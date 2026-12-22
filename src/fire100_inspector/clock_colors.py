"""Edit clock preview colors in memory. Persistence is up to the caller."""

import re

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QButtonGroup, QDialog, QHBoxLayout, QLabel, QVBoxLayout

from .color_picker import ColorFields, PickerSurface
from .lighting_options import COLORS
from .lighting_panel import Swatch
from .palette_view import _STYLE, _button

_AREAS = ("背景", "日期与电量", "时间")
_PRESETS = {
    **{label: rgb for label, rgb in COLORS.items() if rgb is not None},
    "冰青": 0xA2F9F5,
    "琥珀": 0xFFB455,
    "浅紫": 0xBFA8FF,
    "黑色": 0,
}


def _luminance(color):
    def linear(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b, _ = QColor(color).getRgbF()
    return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)


def _chip(color):
    pix = QPixmap(48, 48)
    pix.fill(Qt.transparent)
    with QPainter(pix) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QColor("#8b909d"))
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(QRectF(1, 1, 46, 46), 10, 10)
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


class ClockColorsDialog(QDialog):
    changed = Signal(object)

    def __init__(self, colors, parent=None):
        super().__init__(parent)
        if (
            not isinstance(colors, (tuple, list))
            or len(colors) != 3
            or not all(
                isinstance(c, str) and re.fullmatch(r"#[a-fA-F0-9]{6}", c)
                for c in colors
            )
        ):
            raise ValueError("表盘配色需要三项 #RRGGBB 颜色。")
        self.colors = self.original = tuple(c.lower() for c in colors)
        self.index = 2
        self.setObjectName("paletteDialog")
        self.setStyleSheet(_STYLE)
        self.setWindowTitle("FIRE Studio · 表盘配色")
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(QLabel("表盘配色", objectName="heading"))
        top.addStretch()
        top.addWidget(
            QLabel("仅用于本机预览和图片，不改变内置时钟", objectName="muted")
        )
        root.addLayout(top)

        areas = QHBoxLayout()
        self.areas = QButtonGroup(self)
        for i, name in enumerate(_AREAS):
            button = _button(name, lambda _, index=i: self.select(index))
            button.setAccessibleName(name)
            button.setIconSize(QSize(24, 24))
            button.setCheckable(True)
            self.areas.addButton(button, i)
            areas.addWidget(button, 1)
        root.addLayout(areas)

        row = QHBoxLayout()
        self.sv, self.hue = PickerSurface(), PickerSurface(True)
        self.sv.moved.connect(self._move_sv)
        self.hue.moved.connect(self._move_hue)
        row.addWidget(self.sv, 1)
        row.addWidget(self.hue)
        root.addLayout(row, 1)

        row = QHBoxLayout()
        self.swatches = []
        for name, rgb in _PRESETS.items():
            swatch = Swatch(f"{name} · #{rgb:06X}", rgb)
            swatch.setAutoDefault(False)
            swatch.clicked.connect(lambda _, c=rgb: self._paint(c))
            self.swatches.append(swatch)
            row.addWidget(swatch)
        root.addLayout(row)

        labels = QHBoxLayout()
        labels.setSpacing(4)
        for name in ("HEX", "R", "G", "B"):
            label = QLabel(name, objectName="muted")
            label.setAlignment(Qt.AlignCenter)
            labels.addWidget(label, 2 if name == "HEX" else 1)
        root.addLayout(labels)
        self.fields = ColorFields()
        self.fields.changed.connect(self._paint)
        root.addWidget(self.fields)
        self.status = QLabel(objectName="muted")
        self.fields.invalid.connect(self.status.setText)
        root.addWidget(self.status)

        footer = QHBoxLayout()
        self.reset = _button("还原配色", self._reset)
        self.cancel = _button("取消", self.reject)
        self.use = _button("使用配色", self.accept, "use")
        footer.addWidget(self.reset)
        footer.addStretch()
        footer.addWidget(self.cancel)
        footer.addWidget(self.use)
        root.addLayout(footer)
        self._refresh()
        self.resize(460, 440)

    def select(self, index):
        if self.fields.commit_pending() is False:
            self.areas.button(self.index).setChecked(True)
            return
        self.index = index
        self._refresh()

    def _reset(self):
        self._update_colors(self.original)

    def _update_colors(self, colors, dragging=False):
        changed = colors != self.colors
        self.colors = colors
        self._refresh(dragging)
        if changed:
            self.changed.emit(self.colors)

    def _refresh(self, dragging=False):
        for i, (name, color) in enumerate(zip(_AREAS, self.colors)):
            button = self.areas.button(i)
            button.setIcon(_chip(color))
            button.setText(f"{name}\n{color.upper()}")
        self.areas.button(self.index).setChecked(True)
        rgb = int(self.colors[self.index][1:], 16)
        if not dragging:
            h, s, v, _ = QColor.fromRgb(rgb).getHsv()
            self.sv.hue = self.hue.hue = max(0, h)
            self.sv.sat, self.sv.val = s / 255, v / 255
        self.sv.update()
        self.hue.update()
        for button in self.swatches:
            button.setChecked(button.value == rgb)
        self.fields.show_color(rgb, False)
        self.reset.setEnabled(self.colors != self.original)
        bg, *text = (_luminance(c) + 0.05 for c in self.colors)
        faint = [
            _AREAS[i]
            for i, value in enumerate(text, 1)
            if max(value, bg) / min(value, bg) < 3
        ]
        self.status.setStyleSheet("color:#ffbf83;" if faint else "")
        self.status.setText(
            "、".join(faint) + "与背景颜色相近，可能难以辨认。"
            if faint
            else "选择上方区域，再拖动取色或填写 HEX、RGB。"
        )

    def _paint(self, rgb, *, dragging=False):
        colors = list(self.colors)
        colors[self.index] = f"#{rgb:06x}"
        self._update_colors(tuple(colors), dragging)

    def _move_sv(self, x, y):
        self.sv.sat, self.sv.val = x, 1 - y
        self._drag()

    def _move_hue(self, x, y):
        self.sv.hue = self.hue.hue = round(y * 359)
        if not self.sv.sat or not self.sv.val:
            self.sv.sat = self.sv.val = 1.0
        self._drag()

    def _drag(self):
        color = QColor.fromHsv(
            self.sv.hue, round(self.sv.sat * 255), round(self.sv.val * 255)
        )
        self._paint(color.rgb() & 0xFFFFFF, dragging=True)

    def accept(self):
        if self.fields.commit_pending() is not False:
            super().accept()
