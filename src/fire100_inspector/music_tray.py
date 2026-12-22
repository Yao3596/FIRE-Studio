"""An explicit, stoppable background session. The audio source stays in Studio."""

from collections import deque
from time import monotonic

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


class FrameRate:
    """Recent acknowledgements, including decay when the audio goes quiet."""

    def __init__(self):
        self.times = deque(maxlen=64)

    def add(self):
        self.times.append(monotonic())

    def recent(self):
        cutoff = monotonic() - 1.0
        while self.times and self.times[0] <= cutoff:
            self.times.popleft()
        return len(self.times)


class MusicTray(QObject):
    restoreRequested = Signal()
    stopRequested = Signal()
    exitRequested = Signal()

    def __init__(self, parent, prefs):
        super().__init__(parent)
        self.tray = QSystemTrayIcon(parent.windowIcon(), self)
        self.menu = QMenu(parent)
        self.menu.setStyleSheet("""
            QMenu {background: #202126; color: #f3f4f6; border: 1px solid #36383e; padding: 5px;}
            QMenu::item {padding: 8px 22px 8px 28px; border-radius: 4px;}
            QMenu::item:selected {background:#3b3526; color:#ffda63;}
            QMenu::item:disabled {color:#afb1bc;}
            QMenu::separator {height:1px; background:#393b42; margin:5px;}
        """)
        self.status = self.menu.addAction("FIRE Studio")
        self.status.setEnabled(False)
        self.menu.addSeparator()
        self.open = self.menu.addAction("打开 FIRE Studio")
        self.stop = self.menu.addAction("停止律动")
        self.on_close = self.menu.addAction("律动时关闭窗口收至托盘")
        self.on_close.setCheckable(True)
        self.on_close.setChecked(prefs.value("music/closeToTray", False, type=bool))
        self.on_close.toggled.connect(
            lambda on: prefs.setValue("music/closeToTray", on)
        )
        self.menu.addSeparator()
        self.exit = self.menu.addAction("退出 FIRE Studio")
        self.open.triggered.connect(lambda: self.restoreRequested.emit())
        self.stop.triggered.connect(lambda: self.stopRequested.emit())
        self.exit.triggered.connect(lambda: self.exitRequested.emit())
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._activated)
        self.tray.messageClicked.connect(self.restoreRequested.emit)
        self.background = False
        self.warning = False
        self.update("已停止", False)

    def _activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.restoreRequested.emit()

    def update(self, text, can_stop):
        if self.warning:
            text = "需要检查  ·  点击打开"
        if text != self.status.text():
            self.status.setText(text)
            self.tray.setToolTip("FIRE Studio  ·  " + text)
        self.stop.setEnabled(can_stop)

    def available(self):
        return QSystemTrayIcon.isSystemTrayAvailable()

    def enter(self):
        if not self.available():
            return False
        self.tray.show()
        self.background = self.tray.isVisible()
        return self.background

    def leave(self):
        self.background = False
        self.warning = False
        self.tray.hide()

    def warn(self, message):
        if self.background:
            self.warning = True
            self.update("需要检查  ·  点击打开", self.stop.isEnabled())
            self.tray.showMessage("FIRE Studio", message, QSystemTrayIcon.Warning, 6000)
