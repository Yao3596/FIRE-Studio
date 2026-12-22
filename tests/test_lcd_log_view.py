"""Exercise the LCD log dialog using synthetic text only."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton

    from fire100_inspector.lcd_log_view import LcdLogDialog
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None


@unittest.skipUnless(QApplication, "Requires PySide6")
class LcdLogDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.log = Mock(spec_set=["enabled", "failed", "clear", "read_text"])
        self.log.enabled = False
        self.log.failed = False
        self.log.read_text.return_value = ""
        self.dialog = LcdLogDialog(self.log)
        self.addCleanup(self.dialog.close)
        self.dialog.setAttribute(Qt.WA_DontShowOnScreen)
        self.dialog.show()
        self.app.processEvents()

    def test_open_refresh_and_close_do_not_toggle_recording(self):
        d = self.dialog
        self.assertTrue(d.viewer.isReadOnly())
        self.assertFalse(d.clear_button.isEnabled() or d.copy_button.isEnabled())
        d.refresh_button.click()
        self.assertFalse(self.log.enabled)
        d.toggle.click()
        self.assertTrue(self.log.enabled and d.toggle.isChecked())
        d.refresh_button.click()
        d.close_button.click()
        self.assertTrue(self.log.enabled)
        d = LcdLogDialog(self.log)
        self.addCleanup(d.close)
        self.assertTrue(d.toggle.isChecked())
        d.toggle.click()
        self.assertFalse(self.log.enabled)
        self.log.clear.assert_not_called()

    def test_copy_refreshes_plain_text_and_preserves_clipboard_if_empty(self):
        d = self.dialog
        with patch.object(QApplication, "clipboard") as clipboard:
            self.log.read_text.return_value = "<b>第一条</b>"
            d.refresh_button.click()
            self.assertEqual(d.viewer.toPlainText(), "<b>第一条</b>")
            clipboard.assert_not_called()
            latest = "2026-12-16 00:10:00 校时\n  收到回应\n\n<b>第一条</b>"
            self.log.read_text.return_value = latest
            d.copy_button.click()
            self.assertEqual(d.viewer.toPlainText(), latest)
            self.log.read_text.return_value = ""
            d.copy_button.click()
            self.assertFalse(d.copy_button.isEnabled())
            clipboard.return_value.setText.assert_called_once_with(latest)

    def test_confirm_clear_and_preserve_failure_state(self):
        d = self.dialog
        self.log.read_text.return_value = "USB 校时"
        self.log.failed = True
        d.toggle.click()
        self.assertTrue(d.warning.isVisible())
        with patch.object(
            QMessageBox,
            "question",
            side_effect=[QMessageBox.No, QMessageBox.Yes, QMessageBox.Yes],
        ) as question:
            d.clear_button.click()
            self.assertEqual(question.call_args.args[-1], QMessageBox.No)
            self.log.clear.assert_not_called()
            self.log.clear.return_value = False
            d.clear_button.click()
            self.assertIn("失败", d.status.text())
            self.assertTrue(d.clear_button.isEnabled())
            self.log.clear.return_value = True
            self.log.read_text.return_value = ""
            self.log.failed = False
            d.clear_button.click()
        self.assertFalse(d.warning.isVisible())
        self.assertFalse(d.copy_button.isEnabled() or d.clear_button.isEnabled())
        self.assertTrue(self.log.enabled)
        self.assertEqual(self.log.clear.call_count, 2)

    def test_compact_layout_and_accessible_controls(self):
        d = self.dialog
        self.log.read_text.return_value = ("USB 校时 " + "0" * 120 + "\n") * 50
        self.log.failed = True
        d.toggle.click()
        for width, height in [(510, 340), (750, 490)]:
            d.resize(width, height)
            self.app.processEvents()
            self.assertEqual(d.size().toTuple(), (width, height))
            self.assertTrue(d.viewer.accessibleName())
            self.assertGreaterEqual(d.viewer.height(), 80)
            self.assertEqual(d.viewer.horizontalScrollBar().maximum(), 0)
            self.assertEqual(d.viewer.verticalScrollBar().value(), 0)
            for button in d.findChildren(QPushButton):
                self.assertTrue(button.accessibleName())
                self.assertTrue(d.rect().contains(button.geometry()))
                self.assertGreaterEqual(button.width(), button.sizeHint().width())
            for label in d.findChildren(QLabel):
                if label.wordWrap():
                    self.assertGreaterEqual(
                        label.height(), label.heightForWidth(label.width())
                    )
