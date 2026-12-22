"""Clock colors are local and communicated as immutable preview snapshots."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog

    from fire100_inspector.clock_colors import ClockColorsDialog
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None


@unittest.skipUnless(QApplication, "Requires optional desktop dependencies")
class ClockColorsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.initial = ("#070c10", "#a2f9f5", "#f0faff")
        self.dialog = ClockColorsDialog(self.initial)
        self.addCleanup(self.dialog.close)
        self.dialog.setAttribute(Qt.WA_DontShowOnScreen)
        self.edits = []
        self.dialog.changed.connect(self.edits.append)
        self.dialog.show()
        self.app.processEvents()

    def edit(self, field, text):
        control = self.dialog.fields.fields[field]
        control.setText(text)
        control.setModified(True)

    def test_independent_regions_and_reset(self):
        d = self.dialog
        self.assertEqual(d.areas.checkedId(), 2)
        self.assertEqual(d.colors, self.initial)
        self.assertFalse(d.reset.isEnabled())
        for i in range(3):
            d.areas.button(i).click()
            self.assertEqual(len(self.edits), i)
            d.swatches[i].click()
            self.assertEqual(self.edits[-1][i], f"#{d.swatches[i].value:06x}")
            self.assertEqual(self.edits[-1][i + 1 :], self.initial[i + 1 :])
            self.assertEqual(d.colors, self.edits[-1])
        d.reset.click()
        self.assertEqual(self.edits[-1], self.initial)
        self.assertEqual(self.edits[0][1:], self.initial[1:])
        self.assertFalse(d.reset.isEnabled())

    def test_pending_text_applies_to_original_region_on_switch_and_accept(self):
        d = self.dialog
        self.edit(0, "1234AB")
        d.areas.button(1).click()
        self.assertEqual(d.colors, (*self.initial[:2], "#1234ab"))
        self.edit(3, "120")
        d.use.click()
        self.assertEqual(d.result(), QDialog.Accepted)
        self.assertEqual(self.edits[-1], ("#070c10", "#a2f978", "#1234ab"))
        self.assertEqual(len(self.edits), 2)

    def test_invalid_input_blocks_accept_and_escape_rejects(self):
        d = self.dialog
        self.edit(1, "256")
        QTest.mouseClick(d.use, Qt.LeftButton)
        self.assertIn("RGB", d.status.text())
        self.assertTrue(d.isVisible())
        self.assertFalse(self.edits)
        d.swatches[0].click()
        QTest.keyClick(d, Qt.Key_Escape)
        self.assertEqual(d.result(), QDialog.Rejected)
        self.assertEqual(len(self.edits), 1)

    def test_picker_keyboard_edit_and_low_contrast_notice(self):
        d = self.dialog
        self.edit(0, self.initial[0])
        d.fields.commit_pending()
        self.assertIn("时间与背景", d.status.text())
        QTest.mouseClick(d.sv, Qt.LeftButton)
        self.assertNotEqual(d.colors[2], self.initial[0])
        before = d.colors[2]
        QTest.keyClick(d.hue, Qt.Key_Up)
        self.assertNotEqual(before, d.colors[2])
        self.assertEqual(d.colors[:2], self.initial[:2])
        self.assertEqual(d.colors, self.edits[-1])
        self.assertEqual(d.fields.fields[0].text(), d.colors[2].upper())

    def test_invalid_constructor_args(self):
        for invalid in (
            None,
            self.initial[:2],
            (123, "#a2f9f5", "#f0faff"),
            ("#fff",) * 3,
        ):
            with self.assertRaises(ValueError):
                ClockColorsDialog(invalid)
