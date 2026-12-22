"""Offline tests for the USB trace. No keyboard or application settings required."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector.lcd_log import LcdLog


class LogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "app" / "lcd-usb.log"
        self.log = LcdLog(self.path)

    def test_session_opt_in_and_bounded_retention(self):
        self.assertIsNone(self.log.trace(clock=True))
        self.assertEqual(self.log.read_text(), "")
        self.assertFalse(self.path.exists())
        self.log.enabled = True
        for k in range(53):
            with self.log.trace(clock=False) as trace:
                trace.begin_image(k + 1, 16)
        fresh = LcdLog(self.path)
        self.assertFalse(fresh.enabled)
        rows = fresh.read_text().split("\n\n")
        self.assertEqual(len(rows), 50)
        self.assertIn("53 帧", rows[0])
        self.assertIn("4 帧", rows[-1])
        self.assertTrue(fresh.clear())
        self.assertEqual(self.log.read_text(), "")

    def test_no_raw_data_or_identifiers_even_on_error(self):
        self.log.enabled = True
        with (
            self.assertRaisesRegex(TimeoutError, "private"),
            self.log.trace(clock=True, style="font:private") as trace,
        ):
            trace.command(0x18)
            trace.response(b"private", valid=False)
            raise TimeoutError("private/usb_device_path")
        text = self.log.read_text()
        self.assertNotIn("private", text)
        self.assertIn("失败", text)
        self.assertIn("准备 04 18", text)
        self.assertIn("超时", text)
        self.assertIn("校验失败", text)

    def test_disk_error_never_replaces_operation_result(self):
        self.log.enabled = True
        with self.log.trace(clock=True, style="digital"):
            pass
        text = self.log.read_text()
        with patch("fire100_inspector.lcd_log.os.replace", side_effect=PermissionError):
            with self.log.trace(clock=True):
                pass
            self.assertTrue(self.log.failed)
            with (
                self.assertRaisesRegex(ValueError, "test"),
                self.log.trace(clock=False),
            ):
                raise ValueError("test")
        self.assertEqual(self.log.read_text(), text)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
