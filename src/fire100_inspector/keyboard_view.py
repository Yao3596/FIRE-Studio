"""Scale-independent FIRE-100 drawing and local keyboard input feedback."""

import time
from functools import lru_cache

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QSizePolicy, QWidget

from .effects import ANIMATED, REACTIVE, tint
from .keymap import KEYS, resolve_index

# Case highlights, case shadows, accent cap, cap shadow, ink, dark main keys.
FINISHES = {
    "贵族银": ("#f4f6fa", "#b1b7c2", "#ffdc55", "#e7a924", "#604412", False),
    "五星红": ("#f06062", "#961423", "#ed3f46", "#b81620", "#fff7f2", False),
    "星耀黑": ("#555862", "#18191e", "#80868e", "#474955", "#ffffff", True),
    "紫罗兰": ("#d9c4fb", "#8a69bc", "#bb95f0", "#8765cb", "#341654", False),
}
LCD = QRectF(548, 34, 72, 40)
BY_ID = {key.index: key for key in KEYS}


def gradient(rect, *colors, across=False):
    end = rect.topRight() if across else rect.bottomLeft()
    g = QLinearGradient(rect.topLeft(), end)
    for i, color in enumerate(colors):
        g.setColorAt(i / (len(colors) - 1), QColor(color))
    return g


def rounded(p, rect, radius, fill, edge=None, width=0.65):
    p.setBrush(QColor(fill) if isinstance(fill, str) else fill)
    p.setPen(QPen(QColor(edge), width) if edge else Qt.NoPen)
    p.drawRoundedRect(rect, radius, radius)


def legend(p, rect, name, size, color, bold=False):
    f = QFont("Segoe UI")
    f.setPixelSize(size)
    f.setWeight(QFont.Bold if bold else QFont.DemiBold)
    p.setFont(f)
    p.setPen(QColor(color))
    p.drawText(rect, Qt.AlignCenter, name)


def outline(key):
    return QRectF(key.x - 2, key.y - 1, key.w + 4, key.h + 2)


@lru_cache(maxsize=64)
def _symbol(path, color):
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path d="{path}" fill="none" stroke="{color}" stroke-width="2.2" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    return QSvgRenderer(svg.encode())


def keycap(p, key, pressed, marked, finish, led, caption=None, symbol=None):
    gold = key.index in (1, 85, 94, 106)
    secondary = key.index in (
        103,
        119,
        118,
        121,
        112,
        113,
        117,
        120,
        96,
        99,
        100,
        101,
        102,
        6,
        7,
        8,
        9,
    )
    r = outline(key)
    if pressed:
        r.translate(0, 1.6)
    _, _, accent, shade, ink, dark = finish
    base = ("#fafbfe", "#bcc3cf", "#838b99")
    top = ("#e1e5ec", "#c5cdd9") if secondary else ("#ffffff", "#e6eaf0")
    text_color = "#353b49"
    if dark:
        base = ("#737985", "#252730", "#101215")
        top = ("#505462", "#3b3e49") if secondary else ("#393c44", "#2a2d35")
        text_color = "#e9ecf4"
    if gold:
        base = (accent, shade, QColor(shade).darker(125))
        top = (accent, QColor(accent).darker(108))
        text_color = ink
    if pressed or marked:
        text_color = "#103c39"
        base = ("#adf3ef", "#4fbaa1", "#357360")
        top = (
            ("#bbffeb", "#6fe5c8") if marked and not pressed else ("#76efd1", "#32c9ae")
        )
    rounded(p, r.translated(0, 1.5), 3.2, "#4b4d59")
    rounded(p, r, 3.2, gradient(r, *base), "#606471")
    face = r.adjusted(2, 1.5, -2, -4.5)
    rounded(
        p,
        face,
        3.6,
        gradient(face, *top),
        "#ffffff" if not gold and not dark else QColor(255, 255, 255, 70),
        0.55,
    )
    if led:
        rounded(p, face, 3.6, led)
    title = key.label
    if key.index == 94:
        title = "F I R E    /    1 0 0"
    if key.index == 106:
        title = "↵"
    if caption is not None:
        title = caption
    size = 13 if len(title) == 1 else (9 if len(title) > 3 else 10)
    if caption is not None:
        font = QFont("Segoe UI")
        font.setBold(True)
        font.setPixelSize(size)
        if QFontMetricsF(font).horizontalAdvance(title) > face.width() - 3:
            size = 8
            font.setPixelSize(size)
            title = QFontMetricsF(font).elidedText(
                title, Qt.ElideRight, face.width() - 3
            )
    # On small windows keep all available space for the action name.
    if symbol and p.transform().m11() >= 1:
        target = QRectF(face.center().x() - 6.5, face.top() + 1.2, 13, 13)
        _symbol(symbol, text_color).render(p, target)
        face.adjust(0, 12.5, 0, 0)
        size = min(size, 9)
    legend(p, face, title, size, text_color, True)
    if key.index in (59, 62, 69):
        p.fillRect(
            QRectF(face.center().x() - 3.5, face.bottom() - 3, 7, 1), QColor("#a5aab3")
        )


class Keyboard(QWidget):
    activity = Signal(int, str)
    screenClicked = Signal()

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumHeight(210)
        self.setAccessibleName("FIRE-100 键盘预览")
        self.mode, self.level = 1, 5
        self.finish = FINISHES["贵族银"]
        self.captions = {}
        self.symbols = {}
        self.frame = None
        self.music_colors = None
        self.color, self.speed = None, 3
        self.hit = None
        self.hit_time = -10
        self.motion = QTimer(self, interval=60)
        self.motion.timeout.connect(self._tick)
        self.testing = False
        self.show_lights = True
        self.seen = set()
        self.hovered = self.lit = None
        self.pulse = QTimer(self, singleShot=True)
        self.pulse.timeout.connect(self._clear)

    def _clear(self):
        self.lit = None
        self.update()

    def _view(self):
        scale = min((self.width() - 24) / 800, (self.height() - 20) / 270, 3.1)
        return scale, self.width() / 2 - 399 * scale, self.height() / 2 - 153 * scale

    def _hit(self, event):
        scale, x, y = self._view()
        pt = event.position()
        return next(
            (
                k
                for k in KEYS
                if outline(k).contains((pt.x() - x) / scale, (pt.y() - y) / scale)
            ),
            None,
        )

    def _on_screen(self, event):
        scale, x, y = self._view()
        pt = event.position()
        return LCD.contains((pt.x() - x) / scale, (pt.y() - y) / scale)

    def mouseMoveEvent(self, event):
        key = self._hit(event)
        self.setCursor(
            Qt.PointingHandCursor if key or self._on_screen(event) else Qt.ArrowCursor
        )
        if key != self.hovered:
            self.hovered = key
            self.update()

    def leaveEvent(self, event):
        self.hovered = None
        self.update()

    def mousePressEvent(self, event):
        key = self._hit(event)
        if key and event.button() == Qt.LeftButton:
            self._flash(key, False)
        elif self._on_screen(event) and event.button() == Qt.LeftButton:
            self.screenClicked.emit()

    def _flash(self, key, physical):
        self.hit_time = time.monotonic()
        self.hit = key
        self.lit = key.index
        self.animate()
        if physical and self.testing:
            self.seen.add(key.index)
        self.pulse.start(750)
        self.activity.emit(key.index, key.label)
        self.update()

    def physical(self, index):
        self._flash(BY_ID[index], True)

    def keyPressEvent(self, event):
        if not self.testing and not event.isAutoRepeat():
            index = resolve_index(event.nativeScanCode(), event.nativeVirtualKey())
            if index:
                self._flash(BY_ID[index], False)
        super().keyPressEvent(event)

    def animate(self):
        live = self.mode in ANIMATED or (
            self.mode in REACTIVE and time.monotonic() - self.hit_time < 2.1
        )
        if self.show_lights and self.music_colors is None and live:
            if not self.motion.isActive():
                self.motion.start()
        else:
            self.motion.stop()
        self.update()

    def _tick(self):
        if self.isVisible() and not self.window().isMinimized():
            self.animate()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        s, x, y = self._view()
        p.translate(x, y)
        p.scale(s, s)
        case = QRectF(4, 20, 790, 264)
        for i in range(18, 0, -2):
            rounded(
                p,
                case.adjusted(-i, 9 - i * 0.45, i, 11 + i * 0.55),
                15 + i,
                QColor(0, 0, 0, 19),
            )
        rounded(
            p,
            case.translated(0, 4),
            12,
            gradient(case, "#9498a2", "#525864"),
            "#2b2d32",
        )
        hi, lo = self.finish[:2]
        rounded(p, case, 12, gradient(case, hi, lo, hi, lo, hi, across=True), hi)
        rounded(p, case.adjusted(2, 2, -2, -2), 10, gradient(case, hi, lo, hi), lo)
        recesses = [
            (16, 34, 39, 40),
            (66, 34, 158, 40),
            (228, 34, 154, 40),
            (390, 34, 151, 40),
            (627, 34, 154, 40),
            (16, 82, 564, 151),
            (16, 231, 472, 41),
            (584, 82, 40, 115),
            (540, 194, 40, 61),
            (501, 231, 116, 41),
            (627, 82, 154, 190),
        ]
        for rect in recesses:
            rounded(p, QRectF(*rect), 4, "#414651", "#a6acb6", 1)
        leds = {}
        if self.show_lights:
            now = time.monotonic()
            for k in KEYS:
                if self.music_colors is not None:
                    rgb = self.music_colors.get(k.index, 0)
                    if not rgb:
                        continue
                    intensity, glow = 1.0, 110
                else:
                    rgb, power = tint(
                        self.mode,
                        self.color,
                        self.speed,
                        k,
                        now,
                        self.hit,
                        now - self.hit_time,
                    )
                    if power <= 0:
                        continue
                    intensity = power * self.level / 5
                    glow = 56 if self.color is not None else 22
                led = QColor.fromRgb(rgb)
                led.setAlpha(round(250 * intensity))
                rounded(p, outline(k).adjusted(-1.65, -1.55, 1.65, 1.65), 4, led)
                led.setAlpha(round(glow * intensity))
                leds[k.index] = led
        for k in KEYS:
            keycap(
                p,
                k,
                self.lit == k.index,
                self.testing and k.index in self.seen,
                self.finish,
                leds.get(k.index),
                self.captions.get(k.index),
                self.symbols.get(k.index),
            )
            if self.hovered == k or self.lit == k.index:
                rounded(
                    p,
                    outline(k),
                    3,
                    Qt.NoBrush,
                    "#14aab4" if self.lit == k.index else "#f6ac18",
                    1.8,
                )
        panel = LCD
        rounded(
            p,
            panel,
            3,
            gradient(panel, "#282d39", "#090c13", across=True),
            "#888e99",
            1.5,
        )
        if self.frame is not None:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(panel.adjusted(2, 1, -2, -1), self.frame)
        else:
            legend(p, panel, "FIRE", 14, "#f1f3f7", True)
        p.end()
