"""
tools/kite_session.py: the login code is read from the address pasted after login, and the API key from the login
link (a mistake made on 8 Dec 2026) is caught with a plain message instead of a failed exchange.
Run: PYTHONPATH=. python tests/test_kite_session.py
"""

from tools.kite_session import not_a_request_token, request_token_from

KEY = "abc123key"


def test_the_address_after_login_gives_the_code():
    assert request_token_from("https://127.0.0.1/?action=login&status=success&request_token=XYZ789") == "XYZ789"
    assert request_token_from("action=login&request_token=XYZ789&status=success") == "XYZ789"
    assert request_token_from("  XYZ789 ") == "XYZ789"
    assert not_a_request_token("XYZ789", KEY) == ""


def test_the_api_key_or_the_login_link_is_refused_with_a_reason():
    for pasted in (KEY, f"https://kite.zerodha.com/connect/login?api_key={KEY}&v=3", ""):
        why = not_a_request_token(request_token_from(pasted), KEY)
        assert why and ("API key" in why or "Nothing pasted" in why), pasted


if __name__ == "__main__":
    import sys
    import traceback

    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"  PASS  {fn.__name__}")
        except Exception:
            failed += 1
            print(f"  FAIL  {fn.__name__}")
            traceback.print_exc()
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
