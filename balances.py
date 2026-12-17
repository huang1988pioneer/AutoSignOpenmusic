"""Read-only OpenMusic sidebar balances. Only an encrypted report leaves Actions."""
import base64
import json
import os
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from autosign import ApiError, OpenMusicClient, credit_units, session_cookies_from_env


def job_aliases():
    # These are display hints only. Never use an alias to deduplicate accounts.
    workflow = Path(__file__).parent / ".github/workflows/autosign.yml"
    return {int(n): alias for n, alias in re.findall(
        r"'account (\d+) - ([^']+)'", workflow.read_text(encoding="utf-8"))}


def fetch(cookies, alias):
    client = OpenMusicClient(timeout=15)
    client.apply_cookies(cookies)
    try:
        data = client.get_user()
    except ApiError as error:
        return None, False, "login" if error.code == 401 else "unknown"
    except (OSError, ValueError, AttributeError):
        return None, False, "unknown"
    user = data.get("user") if isinstance(data, dict) else None
    if not isinstance(user, dict) or not (user.get("id") or user.get("email")):
        return None, False, "login"
    identity = str(user.get("id") or user["email"]).strip().lower()
    units = credit_units(data)
    local_name = str(user.get("email") or "").partition("@")[0].casefold()
    matched = bool(alias) and local_name == alias.casefold()
    return identity, matched, units if units is not None else "unknown"


def collect(env, aliases=None):
    # Preserve slot ordering even when requests finish out of order.
    values = [None] * 33
    pending = {}
    groups = {}
    aliases = aliases or {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i in range(33):
            cookies = session_cookies_from_env({
                "OPENMUSIC_ACCESS_TOKEN": env.get(f"TOKEN_{i + 1}", ""),
                "OPENMUSIC_COOKIES": env.get("OPENMUSIC_COOKIES", "") if i == 0 else "",
                "OPENMUSIC_SESSION_ID": env.get("OPENMUSIC_SESSION_ID", "") if i == 0 else "",
            })
            if cookies:
                pending[i] = pool.submit(fetch, cookies, aliases.get(i + 1))
            elif i == 0 and env.get("OPENMUSIC_EMAIL"):
                values[i] = "login"
        for i, task in pending.items():
            identity, matched, value = task.result()
            values[i] = value
            if identity is not None:
                groups.setdefault(identity, []).append((i, matched))

    for group in groups.values():
        if len(group) < 2:
            continue
        matches = [i for i, matched in group if matched]
        readable = [i for i, _ in group if isinstance(values[i], int)]
        if not readable:
            continue
        # When the email prefix matches exactly one configured job name, that
        # slot owns the amount even if its session was read second.
        owner = matches[0] if len(matches) == 1 else readable[0]
        values[owner] = values[readable[0]]
        kind = "match" if len(matches) == 1 else "same"
        for i, _ in group:
            if i != owner:
                values[i] = f"{kind}:{owner + 1}"
    return values


def encrypt_report(public_key, values):
    # 4096-bit RSA-OAEP/SHA256 accepts 446 bytes. Only the 33 anonymous
    # per-slot values or status codes are included, never the profile or ID.
    payload = json.dumps(values, separators=(",", ":")).encode("ascii")
    with tempfile.TemporaryDirectory() as directory:
        key = Path(directory) / "public.der"
        key.write_bytes(base64.b64decode(public_key, validate=True))
        encrypted = subprocess.check_output([
            "openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", str(key),
            "-keyform", "DER", "-pkeyopt", "rsa_padding_mode:oaep",
            "-pkeyopt", "rsa_oaep_md:sha256", "-pkeyopt", "rsa_mgf1_md:sha256",
        ], input=payload, env={"PATH": os.environ["PATH"]})
    return base64.b64encode(encrypted).decode("ascii")


if __name__ == "__main__":
    print("OPENMUSIC_BALANCES_V1", encrypt_report(os.environ["REPORT_PUBLIC_KEY"], collect(os.environ, job_aliases())))
