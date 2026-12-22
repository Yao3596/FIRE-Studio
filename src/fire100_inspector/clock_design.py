"""Local type, desktop clock and still artwork. No device transport here."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def face_font(style):
    font = QFont("Segoe UI")
    if style == "song":
        font.setStyleHint(QFont.Serif)
        font.setFamilies(
            [
                "SimSun",
                "宋体",
                "NSimSun",
                "Noto Serif CJK SC",
                "Times New Roman",
                "DejaVu Serif",
            ]
        )
    elif style.startswith("font:"):
        font.setFamily(style[5:])
    font.setStyleStrategy(QFont.NoSubpixelAntialias)
    return font


def fitted_label(painter, rect, value, font, color, size):
    """Fit wide or tall system fonts inside the 240 x 135 canvas."""
    font = QFont(font)
    while size > 5:
        font.setPixelSize(size)
        metrics = QFontMetricsF(font)
        if (
            metrics.horizontalAdvance(value) <= rect.width() - 2
            and metrics.height() <= rect.height()
        ):
            break
        size -= 1
    painter.setPen(QColor(color))
    painter.setFont(font)
    painter.drawText(rect, Qt.AlignCenter | Qt.TextSingleLine, value)


_SEGMENTS = (
    "abcdef",
    "bc",
    "abged",
    "abgcd",
    "fgbc",
    "afgcd",
    "afgecd",
    "abc",
    "abcdefg",
    "abfgcd",
)
_LINES = {
    "a": (3, 0, 19, 0),
    "b": (22, 3, 22, 18),
    "c": (22, 24, 22, 39),
    "d": (3, 42, 19, 42),
    "e": (0, 24, 0, 39),
    "f": (0, 3, 0, 18),
    "g": (3, 21, 19, 21),
}


def draw_digital(p, rect, value, color):
    """A seven-segment clock drawn with vectors, independent of installed fonts."""
    width = sum(12 if c == ":" else 30 for c in value)
    k = min(rect.height() / 53, rect.width() / (width + 4), 1.0)
    p.save()
    p.translate(rect.center().x() - width * k / 2, rect.center().y() - 21 * k)
    p.scale(k, k)
    p.setPen(QPen(QColor(color), 3.6, Qt.SolidLine, Qt.RoundCap))
    for digit in value:
        if digit == ":":
            for y in (13, 29):
                p.drawPoint(6, y)
            p.translate(12, 0)
        else:
            for stroke in _SEGMENTS[int(digit)]:
                x, y, x2, y2 = _LINES[stroke]
                p.drawLine(x + 4, y, x2 + 4, y2)
            p.translate(30, 0)
    p.restore()


class DesktopClock(QWidget):
    """An independent, user-opened clock. Keeps running while the editor shows media."""

    closed = Signal()

    def __init__(self, render):
        super().__init__(
            None,
            Qt.Window
            | Qt.WindowStaysOnTopHint
            | Qt.CustomizeWindowHint
            | Qt.WindowTitleHint
            | Qt.WindowCloseButtonHint,
        )
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.setWindowTitle("FIRE Studio  ·  桌面时钟")
        self.setMinimumSize(240, 135)
        self.resize(360, 203)
        self.render = render
        self.image = QImage()
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self.refresh)

    def refresh(self):
        self.image = self.render(3)
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self.timer.start()

    def closeEvent(self, event):
        self.timer.stop()
        self.closed.emit()
        super().closeEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.fillRect(self.rect(), self.image.pixelColor(0, 0))
            size = self.image.size().scaled(self.size(), Qt.KeepAspectRatio)
            rect = QRectF(0, 0, size.width(), size.height())
            rect.moveCenter(QRectF(self.rect()).center())
            p.drawImage(rect, self.image)


def nameplate(title, subtitle, style, colors):
    background, accent, foreground = colors
    image = QImage(240, 135, QImage.Format_RGB32)
    image.fill(QColor(background))
    with QPainter(image) as p:
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        p.setPen(QPen(QColor(accent), 1))
        p.drawLine(13, 16, 100, 16)
        p.drawLine(140, 16, 227, 16)
        for offset in (0, 7, 14):
            p.setPen(QPen(QColor(accent), 2))
            p.drawLine(110 + offset, 19, 115 + offset, 13)
        face = face_font(style)
        title_rect = QRectF(8, 27, 224, 61 if subtitle else 84)
        if style == "digital" and all(c in "0123456789:" for c in title) and title:
            draw_digital(p, title_rect, title, foreground)
        else:
            face.setBold(True)
            fitted_label(p, title_rect, title, face, foreground, 46)
        if subtitle:
            fitted_label(
                p, QRectF(10, 89, 220, 30), subtitle, face_font(style), accent, 17
            )
    return image


class ArtworkDialog(QDialog):
    """Make an explicit still. Capture the clock on entering the snapshot tab."""

    def __init__(self, snapshot, style, colors, parent):
        super().__init__(parent)
        self.setWindowTitle("制作小屏图片")
        self.capture = snapshot
        self.font_style = style
        self.colors = colors
        self.setFixedWidth(452)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(12)
        self.tabs = QButtonGroup(self)
        tabs = QHBoxLayout()
        for i, label in enumerate(("个性字牌", "表盘快照")):
            button = QPushButton(label, objectName="choice", checkable=True)
            button.setChecked(i == 0)
            button.setAutoDefault(False)
            self.tabs.addButton(button, i)
            tabs.addWidget(button)
        root.addLayout(tabs)
        self.tabs.idClicked.connect(self.refresh)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        root.addWidget(self.preview)
        self.title = QLineEdit("FIRE 100")
        self.subtitle = QLineEdit("AULA   /   FIRE STUDIO")
        for edit, limit, placeholder in [
            (self.title, 18, "主标题"),
            (self.subtitle, 28, "副标题（可选）"),
        ]:
            edit.setMaxLength(limit)
            edit.setPlaceholderText(placeholder)
            edit.setAccessibleName(placeholder)
            edit.textChanged.connect(self.refresh)
            root.addWidget(edit)
        self.note = QLabel(objectName="info")
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(48)
        root.addWidget(self.note)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.use = QPushButton("转到图片预览", objectName="main")
        self.use.clicked.connect(self.accept)
        self.use.setDefault(True)
        actions.addWidget(self.use)
        root.addLayout(actions)
        self.refresh()

    def refresh(self):
        self.frozen = self.tabs.checkedId() == 1
        title = self.title.text().strip()
        for edit in [self.title, self.subtitle]:
            edit.setVisible(not self.frozen)
        self.use.setEnabled(self.frozen or bool(title))
        if self.frozen:
            self.image = self.capture()
            self.note.setText(
                "时间、电量和图标停在选中快照的这一刻。上传后显示在图片页，无法替换会走时的内置时钟。"
            )
        else:
            self.image = nameplate(
                title, self.subtitle.text().strip(), self.font_style, self.colors
            )
            self.note.setText(
                "字牌沿用当前配色。数码字体适用于数字和冒号。生成图片后可以导出，或接入 USB 后确认上传。"
            )
        self.preview.setPixmap(
            QPixmap.fromImage(
                self.image.scaled(400, 225, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
        )
