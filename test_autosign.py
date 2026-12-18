"""Unit tests for autosign.py (stdlib only, mocked transport)."""

import email.message
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import autosign
from autosign import (
    ApiError,
    OpenMusicClient,
    activity_id_from_status,
    md5_hex,
    parse_cookie_header,
    run,
    session_cookies_from_env,
)


class FakeClient(OpenMusicClient):
    def __init__(self, script):
        super().__init__()
        self.script = script  # {(method, path-prefix): envelope or ApiError}
        self.calls = []

    def _request(self, method, path, body=None):
        self.calls.append((method, path, body))
        for (m, prefix), resp in self.script.items():
            if m == method and path.startswith(prefix):
                if isinstance(resp, Exception):
                    raise resp
                return resp
        raise AssertionError(f"unexpected call {method} {path}")


class ExpiringClient(FakeClient):
    """Cookie session reads as logged out until a login mints a new one."""

    def __init__(self, script):
        super().__init__(script)
        self.logged_in = False

    def _request(self, method, path, body=None):
        if path.startswith("common-api/v1/login"):
            envelope = super()._request(method, path, body)
            self.logged_in = True
            return envelope
        if not self.logged_in and path.startswith("api/activity/check-in/status"):
            self.calls.append((method, path, body))
            return {"code": 200, "message": "ok",
                    "data": {"authenticated": False, "login_required": True,
                             "activity_available": True, "today_checked_in": False}}
        return super()._request(method, path, body)


def fake_headers(set_cookie_values):
    headers = email.message.Message()
    for value in set_cookie_values:
        headers["Set-Cookie"] = value
    return headers


def run_with(monkey_client, env, argv):
    import argparse
    orig = OpenMusicClient
    autosign.OpenMusicClient = lambda base_url="", timeout=30: monkey_client
    try:
        return run(argparse.Namespace(**argv), env=dict(env))
    finally:
        autosign.OpenMusicClient = orig


BASE_ENV = {"OPENMUSIC_EMAIL": "a@b.c", "OPENMUSIC_PASSWORD": "s3cret"}
COOKIE_ENV = {
    "OPENMUSIC_COOKIES": "OPENMUSIC_ACCESS_TOKEN=tok; OPENMUSIC_SESSION_ID=sid",
}
OVERRIDE_ENV = dict(BASE_ENV, CHECKIN_ENDPOINT="POST common-api/v1/checkin")


def ok_user():
    return {"code": 200, "message": "success",
            "data": {"user": {"email": "a@b.c", "id": 1},
                     "permissions_quota": [{"remaining": 50}], "user_credit_balances": [{"credits": 100}]}}


def ok_checkin(today=False, activity_id=42, *, can_check_in=None, completed=False):
    if can_check_in is None:
        can_check_in = not today
    data = {
        "authenticated": True,
        "activity_available": True,
        "today_checked_in": today,
        "can_check_in": can_check_in,
        "completed": completed,
        "activity_id": activity_id,
        "activity": {"activity_id": activity_id, "reward_rules": [{"day": 1, "credits": 10}]},
    }
    return {"code": 200, "message": "ok", "data": data}


def base_script(extra=None):
    script = {
        ("POST", "common-api/v1/login"): {"code": 200, "message": "ok", "data": {}},
        ("GET", "common-api/v1/user"): ok_user(),
        ("GET", "api/activities/current"): {"code": 200, "message": "ok", "data": None},
        ("GET", "api/activity/check-in/status"): ok_checkin(),
        ("GET", "common-api/v1/user-credit-change-log"):
            {"code": 200, "message": "ok", "data": {"list": []}},
    }
    if extra:
        script.update(extra)
    return script


class TestMonthlySchedule(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 25)
        self.status = ok_checkin(can_check_in=False, completed=True)["data"]
        self.status.update(totalCheckInDays=7, next_reward_day=None)
        self.status["activity"]["reward_rules"] = [{"day": d} for d in range(1, 8)]

    def test_seventh_day_waits_for_the_next_daily_status(self):
        for overrides in (
            {"today_checked_in": True}, {"totalCheckInDays": 6},
            {"completed": False}, {"next_reward_day": 8}, {"can_check_in": True},
            {"authenticated": False}, {"login_required": True},
            {"activity_available": False}, {"today_checked_in": None},
        ):
            with self.subTest(overrides=overrides):
                self.assertFalse(autosign.seven_days_complete(self.status | overrides, self.today))
        self.status["activity"]["reward_rules"].append({"day": 8})
        self.assertFalse(autosign.seven_days_complete(self.status, self.today))

    def test_day_eight_writes_only_the_first_of_next_month_without_posting(self):
        c = FakeClient(base_script({
            ("GET", "api/activity/check-in/status"): {"code": 200, "data": self.status},
        }))
        with tempfile.TemporaryDirectory() as directory, patch("autosign.datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 25, 10, tzinfo=autosign.TAIPEI)
            output = Path(directory) / "output"
            summary = Path(directory) / "summary"
            env = dict(COOKIE_ENV, RUNNER_TEMP=directory, GITHUB_OUTPUT=str(output),
                       GITHUB_STEP_SUMMARY=str(summary), ACCOUNT_NUMBER="1")
            with redirect_stdout(io.StringIO()) as log:
                self.assertEqual(run_with(c, env, {"probe": False}), 0)
            self.assertEqual(output.read_text(), "retry=2027-01-01\n")
            self.assertEqual((Path(directory) / "next-check.txt").read_text(), "2027-01-01\n")
            self.assertNotIn("a@b.c", log.getvalue() + summary.read_text())
            self.assertFalse(any(m == "POST" for m, _, _ in c.calls))

    def test_day_eight_still_claims_when_available(self):
        self.status.update(completed=False, can_check_in=True, next_reward_day=8)
        c = FakeClient(base_script({
            ("GET", "api/activity/check-in/status"): {"code": 200, "data": self.status},
            ("POST", "api/activity/check-in/claim"): {"code": 200, "data": {"rewardGranted": True}},
        }))
        self.assertEqual(run_with(c, COOKIE_ENV, {"probe": False}), 0)
        self.assertTrue(any(m == "POST" for m, _, _ in c.calls))

    def test_january_first_does_not_defer_again_for_stale_december_activity(self):
        self.status["activity"]["end_at"] = datetime(2027, 1, 1, 8, tzinfo=autosign.TAIPEI).timestamp()
        self.assertTrue(autosign.seven_days_complete(self.status, self.today))
        self.assertFalse(autosign.seven_days_complete(self.status, date(2027, 1, 1)))

    def test_pause_is_per_account_and_expires_on_first_even_after_a_missed_run(self):
        markers = {"openmusic-until-2027-01-01-2", "openmusic-until-2026-12-01-1"}
        self.assertEqual(autosign.due_accounts([1, 2, 22], markers, self.today), [1, 22])
        self.assertEqual(autosign.due_accounts([2], markers, date(2026, 12, 31)), [])
        for day in (1, 2):
            self.assertEqual(autosign.due_accounts([2], markers, date(2027, 1, day)), [2])
        self.assertEqual(autosign.next_month(date(2028, 2, 29)), date(2028, 3, 1))

    def test_status_failure_never_claims_or_defers(self):
        c = FakeClient(base_script({
            ("GET", "api/activity/check-in/status"): ApiError(503, "unavailable"),
        }))
        self.assertEqual(run_with(c, COOKIE_ENV, {"probe": False}), 3)
        self.assertFalse(any(m == "POST" for m, _, _ in c.calls))


class TestAutosign(unittest.TestCase):
    def test_md5_vector(self):
        self.assertEqual(md5_hex("password"), "5f4dcc3b5aa765d61d8327deb882cf99")

    def test_parse_cookie_header(self):
        cookies = parse_cookie_header(
            "OPENMUSIC_ACCESS_TOKEN=abc; OPENMUSIC_SESSION_ID=xyz; Path=/"
        )
        self.assertEqual(cookies["OPENMUSIC_ACCESS_TOKEN"], "abc")
        self.assertEqual(cookies["OPENMUSIC_SESSION_ID"], "xyz")
        self.assertNotIn("Path", cookies)

    def test_session_cookies_from_token_secret(self):
        cookies = session_cookies_from_env({
            "OPENMUSIC_ACCESS_TOKEN": "jwt-token",
            "OPENMUSIC_SESSION_ID": "sid",
        })
        self.assertEqual(cookies["OPENMUSIC_ACCESS_TOKEN"], "jwt-token")
        self.assertEqual(cookies["OPENMUSIC_SESSION_ID"], "sid")

    def test_cookie_session_skips_login(self):
        c = FakeClient(base_script({
            ("POST", "api/activity/check-in/claim"):
                {"code": 200, "message": "claimed", "data": {"rewardGranted": True}},
        }))
        rc = run_with(c, COOKIE_ENV, {"probe": False})
        self.assertEqual(rc, 0)
        self.assertFalse(any(p.endswith("login") for _, p, _ in c.calls))
        self.assertTrue(any("claim" in p for _, p, _ in c.calls))
        self.assertIn("OPENMUSIC_ACCESS_TOKEN=tok", c._cookie_header)

    def test_set_cookie_renewal_replaces_stale_value(self):
        c = OpenMusicClient()
        c.apply_cookies({"OPENMUSIC_ACCESS_TOKEN": "old", "OPENMUSIC_SESSION_ID": "sid"})
        c._absorb_set_cookie(fake_headers([
            "OPENMUSIC_ACCESS_TOKEN=new; Path=/; HttpOnly; Secure",
        ]))
        self.assertEqual(c.cookies["OPENMUSIC_ACCESS_TOKEN"], "new")
        self.assertEqual(c.cookies["OPENMUSIC_SESSION_ID"], "sid")
        self.assertEqual(c.renewed, ["OPENMUSIC_ACCESS_TOKEN"])
        self.assertIn("OPENMUSIC_ACCESS_TOKEN=new", c._cookie_header)
        self.assertNotIn("=old", c._cookie_header)

    def test_set_cookie_clear_drops_cookie(self):
        c = OpenMusicClient()
        c.apply_cookies({"OPENMUSIC_ACCESS_TOKEN": "old"})
        c._absorb_set_cookie(fake_headers(["OPENMUSIC_ACCESS_TOKEN=; Max-Age=0"]))
        self.assertNotIn("OPENMUSIC_ACCESS_TOKEN", c.cookies)
        self.assertEqual(c._cookie_header, "")

    def test_clear_cookies_empties_session(self):
        c = OpenMusicClient()
        c.apply_cookies({"OPENMUSIC_ACCESS_TOKEN": "old"})
        c.clear_cookies()
        self.assertEqual(c.cookies, {})
        self.assertEqual(c._cookie_header, "")
        self.assertEqual(list(c.jar), [])

    def test_expired_cookie_relogins_and_claims(self):
        env = dict(COOKIE_ENV, **BASE_ENV)
        c = ExpiringClient(base_script({
            ("POST", "api/activity/check-in/claim"):
                {"code": 200, "message": "claimed", "data": {"rewardGranted": True}},
        }))
        self.assertEqual(run_with(c, env, {"probe": False}), 0)
        self.assertTrue(any(p.endswith("common-api/v1/login") for _, p, _ in c.calls))
        self.assertTrue(any("claim" in p for _, p, _ in c.calls))

    def test_expired_cookie_without_credentials_still_exit_2(self):
        c = ExpiringClient(base_script())
        self.assertEqual(run_with(c, COOKIE_ENV, {"probe": False}), 2)
        self.assertFalse(any(p.endswith("common-api/v1/login") for _, p, _ in c.calls))

    def test_relogin_failure_exit_2(self):
        env = dict(COOKIE_ENV, **BASE_ENV)
        c = ExpiringClient(base_script({
            ("POST", "common-api/v1/login"): ApiError(400005, "wrong password", "login"),
        }))
        self.assertEqual(run_with(c, env, {"probe": False}), 2)
        self.assertFalse(any("claim" in p for _, p, _ in c.calls))

    def test_expired_cookie_login_required_exit_2(self):
        c = FakeClient(base_script({
            ("GET", "api/activity/check-in/status"):
                {"code": 200, "message": "ok",
                 "data": {"authenticated": False, "login_required": True,
                          "activity_available": True, "today_checked_in": False}},
        }))
        self.assertEqual(run_with(c, COOKIE_ENV, {"probe": False}), 2)
        self.assertFalse(any("claim" in p for _, p, _ in c.calls))

    def test_login_body_uses_md5(self):
        c = FakeClient({("POST", "common-api/v1/login"):
                        {"code": 200, "message": "ok", "data": {}}})
        c.login("a@b.c", "s3cret")
        _, _, body = c.calls[0]
        self.assertEqual(body["password"], md5_hex("s3cret"))
        self.assertEqual(body["email"], "a@b.c")

    def test_activity_id_from_nested_status(self):
        self.assertEqual(activity_id_from_status({"activity_id": 7}), 7)
        self.assertEqual(
            activity_id_from_status({"activity": {"activity_id": 9}}), 9
        )
        self.assertIsNone(activity_id_from_status({"authenticated": False}))

    def test_full_claim_flow(self):
        c = FakeClient(base_script({
            ("POST", "api/activity/check-in/claim"):
                {"code": 200, "message": "claimed", "data": {"rewardGranted": True}},
        }))
        rc = run_with(c, BASE_ENV, {"probe": False})
        self.assertEqual(rc, 0)
        claim = [call for call in c.calls if call[1].startswith("api/activity/check-in/claim")]
        self.assertEqual(claim[0][2], {"activity_id": 42})

    def test_override_endpoint_still_works(self):
        c = FakeClient(base_script({
            ("POST", "common-api/v1/checkin"):
                {"code": 200, "message": "claimed", "data": {"day": 3}},
        }))
        rc = run_with(c, OVERRIDE_ENV, {"probe": False})
        self.assertEqual(rc, 0)
        self.assertTrue(any(p == "common-api/v1/checkin" for _, p, _ in c.calls))

    def test_already_claimed_counts_as_success(self):
        env = dict(OVERRIDE_ENV, ALREADY_CLAIMED_CODES="400099")
        c = FakeClient(base_script({
            ("POST", "common-api/v1/checkin"):
                {"code": 400099, "message": "already claimed today", "data": {}},
        }))
        self.assertEqual(run_with(c, env, {"probe": False}), 0)

    def test_already_checked_in_status_skips_claim(self):
        c = FakeClient(base_script({
            ("GET", "api/activity/check-in/status"): ok_checkin(today=True),
        }))
        self.assertEqual(run_with(c, BASE_ENV, {"probe": False}), 0)
        self.assertFalse(any("claim" in p for _, p, _ in c.calls))

    def test_completed_activity_skips_claim(self):
        c = FakeClient(base_script({
            ("GET", "api/activity/check-in/status"):
                ok_checkin(can_check_in=False, completed=True),
            ("POST", "api/activity/check-in/claim"):
                ApiError(500, "Internal Server Error", "check-in/claim"),
        }))
        self.assertEqual(run_with(c, BASE_ENV, {"probe": False}), 0)
        self.assertFalse(any("claim" in p for _, p, _ in c.calls))

    def test_unavailable_checkin_skips_claim(self):
        c = FakeClient(base_script({
            ("GET", "api/activity/check-in/status"):
                ok_checkin(can_check_in=False),
            ("POST", "api/activity/check-in/claim"):
                ApiError(500, "Internal Server Error", "check-in/claim"),
        }))
        self.assertEqual(run_with(c, BASE_ENV, {"probe": False}), 0)
        self.assertFalse(any("claim" in p for _, p, _ in c.calls))

    def test_claim_already_checked_in_flag(self):
        c = FakeClient(base_script({
            ("POST", "api/activity/check-in/claim"):
                {"code": 200, "message": "ok",
                 "data": {"alreadyCheckedIn": True, "rewardGranted": False}},
        }))
        self.assertEqual(run_with(c, BASE_ENV, {"probe": False}), 0)

    def test_wrong_password_exit_2(self):
        c = FakeClient({("POST", "common-api/v1/login"):
                        ApiError(400005, "wrong password", "login")})
        self.assertEqual(run_with(c, BASE_ENV, {"probe": False}), 2)

    def test_probe_skips_claim(self):
        c = FakeClient(base_script())
        self.assertEqual(run_with(c, BASE_ENV, {"probe": True}), 0)
        self.assertFalse(any("claim" in p for _, p, _ in c.calls))

    def test_missing_activity_id_exit_3(self):
        c = FakeClient(base_script({
            ("GET", "api/activity/check-in/status"): {"code": 200, "data": {
                "authenticated": True, "today_checked_in": False}},
        }))
        self.assertEqual(run_with(c, BASE_ENV, {"probe": False}), 3)

    def test_absent_activity_requires_confirmed_login_and_no_conflicts(self):
        status = dict(authenticated=True, activity_available=False, today_checked_in=False)
        for key in status:
            self.assertFalse(autosign.no_checkin_activity({k:v for k,v in status.items() if k != key}))
        for change in (dict(login_required=True), dict(can_check_in=True), dict(activity_id=42),
                       dict(today_checked_in=True), dict(authenticated=False)):
            self.assertFalse(autosign.no_checkin_activity(status | change))

    def test_absent_activity_pauses_only_this_account(self):
        c = FakeClient(base_script({
            ("GET", "api/activity/check-in/status"):
                {"code": 200, "message": "ok",
                 "data": {"authenticated": True, "activity_available": False,
                          "today_checked_in": False}},
        }))
        with tempfile.TemporaryDirectory() as directory, patch("autosign.datetime") as clock:
            clock.now.return_value = datetime(2028, 2, 29, 21, tzinfo=autosign.TAIPEI)
            output = Path(directory) / "output"
            env = dict(COOKIE_ENV, RUNNER_TEMP=directory, GITHUB_OUTPUT=str(output))
            self.assertEqual(run_with(c, env, {"probe": False}), 0)
            self.assertEqual(output.read_text(), "retry=2028-03-01\nsuffix=-absent\n")
            self.assertFalse(any(m == "POST" for m, _, _ in c.calls))
            markers = ["openmusic-until-2028-03-01-2-absent"]
            self.assertEqual(autosign.due_accounts([1, 2], markers, date(2028, 2, 29)), [1])
            self.assertEqual(autosign.due_accounts([1, 2], markers, date(2028, 3, 1)), [1, 2])

    def test_missing_credentials_exit_1(self):
        c = FakeClient({})
        self.assertEqual(run_with(c, {}, {"probe": False}), 1)


if __name__ == "__main__":
    unittest.main()
