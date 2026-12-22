"""Offline desktop checks using the recorded FIRE-100 lighting replies."""

import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector import desktop_backend as desktop
from fire100_inspector.lighting_options import COLORS

USB = r"\\?\hid#vid_0c45&pid_800a&mi_03#8&control#{guid}"
RECEIVER = r"\\?\hid#vid_05ac&pid_024f&mi_03#8&receiver#{guid}"
CONTROL = (0x0C45, 0x800A, 0xFF13, 0x0001, 65)


def report(prefix):
    return bytes.fromhex(prefix).ljust(65, b"\x00")


START = report("00 04 18 00 01")
INIT = report("00 04 13 00 01 00 00 00 00 01")
APPLY = report("00 04 02 00 01 08 02")


class DesktopTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(desktop, "scan_bluetooth", return_value={}))
        self.api = stack.enter_context(
            patch.object(desktop.hid, "_WindowsApi")
        ).return_value
        self.api.enumerate_hid_paths.return_value = [USB, RECEIVER]
        self.api.describe.return_value = CONTROL
        self.api.open_control.return_value = 42
        self.oem = stack.enter_context(
            patch.object(desktop, "_oem_running", return_value=False)
        )
        self.profiles = stack.enter_context(
            patch.object(desktop, "read_saved_profiles")
        )
        stack.enter_context(
            patch.object(desktop, "_default_language_path", return_value=None)
        )
        stack.enter_context(patch.object(desktop.time, "sleep"))

    def test_scan_allows_independent_writes_without_database_but_never_opens_control(
        self,
    ):
        self.profiles.side_effect = FileNotFoundError()
        state = desktop.scan()
        self.assertTrue(state["ready"] and state["usb"] and state["receiver"])
        self.assertEqual(state["path"], USB)
        self.assertIsNone(state["saved"])
        self.assertTrue(state["saved_error"])
        self.api.open_control.assert_not_called()
        self.api.get_feature.assert_not_called()
        self.api.set_feature.assert_not_called()

    def test_receiver_only_never_authorizes_a_write(self):
        self.api.enumerate_hid_paths.return_value = [RECEIVER.upper()]
        state = desktop.scan()
        self.assertTrue(state["receiver"])
        self.assertFalse(state["ready"] or state["usb"] or state["path"])
        self.assertIn("USB", state["error"])
        with self.assertRaises(ValueError):
            desktop.apply_lighting(RECEIVER, 1, 5)
        self.api.open_control.assert_not_called()

    def test_rechecks_device_and_oem_before_opening(self):
        path = desktop.scan()["path"]
        other = USB.replace("control", "other")
        for paths, running in (
            ([], False),
            ([USB, other], False),
            ([other], False),
            ([USB], True),
            ([USB], OSError("denied")),
        ):
            with self.subTest(paths=paths, running=running):
                self.api.enumerate_hid_paths.return_value = paths
                self.oem.side_effect = [running]
                with self.assertRaises(RuntimeError):
                    desktop.apply_lighting(path, 2, 5)
        self.api.open_control.assert_not_called()

    def test_wrong_descriptor_or_inaccessible_metadata_fails_closed(self):
        self.api.describe.side_effect = [CONTROL[:-1] + (64,), OSError("denied")]
        for _ in range(2):
            state = desktop.scan()
            self.assertFalse(state["ready"])
            self.assertTrue(state["error"])
        self.api.open_control.assert_not_called()

    def test_invalid_settings_and_overlapping_request_never_touch_control(self):
        for args in [
            (True, 5),
            (1, True),
            (1, 5.0),
            (-1, 1),
            (20, 5),
            (2, 0),
            (1, 6),
            (1, 1, True),
            (1, 5, -1),
            (6, 1, 0x1000000),
            (3, 3, "#ffaa66"),
            (2, 5, None, 0),
            (2, 5, None, 6),
            (1, 5, None, False),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                desktop.apply_lighting(USB, *args)
        with desktop._WRITE_LOCK, self.assertRaisesRegex(RuntimeError, "正在应用"):
            desktop.apply_lighting(USB, 2, 4)
        self.api.open_control.assert_not_called()

    def test_matches_observed_transactions_without_auto_restore(self):
        for mode, level, ack in [
            (1, 5, APPLY),
            (2, 5, report("00 04 02 00 01 09 02")),
            (1, 1, report("00 04 02 00 01 04 02")),
        ]:
            with self.subTest(mode=mode, brightness=level):
                self.api.reset_mock()
                self.api.get_feature.side_effect = [START, INIT, ack]
                result = desktop.apply_lighting(USB.upper(), mode, level)
                self.assertEqual(
                    result,
                    {"mode": mode, "brightness": level, "color": None, "speed": 3},
                )
                self.api.open_control.assert_called_once_with(USB)
                self.api.close.assert_called_once_with(42)
                self.assertEqual(self.api.get_feature.call_count, 3)
                self.assertEqual(
                    [call.args[1] for call in self.api.set_feature.call_args_list],
                    [
                        report("00 04 18"),
                        report("00 04 13 00 00 00 00 00 00 01"),
                        report(
                            f"00 {mode:02x} ff 00 00 00 00 00 00 01 {level:02x} 03 00 00 00 aa 55"
                        ),
                        report("00 04 02"),
                        report("00 04 f0"),
                    ],
                )
        self.profiles.assert_not_called()

    def test_solid_color_bytes_speed_and_fixed_controls(self):
        # Simulated replies for additional settings, not hardware captures.
        for args, expected, checksum, effective in [
            (
                (19, 4, 0x1234AB, 5),
                "13 12 34 ab 00 00 00 00 00 04 05",
                "0c 02",
                (4, 0x1234AB, 5),
            ),
            (
                (1, 4, COLORS["蓝色"], 1),
                "01 00 00 ff 00 00 00 00 00 04 03",
                "06 02",
                (4, 0x0000FF, 3),
            ),
            (
                (6, 1, COLORS["红色"], 2),
                "06 ff 00 00 00 00 00 00 01 01 02",
                "08 02",
                (1, None, 2),
            ),
            (
                (8, 1, COLORS["红色"], 2),
                "08 ff 00 00 00 00 00 00 01 01 02",
                "0a 02",
                (1, None, 2),
            ),
            (
                (0, 2, COLORS["白色"], 1),
                "00 ff 00 00 00 00 00 00 01 05 03",
                "07 02",
                (5, None, 3),
            ),
        ]:
            with self.subTest(args=args):
                self.api.reset_mock()
                self.api.get_feature.side_effect = [
                    START,
                    INIT,
                    report("00 04 02 00 01 " + checksum),
                ]
                result = desktop.apply_lighting(USB, *args)
                self.assertEqual(self.api.set_feature.call_count, 5)
                self.assertEqual(
                    self.api.set_feature.call_args_list[2].args[1],
                    report("00 " + expected + " 00 00 00 aa 55"),
                )
                self.assertEqual(
                    (result["brightness"], result["color"], result["speed"]), effective
                )

    def test_stale_replies_malformed_reports_and_io_failures_never_report_success(self):
        for replies, writes, reason in [
            ([INIT], 1, "回应"),
            ([START, report("00 04 13 00 00")], 2, "回应"),
            ([START, INIT, report("00 04 02 00 01 09 02")], 4, "校验值"),
            ([START, bytes(64)], 2, "通信失败"),
            ([OSError("disconnected")], 1, "通信失败"),
        ]:
            with self.subTest(reason=reason, writes=writes):
                self.api.reset_mock()
                self.api.get_feature.side_effect = replies
                with self.assertRaisesRegex(RuntimeError, reason):
                    desktop.apply_lighting(USB, 1, 5)
                self.assertEqual(self.api.set_feature.call_count, writes)
                self.api.close.assert_called_once_with(42)


if __name__ == "__main__":
    unittest.main()
