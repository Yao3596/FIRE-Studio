"""Pure spectrum effects shared by the Qt preview and the transport worker."""

from __future__ import annotations

import colorsys
from collections.abc import Sequence
from dataclasses import dataclass

from .palette import DEFAULT_COLORS, sample_color, validate_colors

EFFECTS = {"spectrum": "频谱", "mirror": "镜像", "pulse": "全键脉冲"}
PALETTES = {
    "gradient": "渐变",
    "solid": "单色",
    "duo": "双色",
    "rainbow": "彩虹",
    "custom": "多色",
}

# Original foreground combo data, not the combo's row order. In particular,
# green is listed before blue in the driver but is transmitted as 11, not 10.
WIRELESS_PRESETS = {
    1: "绿黄红",
    2: "彩虹色",
    3: "反向彩虹",
    4: "色谱",
    5: "频谱循环",
    6: "白色",
    7: "红色",
    8: "橙色",
    9: "黄色",
    10: "蓝色",
    11: "绿色",
}
WIRELESS_COLORS = {
    "白色": 0xFFFFFF,
    "红色": 0xFF0000,
    "橙色": 0xFF8000,
    "黄色": 0xFFFF00,
    "蓝色": 0x0000FF,
    "绿色": 0x00FF00,
}


@dataclass(frozen=True, slots=True)
class MusicStyle:
    effect: str = "spectrum"
    palette: str = "gradient"
    primary: int = 0xFFCE46
    secondary: int = 0x34DAFF
    brightness: int = 5
    wireless_mode: int | None = None
    stops: tuple[int, ...] = DEFAULT_COLORS

    def __post_init__(self):
        if self.effect not in EFFECTS or self.palette not in PALETTES:
            raise ValueError("不支持此律动效果或配色。")
        if any(
            type(x) is not int or not 0 <= x <= 0xFFFFFF
            for x in (self.primary, self.secondary)
        ):
            raise ValueError("请使用 24 位 RGB 颜色。")
        if type(self.brightness) is not int or not 1 <= self.brightness <= 5:
            raise ValueError("律动亮度必须为 1 到 5 档。")
        if self.wireless_mode is not None and type(self.wireless_mode) is not int:
            raise ValueError("请使用 2.4G 预设编号。")
        object.__setattr__(self, "stops", validate_colors(self.stops))


DEFAULT_STYLE = MusicStyle()


def _wireless_selection(style: MusicStyle) -> int | None:
    if style.wireless_mode is not None:
        return style.wireless_mode if style.wireless_mode in WIRELESS_PRESETS else None
    if style.palette == "solid":
        return next(
            (
                mode
                for mode, name in WIRELESS_PRESETS.items()
                if WIRELESS_COLORS.get(name) == style.primary
            ),
            None,
        )
    return {"gradient": 1, "rainbow": 2}.get(style.palette)


def wireless_mode(style: MusicStyle) -> int:
    """Map only documented foreground modes. The receiver has no RGB fields."""
    return _wireless_selection(style) or 1


def wireless_notice(style: MusicStyle) -> str:
    notices = []
    if _wireless_selection(style) is None:
        notices.append("2.4G 不支持此配色，使用绿黄红预设")
    if style.wireless_mode is None and style.brightness != 5:
        notices.append("2.4G 不支持调节律动前景亮度")
    if style.effect == "pulse":
        notices.append("2.4G 用等高频谱模拟脉冲")
    return "。".join(notices)


def effect_levels(levels: Sequence[int], effect: str = "spectrum") -> tuple[int, ...]:
    """Return 20 column heights. Mirror places bass at the centre."""
    if len(levels) != 20 or any(type(v) is not int or not 0 <= v <= 6 for v in levels):
        raise ValueError("频谱需要 20 个 0 到 6 之间的整数。")
    if effect == "spectrum":
        return tuple(levels)
    if effect == "mirror":
        half = tuple(map(max, levels[::2], levels[1::2]))
        return half[::-1] + half
    if effect == "pulse":
        return (max(levels),) * 20
    raise ValueError("不支持此律动效果。")


def _hsv(hue: float, saturation: float = 1.0, value: float = 1.0) -> int:
    rgb = colorsys.hsv_to_rgb(hue % 1, saturation, value)
    return int.from_bytes(bytes(round(channel * 255) for channel in rgb), "big")


def _rgb(col: int, row: int, style: MusicStyle, elapsed: float, preset: int) -> int:
    # Receiver presets are rendered approximately for preview only. On the
    # wire the keyboard firmware supplies every color, including the animation.
    if preset:
        if preset == 1:
            return (0xFF0000, 0xFFFF00, 0x00FF00)[row // 2]
        if preset in (2, 3):
            return _hsv((col if preset == 2 else 19 - col) / 20)
        if preset == 4:
            return _hsv(row / 6)
        if preset == 5:
            return _hsv(elapsed / 6)
        return WIRELESS_COLORS[WIRELESS_PRESETS[preset]]
    if style.palette == "gradient":
        return _hsv((45 + col * 8) / 360, 140 / 255, (255 - row * 10) / 255)
    if style.palette == "solid":
        return style.primary
    if style.palette == "custom":
        return sample_color(style.stops, col / 19)
    if style.palette == "duo":
        return sample_color((style.primary, style.secondary), col / 19)
    return _hsv(elapsed / 6 + col / 20)


def _dim(rgb: int, scale: float) -> int:
    if scale == 1:
        return rgb
    return int.from_bytes(
        bytes(round(channel * scale) for channel in rgb.to_bytes(3, "big")), "big"
    )


def render_heights(
    heights: tuple[int, ...],
    style: MusicStyle,
    elapsed: float,
    *,
    wireless: bool = False,
) -> tuple[tuple[int, ...], ...]:
    """Render already transformed columns, optionally aligned to physical keys."""
    preset = wireless_mode(style) if wireless else 0
    intensity = 1.0 if wireless else style.brightness / 5
    if style.effect == "pulse" and not wireless:
        peak = max(heights)
        intensity *= peak / 6
        heights = (6 if peak else 0,) * 20
    return tuple(
        tuple(
            _dim(_rgb(col, row, style, elapsed, preset), intensity)
            if height >= 6 - row
            else 0
            for col, height in enumerate(heights)
        )
        for row in range(6)
    )


def render_spectrum(
    levels: Sequence[int],
    style: MusicStyle = DEFAULT_STYLE,
    elapsed: float = 0.0,
    *,
    wireless: bool = False,
) -> tuple[tuple[int, ...], ...]:
    """Six top-to-bottom rows of 20 RGB integers. Elapsed is in seconds."""
    return render_heights(
        effect_levels(levels, style.effect), style, elapsed, wireless=wireless
    )
