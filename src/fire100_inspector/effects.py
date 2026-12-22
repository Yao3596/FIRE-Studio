"""Approximate local previews for the FIRE-100's numbered lighting modes."""

from __future__ import annotations

from colorsys import hsv_to_rgb
from math import atan2, cos, hypot, sin, tau

from .keymap import Key

REACTIVE = frozenset((2, 3, 13, 14, 15))
ANIMATED = frozenset(range(4, 20)) - REACTIVE


def _rgb(hue: float) -> int:
    r, g, b = hsv_to_rgb(hue % 1, 0.82, 1)
    return round(r * 255) << 16 | round(g * 255) << 8 | round(b * 255)


def _wave(phase: float) -> float:
    return 0.5 + 0.5 * cos(tau * phase)


def _impact(mode: int, key: Key, hit: Key | None, elapsed: float) -> float:
    if hit is None or elapsed >= 1:
        return 1.0 if mode == 3 else 0.0
    if mode in (2, 3):
        pulse = max(0.0, 1 - elapsed * 1.7) if key.index == hit.index else 0.0
        return 1 - pulse if mode == 3 else pulse

    dx = (key.x + key.w / 2 - hit.x - hit.w / 2) / 37
    dy = (key.y + key.h / 2 - hit.y - hit.h / 2) / 37
    radius = hypot(dx, dy)
    fade = min(1.0, (1 - elapsed) * 4)
    if mode == 13:  # 一触即发: a burst around the hit
        return fade * max(0.0, 1 - radius / (1 + 14 * elapsed)) * (1 - elapsed)
    if mode == 14:  # 一石二鸟: two trails along the row
        return fade * max(0.0, 1 - abs(abs(dx) - 22 * elapsed) / 3 - abs(dy))
    return fade * max(0.0, 1 - abs(radius - 23 * elapsed) / 2.2)


def tint(
    mode: int,
    color: int | None,
    speed: int,
    key: Key,
    t: float,
    hit: Key | None,
    age: float,
) -> tuple[int, float]:
    """Return 0xRRGGBB and relative intensity, before applying user brightness.

    t is a monotonic clock in seconds. age is seconds since the last hit.
    A color of None enables the multicolor palette.
    """
    if mode == 0:
        return 0, 0.0
    # Coordinates in approximate key widths keep radial effects circular.
    x = (key.x + key.w / 2 - 399) / 37
    y = (key.y + key.h / 2 - 153) / 37
    hue = 0.35 + x / 23 + y / 58
    rate = 0.5 + 0.25 * (speed - 1)
    phase = t * rate / 3.5
    level = 1.0
    if mode in REACTIVE:
        elapsed = max(0.0, age) / (2.4 - speed * 0.4)
        level = _impact(mode, key, hit, elapsed)
    elif mode == 4:  # 繁星点点
        seed = key.index * 0.618034
        level = _wave(phase * (1.2 + seed % 1) + seed) ** 8
        hue = seed + phase / 6
    elif mode == 5:  # 漫天飞舞
        drift = phase * 2 + 0.24 * sin(x + phase * tau)
        level = _wave(y / 7 - drift + round(x) * 0.38) ** 5
        hue += drift / 5
    elif mode == 6:  # 百花争艳
        hue = key.index * 0.381966 + phase
        level = 0.25 + 0.75 * _wave(hue)
    elif mode == 7:  # 动态呼吸
        level = _wave(phase)
    elif mode == 8:  # 光谱循环
        hue = phase
        if color is not None:
            level = 0.3 + 0.7 * _wave(phase)
    elif mode == 9:  # 彩泉涌动
        hue = hypot(x, y + 3) / 7 - phase * 1.6
        level = 0.12 + 0.88 * _wave(hue) ** 2
    elif mode == 10:  # 多彩纵横
        rows, cols = y / 6 - phase, x / 8 + phase
        level = max(_wave(rows), _wave(cols)) ** 3
        hue = rows - cols
    elif mode == 11:  # 随波逐流
        hue -= phase
        level = 0.5 + 0.5 * _wave(hue)
    elif mode == 12:  # 峰回路转
        hue = atan2(y, x) / tau - phase
        level = 0.2 + 0.8 * _wave(hue * 2)
    elif mode == 16:  # 川流不息
        hue = x / 10 - phase * (1 if round(y + 3) % 2 else -1)
        level = _wave(hue) ** 2
    elif mode == 17:  # 重峦叠嶂
        hue = (y - abs((x % 6) - 3)) / 5 + phase
        level = 0.1 + 0.9 * _wave(hue) ** 3
    elif mode == 18:  # 斜风细雨
        hue = x / 8 + y / 5 - phase * 2
        level = _wave(hue) ** 5
    elif mode == 19:  # 来回穿梭
        level = max(0.0, 1 - abs(x - 10 * sin(tau * phase)) / 4)
    return (_rgb(hue) if color is None else color), level
