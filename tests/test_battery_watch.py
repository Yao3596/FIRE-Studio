"""Synthetic battery readings and isolated Qt settings. No device access."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
try:
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    from fire100_inspector import battery_watch as bw
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None


@unittest.skipUnless(QApplication, "Requires PySide6")
class BatteryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefs = QSettings(str(Path(tmp.name) / "test.ini"), QSettings.IniFormat)
        self.watch = bw.BatteryWatch(self.prefs)

    def test_default_off_and_invalid_readings_are_not_saved(self):
        w = self.watch
        self.assertFalse(w.threshold)
        self.assertFalse(w.observe("BT1", 0))
        self.assertEqual(w.current, ("BT1", 0))
        w.set_threshold(20)
        for source, reading in (
            ("private/path", 3),
            ("", 50),
            ("2.4G", 0),
            ("BT1", -1),
            ("BT1", 101),
            ("BT1", False),
            ("BT1", 0.7),
            ("BT3", None),
        ):
            self.assertFalse(w.observe(source, reading))
            self.assertIsNone(w.current)
        self.assertEqual(len(w.records), 1)
        self.assertNotIn("private", self.prefs.value(bw._HISTORY))
        self.assertIn("0%", w.observe("BT1", 0))

    def test_alerts_rearm_independently_after_five_percentage_points(self):
        w = self.watch
        w.set_threshold(20)
        for source in ("BT1", "2.4G", "BT2", "BT3"):
            self.assertFalse(w.observe(source, 21))
            self.assertIn(source, w.observe(source, 20))
            self.assertFalse(w.observe(source, 18))
            w.observe("", None)
            self.assertFalse(w.observe(source, 20))
            self.assertFalse(w.observe(source, 24))
        self.assertFalse(w.observe("BT1", 17))
        w.observe("BT1", 25)
        self.assertIn("15%", w.observe("BT1", 15))
        self.assertFalse(w.observe("2.4G", 15))
        w.set_threshold(20)
        self.assertFalse(w.observe("BT1", 15))
        w.set_threshold(0)
        self.assertFalse(w.observe("BT1", 3))

    def test_history_uses_changes_and_hourly_refresh_capped_on_disk(self):
        w = self.watch
        with patch.object(bw, "time", side_effect=[100, 105, 3699, 3700, 3701, 3702]):
            for _ in range(4):
                w.observe("BT1", 50)
            w.observe("BT2", 50)
            w.observe("BT2", 49)
        self.assertEqual([row[0] for row in w.records], [100, 3700, 3701, 3702])
        for i in range(150):
            w.observe("2.4G", 100 - (i % 91))
        self.assertEqual(len(w.records), 120)
        self.prefs.sync()
        reopened = bw.BatteryWatch(
            QSettings(self.prefs.fileName(), QSettings.IniFormat)
        )
        self.assertEqual(reopened.records, w.records)
        self.assertIsNone(reopened.current)

    def test_bad_settings_never_enable_an_alert_or_show_an_address(self):
        self.prefs.setValue(bw._ALERT, "foo")
        for bad in (
            "{}",
            "null",
            "not-json",
            False,
            "[" * 9000,
            json.dumps([[1, "private", 11], [None, "BT1", 1], [1, "BT1", True]]),
        ):
            self.prefs.setValue(bw._HISTORY, bad)
            watch = bw.BatteryWatch(self.prefs)
            self.assertEqual(watch.records, [])
            self.assertFalse(watch.threshold)

    def test_dialog_immediate_settings_live_readings_and_clear_confirmation(self):
        w = self.watch
        dialog = w.dialog()
        self.addCleanup(dialog.close)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.resize(560, 380)
        dialog.show()
        self.app.processEvents()
        self.assertTrue(dialog.empty.isVisible())
        self.assertFalse(dialog.clear_button.isEnabled())
        dialog.choices.button(15).click()
        self.assertEqual(bw.BatteryWatch(self.prefs).threshold, 15)
        self.assertIn("BT2", w.observe("BT2", 10))
        self.assertIn("10%", dialog.current.text())
        self.assertTrue(dialog.table.isVisible())
        self.assertEqual(dialog.table.item(0, 1).text(), "BT2")
        w.observe("", None)
        self.assertIn("未知", dialog.current.text())
        self.assertEqual(dialog.table.rowCount(), 1)
        self.assertEqual(dialog.table.horizontalScrollBar().maximum(), 0)
        self.assertEqual((dialog.width(), dialog.height()), (560, 380))
        with patch.object(
            QMessageBox, "question", side_effect=[QMessageBox.No, QMessageBox.Yes]
        ):
            dialog.clear_button.click()
            self.assertEqual(len(w.records), 1)
            dialog.clear_button.click()
        self.assertTrue(dialog.empty.isVisible())
        self.assertEqual(w.records, [])
        self.assertFalse(w.observe("BT2", 10))
        self.assertFalse(self.prefs.contains(bw._HISTORY))
        self.assertEqual(w.threshold, 15)
