#!/usr/bin/env python3
"""
Daily Kite access token — the manual 2FA step, made less fiddly.

    python tools/kite_session.py
    eval "$(python tools/kite_session.py --eval)"     # sets the token in this shell, prints nothing secret

1. Prints Zerodha's login URL. You open it, log in on Zerodha's own page with
   your own password and 2FA, and copy `request_token` from the redirect URL.
2. You paste the request token, then your API secret at a hidden prompt.
3. It prints an `export KITE_ACCESS_TOKEN=...` line for you to run. With
   --eval, the export lines go only to the shell's `eval`, so the token is
   never shown on screen and there is nothing to copy (or to paste anywhere
   else by mistake).

What it never does: log in for you, read a TOTP seed, store your API secret,
or write anything to disk. The secret lives in this process's memory for one
call and is gone when it exits. SEBI's retail-algo framework expects a human
2FA login each trading day; this keeps that human in the loop.
"""

from __future__ import annotations

import getpass
import os
import shlex
import sys


def _ask(prompt: str) -> str:
    """A prompt on stderr, so `eval "$(...)"` captures only the export lines."""
    print(prompt, end="", file=sys.stderr, flush=True)
    return input().strip()


def main() -> int:
    as_eval = "--eval" in sys.argv[1:]
    out = sys.stderr if as_eval else sys.stdout
    api_key = os.getenv("KITE_API_KEY") or _ask("Kite API key: ")
    if not api_key:
        print("No API key.", file=sys.stderr)
        return 2
    try:
        from kiteconnect import KiteConnect
    except ImportError:
        print("Run: pip install kiteconnect", file=sys.stderr)
        return 2

    kite = KiteConnect(api_key=api_key)
    print("\n1. Open this URL, log in with your own credentials and 2FA:\n", file=out)
    print("   " + kite.login_url(), file=out)
    print("\n2. After login you land on your redirect URL (a page that does not load). Copy the address\n"
          "   of THAT page (it has request_token=... in it) and paste it here. Not the login link above.\n",
          file=out)
    request_token = ""
    for _ in range(3):
        request_token = request_token_from(_ask("address after login (or its request_token): "))
        why = not_a_request_token(request_token, api_key)
        if not why:
            break
        print(why, file=sys.stderr)
        request_token = ""
    if not request_token:
        print("No request token.", file=sys.stderr)
        return 2
    data = None
    for attempt in range(3):            # a mistyped or twice-pasted secret need not cost a new login
        secret = getpass.getpass("API secret (hidden as you paste it: paste once, then Enter): ").strip()
        if not secret:
            print("No secret.", file=sys.stderr)
            continue
        try:
            data = kite.generate_session(request_token, api_secret=secret)
            break
        except Exception as exc:
            if "checksum" in str(exc).lower():
                print("That API secret does not match the app (pasted twice?). Try again: paste it once, "
                      "then Enter.", file=sys.stderr)
                continue
            print(f"Token exchange failed: {exc}", file=sys.stderr)
            if "expired" in str(exc).lower() or "invalid" in str(exc).lower():
                print("The login code is used up or too old: log in to Zerodha again and paste the new address.",
                      file=sys.stderr)
            return 2
        finally:
            secret = None  # noqa: F841 — drop the reference
    if data is None:
        print("Three wrong secrets: start again.", file=sys.stderr)
        return 2
    if as_eval:
        print(f"export KITE_API_KEY={shlex.quote(api_key)}")
        print(f"export KITE_ACCESS_TOKEN={shlex.quote(data['access_token'])}")
        print("\nLogged in: today's token is set in this shell (valid until tomorrow morning).", file=sys.stderr)
        return 0
    print("\nRun this in the shell that runs the trader (valid until tomorrow morning).\n"
          "It is a password for today: never paste it into a chat or a message.\n")
    print(f"   export KITE_API_KEY={api_key}")
    print(f"   export KITE_ACCESS_TOKEN={data['access_token']}\n")
    return 0


def not_a_request_token(token: str, api_key: str) -> str:
    """Why `token` cannot be the login code, or "" if it may be."""
    if not token:
        return "Nothing pasted. Paste the address of the page you landed on after logging in."
    if token == api_key or "kite.zerodha.com" in token or "api_key=" in token:
        return ("That is the API key from the login link, not the login code. Open the link, log in, then copy the "
                "address of the page you land on (it has request_token=... in it) and paste that.")
    return ""


def request_token_from(text: str) -> str:
    """The token itself, whether the whole redirect address was pasted or only the token."""
    if "request_token=" in text:
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(text if "://" in text else "http://x/?" + text.split("?", 1)[-1]).query)
        return (q.get("request_token") or [""])[0].strip()
    return text.strip()


if __name__ == "__main__":
    raise SystemExit(main())
