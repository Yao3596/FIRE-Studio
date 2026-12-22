"""Offline USB and wireless battery presentation in the clock and toolbar."""

import os
import sys
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
try:
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import QApplication

    from fire100_inspector.battery_watch import BatteryWatch
    from fire100_inspector.screen_view import ScreenPage, clock_frame
    from fire100_inspector.status_view import ConnectionStrip
except ModuleNotFoundError as exc:
    if exc.name not in ("PIL", "PySide6"):
        raise
    QApplication = None


@unittest.skipUnless(QApplication, "Requires PySide6 and Pillow")
class BatteryDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def test_usb_plug_not_confused_with_zero_unknown_or_full(self):
        def indicator(usb, level):
            frame = clock_frame(
                datetime(2026, 12, 19), usb, False, False, False, battery=level
            )
            return frame.copy(140, 0, 100, 27)

        plug = indicator(True, None)
        for invalid in (False, 101, -1):
            self.assertEqual(plug, indicator(True, invalid))
        for level in (None, 0, 100):
            self.assertNotEqual(plug, indicator(False, level))

    def test_toolbar_does_not_show_a_receiver_or_paired_battery_on_usb(self):
        bar = ConnectionStrip()
        self.addCleanup(bar.close)
        bar.set_status(True, True, True, False, 42, {"connected": [1], "battery": 90})
        self.assertEqual(bar.charge.text(), "")
        self.assertIn("键盘小屏", bar.marks[1].toolTip())
        bar.set_status(False, True, True, False, 42)
        self.assertEqual(bar.charge.text().strip(), "42%")

    def test_wireless_history_is_separate_and_clears_immediately(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        watch = BatteryWatch(
            QSettings(str(Path(folder.name) / "prefs.ini"), QSettings.IniFormat)
        )
        watch.observe("2.4G", 18)
        now = datetime(2026, 12, 19, 16, 35)
        with patch(
            "fire100_inspector.battery_watch.time", return_value=now.timestamp()
        ):
            watch.observe("BT2", 52)
        locks = patch(
            "fire100_inspector.screen_view._locks", return_value=(False, False)
        )
        locks.start()
        self.addCleanup(locks.stop)
        page = ScreenPage()
        self.addCleanup(page.close)
        page.setAttribute(Qt.WA_DontShowOnScreen)
        page.resize(732, 500)
        page.set_battery_history(watch.records)
        watch.changed.connect(lambda: page.set_battery_history(watch.records))
        page.show()
        self.app.processEvents()
        history = page.battery_history
        self.assertFalse(history.isVisible())
        page.set_connection(True, True, True, 52)
        self.assertIsNone(page.battery)
        self.assertTrue(history.isVisible())
        self.assertIn("键盘小屏", page.device_status.text())
        for token in ("上次", "BT2", "52%", "2026-12-19 16:35"):
            self.assertIn(token, history.text())
        self.assertNotIn("18%", history.text())
        self.assertLessEqual(page.minimumSizeHint().height(), 500)
        page.sources.button(1).click()
        self.assertFalse(history.isVisible())
        page.sources.button(0).click()
        self.assertTrue(history.isVisible())
        page.set_connection(False, False, True, 0)
        self.assertEqual(page.battery, 0)
        self.assertFalse(history.isVisible())
        page.set_connection(True, False)
        self.assertTrue(history.isVisible())
        usb_frame = page.frame.copy()
        watch.clear()
        self.assertFalse(history.isVisible())
        self.assertEqual(history.text(), "")
        self.assertEqual(usb_frame, page.frame)
        page.clock.stop()
