"""Pure palette tests and a hidden dialog using temporary settings only."""

import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fire100_inspector.keymap import KEYS
from fire100_inspector.palette import (
    DEFAULT_COLORS,
    PRESETS,
    gradient_colors,
    lighting_colors,
    palette_blocks,
    palette_frame,
    sample_color,
    validate_colors,
)

try:
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    from fire100_inspector.palette_view import LIBRARY_KEY, PaletteDialog
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None


class PaletteTests(unittest.TestCase):
    def test_per_key_profiles_follow_the_layout_without_gradient_resampling(self):
        colors = tuple((i * 0x10203) % 0x1000000 for i in range(len(KEYS)))
        by_key = lighting_colors(colors)
        expected = b"".join(
            bytes([key.index]) + colors[pos].to_bytes(3, "big")
            for pos, key in enumerate(KEYS)
        ) + bytes(112)
        self.assertEqual(palette_frame(colors), expected)
        self.assertEqual(
            b"".join(block[1:] for block in palette_blocks(colors)), expected
        )
        self.assertEqual(by_key[KEYS[-1].index], colors[-1])
        with self.assertRaises(ValueError):
            validate_colors(colors)
        for invalid in (
            colors[1:],
            colors + (0,),
            [False] * 100,
            [None] * 100,
            [0x1000000] * 100,
            "a" * 100,
        ):
            with self.assertRaises(ValueError):
                palette_blocks(invalid)

    def test_validation_rejects_invalid_numbers_and_non_sequences(self):
        for raw in [
            (),
            (1,),
            [True, 1],
            (-1, 0),
            [1, 0x1000000],
            [1] * 7,
            "FF0000",
            {0: 2, 1: 3},
            None,
        ]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                validate_colors(raw)
        self.assertEqual(validate_colors([0, 0xFFFFFF]), (0, 0xFFFFFF))

    def test_gradient_uses_actual_horizontal_key_positions(self):
        stops = (0x0000FF, 0x00FF00, 0xFF0000)
        self.assertEqual(sample_color(stops, 0.25), 0x008080)
        self.assertEqual(sample_color(stops, 0.5), stops[1])
        self.assertEqual(sample_color(stops, 0.75), 0x808000)
        leds = gradient_colors(stops)
        self.assertEqual(len(leds), 100)
        self.assertEqual(list(leds), [k.index for k in KEYS])
        self.assertEqual((leds[1], leds[120]), (stops[0], stops[-1]))
        self.assertEqual(leds[94], sample_color(stops, (276 - 36) / (761 - 36)))
        self.assertEqual(leds[120], leds[123])

    def test_all_preset_payloads_encode_blocks_and_padding(self):
        for colors in [*PRESETS.values(), (0, 0)]:
            with self.subTest(colors=colors):
                frame = palette_frame(colors)
                self.assertEqual(len(frame), 512)
                self.assertEqual(frame[400:], bytes(112))
                blocks = palette_blocks(colors)
                self.assertEqual(len(blocks), 8)
                self.assertTrue(all(b[0] == 0 and len(b) == 65 for b in blocks))
                self.assertEqual(b"".join(b[1:] for b in blocks), frame)
                self.assertEqual(
                    frame[:400],
                    b"".join(
                        bytes([key]) + rgb.to_bytes(3, "big")
                        for key, rgb in gradient_colors(colors).items()
                    ),
                )


@unittest.skipUnless(QApplication, "Requires PySide6")
class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.prefs = QSettings(
            str(Path(directory.name) / "colors.ini"), QSettings.IniFormat
        )
        self.prefs.setValue("profiles", "original")

    def dialog(self, colors=DEFAULT_COLORS):
        dlg = PaletteDialog(self.prefs, colors)
        dlg.setAttribute(Qt.WA_DontShowOnScreen)
        dlg.show()
        self.app.processEvents()
        self.addCleanup(dlg.close)
        return dlg

    def test_stops_bounds_reverse_reset_and_cancel(self):
        dlg = self.dialog((0, 0xFFFFFF))
        self.assertFalse(dlg.remove.isEnabled())
        dlg.add.click()
        self.assertEqual(dlg.colors, (0, 0x808080, 0xFFFFFF))
        self.assertEqual(dlg.index, 1)
        for _ in range(3):
            dlg.add.click()
        self.assertEqual(len(dlg.colors), 6)
        self.assertFalse(dlg.add.isEnabled())
        dlg.stops.buttons[5].click()
        self.assertEqual(dlg.index, 5)
        dlg.remove.click()
        self.assertEqual(dlg.index, 4)
        previous = dlg.colors
        dlg.reverse.click()
        self.assertEqual(dlg.colors, previous[::-1])
        self.assertEqual(dlg.index, 0)
        dlg.reset.click()
        self.assertEqual(dlg.colors, (0, 0xFFFFFF))
        dlg.listing.setCurrentRow(2)
        pending = dlg.fields.fields[0]
        pending.setFocus()
        self.app.processEvents()
        pending.setText("#123ABC")
        pending.setModified(True)
        dlg.cancel.click()
        self.assertEqual(dlg.result(), PaletteDialog.Rejected)
        self.assertEqual(dlg.colors, (0, 0xFFFFFF))
        self.assertFalse(self.prefs.contains(LIBRARY_KEY))

    def test_hsv_hex_and_accept_are_local(self):
        dlg = self.dialog()
        dlg.listing.setCurrentRow(2)
        self.assertEqual(dlg.colors, list(PRESETS.values())[2])
        dlg.stops.buttons[1].click()
        dlg.hue.moved.emit(0.0, 120 / 359)
        dlg.sv.moved.emit(1.0, 0.0)
        self.assertEqual(dlg.colors[1], 0x00FF00)
        field = dlg.fields.fields[0]
        field.setText("#oops")
        field.setModified(True)
        dlg.use.click()
        self.assertTrue(dlg.isVisible())
        self.assertEqual(dlg.colors[1], 0x00FF00)
        field.setText("#1234ab")
        field.setModified(True)
        dlg.use.click()
        self.assertEqual(dlg.result(), PaletteDialog.Accepted)
        self.assertEqual(dlg.colors[1], 0x1234AB)
        self.assertEqual(dlg.preview.leds, gradient_colors(dlg.colors))
        self.assertFalse(self.prefs.contains(LIBRARY_KEY))

    def test_save_recall_update_and_confirm_delete_without_changing_profiles(self):
        dlg = self.dialog()
        dlg.name.setText("春风")
        dlg.save.click()
        self.assertEqual(dlg.custom["春风"], DEFAULT_COLORS)
        dlg.reverse.click()
        dlg.save.click()
        updated = DEFAULT_COLORS[::-1]
        self.assertEqual(dlg.custom, {"春风": updated})
        dlg.cancel.click()
        other = self.dialog()
        other.name.setText("春风")
        other.save.click()
        self.assertIn("同名", other.status.text())
        other.tabs.button(1).click()
        other.listing.setCurrentRow(0)
        self.assertEqual(other.colors, updated)
        with patch.object(QMessageBox, "exec", lambda box: box.defaultButton().click()):
            other.delete.click()
        self.assertIn("春风", other.custom)
        with patch.object(
            QMessageBox,
            "exec",
            lambda box: next(
                b
                for b in box.buttons()
                if box.buttonRole(b) == QMessageBox.DestructiveRole
            ).click(),
        ):
            other.delete.click()
        self.assertEqual(json.loads(self.prefs.value(LIBRARY_KEY)), {})
        self.assertEqual(self.prefs.value("profiles"), "original")
        self.assertEqual(other.colors, updated)

    def test_malformed_library_keeps_data_and_working_builtin_presets(self):
        raw = '{"old":[-1,2]}'
        self.prefs.setValue(LIBRARY_KEY, raw)
        dlg = self.dialog()
        self.assertFalse(dlg.save.isEnabled())
        dlg.listing.setCurrentRow(3)
        dlg.use.click()
        self.assertEqual(dlg.colors, list(PRESETS.values())[3])
        self.assertEqual(self.prefs.value(LIBRARY_KEY), raw)

    def test_compact_layout_and_no_settings(self):
        dlg = PaletteDialog(None, DEFAULT_COLORS)
        self.addCleanup(dlg.close)
        dlg.setAttribute(Qt.WA_DontShowOnScreen)
        dlg.resize(736, 480)
        dlg.show()
        self.app.processEvents()
        dlg.tabs.button(1).click()
        self.assertTrue(dlg.empty.isVisible())
        self.assertLess(dlg.preview.geometry().bottom(), dlg.stops.geometry().top())
        self.assertLess(dlg.stops.geometry().bottom(), dlg.sv.geometry().top())
        self.assertLess(dlg.sv.geometry().bottom(), dlg.use.geometry().top())
        self.assertFalse(dlg.grab().isNull())
        dlg.use.click()
        self.assertEqual(dlg.result(), PaletteDialog.Accepted)
