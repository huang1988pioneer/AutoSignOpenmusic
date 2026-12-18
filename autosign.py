"""OpenMusic AI daily auto sign-in + reward claim via public HTTP API.

Pure stdlib (urllib). No third-party dependencies.

Auth (GitHub Secrets):
  * OPENMUSIC_ACCESS_TOKEN     account 1 cookie value from the browser (preferred)
  * OPENMUSIC_ACCESS_TOKEN2 … OPENMUSIC_ACCESS_TOKEN33
                               extra accounts; the workflow maps each to this env var
  * OPENMUSIC_COOKIES          optional full Cookie header (account 1)
  * OPENMUSIC_EMAIL + OPENMUSIC_PASSWORD(_MD5)  optional email-account fallback

Session refresh (the API has no refresh-token endpoint):
  * Set-Cookie renewals sent back by the backend are adopted for the rest of
    the run instead of replaying the value we started with.
  * If the cookie is dead and OPENMUSIC_EMAIL + OPENMUSIC_PASSWORD(_MD5) are
    set, autosign re-logins once to mint a new session and retries; without
    credentials it still exits 2 and asks for the secret to be updated.

Flow (reverse-engineered from the production web client, chunk 13471):
  1. Session cookie OPENMUSIC_ACCESS_TOKEN on .openmusic.ai
     (or POST {BASE}/common-api/v1/login {email, password: md5_hex} to mint it)
  2. GET  {BASE}/common-api/v1/user             -> profile + credit balances
  3. GET  {BASE}/api/activity/check-in/status?entry=refresh
     -> activity_id, today_checked_in, reward_rules
  4. POST {BASE}/api/activity/check-in/claim    {activity_id}
     -> data.alreadyCheckedIn / data.rewardGranted

CHECKIN_ENDPOINT still overrides step 4 if you need a one-off path.

Exit codes: 0 claimed/already-claimed/skipped, 1 config/runtime error,
            2 login failed, 3 claim failed.
"""

from __future__ import annotations

import argparse
import hashlib
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SUCCESS_CODE = 200
CHECKIN_STATUS_PATH = "api/activity/check-in/status?entry=refresh"
CHECKIN_CLAIM_PATH = "api/activity/check-in/claim"
TAIPEI = timezone(timedelta(hours=8))


def next_month(today: date) -> date:
    return (today.replace(day=28) + timedelta(days=4)).replace(day=1)


def seven_days_complete(status, today: date) -> bool:
    """Require a fresh day after the last reward, not just a seven-day calendar."""
    if not isinstance(status, dict) or not (
        status.get("authenticated") is True
        and not status.get("login_required")
        and status.get("activity_available") is True
        and status.get("today_checked_in") is False
        and status.get("can_check_in") is False
        and status.get("completed") is True
        and status.get("totalCheckInDays") == 7
        and status.get("next_reward_day") is None
    ):
        return False
    activity = status.get("activity") or {}
    rules = activity.get("reward_rules") or status.get("reward_rules")
    if rules and [r.get("day") for r in rules if isinstance(r, dict)] != list(range(1, 8)):
        return False
    # At the Taipei month boundary the service may still show the old UTC cycle.
    end = activity.get("end_at")
    if isinstance(end, (int, float)) and datetime.fromtimestamp(end, TAIPEI).date() <= today:
        return False
    return True


def no_checkin_activity(status):
    return (isinstance(status, dict)
            and status.get("authenticated") is True
            and not status.get("login_required")
            and status.get("activity_available") is False
            and status.get("today_checked_in") is False
            and status.get("can_check_in", False) is False
            and activity_id_from_status(status) is None)


def due_accounts(accounts, markers, today: date):
    """A marker is valid only during the month immediately before its retry date."""
    retry = next_month(today)
    waiting = {name.removesuffix("-absent") for name in markers}
    return [n for n in accounts if f"openmusic-until-{retry}-{n}" not in waiting]

# Frontend error catalogue (module 16094 in the web client).
ERROR_NAMES = {
    400002: "EMAIL_NOT_ACTIVATED",
    400004: "EMAIL_NOT_REGISTERED",
    400005: "INCORRECT_PASSWORD",
    400009: "RESET_PASSWORD_NO_PASSWORD_SET",
    400010: "REQUEST_TOO_FREQUENT",
    401001: "ACCOUNT_DISABLED",
    500000: "CREDIT_NOT_ENOUGH",
}


class ApiError(Exception):
    def __init__(self, code, message, path=""):
        super().__init__(f"API {path} -> code={code} message={message!r}")
        self.code = code
        self.message = message
        self.path = path


class ClaimNotConfigured(Exception):
    pass


def md5_hex(password: str) -> str:
    """The web client MD5-hashes the password (CryptoJS MD5, hex) before login."""
    return hashlib.md5(password.encode("utf-8")).hexdigest()


def parse_cookie_header(raw):
    """Parse a Cookie header, JSON object, or Playwright storage-state JSON."""
    raw = (raw or "").strip()
    if not raw:
        return {}
    if raw[0] in "{[":
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict):
            items = data.get("cookies") if isinstance(data.get("cookies"), list) else None
            if items is not None:
                return {
                    str(item.get("name")): str(item.get("value", ""))
                    for item in items
                    if isinstance(item, dict) and item.get("name")
                }
            return {str(key): str(value) for key, value in data.items() if value is not None}
        if isinstance(data, list):
            return {
                str(item.get("name")): str(item.get("value", ""))
                for item in data
                if isinstance(item, dict) and item.get("name")
            }
    cookies = {}
    skip_prefixes = (
        "path=", "domain=", "expires=", "max-age=", "secure", "httponly", "samesite=",
    )
    for part in raw.split(";"):
        part = part.strip()
        if not part or part.lower().startswith(skip_prefixes):
            continue
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        name, value = name.strip(), value.strip().strip('"')
        if name:
            cookies[name] = value
    return cookies


def session_cookies_from_env(env):
    cookies = {}
    raw = env.get("OPENMUSIC_COOKIES", "").strip()
    if raw:
        cookies.update(parse_cookie_header(raw))
    token = env.get("OPENMUSIC_ACCESS_TOKEN", "").strip()
    if token:
        if "OPENMUSIC_ACCESS_TOKEN=" in token or "OPENMUSIC_SESSION_ID=" in token:
            cookies.update(parse_cookie_header(token))
        else:
            cookies["OPENMUSIC_ACCESS_TOKEN"] = token
    session_id = env.get("OPENMUSIC_SESSION_ID", "").strip()
    if session_id:
        cookies["OPENMUSIC_SESSION_ID"] = session_id
    return {name: value for name, value in cookies.items() if name and value}


class OpenMusicClient:
    def __init__(self, base_url="https://www.openmusic.ai", timeout=30):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )
        self.cookies = {}
        self.renewed = []

    @property
    def _cookie_header(self):
        return "; ".join(f"{name}={value}" for name, value in self.cookies.items())

    def apply_cookies(self, cookies):
        """Reuse a browser session instead of posting email/password."""
        cookies = {str(name): str(value) for name, value in (cookies or {}).items() if name and value}
        self.cookies.update(cookies)
        host = urllib.parse.urlparse(self.base_url).hostname or "www.openmusic.ai"
        domain = host[4:] if host.startswith("www.") else host
        if domain and not domain.startswith("."):
            domain = "." + domain
        for name, value in cookies.items():
            self.jar.set_cookie(http.cookiejar.Cookie(
                version=0,
                name=name,
                value=value,
                port=None,
                port_specified=False,
                domain=domain,
                domain_specified=True,
                domain_initial_dot=True,
                path="/",
                path_specified=True,
                secure=True,
                expires=None,
                discard=True,
                comment=None,
                comment_url=None,
                rest={"HttpOnly": None},
                rfc2109=False,
            ))

    def clear_cookies(self):
        """Drop the current session, e.g. right before a re-login refresh."""
        self.cookies.clear()
        self.jar.clear()

    def _absorb_set_cookie(self, headers):
        """Adopt session cookies the backend rotates mid-flight.

        The Cookie header is rendered from self.cookies, so without this the
        value we started with would be replayed forever and any renewal the
        server hands back in Set-Cookie would be thrown away.
        """
        get_all = getattr(headers, "get_all", None)
        if get_all is None:
            return
        for raw in get_all("Set-Cookie") or []:
            name, _, value = raw.split(";", 1)[0].strip().partition("=")
            name, value = name.strip(), value.strip().strip('"')
            if not name:
                continue
            if not value:  # server clearing the cookie
                self.cookies.pop(name, None)
                continue
            if self.cookies.get(name) != value:
                if name in self.cookies and name not in self.renewed:
                    self.renewed.append(name)
                self.cookies[name] = value

    def _request(self, method, path, body=None):
        url = self.base_url + "/" + path.lstrip("/")
        data = None
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) autosign/1.0",
            "Accept": "application/json",
            "Origin": self.base_url,
            "Referer": self.base_url + "/",
        }
        if self._cookie_header:
            headers["Cookie"] = self._cookie_header
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                self._absorb_set_cookie(resp.headers)
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            self._absorb_set_cookie(e.headers)
            raw = e.read().decode("utf-8", errors="replace") or "{}"
            try:
                env = json.loads(raw)
                raise ApiError(env.get("code", e.code), env.get("message", raw[:200]), path)
            except (ValueError, ApiError) as exc:
                if isinstance(exc, ApiError):
                    raise
                raise ApiError(e.code, f"HTTP {e.code}: {raw[:200]}", path)
        try:
            return json.loads(raw)
        except ValueError:
            raise ApiError(-1, f"non-JSON response: {raw[:200]!r}", path)

    @staticmethod
    def _check(envelope, path):
        code = envelope.get("code")
        if code != SUCCESS_CODE:
            raise ApiError(code, envelope.get("message", ""), path)
        return envelope.get("data")

    def login(self, email, password_or_md5, password_is_md5=False):
        body = {
            "email": email,
            "password": password_or_md5 if password_is_md5 else md5_hex(password_or_md5),
            "utm": None,
            "source": None,
        }
        env = self._request("POST", "common-api/v1/login", body)
        return self._check(env, "common-api/v1/login")

    def get_user(self):
        env = self._request("GET", "common-api/v1/user")
        return self._check(env, "common-api/v1/user")

    def get_activities_current(self):
        # Next.js proxy route; returns {"code":200,"data":None} when logged out.
        env = self._request("GET", "api/activities/current")
        return self._check(env, "api/activities/current")

    def get_checkin_status(self, entry="refresh"):
        path = (
            CHECKIN_STATUS_PATH
            if entry == "refresh"
            else f"api/activity/check-in/status?entry={entry}"
        )
        env = self._request("GET", path)
        return self._check(env, path)

    def get_credit_log(self, per_page=5):
        env = self._request(
            "GET",
            f"common-api/v1/user-credit-change-log?per_page={per_page}"
            "&order_by=occurred_at&sort_direction=desc",
        )
        return self._check(env, "common-api/v1/user-credit-change-log")

    def claim(self, method, path, body=None, already_claimed_codes=()):
        env = self._request(method, path, body)
        code = env.get("code")
        data = env.get("data")
        already = code in already_claimed_codes or (
            isinstance(data, dict) and bool(data.get("alreadyCheckedIn"))
        )
        if code == SUCCESS_CODE or already:
            return {"already": already, "data": data, "message": env.get("message", "")}
        raise ApiError(code, env.get("message", ""), path)


def activity_id_from_status(data):
    """activity_id is nested on the activity object when logged in."""
    if not isinstance(data, dict):
        return None
    if data.get("activity_id") is not None:
        return data["activity_id"]
    for key in ("activity", "check_in", "checkin"):
        nested = data.get(key)
        if isinstance(nested, dict) and nested.get("activity_id") is not None:
            return nested["activity_id"]
    for value in data.values():
        if isinstance(value, dict) and value.get("activity_id") is not None:
            return value["activity_id"]
    return None


def credit_units(data):
    """OpenMusic sidebar: first quota + first credit balance, in tenths of a point."""
    if not isinstance(data, dict):
        return None
    total = 0
    known = False
    for key, field in (("permissions_quota", "remaining"), ("user_credit_balances", "credits")):
        rows = data.get(key)
        if rows is None:
            continue
        if not isinstance(rows, list):
            return None
        if not rows:
            continue
        raw = rows[0].get(field) if isinstance(rows[0], dict) else None
        if isinstance(raw, str) and raw.isascii() and raw.isdigit() and len(raw) <= 12:
            raw = int(raw)
        if type(raw) is not int or raw < 0:
            return None
        total += raw
        known = True
    return total if known else None


def summarize_user(data):
    units = credit_units(data)
    if units is None:
        return "credits unknown"
    return f"credits={units // 10}" + (f".{units % 10}" if units % 10 else "")


EXPIRED_HINT = ("hint: cookie/session expired — update OPENMUSIC_ACCESS_TOKEN "
                "in GitHub Secrets")
RELOGIN_HINT = ("hint: set OPENMUSIC_EMAIL + OPENMUSIC_PASSWORD (or "
                "OPENMUSIC_PASSWORD_MD5) so autosign can re-login by itself "
                "when the cookie expires")


def _login(client, email, password, password_md5):
    """Mint a fresh session cookie. Returns 0, or the exit code to fail with."""
    try:
        client.login(email, password_md5 or password,
                     password_is_md5=bool(password_md5))
    except ApiError as e:
        name = ERROR_NAMES.get(e.code, "")
        print(f"LOGIN FAILED code={e.code} {name}")
        if e.code == 400010:
            print("hint: rate limited, retry later (GitHub Actions `retry` handles this)")
        return 2
    print("LOGIN OK")
    return 0


def _write_summary(env, account, claim_status, before):
    summary = env.get("GITHUB_STEP_SUMMARY")
    if not summary:
        return
    with open(summary, "a", encoding="utf-8") as f:
        f.write(f"### OpenMusic autosign\n- session: {account} OK\n"
                f"- claim: {claim_status}\n"
                f"- before: {before}\n")


def run(args, env=os.environ):
    email = env.get("OPENMUSIC_EMAIL", "").strip()
    password = env.get("OPENMUSIC_PASSWORD", "")
    password_md5 = env.get("OPENMUSIC_PASSWORD_MD5", "").strip()
    base = env.get("OPENMUSIC_BASE_URL", "https://www.openmusic.ai").strip()
    cookies = session_cookies_from_env(env)
    if not cookies and (not email or (not password and not password_md5)):
        print(
            "missing OPENMUSIC_ACCESS_TOKEN "
            "(copy that one cookie value from the browser). "
            "OPENMUSIC_COOKIES is optional if you paste a full Cookie header.",
            file=sys.stderr,
        )
        return 1

    client = OpenMusicClient(base_url=base)
    account = env.get("ACCOUNT_NUMBER", "current")
    # A dead cookie is only refreshable when we also hold the credentials that
    # minted it; on the email/password path we have just logged in anyway.
    can_relogin = bool(cookies and email and (password or password_md5))
    if cookies:
        client.apply_cookies(cookies)
        print("SESSION COOKIES " + ",".join(sorted(cookies)))
    else:
        rc = _login(client, email, password, password_md5)
        if rc:
            return rc

    def describe(data):
        # The repository and its Actions logs and job summaries can be public.
        return "credits private" if env.get("GITHUB_ACTIONS") else summarize_user(data)

    state = {}

    def load_state():
        """Read-only state first so --probe / logs always show balances.

        Returns (expired_reason, fatal_rc). A reason means the session is dead
        and a re-login may revive it; fatal_rc is the exit code to use if not.
        """
        state.clear()
        try:
            user = client.get_user()
        except ApiError as e:
            print(f"USER FETCH FAILED code={e.code}")
            return ("user fetch failed", 2) if cookies else (None, 1)
        state["user"] = user
        print("USER", describe(user))
        user_email = (user.get("user") or {}).get("email") if isinstance(user, dict) else None
        if not user_email and cookies and not (
                isinstance(user, dict) and (user.get("user") or {}).get("id")):
            print("SESSION EXPIRED: /common-api/v1/user has no logged-in profile")
            return "/common-api/v1/user has no logged-in profile", 2
        try:
            status = client.get_checkin_status()
        except ApiError as e:
            print(f"CHECKIN_STATUS FAILED code={e.code}")
            return None, 3
        if not isinstance(status, dict):
            print("CHECKIN_STATUS FAILED: invalid status")
            return None, 3
        state["checkin"] = status
        fields = ("authenticated", "activity_available", "today_checked_in",
                  "can_check_in", "totalCheckInDays", "completed", "next_reward_day")
        print("CHECKIN_STATUS", json.dumps({k: status[k] for k in fields if k in status}))
        if status.get("login_required") or status.get("authenticated") is False:
            print("SESSION EXPIRED: sign-in required")
            return "sign-in required", 2
        if args.probe:
            try:
                print("ACTIVITY", json.dumps(client.get_activities_current())[:1000])
                print("CREDIT_LOG", json.dumps(client.get_credit_log())[:800])
            except ApiError as e:
                print(f"PROBE FAILED code={e.code}")
        return None, 0

    expired, fatal = load_state()
    if expired and can_relogin:
        print(f"SESSION REFRESH: {expired} — re-logging in")
        client.clear_cookies()
        rc = _login(client, email, password, password_md5)
        if rc:
            return rc
        expired, fatal = load_state()
        if not expired:
            print("SESSION REFRESHED: cookie renewed by re-login, continuing")
    if expired or fatal:
        if expired and can_relogin:
            print("hint: re-login succeeded but the session still reads as logged "
                  "out; check OPENMUSIC_EMAIL / OPENMUSIC_PASSWORD")
        elif expired:
            print(EXPIRED_HINT)
            print(RELOGIN_HINT)
        return fatal or 2

    if client.renewed:
        print("SESSION COOKIE ROTATED " + ",".join(client.renewed) +
              " (server issued a fresh value; the stored secret still has the old one)")

    user = state.get("user")
    checkin = state.get("checkin")

    if args.probe:
        print("PROBE MODE: state dumped, no claim attempted")
        return 0

    already = [int(x) for x in env.get("ALREADY_CLAIMED_CODES", "").split(",") if x.strip().isdigit()]
    before = describe(user)

    if isinstance(checkin, dict) and checkin.get("today_checked_in"):
        print(f"ALREADY CLAIMED today_checked_in=true {before}")
        _write_summary(env, account, "already claimed", before)
        return 0

    # The API returns these flags before a claim is allowed.  In particular,
    # completed=true is the end of a reward cycle, where the claim endpoint
    # currently responds with HTTP 500 instead of a useful business error.
    today = datetime.now(TAIPEI).date()
    absent = no_checkin_activity(checkin)
    if absent or seven_days_complete(checkin, today):
        retry = next_month(today)
        reason = "no check-in activity" if absent else "7 days complete"
        print(f"{reason}: next check {retry} (Asia/Taipei)")
        _write_summary(env, account, f"{reason}, next check {retry}", before)
        if env.get("GITHUB_OUTPUT") and env.get("RUNNER_TEMP"):
            marker = Path(env["RUNNER_TEMP"]) / "next-check.txt"
            marker.write_text(f"{retry}\n", encoding="utf-8")
            with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                output.write(f"retry={retry}\n")
                if absent:
                    output.write("suffix=-absent\n")
        return 0

    if isinstance(checkin, dict) and checkin.get("completed"):
        print(f"CHECK-IN ACTIVITY COMPLETED completed=true; skipping claim {before}")
        _write_summary(env, account, "activity completed (skipped)", before)
        return 0

    if isinstance(checkin, dict) and checkin.get("can_check_in") is False:
        print(f"CHECK-IN UNAVAILABLE can_check_in=false; skipping claim {before}")
        _write_summary(env, account, "unavailable (skipped)", before)
        return 0

    endpoint = env.get("CHECKIN_ENDPOINT", "").strip()
    if endpoint:
        parts = endpoint.split(None, 1)
        if len(parts) != 2:
            print("bad CHECKIN_ENDPOINT, want 'METHOD path'", file=sys.stderr)
            return 1
        method, path = parts
        body_raw = env.get("CHECKIN_BODY_JSON", "").strip()
        try:
            body = json.loads(body_raw) if body_raw else None
        except ValueError:
            print("bad CHECKIN_BODY_JSON", file=sys.stderr)
            return 1
    else:
        activity_id = activity_id_from_status(checkin)
        if activity_id is None:
            print("CLAIM FAILED: no activity_id in CHECKIN_STATUS; "
                  "is a check-in campaign running?")
            return 3
        method, path = "POST", CHECKIN_CLAIM_PATH
        body = {"activity_id": activity_id}
        print(f"CLAIM {method} {path} activity_id={activity_id}")

    try:
        # Small delay so a same-second credit-log comparison is meaningful.
        time.sleep(1)
        result = client.claim(method.upper(), path, body, tuple(already))
    except ApiError as e:
        name = ERROR_NAMES.get(e.code, "")
        print(f"CLAIM FAILED code={e.code} {name}")
        return 3
    if result["already"]:
        print(f"ALREADY CLAIMED {before}")
    elif isinstance(result["data"], dict) and result["data"].get("rewardGranted") is False:
        print("CLAIM FAILED: rewardGranted=false")
        return 3
    else:
        try:
            after = describe(client.get_user())
        except ApiError:
            after = "unknown (re-fetch failed)"
        print("CLAIMED", "rewardGranted=true" if isinstance(result["data"], dict)
              and result["data"].get("rewardGranted") is True else "code=200")
        print(f"BEFORE {before}")
        print(f"AFTER  {after}")
    _write_summary(
        env,
        account,
        "already claimed" if result["already"] else "claimed",
        before,
    )
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="OpenMusic AI daily auto sign-in")
    p.add_argument("--probe", action="store_true",
                   help="use session cookies + dump user/activity/credit state, skip claim")
    args = p.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
