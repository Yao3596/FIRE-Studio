"""Original vector marks for the twenty FIRE-100 lighting choices."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _mark(p, mode):
    def line(*points):
        path = QPainterPath(QPointF(*points[0]))
        for point in points[1:]:
            path.lineTo(*point)
        p.drawPath(path)

    def circle(x, y, radius):
        p.drawEllipse(QPointF(x, y), radius, radius)

    def dot(x, y):
        p.drawPoint(QPointF(x, y))

    if mode == 0:
        p.drawArc(QRectF(4, 4, 16, 16), 126 * 16, 288 * 16)
        line((12, 2), (12, 11))
    elif mode == 1:
        circle(12, 12, 5)
        for _ in range(8):
            line((12, 2), (12, 4))
            p.translate(12, 12)
            p.rotate(45)
            p.translate(-12, -12)
    elif mode in (2, 3):
        p.drawRoundedRect(QRectF(4, 4, 16, 16), 4, 4)
        if mode == 2:
            circle(12, 12, 2.5)
        else:
            line((2, 22), (22, 2))
    elif mode == 4:
        line(
            (9, 3),
            (11, 10),
            (17, 12),
            (11, 14),
            (9, 21),
            (7, 14),
            (2, 12),
            (7, 10),
            (9, 3),
        )
        line((16, 5), (21, 5))
        line((18.5, 2.5), (18.5, 7.5))
        dot(19, 18)
    elif mode == 5:
        p.translate(12, 12)
        for _ in range(6):
            line((0, 0), (0, -10))
            line((-2, -8), (0, -6), (2, -8))
            p.rotate(60)
    elif mode == 6:
        p.translate(12, 12)
        for _ in range(5):
            p.drawEllipse(QRectF(-3.2, -10, 6.4, 7.3))
            p.rotate(72)
    elif mode == 7:
        line((2, 12), (6, 12), (9, 4), (14, 20), (17, 12), (22, 12))
    elif mode == 8:
        for _ in range(2):
            p.drawArc(QRectF(4, 4, 16, 16), 15 * 16, 137 * 16)
            line((16, 10), (20, 10), (20, 6))
            p.translate(24, 24)
            p.rotate(180)
    elif mode == 9:
        for d in (-1, 1):
            path = QPainterPath(QPointF(12, 20))
            path.quadTo(12 + 4 * d, 5, 12 + 10 * d, 11)
            p.drawPath(path)
            dot(12 + 7 * d, 16)
        line((12, 13), (12, 7))
        dot(12, 3)
    elif mode == 10:
        for i in (7, 17):
            line((2, i), (22, i))
            line((i, 2), (i, 22))
    elif mode == 11:
        for y in (6, 12, 18):
            path = QPainterPath(QPointF(2, y))
            path.cubicTo(8, y - 6, 16, y + 6, 22, y)
            p.drawPath(path)
    elif mode == 12:
        path = QPainterPath(QPointF(4, 5))
        path.lineTo(17, 5)
        path.cubicTo(22, 5, 22, 12, 17, 12)
        path.lineTo(7, 12)
        path.cubicTo(2, 12, 2, 19, 7, 19)
        path.lineTo(20, 19)
        p.drawPath(path)
        line((17, 16), (20, 19), (17, 22))
    elif mode == 13:
        line((14, 2), (4, 14), (11, 14), (10, 22), (20, 10), (13, 10), (14, 2))
    elif mode == 14:
        line((10, 3), (4, 3), (4, 9))
        line((14, 3), (20, 3), (20, 9))
        line((4, 3), (12, 12), (20, 3))
        line((12, 12), (12, 21))
    elif mode == 15:
        for r in (4, 9):
            circle(12, 12, r)
        dot(12, 12)
    elif mode == 16:
        for x, y in ((3, 7), (6, 12), (2, 17)):
            line((x, y), (x + 10, y))
        line((17, 7), (22, 12), (17, 17))
    elif mode == 17:
        line((2, 19), (9, 5), (16, 19), (2, 19))
        line((13, 12), (16, 7), (22, 19), (16, 19))
    elif mode == 18:
        for x, y in ((4, 14), (9, 12), (12, 19), (17, 14), (4, 20)):
            line((x, y), (x + 4, y - 8))
    elif mode == 19:
        line((3, 8), (21, 8), (17, 4))
        line((21, 16), (3, 16), (7, 20))


def mode_icon(mode):
    color = (
        "#ff979e"
        if not mode
        else ("#83ddc5", "#bdaaff", "#8ecaff", "#efb98d")[(mode - 1) // 5]
    )
    icon = QIcon()
    for state, tint in ((QIcon.Off, color), (QIcon.On, "#ffda63")):
        image = QPixmap(48, 48)
        image.fill(Qt.transparent)
        p = QPainter(image)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(2, 2)
        p.setPen(QPen(QColor(tint), 2.1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        _mark(p, mode)
        p.end()
        image.setDevicePixelRatio(2)
        icon.addPixmap(image, QIcon.Normal, state)
    return icon
