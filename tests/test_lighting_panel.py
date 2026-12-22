"""Offline lighting control interactions. No Studio settings or HID access."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

try:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

    from fire100_inspector.lighting_panel import LightingPanel
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None


PALETTE = (0xEB71DA, 0x0E89FF, 0x51FFBD)


@unittest.skipUnless(QApplication, "Requires PySide6")
class LightingPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = panel = LightingPanel()
        self.frame = QWidget()
        self.frame.setAttribute(Qt.WA_DontShowOnScreen)
        layout = QVBoxLayout(self.frame)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(panel)
        self.frame.resize(1062, 248)
        self.frame.show()
        self.app.processEvents()
        self.addCleanup(self.frame.close)
        self.events = []
        for signal in (
            "edited",
            "colorEditing",
            "colorFinished",
            "previewed",
            "paletteRequested",
        ):
            getattr(panel, signal).connect(
                lambda name=signal: self.events.append((name, panel.palette_colors))
            )

    def test_programmatic_palette_and_request_do_not_edit(self):
        p = self.panel
        p.select(1, 5, None, 3)
        p.set_palette(PALETTE)
        self.assertEqual(p.palette_colors, PALETTE)
        self.assertTrue(p.palette_button.isChecked())
        self.assertIn("自定义", p.color_label.text())
        self.assertFalse(any(b.isChecked() for b in p.swatches))
        p.palette_button.click()
        self.assertEqual(self.events, [("paletteRequested", PALETTE)])
        self.assertTrue(p.palette_button.isChecked())
        p.set_palette(())
        self.assertTrue(p.swatches[0].isChecked())
        self.assertFalse(p.palette_button.isChecked())
        self.assertEqual(p.raw(), (1, 5, None, 3))
        self.assertEqual(p.color_label.text(), "多彩")

    def test_exit_palette_before_user_color_or_mode_change(self):
        p = self.panel

        def enter_hex():
            field = p.fields.fields[0]
            field.setText("#112233")
            field.setModified(True)
            field.editingFinished.emit()

        for change in (
            p.modes.button(1).click,
            p.modes.button(12).click,
            p.swatches[0].click,
            p.swatches[2].click,
            lambda: p.custom.moved.emit(0.2, 0.4),
            lambda: p.hue.moved.emit(0.4, 0.2),
            enter_hex,
        ):
            p.select(1, 5, None, 3)
            p.set_palette(PALETTE)
            self.events.clear()
            change()
            self.assertTrue(self.events)
            self.assertTrue(all(not colors for _, colors in self.events))
            self.assertFalse(p.palette_colors)
            self.assertFalse(p.palette_button.isChecked())

    def test_slider_previews_preserve_palette_and_commit_once_on_release(self):
        p = self.panel
        p.set_palette(PALETTE)
        p.level.button(3).click()
        self.assertEqual(p.level_slider.value(), 3)
        self.assertEqual(self.events, [("edited", PALETTE)])
        self.events.clear()
        slider = p.level_slider
        QTest.mousePress(slider, Qt.LeftButton, pos=QPoint(1, 10))
        self.assertEqual(p.raw()[1], 1)
        QTest.mouseMove(slider, QPoint(slider.width() - 1, 10))
        self.assertEqual(p.raw()[1], 5)
        self.assertEqual(p.percent.text(), "100%")
        self.assertEqual(self.events[0], ("colorEditing", PALETTE))
        self.assertTrue(all(ev == "previewed" for ev, _ in self.events[1:]))
        QTest.mouseRelease(slider, Qt.LeftButton, pos=QPoint(slider.width() - 1, 10))
        self.assertEqual(self.events[-1], ("colorFinished", PALETTE))
        self.assertTrue(all(colors == PALETTE for _, colors in self.events))
        self.assertEqual(p.palette_colors, PALETTE)
        self.assertFalse(p.swatches[0].isChecked())

    def test_rail_click_keyboard_disabled_and_programmatic_sync(self):
        p = self.panel
        p.select(2, 2, 0x112233, 5)
        self.assertFalse(self.events)
        QTest.mouseClick(p.speed_slider, Qt.LeftButton, pos=QPoint(2, 10))
        self.assertEqual(p.speed.checkedId(), 1)
        self.assertEqual(p.rate.text(), "1 档")
        QTest.keyClick(p.speed_slider, Qt.Key_Right)
        self.assertEqual(p.speed.checkedId(), 2)
        p.select(1, 5, None, 3)
        self.assertFalse(p.speed_slider.isEnabled())
        p.select(0, 5, None, 3)
        self.assertFalse(p.level_slider.isEnabled())
        self.assertFalse(p.custom.isEnabled())
        self.assertTrue(p.palette_button.isEnabled())

    def test_pending_hex_valid_and_invalid_on_drag(self):
        p = self.panel
        field = p.fields.fields[0]
        field.setText("#121314")
        field.setModified(True)
        QTest.mouseClick(p.level_slider, Qt.LeftButton, pos=QPoint(2, 10))
        self.assertEqual(p.raw(), (1, 1, 0x121314, 3))
        self.assertEqual([n for n, _ in self.events].count("colorFinished"), 1)
        field.setText("#fa")
        field.setModified(True)
        self.events.clear()
        QTest.mouseClick(
            p.level_slider, Qt.LeftButton, pos=QPoint(p.level_slider.width() - 1, 10)
        )
        self.assertEqual(p.raw(), (1, 1, 0x121314, 3))
        self.assertEqual(p.level_slider.value(), 1)
        self.assertFalse(any(n in ("edited", "colorFinished") for n, _ in self.events))

    def test_panel_fits_large_and_compact_windows(self):
        p = self.panel
        p.set_palette(PALETTE)
        self.assertEqual(len(p.modes.buttons()), 20)
        self.assertTrue(all(not b.icon().isNull() for b in p.modes.buttons()))
        for width, height in ((1062, 248), (2440, 418), (732, 228)):
            self.frame.resize(width, height)
            self.app.processEvents()
            self.assertEqual((p.width(), p.height()), (width, height))
            for w in [
                p.level_slider,
                p.speed_slider,
                p.custom,
                p.hue,
                p.palette_button,
                *p.modes.buttons(),
                *p.swatches,
                *p.fields.fields,
            ]:
                corner = w.mapTo(p, w.rect().bottomRight())
                self.assertTrue(p.rect().contains(corner))
                self.assertGreater(w.height(), 15)
            self.assertFalse(p.grab().isNull())


if __name__ == "__main__":
    unittest.main()
