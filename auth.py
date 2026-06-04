import os
import json
import re
import sys
import time
import random
import string
from pathlib import Path
from urllib.parse import urlsplit

import requests
from dotenv import load_dotenv
from tgtg import TgtgClient
from tgtg.exceptions import TgtgLoginError, TgtgAPIError

load_dotenv()

BASE_DIR = Path(__file__).parent
TOKENS_FILE = BASE_DIR / "tokens.json"

DATADOME_SDK_URL = "https://api-sdk.datadome.co/sdk/"
DATADOME_KEY = "1D42C2CA6131C526E09F294FE96F94"
DATADOME_SDK_VERSION = "3.0.4"
TGTG_BASE_URL = "https://apptoogoodtogo.com/api/"


def _generate_datadome_cid():
    charset = string.ascii_letters + string.digits + "~_"
    return "".join(random.choice(charset) for _ in range(120))


def fetch_datadome_cookie(user_agent, apk_version, request_url):
    """Fetch a fresh DataDome cookie from their SDK endpoint."""
    params = {
        "camera": '{"auth":"true", "info":"{\\"front\\":\\"2000x1500\\",\\"back\\":\\"5472x3648\\"}"}',
        "cid": _generate_datadome_cid(),
        "ddk": DATADOME_KEY,
        "ddv": DATADOME_SDK_VERSION,
        "ddvc": apk_version,
        "events": '[{"id":1,"message":"response validation","source":"sdk","date":' + str(int(time.time() * 1000)) + "}]",
        "inte": "android-java-okhttp",
        "mdl": "Pixel 7 Pro",
        "os": "Android",
        "osn": "UPSIDE_DOWN_CAKE",
        "osr": "14",
        "osv": "34",
        "request": request_url,
        "screen_d": "3.5",
        "screen_x": "1440",
        "screen_y": "3120",
        "ua": user_agent,
    }
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "*/*",
        "User-Agent": user_agent,
        "Accept-Encoding": "gzip, deflate, br",
    }
    try:
        r = requests.post(DATADOME_SDK_URL, data=params, headers=headers, timeout=10)
        r.raise_for_status()
        data = r.json()
        if data.get("status") == 200 and data.get("cookie"):
            m = re.search(r"datadome=([^;]+)", data["cookie"])
            if m:
                return m.group(1)
    except Exception as e:
        print(f"  Warning: could not fetch DataDome cookie: {e}")
    return None


def inject_datadome_cookie(client, request_url=None):
    """Fetch a DataDome cookie and inject it into the client's session."""
    if request_url is None:
        request_url = TGTG_BASE_URL + "auth/v5/authByEmail"
    apk_version = getattr(client, "version", "24.11.0")
    cookie_value = fetch_datadome_cookie(client.user_agent, apk_version, request_url)
    if cookie_value:
        domain = urlsplit(TGTG_BASE_URL).hostname
        client.session.cookies.set("datadome", cookie_value, domain=f".{domain}", path="/", secure=True)
        return True
    return False


def is_403_error(error):
    """Check if an exception is a 403 DataDome block."""
    try:
        return error.args[0] == 403
    except (IndexError, TypeError):
        return False


def save_tokens(credentials):
    TOKENS_FILE.write_text(json.dumps(credentials, indent=2))
    try:
        TOKENS_FILE.chmod(0o600)
    except OSError:
        pass


def load_tokens():
    if TOKENS_FILE.exists():
        return json.loads(TOKENS_FILE.read_text())
    return None


def get_client():
    tokens = load_tokens()
    if not tokens:
        print("Not logged in. Run: python auth.py")
        sys.exit(1)
    return TgtgClient(
        access_token=tokens["access_token"],
        refresh_token=tokens["refresh_token"],
        user_id=tokens["user_id"],
        cookie=tokens.get("cookie", ""),
    )


def save_client_tokens(client):
    tokens = {
        "access_token": client.access_token,
        "refresh_token": client.refresh_token,
        "user_id": client.user_id,
        "cookie": getattr(client, "cookie", ""),
    }
    save_tokens(tokens)


def login():
    email = os.getenv("TGTG_EMAIL")
    if not email:
        email = input("Enter your TGTG email: ").strip()

    print(f"\nSending login email to {email}...")
    print("Check your inbox and click the login link, then come back here.\n")

    client = TgtgClient(email=email)
    inject_datadome_cookie(client)
    try:
        credentials = client.get_credentials()
    except (TgtgLoginError, TgtgAPIError) as e:
        if is_403_error(e):
            print("  Got 403, refreshing DataDome cookie and retrying...")
            inject_datadome_cookie(client)
            credentials = client.get_credentials()
        else:
            raise
    save_tokens(credentials)
    print("Login successful! Tokens saved.\n")
    return client


def verify_auth():
    """Force a token refresh and handle captcha if needed. Call before polling."""
    client = get_client()
    inject_datadome_cookie(client, TGTG_BASE_URL + "item/v8/")
    try:
        client.get_items(favorites_only=True, page_size=1, page=1)
    except (TgtgLoginError, TgtgAPIError) as e:
        if is_403_error(e):
            print("  Got 403, refreshing DataDome cookie and retrying...")
            inject_datadome_cookie(client, TGTG_BASE_URL + "item/v8/")
            client.get_items(favorites_only=True, page_size=1, page=1)
        else:
            raise
    save_client_tokens(client)
    print("Auth verified. Tokens refreshed and saved.")
    return client


if __name__ == "__main__":
    login()
