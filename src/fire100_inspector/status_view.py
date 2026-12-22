"""Compact toolbar with the same connection marks as the LCD preview."""

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from .connection_icons import draw_connection_icon


def _mark(index, color):
    pixmap = QPixmap(44, 44)
    pixmap.fill(Qt.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        draw_connection_icon(painter, QRectF(0, 0, 44, 44), index, QColor(color))
    pixmap.setDevicePixelRatio(2)
    return pixmap


def bluetooth_label(status):
    """Keep paired-but-offline slots distinct from a live keyboard."""
    if not status.get("available", True):
        return "系统蓝牙状态不可用"
    connected = status.get("connected", [])
    paired = [n for n in status.get("paired", []) if n not in connected]
    labels = []
    for slots, name in (
        (connected, "已连接"),
        (paired, "已配对，未连接"),
        (status.get("unknown", []), "状态未知"),
    ):
        if slots:
            labels.append("、".join(f"BT{n}" for n in slots) + " " + name)
    if connected and status.get("battery") is not None:
        labels[0] += f" · {status['battery']}%"
    return "\n".join(labels) or "未发现蓝牙配对"


class ConnectionStrip(QWidget):
    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.receiver = QPushButton()
        self.receiver.setIconSize(QSize(22, 22))
        self.receiver.setFocusPolicy(Qt.TabFocus)
        self.receiver.setCursor(Qt.PointingHandCursor)
        self.marks = [QLabel(), QLabel(), self.receiver, QLabel()]
        for item in self.marks:
            item.setFixedSize(32, 32)
            if isinstance(item, QLabel):
                item.setAlignment(Qt.AlignCenter)
            row.addWidget(item)
        self.charge = QLabel()
        row.addWidget(self.charge)
        self.set_status(False, False, False, False, None)
        self.receiver.setEnabled(False)

    def set_status(
        self,
        usb,
        present,
        online,
        blocked,
        battery,
        bluetooth=None,
        *,
        usb_battery=None,
    ):
        bluetooth = bluetooth or {}
        bt = bool(bluetooth.get("connected"))
        active = online and not usb and not blocked
        colors = [
            "#80e7e4",
            "#b1c5ff" if usb and not blocked else None,
            "#aaeb82" if active else None,
            "#5bc5fe" if bt else None,
        ]
        tips = [
            "Windows",
            "USB 已连接 · 未读到电量，请查看键盘小屏" if usb else "USB 有线未连接",
            ("2.4G 键盘已回应" if active else "检测到接收器，尚未确认无线连接")
            if present
            else "未检测到 2.4G 接收器",
            bluetooth_label(bluetooth) + "\n可检测按键和预览，暂不支持写入。",
        ]
        if present and bt and not usb:
            tips[2] = "蓝牙已连接 · 切至 2.4G 档后刷新"
        elif present and not usb and not blocked:
            tips[2] += " · 点击重新查询连接和电量"
            if not active:
                colors[2] = "#ffbe75"
        if usb and usb_battery is not None:
            tips[1] = "USB 电量参考值，请核对键盘小屏"
        if blocked:
            tips[1] = tips[2] = "原厂驱动运行中，仅可预览"
        for index, item in enumerate(self.marks):
            color = colors[index] or "#727785"
            bg = color if colors[index] else "#808699"
            item.setStyleSheet(
                f"QWidget {{padding:0;border:1px solid #35{bg[1:]};"
                f"background: #10{bg[1:]};border-radius:7px;}}"
                "QPushButton:enabled:hover {background:#383b40;}"
                "QPushButton:focus {border:1px solid #ffda63;}"
            )
            pixmap = _mark(index, color)
            if item is self.receiver:
                icon = QIcon(pixmap)
                icon.addPixmap(pixmap, QIcon.Disabled)
                item.setIcon(icon)
            else:
                item.setPixmap(pixmap)
            item.setToolTip(tips[index])
            item.setAccessibleName(tips[index])
        charge = (
            battery if active else bluetooth.get("battery") if bt and not usb else None
        )
        if usb and not blocked:
            charge = usb_battery
        self.charge.setVisible(charge is not None)
        self.charge.setText(f" {charge}%" if charge is not None else "")
        self.charge.setStyleSheet(
            "font-weight:bold;color:" + ("#aaeb82" if active else "#5bc5fe")
        )
        self.charge.setToolTip(
            tips[1]
            if usb
            else "上次查询的无线电量"
            if active
            else "Windows 提供的蓝牙电量"
        )


class MusicStrip(QFrame):
    """A visible return/stop control while audio runs on a different page."""

    def __init__(self):
        super().__init__(objectName="musicStrip")
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 1, 3, 1)
        row.setSpacing(1)
        self.open = QPushButton()
        self.open.setAccessibleName("返回音乐律动")
        self.open.setToolTip("返回音乐律动，实时调整效果和配色")
        self.stop = QPushButton("停止")
        self.stop.setAccessibleName("停止音乐律动")
        self.stop.setToolTip("停止播放和键盘同步")
        self.stop.setFixedWidth(49)
        for b in (self.open, self.stop):
            b.setFixedHeight(28)
            b.setFocusPolicy(Qt.TabFocus)
            b.setCursor(Qt.PointingHandCursor)
            row.addWidget(b)
        self.setStyleSheet("""
            QFrame#musicStrip {background:#2c281f;border:1px solid #5a4c29;border-radius:8px;}
            QPushButton {background:transparent; padding:0 10px; color:#ffda63; font-size:13px; border-radius:5px;}
            QPushButton:hover {background:#49402a;}
            QPushButton:focus {border:1px solid #ffda63;}
        """)
        self.hide()
