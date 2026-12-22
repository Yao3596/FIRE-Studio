"""FIRE-100 owner-supplied quick card, shared by the interactive and print guides."""

from .lighting_options import MODES

SHORTCUTS = (
    (
        "灯光控制",
        (
            (67, "\\", "切换灯效模式"),
            (37, "Tab", "切换灯光颜色"),
            (101, "↑", "提高亮度"),
            (100, "↓", "降低亮度"),
            (99, "←", "降低速度"),
            (102, "→", "提高速度"),
        ),
    ),
    (
        "LCD 屏幕",
        (
            (103, "Backspace", "开关显示屏"),
            (118, "PgUp", "向左选择"),
            (121, "PgDn", "向右选择"),
            (85, "Enter", "确认或返回"),
        ),
    ),
    (
        "连接与系统",
        (
            (19, "~", "2.4G 对码"),
            (20, "1", "蓝牙设备 1"),
            (21, "2", "蓝牙设备 2"),
            (22, "3", "蓝牙设备 3"),
            (117, "Home", "滚动锁定"),
            (120, "End", "暂停（Pause）"),
            (92, "Win", "锁定 Win 键"),
            (1, "Esc", "恢复默认设置"),
        ),
    ),
)

FN_HINTS = {idx: action for _, rows in SHORTCUTS for idx, _, action in rows}
CARD_ORDER = (*range(11, 20), *range(1, 11), 0)

# The printed name of mode 5 differs from the driver's label.
CARD_NAMES = {**MODES, 5: "漫天飞雪"}
MENU = (
    ("灯光颜色", "用 Fn + PgUp 或 Fn + PgDn 选择多彩或单色，按 Fn + Enter 确认。"),
    ("灯光亮度", "Fn + ↑ 调亮，Fn + ↓ 调暗。共 5 档，每档 20%。"),
    ("灯光速率", "Fn + → 加快，Fn + ← 减慢。共 5 档，每档 20%。"),
    ("音量调节", "Fn + PgUp 增大音量，Fn + PgDn 减小音量，按 Fn + Enter 确认。"),
    ("语言选择", "用 Fn + PgUp 或 Fn + PgDn 选择中文或英文，按 Fn + Enter 确认。"),
)

LCD_NOTE = "屏幕图标下的横线表示当前选项。"
DRIVER_NOTE = "说明卡标注，原厂驱动可在 USB 和 2.4G 模式下自定义按键、设置宏和调节 1600 多万种颜色。"
MODE_NOTE = "说明卡上的「漫天飞雪」在灯效设置中显示为「漫天飞舞」。"
