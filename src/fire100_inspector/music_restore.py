"""Confirmed lighting snapshots for music stop. No HID or automatic writes."""

import json
from hashlib import sha256

from .lighting_options import MODES, normalize_lighting, supports_speed
from .palette import lighting_colors, palette_title


def scaled_palette(colors, level):
    """Temporary USB RGB reports have no brightness field. Scale exactly once."""
    return tuple(
        int.from_bytes(
            bytes(round(c * level / 5) for c in color.to_bytes(3, "big")), "big"
        )
        for color in colors
    )


def preset_snapshot(entry, transport):
    if len(entry) == 6:
        if transport != "usb":
            return None
        return scaled_palette(entry[5], entry[2])
    return normalize_lighting(*entry[1:5])


def describe(snapshot):
    if isinstance(snapshot, tuple):
        return palette_title(snapshot)
    mode = snapshot["mode"]
    if not mode:
        return MODES[mode]
    color = snapshot["color"]
    name = "多彩" if color is None else f"#{color:06X}"
    text = f"{MODES[mode]} · {name} · {snapshot['brightness'] * 20}%"
    if supports_speed(mode):
        text += f" · 速度 {snapshot['speed']}"
    return text


def _key(route):
    return f"music/last-light-v1-{route[0]}"


def _identity(route):
    # A match is only a local hint. Even the same port may have a different
    # physical keyboard. Never store a raw HID path or treat this as readback.
    return sha256(route[1].casefold().encode()).hexdigest()


def remember(prefs, route, snapshot):
    prefs.setValue(_key(route), json.dumps([_identity(route), snapshot]))


def previous(prefs, route):
    """At most one record per transport. Reject foreign paths and malformed data."""
    raw = prefs.value(_key(route))
    if not isinstance(raw, str) or len(raw) > 2048:
        return None
    try:
        identity, data = json.loads(raw)
        if identity != _identity(route):
            return None
        if isinstance(data, list) and route[0] == "usb":
            lighting_colors(data)
            return tuple(data)
        if (
            isinstance(data, dict)
            and set(data) == {"mode", "brightness", "color", "speed"}
            and normalize_lighting(**data) == data
        ):
            return data
    except (ValueError, TypeError, RecursionError):
        pass
    return None
