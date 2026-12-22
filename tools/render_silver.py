"""Rebuild the original 240x135 FIRE animation bundled with the LCD editor."""

import math
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from fire100_inspector.screen_view import export_media

COUNT = 32


def foil():
    path = QPainterPath()
    path.setFillRule(Qt.OddEvenFill)

    def outline(*points):
        path.moveTo(*points[0])
        for point in points[1:]:
            path.lineTo(*point)
        path.closeSubpath()

    # Slanted, cut-metal lettering. All coordinates are in LCD pixels.
    outline(
        (0, 0),
        (46, 0),
        (44, 11),
        (14, 11),
        (14, 19),
        (38, 19),
        (36, 29),
        (14, 29),
        (14, 47),
        (0, 47),
    )
    outline((52, 0), (66, 0), (66, 47), (52, 47))
    outline(
        (74, 0),
        (113, 0),
        (122, 8),
        (122, 23),
        (113, 31),
        (124, 47),
        (107, 47),
        (97, 32),
        (88, 32),
        (88, 47),
        (74, 47),
    )
    outline((88, 11), (106, 11), (108, 13), (108, 19), (106, 21), (88, 21))
    outline(
        (130, 0),
        (177, 0),
        (175, 11),
        (144, 11),
        (144, 18),
        (171, 18),
        (169, 28),
        (144, 28),
        (144, 36),
        (177, 36),
        (175, 47),
        (130, 47),
    )
    return path


def glint(p, x, y, size):
    halo = QRadialGradient(x, y, size * 1.45)
    halo.setColorAt(0, QColor(230, 252, 255, 224))
    halo.setColorAt(0.4, QColor(109, 188, 255, 85))
    halo.setColorAt(1, QColor(110, 175, 255, 0))
    p.fillRect(QRectF(x - size * 1.5, y - size * 1.5, 3 * size, 3 * size), halo)
    star = QPainterPath()
    star.moveTo(x - size, y)
    for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
        star.quadTo(x, y, x + dx * size, y + dy * size * 0.76)
    p.fillPath(star, Qt.white)


def frame(index):
    phase = index / COUNT
    t = phase * math.tau
    img = QImage(960, 540, QImage.Format_RGB32)
    img.fill(QColor("#020409"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(4, 4)
    glow = QRadialGradient(120, 68, 124)
    glow.setColorAt(0, QColor("#263a58"))
    glow.setColorAt(1, QColor("#020409"))
    p.scale(1, 0.61)
    p.translate(0, 42)
    p.fillRect(QRectF(0, -42, 240, 222), glow)
    p.translate(0, -42)
    p.scale(1, 1 / 0.61)
    for i in range(24):
        x = (53 * i + 7) % 236 + 2
        y = (i * 37 + 13) % 123 + 6
        p.setOpacity(0.18 + 0.6 * (0.5 + 0.5 * math.sin(t + 1.7 * i)))
        p.fillRect(QRectF(x, y, 1.2, 1.2), QColor("#acdcff"))
    p.setOpacity(1)

    # Two opposing highlights trace a single tilted orbit behind the type.
    p.save()
    p.translate(120, 67)
    p.rotate(-11)
    orbit = QRectF(-109, -41, 218, 82)
    p.setPen(QPen(QColor("#375373"), 0.85))
    p.drawEllipse(orbit)
    for offset in (0, math.pi):
        a = offset + t
        for i in range(32):
            p.setPen(QPen(QColor(195, 227, 255, 8 + 7 * i), 0.65 + 0.025 * i))
            p.drawArc(orbit, int((math.degrees(a) - 96 + i * 3) * 16), 52)
        glint(p, 109 * math.cos(a), -41 * math.sin(a), 6)
    p.restore()

    p.save()
    p.translate(37, 39)
    p.shear(-0.24, 0)
    letters = foil()
    p.translate(0, 3)
    p.strokePath(letters, QPen(QColor("#030711"), 5))
    p.fillPath(letters, QColor("#59708d"))
    p.translate(0, -3)
    metal = QLinearGradient(0, 0, 0, 47)
    for pos, color in [
        (0, "#b1c3da"),
        (0.16, "#ffffff"),
        (0.47, "#e7f1fc"),
        (0.51, "#94acc8"),
        (0.85, "#e4effb"),
        (1, "#ffffff"),
    ]:
        metal.setColorAt(pos, QColor(color))
    p.fillPath(letters, metal)
    p.strokePath(letters, QPen(QColor("#f0f8ff"), 0.75))
    x = 315 * phase - 60
    flare = QLinearGradient(x - 33, 0, x + 33, 7)
    for pos, alpha in [
        (0, 0),
        (0.32, 119),
        (0.44, 246),
        (0.61, 255),
        (0.7, 142),
        (1, 0),
    ]:
        flare.setColorAt(pos, QColor(255, 255, 255, alpha))
    p.fillPath(letters, flare)
    p.restore()

    # Compact model number and two tapered rules.
    p.setPen(QPen(QColor("#d8eaff"), 3.1))
    p.drawPolyline([QPointF(99, 99), QPointF(104, 96), QPointF(104, 109)])
    for x in (113, 131):
        p.drawRoundedRect(QRectF(x, 96, 11, 12), 3, 3)
    for side in (-1, 1):
        bar = QLinearGradient(120 + side * 33, 0, 120 + side * 76, 0)
        bar.setColorAt(0, QColor("#d7edff"))
        bar.setColorAt(1, QColor(100, 161, 204, 0))
        p.fillRect(QRectF(44 if side < 0 else 153, 101, 43, 1.5), bar)
    glint(p, 50, 39, 2 + 10 * max(0, math.cos(t - 1.5)) ** 6)
    glint(p, 199, 85, 2 + 10 * max(0, math.cos(t - 4.8)) ** 6)
    p.end()
    return img.scaled(240, 135, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


if __name__ == "__main__":
    frames = [frame(i) for i in range(COUNT)]
    export_media(
        ROOT / "src" / "fire100_inspector" / "silver-fire.gif", frames, [80] * COUNT
    )
