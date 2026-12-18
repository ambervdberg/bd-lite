"""The optional server token: where it lives, which hosts may run without it, and the check on each request.

With no token the server trusts every caller that reaches it, which is safe only on loopback.
"""

import hmac
import ipaddress
from collections.abc import Mapping
from http.cookies import CookieError, SimpleCookie

from . import paths


# The board keeps the token in this cookie after its login link, since a page cannot add a header to its own load.
COOKIE_NAME = "bd_lite_token"
COOKIE_DAYS = 365


class BindRefused(Exception):
    """A bind the server will not make. The message says what to fix."""


def read_token() -> str:
    """The token in the server's token file, or "" when there is none. Read once at start, so a change needs a restart."""
    try:
        return paths.token_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def is_loopback(host: str) -> bool:
    """True when `host` only takes connections from this machine. Any other name or address counts as the network."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_bind(host: str, token: str) -> None:
    """Refuse a network bind with no token, since anyone on the network could then read and write every repo."""
    if not token and not is_loopback(host):
        raise BindRefused(f"refusing to listen on {host} without a token: put one in {paths.token_file()} "
                          "or listen on 127.0.0.1")


def presented_token(headers: Mapping[str, str]) -> str:
    """The token a caller sent as `Authorization: Bearer <token>`, else in the board cookie, else ""."""
    scheme, _, value = (headers.get("Authorization") or "").partition(" ")
    if scheme.lower() == "bearer":
        return value.strip()
    cookie = SimpleCookie()
    try:
        cookie.load(headers.get("Cookie") or "")
    except CookieError:
        return ""
    morsel = cookie.get(COOKIE_NAME)
    return morsel.value if morsel else ""


def cookie_header(token: str) -> str:
    """The Set-Cookie value that keeps `token` for the board. HttpOnly keeps it from page scripts, Strict from other sites."""
    cookie = SimpleCookie()
    cookie[COOKIE_NAME] = token
    morsel = cookie[COOKIE_NAME]
    morsel.update({"httponly": True, "samesite": "Strict", "path": "/", "max-age": str(COOKIE_DAYS * 86400)})
    return morsel.OutputString()


def token_matches(token: str, presented: str) -> bool:
    """True when no token is set or `presented` is it. compare_digest keeps the time from leaking it."""
    return not token or hmac.compare_digest(presented.encode("utf-8"), token.encode("utf-8"))


def token_ok(token: str, headers: Mapping[str, str]) -> bool:
    """True when no token is set or the caller sent the right one in a header or the board cookie."""
    return token_matches(token, presented_token(headers))
