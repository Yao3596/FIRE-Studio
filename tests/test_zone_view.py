"""Local-only zone selection, history, color fields and output order."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector.keymap import KEYS

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog

    from fire100_inspector.zone_view import ZoneDialog
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None


@unittest.skipUnless(QApplication, "Requires optional desktop dependencies")
class ZoneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.initial = {key.index: key.index * 1000 for key in reversed(KEYS)}
        self.dialog = ZoneDialog(self.initial)
        self.addCleanup(self.dialog.close)
        self.dialog.setAttribute(Qt.WA_DontShowOnScreen)
        self.dialog.show()
        self.app.processEvents()
        self.board = self.dialog.board

    def center(self, index):
        return self.board.key_rect(index).center().toPoint()

    def test_toggle_and_drag_in_both_directions(self):
        for width, height in ((712, 490), (880, 575), (1420, 800)):
            self.dialog.resize(width, height)
            self.app.processEvents()
            QTest.mouseClick(self.board, Qt.LeftButton, pos=self.center(96))
            self.assertEqual(self.board.highlights, {96})
            QTest.mouseClick(
                self.board, Qt.LeftButton, Qt.ControlModifier, self.center(56)
            )
            self.assertEqual(self.board.highlights, {56, 96})
            QTest.mouseClick(
                self.board, Qt.LeftButton, Qt.ControlModifier, self.center(96)
            )
            self.assertEqual(self.board.highlights, {56})
            QTest.mousePress(self.board, Qt.LeftButton, pos=self.center(58))
            QTest.mouseMove(self.board, self.center(56))
            QTest.mouseRelease(self.board, Qt.LeftButton, pos=self.center(56))
            self.assertEqual(self.board.highlights, {56, 57, 58})
            QTest.mousePress(
                self.board, Qt.LeftButton, Qt.ControlModifier, self.center(56)
            )
            QTest.mouseRelease(
                self.board, Qt.LeftButton, Qt.ControlModifier, self.center(57)
            )
            self.assertEqual(self.board.highlights, {58})

    def test_groups_clear_and_accessible_navigation(self):
        for name, count in (
            ("WASD", 4),
            ("方向键", 4),
            ("小键盘", 17),
            ("字母区", 26),
            ("F1–F12", 12),
            ("全选", 100),
        ):
            self.dialog.groups[name].click()
            self.assertEqual(len(self.board.highlights), count)
            self.assertTrue(self.dialog.groups[name].isChecked())
        QTest.mouseClick(self.board, Qt.LeftButton, pos=self.center(0))
        self.assertFalse(self.board.highlights)
        self.assertFalse(self.dialog.sv.isEnabled())
        self.assertFalse(self.dialog.fields.isEnabled())
        QTest.keyClick(self.board, Qt.Key_Space)
        self.assertEqual(self.board.highlights, {56})
        QTest.keyClick(self.board, Qt.Key_Right)
        QTest.keyClick(self.board, Qt.Key_Space, Qt.ControlModifier)
        self.assertEqual(self.board.highlights, {56, 57})

    def test_accept_commits_pending_and_preserves_key_order(self):
        field = self.dialog.fields.fields[0]
        field.setText("#0123FE")
        field.setModified(True)
        self.dialog.use.click()
        self.assertEqual(self.dialog.result(), QDialog.Accepted)
        self.assertEqual(
            self.dialog.colors,
            tuple(
                0x0123FE if k.index in {39, 56, 57, 58} else k.index * 1000
                for k in KEYS
            ),
        )
        self.assertEqual(self.initial[39], 39000)

    def test_invalid_hex_and_cancel_keep_original(self):
        self.dialog.groups["全选"].click()
        self.dialog.swatches[-1].click()
        self.assertEqual(set(self.board.colors.values()), {0})
        field = self.dialog.fields.fields[0]
        field.setText("GGGGGG")
        field.setModified(True)
        self.dialog.use.click()
        self.assertTrue(self.dialog.isVisible())
        self.assertIn("HEX", self.dialog.status.text())
        self.dialog.cancel.click()
        self.assertEqual(self.dialog.result(), QDialog.Rejected)
        self.assertEqual(self.dialog.colors, tuple(k.index * 1000 for k in KEYS))

    def test_drag_undo_redo_and_branch(self):
        self.dialog.sv.moved.emit(0.25, 0.25)
        self.dialog.sv.moved.emit(0.75, 0.75)
        self.dialog.sv.released.emit()
        changed = self.board.colors.copy()
        self.assertNotEqual(changed, self.initial)
        self.dialog.undo.click()
        self.assertEqual(self.board.colors, self.initial)
        self.assertFalse(self.dialog.undo.isEnabled())
        self.dialog.redo.click()
        self.assertEqual(self.board.colors, changed)
        self.dialog.undo.click()
        self.dialog.groups["小键盘"].click()
        self.dialog.swatches[0].click()
        self.assertFalse(self.dialog.redo.isEnabled())
        self.assertEqual(self.board.colors[32], 0xFF0000)
        self.assertEqual(self.board.colors[56], self.initial[56])

    def test_malformed_inputs(self):
        for invalid in (
            {},
            {**self.initial, 1: -1},
            {**self.initial, 2: 1 << 24},
            {**self.initial, 3: True},
            {**self.initial, 0: 0},
        ):
            with self.assertRaises(ValueError):
                ZoneDialog(invalid)
