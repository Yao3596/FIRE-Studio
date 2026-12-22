"""FIRE-100 preset IDs and controls from the original t_light_data rows."""

from __future__ import annotations

MODES = {
    1: "静态恒亮",
    2: "单点亮",
    3: "单熄灭",
    4: "繁星点点",
    5: "漫天飞舞",
    6: "百花争艳",
    7: "动态呼吸",
    8: "光谱循环",
    9: "彩泉涌动",
    10: "多彩纵横",
    11: "随波逐流",
    12: "峰回路转",
    13: "一触即发",
    14: "一石二鸟",
    15: "涟漪扩散",
    16: "川流不息",
    17: "重峦叠嶂",
    18: "斜风细雨",
    19: "来回穿梭",
    0: "关闭背光",
}

# Display values are RGB (0xRRGGBB); None selects the keyboard's multicolor mode.
COLORS = {
    "多彩": None,
    "红色": 0xFF0000,
    "橙色": 0xFF8000,
    "黄色": 0xFFFF00,
    "绿色": 0x00FF00,
    "青色": 0x00FFFF,
    "蓝色": 0x0000FF,
    "紫色": 0xAA00FF,
    "白色": 0xFFFFFF,
}


# config_func: 0x00 off, 0x31 static, 0x03 fixed multicolor, 0x33/37/3b animated.
def supports_brightness(mode: int) -> bool:
    return mode in MODES and mode != 0


def supports_speed(mode: int) -> bool:
    return mode in MODES and mode not in (0, 1)


def supports_color(mode: int) -> bool:
    return mode in MODES and mode not in (0, 6, 8)


def normalize_lighting(
    mode: int, brightness: int, color: int | None = None, speed: int = 3
) -> dict:
    """Check user inputs and use the factory defaults for unsupported fields."""
    if type(mode) is not int or mode not in MODES:
        raise ValueError("请选择 FIRE-100 支持的灯效。")
    if type(brightness) is not int or not 1 <= brightness <= 5:
        raise ValueError("亮度必须是 1 到 5 档。")
    if type(speed) is not int or not 1 <= speed <= 5:
        raise ValueError("速度必须是 1 到 5 档。")
    if color is not None and (type(color) is not int or not 0 <= color <= 0xFFFFFF):
        raise ValueError("颜色必须是多彩或有效的 RGB 颜色。")
    return {
        "mode": mode,
        "brightness": brightness if supports_brightness(mode) else 5,
        "color": color if supports_color(mode) else None,
        "speed": speed if supports_speed(mode) else 3,
    }
