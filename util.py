"""Small helpers shared across the Duracell Energy platforms."""
from __future__ import annotations

from datetime import time


def decode_register_time(value: str | None) -> time | None:
    """Decode a register value encoded as H*256+M into a time object."""
    if value is None:
        return None
    try:
        raw = int(value)
    except (TypeError, ValueError):
        return None
    hour, minute = divmod(raw, 256)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return time(hour=hour, minute=minute)


def encode_register_time(value: time) -> str:
    """Encode a time object into the H*256+M register format used by the device."""
    return str(value.hour * 256 + value.minute)
