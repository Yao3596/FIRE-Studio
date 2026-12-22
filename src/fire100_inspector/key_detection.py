"""Local key feedback for FIRE Studio's focused widgets."""

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from . import keyboard_source as source
from .keymap import resolve_index


class _SourceButton(QPushButton):
    """Use one native child window for the opt-in foreground messages."""

    def __init__(self, detector):
        super().__init__(detector.window)
        self.detector = detector
        self.setAttribute(Qt.WA_DontCreateNativeAncestors)
        self.setObjectName("choice")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)

    def nativeEvent(self, kind, message):
        if kind == b"windows_generic_MSG" and hasattr(self, "detector"):
            self.detector._message(message)
        # Let the platform perform the required foreground WM_INPUT cleanup.
        return super().nativeEvent(kind, message)


class KeyDetection(QObject):
    """Observe just the current widget of this window, never a system hook."""

    sourceChanged = Signal()

    def __init__(
        self, window: QWidget, board: QWidget, callback: Callable[[int], None]
    ):
        super().__init__(window)
        self.window = window
        self.board = board
        self.callback = callback
        self.print_pressed = False
        self.source_button = _SourceButton(self)
        self.source_button.toggled.connect(self._select)
        self._active = False
        self._registered = False
        self._candidate = None
        self._selected = None
        self._interfaces = set()
        self._down = set()
        self._refresh()
        self.window.installEventFilter(self)
        app = QApplication.instance()
        app.focusChanged.connect(self._focus_changed)
        self._focus_changed(None, app.focusWidget())

    def set_active(self, active: bool):
        self._active = active
        self._refresh()

    def set_connection(self, state: dict):
        self._candidate = source.candidate(state)
        self._refresh()

    def _select(self, enabled):
        self._selected = self._candidate if enabled else None
        self._interfaces.clear()
        self.print_pressed = False
        self._refresh()
        self.sourceChanged.emit()

    def _focused(self):
        focus = QApplication.focusWidget()
        return (
            self._active
            and self.board.testing
            and self.board.isVisible()
            and QApplication.activeWindow() is self.window
            and focus is not None
            and focus.window() is self.window
            and not self.window.isMinimized()
        )

    def _pause(self):
        self._down.clear()
        if self._registered:
            self._registered = False
            source.register(None)

    def _refresh(self):
        button = self.source_button
        if not button.isChecked():
            self._pause()
            button.setEnabled(bool(self._candidate))
            label = self._candidate[0] if self._candidate else "本设备"
            button.setText(f"仅测 {label}")
            button.setToolTip(
                "当前检测所有键盘。点击后只认所选来源，切换会清空检测记录。"
                if self._candidate
                else "未确认唯一设备，当前检测所有键盘。"
            )
            return
        label = self._selected[0] if self._selected else "本设备"
        if (
            not self._selected
            or self._selected != self._candidate
            or not self._focused()
        ):
            self._pause()
        else:
            try:
                allowed = source.keyboards(self._selected)
                if not allowed or self._interfaces and allowed != self._interfaces:
                    self._pause()
                elif not self._registered:
                    self._interfaces = allowed
                    self._registered = source.register(int(button.winId()))
            except (AttributeError, OSError, RuntimeError):
                self._pause()
        if self._registered:
            button.setText(f"仅测 {label}  ·  开")
            button.setToolTip("仅统计当前设备。再次点击可清空记录并恢复检测所有键盘。")
        else:
            button.setText(f"{label}  ·  已暂停")
            button.setToolTip(
                "窗口失焦或无法核对原设备，已暂停。回到本页或刷新后重新选择。"
            )

    def _message(self, message):
        if not getattr(self, "_registered", False) or not self._focused():
            return
        try:
            matched = source.key_from_message(message, self._interfaces)
        except (AttributeError, OSError, RuntimeError):
            self._pause()
            self.source_button.setText("来源不可用  ·  已暂停")
            return
        if matched is None:
            return
        index, released = matched
        if released:
            if index == 112 and index not in self._down:
                self.callback(index)
            self._down.discard(index)
        elif index not in self._down:
            self._down.add(index)
            self.callback(index)

    def _focus_changed(self, previous, current):
        self.print_pressed = False
        if (
            previous is not None
            and previous is not self.window
            and previous.window() is self.window
        ):
            previous.removeEventFilter(self)
        if current is not None and current.window() is self.window:
            current.installEventFilter(self)
        if self.source_button.isChecked():
            self._refresh()

    def eventFilter(self, watched, event):
        kind = event.type()
        # Native child removal can deliver events while Python clears Qt objects.
        if watched is getattr(self, "window", None):
            if kind in (QEvent.WindowDeactivate, QEvent.Hide, QEvent.Close):
                self._pause()
            elif kind in (QEvent.WindowActivate, QEvent.WindowStateChange):
                self._refresh()
        if kind not in (QEvent.KeyPress, QEvent.KeyRelease):
            return False
        if (
            QApplication.activeWindow() is not self.window
            or not self.board.testing
            or watched is not QApplication.focusWidget()
        ):
            return False
        if self.source_button.isChecked():
            # No generic Qt event may count while the selected source is paused.
            return (
                watched is self.board
                and kind == QEvent.KeyPress
                and event.key() == Qt.Key_Tab
                and event.modifiers() == Qt.NoModifier
            )
        idx = resolve_index(event.nativeScanCode(), event.nativeVirtualKey())
        if idx is None:
            return False
        if kind == QEvent.KeyRelease:
            # Windows may deliver Print Screen only on release.
            if idx == 112:
                if not self.print_pressed and not event.isAutoRepeat():
                    self.callback(idx)
                self.print_pressed = False
            return False
        if not event.isAutoRepeat():
            if idx == 112:
                self.print_pressed = True
            self.callback(idx)
        # Plain Tab on the board should not focus a button mid-test. Shift+Tab
        # remains available for keyboard navigation, as do system shortcuts.
        return (
            watched is self.board and idx == 37 and event.modifiers() == Qt.NoModifier
        )
