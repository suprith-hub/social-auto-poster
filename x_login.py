#!/usr/bin/env python3
"""
One-time X login (OAuth 2.0 with PKCE). Run it on your own computer:

    python3 x_login.py

It asks for your app's Client ID and Client Secret (from the X developer
portal, "Keys and tokens" -> OAuth 2.0 Client ID and Client Secret), opens X in
your browser so you can approve the app, and saves the refresh token to
.x_refresh_token (git-ignored). The token is never printed.

Then put it in GitHub:
    gh secret set X_REFRESH_TOKEN < .x_refresh_token

The callback URL in your X app settings must match --redirect-uri
(default http://127.0.0.1:8765/callback). If you registered a website URL
instead, pass it with --redirect-uri and paste the address you land on.
"""
import argparse
import base64
import getpass
import hashlib
import http.server
import os
import secrets
import sys
import threading
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests

AUTH_URL = "https://x.com/i/oauth2/authorize"
TOKEN_URL = "https://api.x.com/2/oauth2/token"
SCOPES = "tweet.read tweet.write users.read media.write offline.access"
TOKEN_FILE = Path(__file__).resolve().parent / ".x_refresh_token"


def wait_for_local_callback(redirect_uri: str) -> str:
    """Serve the redirect on 127.0.0.1/localhost and return the full URL X sends back."""
    u = urlparse(redirect_uri)
    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if urlparse(self.path).path != (u.path or "/"):
                self.send_response(404)
                self.end_headers()
                return
            result["url"] = f"{u.scheme}://{u.netloc}{self.path}"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<h2>Done. You can close this tab and go back to the terminal.</h2>")
            threading.Thread(target=self.server.shutdown, daemon=True).start()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer((u.hostname, u.port or 80), Handler)
    server.serve_forever()
    return result["url"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--redirect-uri", default="http://127.0.0.1:8765/callback")
    args = ap.parse_args()

    client_id = os.environ.get("X_CLIENT_ID") or input("X Client ID: ").strip()
    client_secret = os.environ.get("X_CLIENT_SECRET") or getpass.getpass(
        "X Client Secret (hidden): ").strip()

    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    url = AUTH_URL + "?" + urlencode({
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": args.redirect_uri,
        "scope": SCOPES,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    })

    print("\nOpening X in your browser. Log in as the account that should post, "
          "then click Authorize app.\nIf the browser does not open, visit:\n\n" + url + "\n")
    webbrowser.open(url)

    host = urlparse(args.redirect_uri).hostname
    if host in ("127.0.0.1", "localhost"):
        back = wait_for_local_callback(args.redirect_uri)
    else:
        back = input("After approving, paste the full address from the browser bar: ").strip()

    q = parse_qs(urlparse(back).query)
    if q.get("state", [""])[0] != state:
        sys.exit("State did not match. Start again.")
    if "code" not in q:
        sys.exit(f"X did not return a code: {q.get('error', ['unknown'])[0]}")

    r = requests.post(TOKEN_URL, auth=(client_id, client_secret), data={
        "grant_type": "authorization_code",
        "code": q["code"][0],
        "redirect_uri": args.redirect_uri,
        "code_verifier": verifier,
    }, timeout=60)
    if not r.ok:
        sys.exit(f"Token request failed ({r.status_code}): {r.text[:300]}")
    body = r.json()
    if not body.get("refresh_token"):
        sys.exit("X returned no refresh token. Check that offline.access is allowed.")

    TOKEN_FILE.write_text(body["refresh_token"])
    TOKEN_FILE.chmod(0o600)
    print(f"\nSaved refresh token to {TOKEN_FILE.name} (scopes: {body.get('scope')}).")
    print("Now run:  gh secret set X_REFRESH_TOKEN < .x_refresh_token")
    print("Also add X_CLIENT_ID and X_CLIENT_SECRET as repository secrets.")


if __name__ == "__main__":
    main()
