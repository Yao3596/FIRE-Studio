"""Scalable line drawing of the FIRE-100. Emits local key indices only."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from .editor_data import FN_INDEX, KEY_NAMES, NUM_PAD
from .keymap import KEYS

_ROWS = {y: row for row, y in enumerate(sorted({key.y for key in KEYS}))}
_SHIFT = {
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
_PAD = {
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
_LEGENDS = {0: "LCD", 33: "÷", 34: "×", 106: "↵", 122: "−"}
_TITLES = {0: "LCD 小屏幕", **KEY_NAMES}


class VirtualKeyboard(QWidget):
    """A local key picker, also used by the guide where LCD=0 is selectable."""

    keyClicked = Signal(int)

    def __init__(self, parent=None, *, guide=False):
        super().__init__(parent)
        self.guide = guide
        self.selected = None
        self.highlights = set()
        self._hover = self._pressed = None
        self._cursor = 56
        self._rects = {}
        self.setAccessibleName("FIRE-100 按键示意图" if guide else "目标键盘")
        self.setAccessibleDescription("方向键选择，按回车或空格确认")
        self.setFocusPolicy(Qt.TabFocus)
        self.setMouseTracking(True)
        self.setMinimumHeight(128)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def sizeHint(self):
        return QSize(920, 268)

    def set_selected(self, index):
        self.selected = index
        if index is not None and self._available(index):
            self._cursor = index
        self.update()

    def set_highlights(self, indices):
        self.highlights = set(indices)
        self.update()

    def _available(self, index):
        return index in _TITLES and (self.guide or index not in (0, FN_INDEX))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        w = min(self.width() - 2, self.height() * 4.5, 1360)
        h = min(self.height() - 2, w * 0.332)
        left, top = (self.width() - w) / 2, (self.height() - h) / 2
        self._case = QRectF(left, top, w, h)
        # Keep the original horizontal offsets, even when the window is short.
        sx = w / 782
        sy = h / 250
        for key in KEYS:
            row = _ROWS[key.y]
            y = 9 + row * 38 + (6 if row else 0)
            self._rects[key.index] = QRectF(
                left + (key.x - 11) * sx,
                top + y * sy,
                (key.w + 4) * sx,
                (73 if key.h > 32 else 35) * sy,
            )
        self._rects[0] = QRectF(left + 538 * sx, top + 9 * sy, 73 * sx, 35 * sy)

    def key_rect(self, index):
        return QRectF(self._rects[index])

    def _hit(self, event):
        return next(
            (i for i, r in self._rects.items() if r.contains(event.position())), None
        )

    def mouseMoveEvent(self, event):
        idx = self._hit(event)
        if idx != self._hover:
            self._hover = idx
            self.setCursor(
                Qt.PointingHandCursor if self._available(idx) else Qt.ArrowCursor
            )
            self.setToolTip(
                _TITLES.get(idx, "")
                if self._available(idx)
                else "Fn 为固件保留键"
                if idx == FN_INDEX
                else ""
            )
            self.update()

    def leaveEvent(self, event):
        self._hover = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pressed = self._hit(event)
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            idx, self._pressed = self._pressed, None
            self.update()
            if self._available(idx) and idx == self._hit(event):
                self._cursor = idx
                self.keyClicked.emit(idx)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            if not event.isAutoRepeat():
                self.keyClicked.emit(self._cursor)
            return
        direction = {
            Qt.Key_Left: (-1, 0),
            Qt.Key_Right: (1, 0),
            Qt.Key_Up: (0, -1),
            Qt.Key_Down: (0, 1),
        }.get(event.key())
        if not direction:
            return super().keyPressEvent(event)
        dx, dy = direction
        current = self._rects[self._cursor].center()
        choices = []
        for i, rect in self._rects.items():
            if not self._available(i):
                continue
            delta = rect.center() - current
            forward = delta.x() * dx + delta.y() * dy
            side = abs(delta.x() * dy + delta.y() * dx)
            if forward > 0 and side <= 2 * forward:
                choices.append((forward + 1.5 * side, i))
        if choices:
            self._cursor = min(choices)[1]
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#454a56"), 1.2))
        painter.setBrush(QColor("#121419"))
        painter.drawRoundedRect(self._case, 10, 10)
        h = self._rects[1].height()
        size = min(17, max(11, round(h * 0.41)))
        for key in KEYS:
            self._draw_key(painter, key.index, key.label, size)
        self._draw_key(painter, 0, "LCD" if self.guide else "", size)
        painter.end()

    def _draw_key(self, p, index, caption, size):
        rect = self._rects[index]
        usable = self._available(index) and self.isEnabled()
        if not usable:
            edge, base, ink = "#373b45", "#14161b", "#717684"
        elif index == self.selected or index == self._pressed:
            edge, base, ink = "#ffda63", "#494025", "#ffdf7c"
        elif index in self.highlights:
            edge, base, ink = "#62cba9", "#173731", "#a5ffe6"
        elif index in NUM_PAD or index == 32:
            edge, base, ink = "#69778f", "#1d2430", "#d1e1fb"
        else:
            edge, base, ink = "#656977", "#1c1e25", "#e4e8f1"
        if usable and (
            index == self._hover or (self.hasFocus() and index == self._cursor)
        ):
            edge = "#f8f9ff"
            if index != self.selected and index not in self.highlights:
                base = "#373e4b"
        p.setPen(QPen(QColor(edge), 1.4 if index == self.selected else 1))
        p.setBrush(QColor(base))
        p.drawRoundedRect(rect, 3, 3)
        if index == 0 and not self.guide:
            return
        if rect.height() >= 29 and rect.width() >= 34:
            bevel = rect.adjusted(3, 2.5, -3, -4)
            p.setPen(QPen(QColor(edge).darker(136), 0.8))
            p.drawRoundedRect(bevel, 2, 2)
            p.drawLine(bevel.bottomLeft(), rect.bottomLeft())
            p.drawLine(bevel.bottomRight(), rect.bottomRight())
            p.drawLine(bevel.topLeft(), rect.topLeft())
            p.drawLine(bevel.topRight(), rect.topRight())
            rect = bevel
        label = _LEGENDS.get(index, caption)
        if index == 103 and rect.width() >= 82:
            label = "Backspace"
        if index in _SHIFT and rect.width() >= 29:
            label = _SHIFT[index] + "  " + label
        if index in _PAD and rect.height() >= 27:
            top = rect.adjusted(0, 0, 0, -rect.height() * 0.4)
            bottom = rect.adjusted(0, rect.height() * 0.53, 0, 0)
            self._text(p, top, label, size - 1, ink)
            self._text(p, bottom, _PAD[index], min(11, size - 2), ink)
        else:
            self._text(p, rect, label, size if len(label) == 1 else min(13, size), ink)

    @staticmethod
    def _text(p, rect, label, size, color):
        f = QFont("Segoe UI")
        f.setWeight(QFont.DemiBold)
        f.setPixelSize(size)
        p.setFont(f)
        fit = p.fontMetrics().horizontalAdvance(label)
        if fit > rect.width() - 3:
            f.setPixelSize(max(8, int(size * (rect.width() - 3) / fit)))
            p.setFont(f)
        p.setPen(QColor(color))
        p.drawText(rect, Qt.AlignCenter, label)
