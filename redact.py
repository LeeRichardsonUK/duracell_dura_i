"""Helpers for blanking out private information before anything is logged.

Two complementary rules are applied:

1. Key based - any dict key / header name that looks private (authorization,
   cookie, sign, GoodsID, MemberAutoID, serial numbers, SSIDs, tokens ...) has
   its value replaced, whatever that value is.
2. Value based - the credentials the user actually configured are scrubbed
   from every logged string, wherever they happen to appear (URLs, free text,
   numbers inside JSON, ...).
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

REDACTED = "***"

# Secrets shorter than this are not scrubbed by value: replacing e.g. "5" in
# every string would mangle unrelated numbers. They are still caught by key.
MIN_SECRET_LENGTH = 6

# Compared after lower-casing and stripping everything that is not a letter or
# digit, so "Goods_ID", "goodsId" and "GoodsID" all match "goodsid".
_SENSITIVE_KEYS = frozenset(
    {
        "authorization",
        "cookie",
        "setcookie",
        "sign",
        "signature",
        "goodsid",
        "goodsname",
        "memberautoid",
        "memberid",
        "membername",
        "userid",
        "username",
        "nickname",
        "realname",
        "sn",
        "devicesn",
        "mac",
        "macaddress",
        "ssid",
        "wifissid",
        "wifiname",
        "imei",
        "iccid",
        "address",
        "latitude",
        "longitude",
        "lat",
        "lng",
        "lon",
        "gps",
    }
)

# Any key containing one of these fragments is treated as sensitive too.
_SENSITIVE_FRAGMENTS = (
    "authorization",
    "cookie",
    "token",
    "secret",
    "password",
    "passwd",
    "serial",
    "email",
    "phone",
)


def _normalise(key: Any) -> str:
    return "".join(ch for ch in str(key).lower() if ch.isalnum())


def is_sensitive_key(key: Any) -> bool:
    """Return True if a field with this name should never have its value logged."""
    norm = _normalise(key)
    if norm in _SENSITIVE_KEYS:
        return True
    return any(fragment in norm for fragment in _SENSITIVE_FRAGMENTS)


class Redactor:
    """Blank out private information in text, headers and JSON-like data."""

    def __init__(self, secrets: Iterable[Any]) -> None:
        unique = {
            str(secret)
            for secret in secrets
            if secret is not None and len(str(secret)) >= MIN_SECRET_LENGTH
        }
        # Longest first so a secret that contains another is replaced whole.
        self._secrets = sorted(unique, key=len, reverse=True)

    def text(self, value: str) -> str:
        """Scrub the configured secret values out of a string."""
        for secret in self._secrets:
            if secret in value:
                value = value.replace(secret, REDACTED)
        return value

    def headers(self, headers: Mapping[str, Any]) -> dict[str, str]:
        """Return a copy of the headers that is safe to log."""
        return {
            key: REDACTED if is_sensitive_key(key) else self.text(str(value))
            for key, value in headers.items()
        }

    def data(self, value: Any) -> Any:
        """Return a copy of arbitrary JSON-like data that is safe to log."""
        if isinstance(value, Mapping):
            return {
                key: REDACTED if is_sensitive_key(key) else self.data(item)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [self.data(item) for item in value]
        if isinstance(value, str):
            return self.text(value)
        return value
