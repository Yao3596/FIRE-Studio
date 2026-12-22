"""Connection indicators shared by the LCD clock and the Studio toolbar."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen


def draw_connection_icon(
    painter: QPainter, rect: QRectF, index: int, color: QColor
) -> None:
    """Draw Windows, USB, wireless or Bluetooth in a centered 24-unit view box."""
    side = min(rect.width(), rect.height())
    if side <= 0 or index not in range(4):
        return
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.translate(QRectF(rect).center())
    painter.scale(side / 24, side / 24)
    painter.translate(-12, -12)
    painter.setPen(QPen(color, 2.1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(Qt.NoBrush)
    if index == 0:
        for x in (2.5, 13):
            for y in (2.5, 13):
                painter.fillRect(QRectF(x, y, 8.5, 8.5), color)
    elif index == 1:
        path = QPainterPath(QPointF(12, 5))
        path.lineTo(12, 19)
        path.moveTo(12, 16)
        path.lineTo(5, 12)
        path.lineTo(5, 9)
        path.moveTo(12, 13)
        path.lineTo(19, 9)
        path.lineTo(19, 7)
        painter.drawPath(path)
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        tip = QPainterPath(QPointF(12, 0.5))
        tip.lineTo(8.5, 6)
        tip.lineTo(15.5, 6)
        painter.drawPath(tip)
        painter.drawEllipse(QPointF(12, 20), 3, 3)
        painter.drawEllipse(QPointF(5, 8.5), 2.4, 2.4)
        painter.fillRect(QRectF(16.75, 3, 4.5, 4.5), color)
    elif index == 2:
        for radius in (5, 10, 15):
            painter.drawArc(
                QRectF(12 - radius, 20 - radius, 2 * radius, 2 * radius),
                48 * 16,
                84 * 16,
            )
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(12, 20), 1.7, 1.7)
    else:
        path = QPainterPath(QPointF(6, 6))
        path.lineTo(18, 17)
        path.lineTo(12, 22)
        path.lineTo(12, 2)
        path.lineTo(18, 7)
        path.lineTo(6, 18)
        painter.drawPath(path)
    painter.restore()
