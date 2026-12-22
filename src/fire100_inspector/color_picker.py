"""Inline RGB/HSV picker. A drag paints locally and commits on release."""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QSizePolicy, QWidget


class PickerSurface(QWidget):
    moved = Signal(float, float)
    released = Signal()

    def __init__(self, hue_strip=False):
        super().__init__()
        self.strip = hue_strip
        self.hue, self.sat, self.val = 34, 0.86, 1.0
        self.setCursor(Qt.CrossCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAccessibleName("色相" if hue_strip else "饱和度和明度")
        self.setToolTip(self.accessibleName() + " · 拖动预览，松开选定")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        if self.strip:
            self.setFixedWidth(18)
        else:
            self.setMinimumWidth(80)
        self.setMinimumHeight(90)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.28)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        shape = QPainterPath()
        shape.addRoundedRect(r, 5, 5)
        p.setClipPath(shape)
        if self.strip:
            colors = QLinearGradient(r.topLeft(), r.bottomLeft())
            for n in range(7):
                colors.setColorAt(n / 6, QColor.fromHsv(60 * n % 360, 255, 255))
            p.fillRect(r, colors)
        else:
            colors = QLinearGradient(r.topLeft(), r.topRight())
            colors.setColorAt(0, Qt.white)
            colors.setColorAt(1, QColor.fromHsv(self.hue, 255, 255))
            p.fillRect(r, colors)
            shadow = QLinearGradient(r.topLeft(), r.bottomLeft())
            shadow.setColorAt(0, QColor(0, 0, 0, 0))
            shadow.setColorAt(1, Qt.black)
            p.fillRect(r, shadow)
        p.setClipping(False)
        if self.hasFocus():
            p.setPen(QPen(QColor("#ffda63"), 1.5))
            p.drawPath(shape)
        for col, width in (("#14151b", 3.5), ("#ffffff", 1.7)):
            p.setPen(QPen(QColor(col), width))
            if self.strip:
                y = 4 + (self.height() - 8) * self.hue / 359
                p.drawRoundedRect(QRectF(1, y - 2, self.width() - 2, 4), 2, 2)
            else:
                center = QPointF(
                    6 + (self.width() - 12) * self.sat,
                    6 + (self.height() - 12) * (1 - self.val),
                )
                p.drawEllipse(center, 4.3, 4.3)
        p.end()

    def _move(self, event):
        pos = event.position()
        pad = 4 if self.strip else 6
        x = (pos.x() - pad) / (self.width() - 2 * pad)
        y = (pos.y() - pad) / (self.height() - 2 * pad)
        self.moved.emit(max(0, min(x, 1)), max(0, min(y, 1)))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._move(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self._move(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._move(event)
            self.released.emit()

    def keyPressEvent(self, event):
        direction = {
            Qt.Key_Left: (-1, 0),
            Qt.Key_Right: (1, 0),
            Qt.Key_Up: (0, -1),
            Qt.Key_Down: (0, 1),
        }.get(event.key())
        if not direction:
            return super().keyPressEvent(event)
        dx, dy = direction
        clamp = lambda v: max(0.0, min(1.0, v))
        if self.strip:
            self.moved.emit(0, clamp((self.hue + 3 * (dx + dy)) / 359))
        else:
            self.moved.emit(
                clamp(self.sat + 0.02 * dx), clamp(1 - self.val + 0.02 * dy)
            )
        self.released.emit()


class ColorFields(QWidget):
    changed = Signal(int)
    invalid = Signal(str)

    def __init__(self):
        super().__init__()
        self.setStyleSheet("""
        QLineEdit {background:#111216;border:1px solid #353740; border-radius:5px;
        padding:1px; color:#edf0f6; font: 13px "Consolas";}
        QLineEdit:focus {border-color:#ebcb63;}
        QLineEdit:disabled {color:#777a84;}
        """)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.fields = []
        for i, title in enumerate(("HEX", "红 R", "绿 G", "蓝 B")):
            edit = QLineEdit()
            edit.setAlignment(Qt.AlignCenter)
            edit.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            edit.setMinimumWidth(73 if i == 0 else 36)
            edit.setFixedHeight(26)
            edit.setAccessibleName(title)
            edit.setToolTip("HEX · 例如 #FFA732" if i == 0 else title + " · 0 到 255")
            edit.setPlaceholderText("—")
            edit.editingFinished.connect(lambda index=i: self.commit(index))
            self.fields.append(edit)
            row.addWidget(edit, 2 if i == 0 else 1)
        self.last = 0xFFA732
        self.multi = True

    def show_color(self, rgb, multi):
        self.last, self.multi = rgb, multi
        values = [f"#{rgb:06X}", str(rgb >> 16), str(rgb >> 8 & 255), str(rgb & 255)]
        for field, value in zip(self.fields, values):
            field.setText("" if multi else value)
            field.setModified(False)

    def commit_pending(self):
        """Tab-focus buttons don't finish a QLineEdit on mouse press."""
        for i, field in enumerate(self.fields):
            if field.isModified():
                return self.commit(i)
        return None

    def commit(self, index):
        field = self.fields[index]
        if not field.isModified():
            return
        raw = field.text().strip()
        try:
            if index == 0:
                code = raw.removeprefix("#")
                if len(code) != 6 or any(
                    c not in "0123456789ABCDEFabcdef" for c in code
                ):
                    raise ValueError
                rgb = int(code, 16)
            else:
                if (
                    not raw.isascii()
                    or not raw.isdecimal()
                    or len(raw) > 3
                    or int(raw) > 255
                ):
                    raise ValueError
                shift = 8 * (3 - index)
                rgb = ((0 if self.multi else self.last) & ~(255 << shift)) | (
                    int(raw) << shift
                )
        except ValueError:
            self.show_color(self.last, self.multi)
            self.invalid.emit("请填写六位 HEX 颜色或 0–255 的 RGB 数值。")
            return False
        self.show_color(rgb, False)
        self.changed.emit(rgb)
        return True
