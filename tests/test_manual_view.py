"""Exercise only the offline guide and the bundled PDF export."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector.keymap import KEYS
from fire100_inspector.lighting_options import COLORS, MODES, supports_color
from fire100_inspector.manual_data import CARD_NAMES, CARD_ORDER, FN_HINTS, MENU

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from fire100_inspector import manual_view
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None


class ManualDataTests(unittest.TestCase):
    def test_complete_card(self):
        self.assertEqual(len(FN_HINTS), 18)
        self.assertTrue(set(FN_HINTS) <= {key.index for key in KEYS})
        self.assertEqual(len(MENU), 5)
        self.assertEqual(CARD_ORDER[0], 11)
        self.assertEqual(CARD_ORDER[-1], 0)
        self.assertCountEqual(CARD_ORDER, MODES)
        self.assertEqual(CARD_NAMES[5], "漫天飞雪")
        self.assertEqual(MODES[5], "漫天飞舞")


@unittest.skipUnless(QApplication, "Requires PySide6")
class ManualViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.page = manual_view.ManualPage()
        self.addCleanup(self.page.close)
        self.page.setAttribute(Qt.WA_DontShowOnScreen)
        self.page.resize(732, 524)
        self.page.show()
        self.app.processEvents()

    def test_virtual_guide_and_shortcuts(self):
        page = self.page
        self.assertEqual(page.board.highlights, {0, 96, *FN_HINTS})
        for index in (0, 96, 86, *FN_HINTS):
            pos = page.board.key_rect(index).center().toPoint()
            QTest.mouseClick(page.board, Qt.LeftButton, pos=pos)
            self.assertEqual(page.board.selected, index)
            if index in FN_HINTS:
                self.assertIn(FN_HINTS[index], page.action.text())
            elif index == 0:
                self.assertIn("LCD", page.chord.text())
            elif index == 86:
                self.assertIn("小键盘", page.chord.text())
                self.assertNotIn("蓝牙", page.action.text())
            else:
                self.assertEqual(page.chord.text(), "Fn")
        for index in FN_HINTS:
            page.group.button(1).click()
            page.shortcuts.button(index).click()
            self.assertEqual(page.sections.currentIndex(), 0)
            self.assertEqual(page.board.selected, index)

    def test_preview_and_hidden_timer(self):
        page = self.page
        self.assertFalse(page.preview.motion.isActive())
        page.group.button(2).click()
        self.assertTrue(page.preview.motion.isActive())
        for i, color in enumerate(COLORS.values()):
            page.palette.button(i).click()
            self.assertEqual(page.preview.color, color)
        for mode in CARD_ORDER:
            page.modes.button(mode).click()
            self.assertEqual(page.preview.mode, mode)
            self.assertIn(CARD_NAMES[mode], page.mode_note.text())
            self.assertEqual(page.palette.button(1).isEnabled(), supports_color(mode))
            if not supports_color(mode):
                self.assertIsNone(page.preview.color)
        page.modes.button(11).click()
        page.group.button(0).click()
        self.assertFalse(page.preview.motion.isActive())

    def test_zoom_and_small_window(self):
        page = self.page
        initial = page.action.font().pixelSize()
        for _ in range(10):
            page.larger.click()
        self.assertGreater(page.action.font().pixelSize(), initial)
        self.assertFalse(page.larger.isEnabled())
        for zoom in (180, 100):
            if zoom == 100:
                page.amount.click()
            for index in range(3):
                page.group.button(index).click()
                self.app.processEvents()
                self.assertLessEqual(page.minimumSizeHint().width(), 732)
                self.assertEqual(
                    page.sections.currentWidget().horizontalScrollBar().maximum(), 0
                )
        self.assertEqual(page.action.font().pixelSize(), initial)

    def test_export_copy(self):
        pdf = manual_view.GUIDE_PDF.read_bytes()
        self.assertTrue(pdf.startswith(b"%PDF-"))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "说明卡"
            with patch.object(
                manual_view.QFileDialog,
                "getSaveFileName",
                return_value=(str(output), ""),
            ):
                self.page._export()
            self.assertEqual(output.with_suffix(".pdf").read_bytes(), pdf)


if __name__ == "__main__":
    unittest.main()
