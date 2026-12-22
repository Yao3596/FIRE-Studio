"""Offline USB clock checks. Responses are synthetic, not hardware captures."""

import sys
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector import desktop_backend as desktop
from fire100_inspector import screen_clock as clock
from fire100_inspector.lcd_log import LcdLog

USB = r"\\?\hid#vid_0c45&pid_800a&mi_03#8&control#{guid}"
RECEIVER = r"\\?\hid#vid_05ac&pid_024f&mi_03#8&receiver#{guid}"
CONTROL = (0x0C45, 0x800A, 0xFF13, 0x0001, 65)


def report(prefix):
    return bytes.fromhex(prefix).ljust(65, b"\x00")


ACKS = [
    report("00 04 18 00 01"),
    report("00 04 28 00 01"),
    clock._clock_data(datetime(2026, 12, 13, 23, 59, 58)),
    report("00 04 02 00 01"),
]


class ClockTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.api = stack.enter_context(
            patch.object(clock.hid, "_WindowsApi")
        ).return_value
        self.api.enumerate_hid_paths.return_value = [USB, RECEIVER]
        self.api.describe.return_value = CONTROL
        self.api.open_control.return_value = 42
        self.api.get_feature.side_effect = ACKS
        self.oem = stack.enter_context(
            patch.object(desktop, "_oem_running", return_value=False)
        )
        self.now = stack.enter_context(patch.object(clock, "datetime")).now
        self.now.return_value = datetime(2026, 12, 13, 23, 59, 58)
        self.sleep = stack.enter_context(patch.object(clock.time, "sleep"))

    def test_unattended_sync_validates_lcd_before_accessing_control(self):
        with patch("fire100_inspector.screen_upload._screen_path") as verify:
            verify.side_effect = RuntimeError("不同设备")
            with self.assertRaisesRegex(RuntimeError, "不同设备"):
                clock.sync_automatically(USB)
            self.api.open_control.assert_not_called()
            verify.side_effect = None
            self.assertEqual(
                clock.sync_automatically(USB)["time"], "2026-12-13 23:59:58"
            )
            verify.assert_called_with(USB)
            self.assertEqual(self.api.set_feature.call_count, 4)

    def test_four_usb_exchanges_use_local_time_after_initialization(self):
        def now():
            return (
                datetime(2026, 12, 12, 23, 59, 59)
                if self.api.get_feature.call_count < 2
                else datetime(2026, 12, 13, 0, 0, 1)
            )

        self.now.side_effect = now
        self.api.get_feature.side_effect = [
            *ACKS[:2],
            clock._clock_data(datetime(2026, 12, 13, 0, 0, 1)),
            ACKS[3],
        ]
        result = clock.sync_time(USB.upper())
        self.assertEqual(result, {"time": "2026-12-13 00:00:01"})
        data = (
            bytes.fromhex("00 00 01 5A 1A 0C 0D 00 00 01 00 00")
            + bytes(51)
            + b"\xaa\x55"
        )
        expected = []
        for packet in (
            report("00 04 18"),
            report("00 04 28 00 00 00 00 00 00 01"),
            data,
            report("00 04 02"),
        ):
            expected.extend([call.set_feature(42, packet), call.get_feature(42)])
        self.assertEqual(
            [c for c in self.api.method_calls if c[0].endswith("_feature")], expected
        )
        self.sleep.assert_has_calls([call(0.035)] * 8)
        self.api.open_control.assert_called_once_with(USB)
        self.api.close.assert_called_once_with(42)
        self.assertFalse(desktop._WRITE_LOCK.locked())

    def test_preview_font_has_no_effect_on_real_clock_payload_or_report_count(self):
        with tempfile.TemporaryDirectory() as temp:
            log = LcdLog(Path(temp) / "lcd-usb.log")
            log.enabled = True
            commands = []
            for style in ("song", "digital", "font:private"):
                self.api.reset_mock()
                self.api.get_feature.side_effect = ACKS
                with log.trace(clock=True, style=style) as trace:
                    clock.sync_time(USB, trace=trace)
                self.assertEqual(self.api.get_feature.call_count, 4)
                self.assertEqual(self.api.set_feature.call_count, 4)
                commands.append(self.api.set_feature.call_args_list)
            self.assertEqual(commands[0], commands[1])
            self.assertEqual(commands[1], commands[2])
            text = log.read_text()
            self.assertEqual(text.count("完整回显"), 3)
            self.assertIn("电脑预览选用数码", text)
            self.assertNotIn("private", text)
            self.assertNotIn(USB, text)
            self.api.get_feature.side_effect = [*ACKS[:2], bytes(65)]
            with self.assertRaises(RuntimeError), log.trace(clock=True) as trace:
                clock.sync_time(USB, trace=trace)
            last = log.read_text().split("\n\n")[0]
            self.assertIn("回显不符", last)
            self.assertNotIn("提交", last)

    def test_leap_day_uses_binary_values_and_windows_weekday(self):
        packet = clock._clock_data(datetime(2024, 2, 29, 23, 59, 58))
        self.assertEqual(
            packet[:12], bytes.fromhex("00 00 01 5A 18 02 1D 17 3B 3A 00 04")
        )
        self.assertEqual(packet[12:], bytes(51) + b"\xaa\x55")

    def test_unencodable_date_opens_no_session(self):
        for year in (1999, 2256):
            self.now.return_value = datetime(year, 1, 1)
            with self.assertRaisesRegex(ValueError, "年份"):
                clock.sync_time(USB)
        self.api.open_control.assert_not_called()

    def test_requires_unique_same_usb_path_valid_descriptor_and_idle_driver(self):
        other = USB.replace("control", "other")
        with self.assertRaises(ValueError):
            clock.sync_time(RECEIVER)
        with desktop._WRITE_LOCK, self.assertRaises(RuntimeError):
            clock.sync_time(USB)
        for paths, oem in (
            ([RECEIVER], False),
            ([USB, other], False),
            ([other], False),
            ([USB], True),
            ([USB], OSError("denied")),
        ):
            self.api.enumerate_hid_paths.return_value = paths
            self.oem.side_effect = [oem]
            with self.subTest(paths=paths, oem=oem), self.assertRaises(RuntimeError):
                clock.sync_time(USB)
        self.oem.side_effect = None
        self.api.describe.side_effect = [CONTROL, CONTROL[:-1] + (64,)]
        with self.assertRaises(RuntimeError):
            clock.sync_time(USB)
        self.api.open_control.assert_not_called()
        self.api.set_feature.assert_not_called()
        self.assertFalse(desktop._WRITE_LOCK.locked())

    def test_first_bad_reply_stops_the_sequence_including_before_commit(self):
        for i, bad in enumerate([bytes(65), ACKS[0], report("00 00 00 00 02"), b""]):
            self.api.reset_mock()
            self.api.get_feature.side_effect = ACKS[:i] + [bad]
            with (
                self.subTest(step=i),
                self.assertRaisesRegex(RuntimeError, "未获完整确认"),
            ):
                clock.sync_time(USB)
            self.assertEqual(self.api.set_feature.call_count, i + 1)
            self.assertEqual(self.api.get_feature.call_count, i + 1)
            self.api.close.assert_called_once_with(42)
            self.assertFalse(desktop._WRITE_LOCK.locked())

    def test_rejects_stale_or_corrupted_time_echo_even_when_year_byte_is_one(self):
        self.now.return_value = datetime(2001, 1, 1, 12, 34, 56)
        packet = clock._clock_data(self.now.return_value)
        for offset in (0, 3, 9, 11, 64):
            self.api.reset_mock()
            changed = bytearray(packet)
            changed[offset] ^= 1
            self.api.get_feature.side_effect = [*ACKS[:2], bytes(changed), ACKS[3]]
            with self.subTest(offset=offset), self.assertRaises(RuntimeError):
                clock.sync_time(USB)
            self.assertEqual(self.api.set_feature.call_count, 3)

    def test_write_error_is_not_retried(self):
        self.api.set_feature.side_effect = [None, None, OSError("USB disconnected")]
        with self.assertRaisesRegex(RuntimeError, "未获完整确认"):
            clock.sync_time(USB)
        self.assertEqual(self.api.set_feature.call_count, 3)
        self.assertEqual(self.api.get_feature.call_count, 2)
        self.api.close.assert_called_once_with(42)
        self.assertFalse(desktop._WRITE_LOCK.locked())


if __name__ == "__main__":
    unittest.main()
