"""Read-only OpenMusic sidebar balances. Only an encrypted report leaves Actions."""
import base64
import json
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from autosign import ApiError, OpenMusicClient, credit_units, session_cookies_from_env


def fetch(cookies):
    client = OpenMusicClient(timeout=15)
    client.apply_cookies(cookies)
    try:
        data = client.get_user()
    except ApiError as error:
        return None, "login" if error.code == 401 else "unknown"
    except (OSError, ValueError, AttributeError):
        return None, "unknown"
    user = data.get("user") if isinstance(data, dict) else None
    if not isinstance(user, dict) or not (user.get("id") or user.get("email")):
        return None, "login"
    identity = str(user.get("id") or user["email"]).strip().lower()
    units = credit_units(data)
    return identity, units if units is not None else "unknown"


def collect(env):
    # Preserve slot ordering even when requests finish out of order.
    values = [None] * 33
    pending = {}
    seen = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i in range(33):
            cookies = session_cookies_from_env({
                "OPENMUSIC_ACCESS_TOKEN": env.get(f"TOKEN_{i + 1}", ""),
                "OPENMUSIC_COOKIES": env.get("OPENMUSIC_COOKIES", "") if i == 0 else "",
                "OPENMUSIC_SESSION_ID": env.get("OPENMUSIC_SESSION_ID", "") if i == 0 else "",
            })
            if cookies:
                pending[i] = pool.submit(fetch, cookies)
            elif i == 0 and env.get("OPENMUSIC_EMAIL"):
                values[i] = "login"
        for i, task in pending.items():
            identity, value = task.result()
            if identity in seen:
                value = f"same:{seen[identity]}"
            elif isinstance(value, int):
                seen[identity] = i + 1
            values[i] = value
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
    print("OPENMUSIC_BALANCES_V1", encrypt_report(os.environ["REPORT_PUBLIC_KEY"], collect(os.environ)))
