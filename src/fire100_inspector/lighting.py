"""Build the FIRE-100 wired lighting transaction as offline Feature reports."""

from typing import Mapping


_REPORT_LENGTH = 65
_FIELD_LIMITS = {
    "mode": 19,
    "color_value": 0xFFFFFF,
    "colorful": 1,
    "brightness": 5,
    "speed": 5,
    "direction": 255,
}


def build_lighting_reports(settings: Mapping[str, int]) -> list[dict]:
    """Encode the six lighting settings and indicate which reports expect an ACK."""
    for field, maximum in _FIELD_LIMITS.items():
        if field not in settings:
            raise ValueError(f"Missing lighting setting: {field}")
        value = settings[field]
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= maximum:
            raise ValueError(f"Lighting {field} must be an integer from 0 to {maximum}")

    # Index 0 is the Windows HID report ID. Device payload fields start at index 1.
    data = bytearray(17)
    data[1] = settings["mode"]
    data[2:5] = settings["color_value"].to_bytes(3, byteorder="little")
    data[9] = settings["colorful"]
    data[10] = settings["brightness"]
    data[11] = settings["speed"]
    data[12] = settings["direction"]
    data[15:17] = b"\xaa\x55"

    reports = (
        ("start", b"\x00\x04\x18", True),
        ("initialize", b"\x00\x04\x13" + bytes(6) + b"\x01", True),
        ("lighting_data", bytes(data), False),
        ("apply", b"\x00\x04\x02", True),
        ("end", b"\x00\x04\xf0", False),
    )
    return [
        {
            "name": name,
            "report": report.ljust(_REPORT_LENGTH, b"\x00"),
            "expect_ack": expect_ack,
        }
        for name, report, expect_ack in reports
    ]
