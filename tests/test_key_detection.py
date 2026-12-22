"""Synthetic input only: no system-wide key events or hardware access."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fire100_inspector.keymap import resolve_index

try:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication, QPushButton, QWidget

    from fire100_inspector.key_detection import KeyDetection
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None


class NativeScanTests(unittest.TestCase):
    def test_navigation_is_not_the_numlock_off_keypad(self):
        for scan, vk, nav, pad in [
            (0x47, 0x24, 117, 50),
            (0x48, 0x26, 101, 51),
            (0x49, 0x21, 118, 52),
            (0x4B, 0x25, 99, 68),
            (0x4D, 0x27, 102, 70),
            (0x4F, 0x23, 120, 86),
            (0x50, 0x28, 100, 87),
            (0x51, 0x22, 121, 88),
            (0x53, 0x2E, 119, 105),
        ]:
            with self.subTest(scan=scan):
                self.assertEqual(resolve_index(0xE000 | scan, vk), nav)
                self.assertEqual(resolve_index(0x100 | scan, vk), nav)
                self.assertEqual(resolve_index(scan, vk), pad)

    def test_extended_keys_are_not_their_non_extended_counterparts(self):
        self.assertEqual(resolve_index(0xE01C, 0x0D), 106)
        self.assertEqual(resolve_index(0x1C, 0x0D), 85)
        self.assertEqual(resolve_index(0xE01D, 0x11), 98)
        self.assertEqual(resolve_index(0x1D, 0x11), 91)
        self.assertEqual(resolve_index(0xE035, 0x6F), 33)
        self.assertEqual(resolve_index(0x35, 0xBF), 83)
        self.assertEqual(resolve_index(0xE037, 0x2C), 112)
        self.assertEqual(resolve_index(0x37, 0x6A), 34)
        self.assertEqual(resolve_index(0xE05B, 0x5B), 92)
        self.assertEqual(resolve_index(0x42, 0x77), 9)
        self.assertEqual(resolve_index(0, 0x77), 9)
        self.assertIsNone(resolve_index(0, 0))
        self.assertIsNone(resolve_index(0xE045, 0x13))


@unittest.skipUnless(QApplication, "Requires optional desktop dependencies")
class FocusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def test_input_stays_in_foreground_tester_and_printscreen_can_arrive_on_release(
        self,
    ):
        window = QWidget()
        board = QWidget(window)
        board.testing = True
        board.setFocusPolicy(Qt.StrongFocus)
        other = QPushButton(window)
        seen = []
        self.detector = KeyDetection(window, board, seen.append)

        def send(key, scan, vk, kind=QEvent.KeyPress):
            event = QKeyEvent(kind, key, Qt.NoModifier, scan, vk, 0)
            QApplication.sendEvent(self.app.focusWidget(), event)

        window.show()
        self.addCleanup(window.close)
        board.setFocus()
        self.app.processEvents()
        send(Qt.Key_Tab, 0x0F, 0x09)
        self.assertTrue(board.hasFocus())
        send(Qt.Key_Up, 0xE048, 0x26)
        send(Qt.Key_Print, 0, 0x2C, QEvent.KeyRelease)
        send(Qt.Key_Print, 0xE037, 0x2C)
        send(Qt.Key_Print, 0xE037, 0x2C, QEvent.KeyRelease)
        other.setFocus()
        send(Qt.Key_F8, 0x42, 0x77)
        self.assertEqual(seen, [37, 101, 112, 112, 9])
        board.testing = False
        send(Qt.Key_Down, 0xE050, 0x28)
        board.testing = True
        popup = QPushButton()
        popup.show()
        self.addCleanup(popup.close)
        popup.setFocus()
        self.app.processEvents()
        self.assertTrue(popup.hasFocus())
        send(Qt.Key_Left, 0xE04B, 0x25)
        self.assertEqual(seen, [37, 101, 112, 112, 9])
