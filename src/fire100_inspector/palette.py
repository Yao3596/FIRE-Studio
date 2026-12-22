"""FIRE-100 per-key colors, gradients and RGB payloads. No Qt or HID access."""

from __future__ import annotations

from collections.abc import Mapping

from .keymap import KEYS

PRESETS = {
    "极光海岸": (0x7350FF, 0x2783FF, 0x12DDD8, 0x91FFAF),
    "落日余晖": (0xFFCA4F, 0xFF673F, 0xF02C84, 0x762FFF),
    "薄荷苏打": (0x11C982, 0x95FFD5, 0xDDFDFF, 0x33B5FF),
    "樱花微雨": (0xFF5199, 0xFFB9D2, 0xF9E4FF, 0xAF85FF),
    "熔岩之心": (0xB00828, 0xFF381A, 0xFFB126, 0xFF381A, 0xB00828),
    "月下冰川": (0x446BFF, 0x8FDCFF, 0xF3FBFF, 0x8FDCFF, 0x446BFF),
    "霓虹夜行": (0x09E2FF, 0x4D35FF, 0xFF26DA),
    "彩虹光谱": (0xFF285A, 0xFF9D2E, 0xFFF45C, 0x32ED92, 0x308CFF, 0xBD41FF),
}
DEFAULT_COLORS = PRESETS["极光海岸"]


def validate_colors(colors: tuple[int, ...] | list[int]) -> tuple[int, ...]:
    if (
        not isinstance(colors, (list, tuple))
        or not 2 <= len(colors) <= 6
        or any(type(c) is not int or not 0 <= c <= 0xFFFFFF for c in colors)
    ):
        raise ValueError("配色需要 2 至 6 个 24 位 RGB 颜色。")
    return tuple(colors)


def sample_color(colors: tuple[int, ...], position: float) -> int:
    """Interpolate a validated palette at a position between 0 and 1."""
    distance = max(0.0, min(1.0, position)) * (len(colors) - 1)
    left = min(int(distance), len(colors) - 2)
    t = distance - left
    a, b = colors[left], colors[left + 1]
    result = 0
    for shift in (16, 8, 0):
        start = a >> shift & 255
        end = b >> shift & 255
        result |= round(start + (end - start) * t) << shift
    return result


_CENTRES = {k.index: k.x + k.w / 2 for k in KEYS}
_LEFT = min(_CENTRES.values())
_SPAN = max(_CENTRES.values()) - _LEFT


def gradient_colors(colors: tuple[int, ...] | list[int]) -> dict[int, int]:
    """Use each key's horizontal centre, including wide and offset keys."""
    stops = validate_colors(colors)
    return {
        index: sample_color(stops, (x - _LEFT) / _SPAN) for index, x in _CENTRES.items()
    }


def is_key_palette(colors) -> bool:
    return isinstance(colors, (tuple, list)) and len(colors) == len(KEYS)


def lighting_colors(colors: tuple[int, ...] | list[int]) -> dict[int, int]:
    """Lighting profiles can hold either gradient stops or an exact key array.

    Per-key arrays follow the physical layout order, never an assumed range of
    HID indices. The music palette library still accepts only 2–6 stops.
    """
    if not is_key_palette(colors):
        return gradient_colors(colors)
    if any(type(c) is not int or not 0 <= c <= 0xFFFFFF for c in colors):
        raise ValueError("分区方案需要每个按键的 24 位 RGB 颜色。")
    return {key.index: c for key, c in zip(KEYS, colors, strict=True)}


def palette_title(colors) -> str:
    return "逐键分区" if is_key_palette(colors) else f"{len(colors)} 色渐变"


def rgb_frame(colors: Mapping[int, int]) -> bytes:
    """0x432A20 stores the index and R,G,B of each key in original XML order."""
    payload = bytearray(512)
    for pos, key in enumerate(KEYS):
        offset = pos * 4
        payload[offset] = key.index
        payload[offset + 1 : offset + 4] = colors[key.index].to_bytes(3, "big")
    return bytes(payload)


def rgb_blocks(colors: Mapping[int, int]) -> tuple[bytes, ...]:
    payload = rgb_frame(colors)
    return tuple(b"\0" + payload[i : i + 64] for i in range(0, 512, 64))


def palette_frame(colors: tuple[int, ...]) -> bytes:
    """One 512-byte payload before report IDs and control commands."""
    return rgb_frame(lighting_colors(colors))


def palette_blocks(colors: tuple[int, ...]) -> tuple[bytes, ...]:
    """Eight 65-byte Feature reports between 04 20 and 04 02."""
    return rgb_blocks(lighting_colors(colors))
