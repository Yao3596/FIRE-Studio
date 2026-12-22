"""Synthetic Windows snapshots. No hardware, registry, settings or clipboard use."""

import os
import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector import diagnostics as d

try:
    from PySide6.QtWidgets import QApplication, QLabel, QWidget

    from fire100_inspector.diagnostics_view import DiagnosticsDialog
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None

USB = r"\\?\hid#vid_0c45&pid_800a&mi_03#private-path"
RADIO = r"\\?\hid#vid_05ac&pid_024f&mi_03#private-receiver"


class CapsPreferenceTests(unittest.TestCase):
    def test_shift_bit_default_missing_permission_and_bad_type(self):
        registry = MagicMock(REG_DWORD=4)
        with patch.dict(sys.modules, {"winreg": registry}):
            for value, kind, expected in (
                (0, 4, "按 Caps Lock 关闭"),
                (0x10002, 4, "按 Shift 关闭"),
                (2, 4, "按 Caps Lock 关闭"),
                ("65536", 1, "设置未知"),
            ):
                registry.QueryValueEx.return_value = (value, kind)
                self.assertEqual(d._caps_check().status, expected)
            registry.QueryValueEx.side_effect = FileNotFoundError()
            self.assertFalse(d._shift_unlock())
            registry.OpenKey.side_effect = PermissionError()
            self.assertIsNone(d._shift_unlock())
            registry.SetValueEx.assert_not_called()
            registry.CreateKey.assert_not_called()


class SnapshotFixture(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.hid = stack.enter_context(
            patch.object(d.hid_backend, "_WindowsApi")
        ).return_value
        self.hid.enumerate_hid_paths.return_value = []
        self.oem = stack.enter_context(
            patch.object(d.desktop_backend, "_oem_running", return_value=False)
        )
        self.ble = stack.enter_context(
            patch.object(
                d.bluetooth_status, "scan_bluetooth", return_value={"available": True}
            )
        )
        self.shift = stack.enter_context(
            patch.object(d, "_shift_unlock", return_value=False)
        )
        self.scan = stack.enter_context(patch.object(d.desktop_backend, "scan"))

    def tearDown(self):
        self.scan.assert_not_called()
        self.hid.describe.assert_not_called()
        self.hid.open_control.assert_not_called()
        self.hid.set_feature.assert_not_called()
        self.hid.get_feature.assert_not_called()


class DiagnosticsTests(SnapshotFixture):
    def test_driver_conflict_and_three_slots_are_independent(self):
        self.hid.enumerate_hid_paths.return_value = [USB, RADIO]
        self.oem.return_value = True
        self.shift.return_value = True
        self.ble.return_value = {
            "available": True,
            "paired": [1, 3],
            "connected": [3],
            "battery": 0,
            "name": "private-user",
        }
        result = d.collect(RADIO, 93)
        self.assertEqual(len(result), 7)
        self.assertEqual(
            [i.status for i in result[2:5]],
            ["已配对 · 未连接", "未检出记录", "已配对 · 已连接"],
        )
        self.assertIn("0%", result[4].suggestion)
        self.assertEqual(result[5].tone, "warn")
        self.assertEqual(result[6].tone, "warn")
        text = d.report(result)
        self.assertNotIn("private", text)
        self.assertNotIn("93%", text)

    def test_receiver_reply_requires_same_unique_path_and_no_competing_route(self):
        self.hid.enumerate_hid_paths.return_value = [RADIO.upper()]
        self.assertIn("上次电量 42%", d.report(d.collect(RADIO, 42)))
        self.assertNotIn("42%", d.report(d.collect(RADIO + "x", 42)))
        self.assertNotIn("private", d.report(d.collect(RADIO, "private")))
        self.assertIn("连接待查", d.report(d.collect()))
        self.ble.return_value = {"available": True, "paired": [2], "connected": [2]}
        self.assertNotIn("42%", d.report(d.collect(RADIO, 42)))
        self.hid.enumerate_hid_paths.return_value = [RADIO, RADIO + "x", USB, USB + "x"]
        self.assertEqual(d.report(d.collect(RADIO, 42)).count("多个匹配接口"), 2)

    def test_disconnected_unverified_and_ambiguous_ble_do_not_leak_battery(self):
        for values in (
            {"available": False, "connected": [1]},
            {"available": True, "paired": [1], "connected": []},
            {"available": True, "connected": [1], "unknown": [2]},
            {"available": True, "connected": [1, 3]},
        ):
            self.ble.return_value = dict(values, battery=78)
            self.assertNotIn("%", d.report(d.collect()))
        self.ble.return_value = {
            "available": True,
            "connected": [1],
            "battery": "private",
        }
        self.assertNotIn("private", d.report(d.collect()))

    def test_failed_checks_report_uncertainty_without_raw_errors(self):
        self.hid.enumerate_hid_paths.side_effect = OSError("private-path")
        self.oem.side_effect = OSError("private-user")
        self.ble.return_value = {"available": False}
        self.shift.return_value = None
        text = d.report(d.collect())
        self.assertNotIn("private", text)
        self.assertEqual(text.count("蓝牙记录不可用"), 3)
        self.assertEqual(text.count("枚举失败"), 2)
        self.assertNotIn("未检测到", text)
        self.assertIn("设置未知", text)


@unittest.skipUnless(QApplication, "Requires PySide6")
class DiagnosticsViewTests(SnapshotFixture):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def test_refresh_and_copy_only_sanitized_snapshot(self):
        parent = QWidget()
        parent.rx_online = True
        parent.rx_battery = 78
        parent.state = {"receiver_path": RADIO, "secret": "private-user"}
        self.hid.enumerate_hid_paths.return_value = [RADIO]
        with patch.object(QApplication, "clipboard") as clipboard:
            dialog = DiagnosticsDialog(parent)
            self.assertIn("上次电量 78%", dialog.report)
            self.ble.return_value = {
                "available": True,
                "connected": [1],
                "paired": [1],
                "battery": 50,
            }
            dialog.refresh_button.click()
            self.assertNotIn("78%", dialog.report)
            self.assertIn("50%", dialog.report)
            self.assertNotIn("private", dialog.report)
            clipboard.assert_not_called()
            dialog.copy_button.click()
            clipboard.return_value.setText.assert_called_once_with(dialog.report)
            self.assertEqual(self.ble.call_count, 2)
            parent.close()

    def test_narrow_and_default_layouts(self):
        self.shift.return_value = True
        self.oem.return_value = True
        self.ble.return_value = {
            "available": True,
            "paired": [1, 2],
            "connected": [2],
            "battery": 100,
        }
        dialog = DiagnosticsDialog()
        self.addCleanup(dialog.close)
        dialog.show()
        for width, height in [(800, 538), (600, 380), (900, 600)]:
            dialog.resize(width, height)
            self.app.processEvents()
            table = dialog.scroll.widget()
            self.assertEqual(dialog.width(), width)
            self.assertEqual(dialog.scroll.horizontalScrollBar().maximum(), 0)
            for item in table.findChildren(QLabel):
                self.assertTrue(table.rect().contains(item.geometry()))
                if item.wordWrap():
                    self.assertGreaterEqual(
                        item.height(), item.heightForWidth(item.width())
                    )
                else:
                    self.assertGreaterEqual(item.width(), item.sizeHint().width())
            if width >= 800:
                self.assertEqual(dialog.scroll.verticalScrollBar().maximum(), 0)


if __name__ == "__main__":
    unittest.main()
