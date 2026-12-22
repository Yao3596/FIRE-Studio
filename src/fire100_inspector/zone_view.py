"""Local, undoable selection and coloring of the 100 FIRE-100 key LEDs."""

from __future__ import annotations

from collections import deque

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QVBoxLayout,
)

from .color_picker import ColorFields, PickerSurface
from .editor_data import KEY_NAMES, NUM_PAD
from .keymap import KEYS
from .lighting_options import COLORS
from .lighting_panel import Swatch
from .palette_view import _STYLE, _button
from .virtual_keyboard import VirtualKeyboard

_IDS = tuple(key.index for key in KEYS)
_GROUPS = {
    "WASD": {39, 56, 57, 58},
    "方向键": {99, 100, 101, 102},
    "小键盘": NUM_PAD | {32},
    "字母区": {k.index for k in KEYS if len(k.label) == 1 and "A" <= k.label <= "Z"},
    "F1–F12": set(range(2, 14)),
    "全选": set(_IDS),
}
_SWATCHES = {
    **{name: rgb for name, rgb in COLORS.items() if rgb is not None},
    "薄荷": 0x4AFFB7,
    "冰蓝": 0x72BAFF,
    "粉色": 0xFF529E,
    "熄灭": 0,
}


class _SelectedColors(QFrame):
    """Show actual colors in key order instead of a placeholder for a mixed zone."""

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 5, 5)
        painter.setClipPath(shape)
        colors = self.colors or (0x282A32,)
        for i, value in enumerate(colors):
            left = self.width() * i // len(colors)
            right = self.width() * (i + 1) // len(colors)
            painter.fillRect(
                left, 0, right - left, self.height(), QColor.fromRgb(value)
            )
        painter.setClipping(False)
        painter.setPen(QColor("#393b44"))
        painter.drawPath(shape)
        painter.end()


class _ZoneBoard(VirtualKeyboard):
    """Share Studio's physical key rectangles and arrow navigation, including Fn."""

    selection = Signal(set)

    def __init__(self, colors):
        super().__init__()
        self.colors = colors
        self._origin = None
        self._box = QRectF()
        self.setAccessibleName("逐键灯光分区")
        self.setAccessibleDescription(
            "点选或拖动框选，按住 Ctrl 增减按键。方向键移动，空格选中。"
        )

    def _available(self, index):
        return index in self.colors

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._origin = event.position()
            self._base = (
                self.highlights.copy()
                if event.modifiers() & Qt.ControlModifier
                else set()
            )

    def mouseMoveEvent(self, event):
        if self._origin is None:
            super().mouseMoveEvent(event)
            if self._hover in self.colors:
                self.setToolTip(
                    f"{KEY_NAMES[self._hover]}  ·  #{self.colors[self._hover]:06X}"
                )
            return
        self._select(event)

    def _select(self, event):
        pos = event.position()
        if (pos - self._origin).manhattanLength() < 5:
            self._box = QRectF()
            key = self._hit(event)
            keys = {key} if key in self.colors else set()
            if keys:
                self._cursor = key
        else:
            self._box = (
                QRectF(self._origin, pos).normalized().adjusted(-0.5, -0.5, 0.5, 0.5)
            )
            keys = {i for i in _IDS if self._box.intersects(self._rects[i])}
        new = self._base ^ keys
        if new != self.highlights:
            self.selection.emit(new)
        self.update()

    def mouseReleaseEvent(self, event):
        if self._origin is not None and event.button() == Qt.LeftButton:
            self._select(event)
            self._origin = None
            self._box = QRectF()
            self.update()

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.SelectAll):
            self.selection.emit(set(_IDS))
        elif event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            if not event.isAutoRepeat():
                base = (
                    self.highlights if event.modifiers() & Qt.ControlModifier else set()
                )
                self.selection.emit(base ^ {self._cursor})
        else:
            super().keyPressEvent(event)

    def _draw_key(self, p, index, caption, size):
        if not index:
            super()._draw_key(p, index, caption, size)
            return
        rect = self._rects[index]
        if index == 106:
            caption = "↵"
        color = QColor.fromRgb(self.colors[index])
        selected = index in self.highlights
        hover = index == self._hover or (self.hasFocus() and index == self._cursor)
        p.setBrush(color)
        p.setPen(
            QPen(
                QColor("#ffdb63" if selected else "#f4f6ff" if hover else "#454954"),
                2 if selected or hover else 1,
            )
        )
        p.drawRoundedRect(rect, 4, 4)
        if selected:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#14151b"), 1.5))
            p.drawRoundedRect(rect.adjusted(1.6, 1.6, -1.6, -1.6), 3, 3)
        bright = (
            0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue() > 137
        )
        ink = QColor("#111219" if bright else "#ffffff")
        font = QFont("Segoe UI")
        font.setBold(True)
        font.setPixelSize(min(size, int((rect.width() - 4) / (0.64 * len(caption)))))
        p.setFont(font)
        p.setPen(ink)
        p.drawText(rect, Qt.AlignCenter, caption)
        if hover:
            p.fillRect(QRectF(rect.center().x() - 5, rect.bottom() - 6, 10, 2), ink)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self._box.isEmpty():
            p = QPainter(self)
            p.setBrush(QColor(255, 218, 99, 48))
            p.setPen(QPen(QColor("#ffda63"), 1, Qt.DashLine))
            p.drawRect(self._box)
            p.end()


class ZoneDialog(QDialog):
    """All changes are local. Only an accepted dialog yields a new ordered tuple."""

    def __init__(self, initial: dict[int, int], parent=None):
        super().__init__(parent)
        if set(initial) != set(_IDS) or any(
            type(color) is not int or not 0 <= color <= 0xFFFFFF
            for color in initial.values()
        ):
            raise ValueError("请提供 FIRE-100 全部 100 个按键的 RGB 颜色")
        self.setObjectName("zoneDialog")
        self.setWindowTitle("FIRE Studio  ·  逐键配色")
        self.setStyleSheet(_STYLE + "QDialog#zoneDialog {background:#101114;}")
        self.colors = tuple(initial[i] for i in _IDS)
        self._history = deque(maxlen=64)
        self._future = []
        self._gesture = None
        self.board = _ZoneBoard(dict(initial))
        self.board.selection.connect(self.select)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(10)
        header = QHBoxLayout()
        header.addWidget(QLabel("逐键配色", objectName="heading"))
        header.addWidget(
            QLabel("点选或拖动框选，按住 Ctrl 可增减选区", objectName="muted")
        )
        header.addStretch()
        self.undo = _button("撤销", lambda: self._restore(self._history, self._future))
        self.redo = _button("重做", lambda: self._restore(self._future, self._history))
        self.undo.setToolTip("撤销上一次调色  Ctrl + Z")
        self.redo.setToolTip("重做上一次调色  Ctrl + Y")
        for button in (self.undo, self.redo):
            header.addWidget(button)
        layout.addLayout(header)
        layout.addWidget(self.board, 6)
        row = QHBoxLayout()
        self.groups = {}
        for title, indices in _GROUPS.items():
            button = _button(title, lambda _, keys=indices: self.select(keys))
            button.setCheckable(True)
            self.groups[title] = button
            row.addWidget(button)
        row.addWidget(_button("清空选区", lambda: self.select(set())))
        row.addStretch()
        self.count = QLabel(objectName="caption")
        row.addWidget(self.count)
        layout.addLayout(row)
        layout.addLayout(self._controls(), 3)
        footer = QHBoxLayout()
        self.status = QLabel(objectName="muted")
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.fields.invalid.connect(self.status.setText)
        footer.addWidget(self.status, 1)
        self.cancel = _button("取消", self.reject)
        self.use = _button("使用配色", self.accept, "use")
        footer.addWidget(self.cancel)
        footer.addWidget(self.use)
        layout.addLayout(footer)
        self.select(_GROUPS["WASD"])
        self.resize(880, 575)

    def _controls(self):
        row = QHBoxLayout()
        row.setSpacing(12)
        self.sv, self.hue = PickerSurface(), PickerSurface(True)
        self.sv.moved.connect(self._move_sv)
        self.hue.moved.connect(self._move_hue)
        for picker in (self.sv, self.hue):
            row.addWidget(picker)
            picker.released.connect(self._finish_gesture)
        palette = QGridLayout()
        palette.setSpacing(4)
        self.swatches = []
        for n, (name, rgb) in enumerate(_SWATCHES.items()):
            button = Swatch(f"{name}  ·  #{rgb:06X}", rgb)
            button.setAutoDefault(False)
            button.setFixedSize(31, 31)
            button.clicked.connect(lambda _, c=rgb: self._paint(c))
            self.swatches.append(button)
            palette.addWidget(button, n // 4, n % 4, Qt.AlignCenter)
        row.addLayout(palette)
        detail = QVBoxLayout()
        self.chip = _SelectedColors()
        self.chip.setToolTip("所选按键的实际配色，按键盘从上到下、从左到右排列")
        self.chip.setMinimumHeight(19)
        detail.addWidget(self.chip, 1)
        labels = QHBoxLayout()
        labels.setSpacing(4)
        for name in ("HEX", "R", "G", "B"):
            label = QLabel(name, objectName="muted")
            label.setAlignment(Qt.AlignCenter)
            labels.addWidget(label, 2 if name == "HEX" else 1)
        detail.addLayout(labels)
        self.fields = ColorFields()
        self.fields.changed.connect(self._paint)
        detail.addWidget(self.fields)
        row.addLayout(detail, 4)
        row.setStretch(0, 5)
        return row

    def select(self, keys):
        self.fields.commit_pending()
        self._finish_gesture()
        self.board.set_highlights(keys)
        self._refresh()

    def _refresh(self, *, dragging=False):
        selected = self.board.highlights
        values = [self.board.colors[i] for i in _IDS if i in selected]
        rgb = values[0] if values else 0
        multi = len(set(values)) != 1
        if not dragging:
            h, s, v, _ = QColor.fromRgb(rgb).getHsv()
            self.sv.hue = self.hue.hue = max(0, h)
            self.sv.sat, self.sv.val = s / 255, v / 255
        for control in (self.sv, self.hue, self.fields, *self.swatches):
            control.setEnabled(bool(values))
            control.update()
        for button in self.swatches:
            button.setChecked(not multi and button.value == rgb)
        for name, button in self.groups.items():
            button.setChecked(_GROUPS[name] == selected)
        self.fields.show_color(rgb, multi)
        self.count.setText(f"已选 {len(values)} / 100 键")
        self.chip.colors = values
        self.chip.update()
        self.status.setText(
            "请先选择要调色的按键。"
            if not values
            else "选区包含多种颜色。选择新颜色会统一选区，其他按键保持不变。"
            if multi
            else "当前仅在本地预览，未选中的按键保持原色。"
        )
        self.undo.setEnabled(bool(self._history))
        self.redo.setEnabled(bool(self._future))
        self.board.update()

    def _snapshot(self):
        return tuple(self.board.colors[i] for i in _IDS)

    def _paint(self, rgb, *, dragging=False):
        if not self.board.highlights:
            return
        previous = self._snapshot()
        if dragging and self._gesture is None:
            self._gesture = previous
        for i in self.board.highlights:
            self.board.colors[i] = rgb
        if not dragging and self._snapshot() != previous:
            self._history.append(previous)
            self._future.clear()
        self._refresh(dragging=dragging)

    def _finish_gesture(self):
        if self._gesture is not None:
            if self._snapshot() != self._gesture:
                self._history.append(self._gesture)
                self._future.clear()
            self._gesture = None
            self.undo.setEnabled(bool(self._history))
            self.redo.setEnabled(bool(self._future))

    def _restore(self, source, dest):
        self.fields.commit_pending()
        self._finish_gesture()
        if source:
            dest.append(self._snapshot())
            self.board.colors = dict(zip(_IDS, source.pop()))
            self._refresh()

    def _move_sv(self, x, y):
        self.sv.sat, self.sv.val = x, 1 - y
        self._drag()

    def _move_hue(self, x, y):
        self.sv.hue = self.hue.hue = round(y * 359)
        if not self.sv.sat or not self.sv.val:
            self.sv.sat = self.sv.val = 1.0
        self._drag()

    def _drag(self):
        rgb = QColor.fromHsv(
            self.sv.hue, round(self.sv.sat * 255), round(self.sv.val * 255)
        ).rgb()
        self._paint(rgb & 0xFFFFFF, dragging=True)

    def keyPressEvent(self, event):
        if not isinstance(self.focusWidget(), QLineEdit):
            if event.matches(QKeySequence.Undo):
                self.undo.click()
                return
            if event.matches(QKeySequence.Redo):
                self.redo.click()
                return
        super().keyPressEvent(event)

    def accept(self):
        if self.fields.commit_pending() is not False:
            self.colors = self._snapshot()
            super().accept()
