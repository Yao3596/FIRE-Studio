"""Build docs/FIRE-100-guide.pdf on Windows with reportlab, without opening USB or Qt."""

import os
import sys
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from fire100_inspector.keymap import KEYS
from fire100_inspector.lighting_options import COLORS
from fire100_inspector.manual_data import (
    CARD_NAMES,
    CARD_ORDER,
    DRIVER_NOTE,
    FN_HINTS,
    LCD_NOTE,
    MENU,
    MODE_NOTE,
    SHORTCUTS,
)

W, H = landscape(A4)
M = 32
WIDTH = W - M * 2
INK = "#141C2A"
SLATE = "#465566"
TEAL = "#006956"
MINT = "#DCF6F0"
YELLOW = "#FFDC66"
PAPER = "#F3F5F8"
EDGE = "#D8DEE5"
SHIFT = {
    **dict(zip(range(19, 32), "~!@#$%^&*()_+")),
    48: "{",
    49: "}",
    67: "|",
    65: ":",
    66: '"',
    81: "<",
    82: ">",
    83: "?",
}
PAD = {
    50: "Home",
    51: "↑",
    52: "PgUp",
    68: "←",
    70: "→",
    86: "End",
    87: "↓",
    88: "PgDn",
    104: "Ins",
    105: "Del",
}


class Guide:
    def __init__(self, path):
        for name, file in (("Body", "msyh.ttc"), ("Bold", "msyhbd.ttc")):
            pdfmetrics.registerFont(
                TTFont(name, str(Path(os.environ["WINDIR"]) / "Fonts" / file))
            )
        self.c = Canvas(str(path), pagesize=(W, H), pageCompression=1, invariant=1)
        self.c.setCreator("FIRE Studio")
        self.c.setAuthor("FIRE Studio")
        self.c.setTitle("FIRE-100 三模机械键盘 · 30 秒快速操作指引")

    def text(self, x, y, s, size=11, color=INK, bold=False, anchor="left", limit=None):
        font = "Bold" if bold else "Body"
        if limit:
            size = min(size, limit / max(pdfmetrics.stringWidth(s, font, 1), 1))
        self.c.setFillColor(HexColor(color))
        self.c.setFont(font, size)
        draw = {
            "left": self.c.drawString,
            "center": self.c.drawCentredString,
            "right": self.c.drawRightString,
        }
        draw[anchor](x, H - y, s)

    def rect(self, x, y, w, h, fill, r=0, edge=None):
        if edge:
            self.c.setStrokeColor(HexColor(edge))
            self.c.setLineWidth(0.7)
        self.c.setFillColor(HexColor(fill))
        self.c.roundRect(x, H - y - h, w, h, r, stroke=bool(edge), fill=1)

    def header(self, num, title, subtitle):
        self.c.bookmarkPage(str(num))
        self.c.addOutlineEntry(title, str(num))
        self.rect(M, 22, 6, 18, YELLOW, 1)
        self.text(M + 13, 36, "FIRE-100", 13, INK, True)
        self.text(M + 90, 35, "三模机械键盘", 10, SLATE)
        self.text(W - M, 35, "USB   /   2.4G   /   蓝牙", 10, SLATE, True, "right")
        self.text(M, 72, title, 22, INK, True)
        self.text(W - M, 70, subtitle, 10, SLATE, False, "right")
        self.rect(M, 556, WIDTH, 1, EDGE)
        self.text(M, 575, "FIRE Studio   /   依据随附说明卡整理", 9, SLATE)
        self.text(W - M, 575, f"0{num}    /    02", 10, INK, True, "right")

    def diagram(self):
        k = WIDTH / 782
        self.rect(M, 88, WIDTH, 250 * k, PAPER, 10, "#BAC5D1")
        for key in KEYS:
            x = M + (key.x - 11) * k
            y = 88 + (key.y - 29) * k
            w, h = (key.w + 4) * k, (key.h + 3) * k
            base, edge, color = "#FFFFFF", "#B8C1CC", INK
            if key.index == 96:
                base, edge = YELLOW, "#C59926"
            if key.index in FN_HINTS:
                base, edge, color = MINT, "#67B5A9", TEAL
            self.rect(x, y, w, h, base, 3, edge)
            label = {103: "Backspace", 33: "÷", 34: "×"}.get(key.index, key.label)
            alt = SHIFT.get(key.index)
            pad = PAD.get(key.index)
            if alt:
                self.text(x + w / 2, y + 12, alt, 8, color, False, "center")
            if pad:
                self.text(x + w / 2, y + 28, pad, 8, color, False, "center")
            offset = 6 if alt else -5 if pad else 0
            self.text(
                x + w / 2,
                y + h * 0.5 + 3.7 + offset,
                label,
                10.6,
                color,
                True,
                "center",
                w - 4,
            )
            if key.index in (59, 62, 69):
                self.rect(x + w / 2 - 3.5, y + h - 4, 7, 1.3, "#B8C1CC", 0.5)
        self.rect(M + 538 * k, 88 + 9 * k, 73 * k, 35 * k, INK, 3)
        self.text(M + 574 * k, 88 + 30 * k, "LCD", 11, "#FFFFFF", True, "center")

    def front(self):
        self.header(
            1,
            "30 秒快速操作指引",
            "按住图中标黄的 Fn 键，再按绿色标注的键。蓝牙切换使用主键区的 1、2、3。",
        )
        self.diagram()
        for n, (title, rows) in enumerate(SHORTCUTS):
            x = M + n * (WIDTH + 15) / 3
            self.text(x, 364, title, 13, INK, True)
            if n:
                self.rect(x - 17, 354, 1, 185, EDGE)
            for row, (_, key, action) in enumerate(rows):
                y = 376 + row * 21
                self.rect(x, y, 93, 17.5, MINT, 4)
                self.text(
                    x + 46.5, y + 12.6, f"Fn + {key}", 10, TEAL, True, "center", 87
                )
                self.text(x + 105, y + 12.6, action, 10.7)
        self.text(M, 524, "亮度与速度各 5 档，每档 20%。", 10, SLATE)
        self.text(M + (WIDTH + 15) / 3, 481, LCD_NOTE, 10, SLATE)
        self.text(M + (WIDTH + 15) / 3, 504, "Fn + Enter 使用主键区回车键。", 10, SLATE)
        self.c.showPage()

    def back(self):
        self.header(
            2,
            "小屏菜单与灯效",
            "用 Fn + PgUp、Fn + PgDn 左右选择，按 Fn + Enter 确认或返回。",
        )
        self.text(M, 104, "LCD 屏幕", 13, INK, True)
        self.text(W - M, 104, LCD_NOTE, 10, SLATE, False, "right")
        for i, (item, detail) in enumerate(MENU):
            y = 114 + i * 26
            self.rect(M, y, WIDTH, 25, PAPER if i % 2 == 0 else "#FFFFFF")
            self.text(M + 15, y + 17, item, 11, TEAL, True)
            self.text(M + 133, y + 17, detail, 11)
        self.text(M, 274, "灯光颜色", 13, INK, True)
        self.text(W - M, 274, "Fn + Tab   切换颜色", 10, SLATE, False, "right")
        for i, (name, rgb) in enumerate(COLORS.items()):
            x = M + i * (WIDTH + 8) / 9
            self.rect(x, 284, (WIDTH + 8) / 9 - 8, 29, PAPER, 5)
            if rgb is None:
                for j, color in enumerate(
                    ("#ee4052", "#fec93b", "#39c483", "#4298ff", "#904eff")
                ):
                    self.rect(x + 13 + j * 3, 292, 3.1, 13, color)
            else:
                self.rect(
                    x + 13,
                    292,
                    15,
                    13,
                    f"#{rgb:06x}",
                    3,
                    "#B2BFCC" if rgb == 0xFFFFFF else None,
                )
            self.text(x + 39, 303, name, 10.6)
        self.text(M, 346, "19 种灯效与关闭背光", 13, INK, True)
        self.text(
            W - M,
            346,
            "Fn + \\   循环切换。表格按纸卡从左到右、从上到下排列。",
            10,
            SLATE,
            False,
            "right",
        )
        cell = (WIDTH + 6) / 5
        for i, mode in enumerate(CARD_ORDER):
            x = M + cell * (i % 5)
            y = 358 + (i // 5) * 32
            self.rect(x, y, cell - 6, 27, "#FFF1BC" if i == 0 else PAPER, 4)
            self.text(x + 10, y + 17.9, f"{i + 1:02d}", 9.5, SLATE, True)
            self.text(
                x + 35,
                y + 18.5,
                CARD_NAMES[mode] + ("（默认）" if i == 0 else ""),
                11,
                INK,
                True,
            )
        self.text(M, 509, MODE_NOTE, 10, SLATE)
        self.text(M, 531, DRIVER_NOTE, 10, SLATE)
        self.c.showPage()
        self.c.save()


if __name__ == "__main__":
    guide = Guide(ROOT / "docs" / "FIRE-100-guide.pdf")
    guide.front()
    guide.back()
