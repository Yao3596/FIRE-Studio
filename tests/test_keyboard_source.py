"""Synthetic PnP, native messages and Qt focus. Never registers keyboard input."""

import ctypes as ct
import os
import sys
import unittest
from contextlib import ExitStack
from ctypes import wintypes as w
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fire100_inspector import keyboard_source as src

try:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

    from fire100_inspector.key_detection import KeyDetection
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None


_BT1 = {"bluetooth": {"available": True, "connected": [1]}}
_RAW = r"\\?\hid#test#01"
_CONTROL = r"\\?\hid#vid_0c45&pid_800a&mi_03#control"


class SourceTests(unittest.TestCase):
    def test_candidates_are_unambiguous(self):
        receiver = {"receiver_path": src.desktop_backend._RECEIVER_PREFIX + "sample"}
        usb = {"usb": True, "path": _CONTROL}
        self.assertEqual(src.candidate(dict(_BT1, **receiver)), ("BT1", ""))
        self.assertEqual(
            src.candidate(dict(usb, bluetooth={"available": True})), ("USB", _CONTROL)
        )
        self.assertEqual(
            src.candidate(dict(receiver, bluetooth={"available": True}))[0], "接收器"
        )
        for state in [
            {},
            dict(_BT1, **usb),
            dict(_BT1, wired_present=True),
            dict(receiver, bluetooth={"available": False}),
            dict(receiver, bluetooth={"available": True, "connected": [1, 2]}),
            dict(
                receiver,
                bluetooth={"available": True, "connected": [1], "unknown": [3]},
            ),
        ]:
            with self.subTest(state=state):
                self.assertIsNone(src.candidate(state))

    def test_only_connected_matching_bt_keyboard_collections(self):
        bt = src.bt
        service = bt._SERVICE
        nodes = {
            "one": {
                id(bt._FRIENDLY): "AULA-FIRE-100-1",
                id(bt._FLAGS): bt._CONNECTED,
                id(bt._CHILDREN): [service],
            },
            "two": {id(bt._FRIENDLY): "AULA-FIRE-100-2", id(bt._FLAGS): bt._PAIRED},
            service: {
                id(bt._IDS): [
                    rf"BTHLEDevice\{service}_Dev_VID&0105ac_PID&024f_REV&0138"
                ],
                id(bt._CHILDREN): [r"HID\TEST\01", r"HID\TEST\02", r"HID\TEST\03"],
            },
            r"HID\TEST\01": {id(bt._IDS): ["HID_DEVICE_SYSTEM_KEYBOARD"]},
            r"HID\TEST\02": {id(bt._IDS): ["HID_DEVICE_SYSTEM_MOUSE"]},
            r"HID\TEST\03": {id(bt._IDS): ["hid_device_system_keyboard"]},
        }
        with (
            patch.object(bt, "_parents", return_value=["one", "two"]),
            patch.object(bt, "_locate", side_effect=lambda n: n),
            patch.object(bt, "_read", side_effect=lambda n, k, _: nodes[n].get(id(k))),
        ):
            self.assertEqual(src.keyboards(("BT1", "")), {_RAW, r"\\?\hid#test#03"})
            self.assertFalse(src.keyboards(("BT2", "")))
            nodes["two"][id(bt._FLAGS)] = bt._CONNECTED
            self.assertFalse(src.keyboards(("BT1", "")))
            nodes["two"][id(bt._FLAGS)] = bt._PAIRED
            nodes[service][id(bt._IDS)] = ["unknown keyboard"]
            self.assertFalse(src.keyboards(("BT1", "")))

    def test_composite_sources_require_same_vid_pid_and_container(self):
        for control in [_CONTROL, src.desktop_backend._RECEIVER_PREFIX + "control"]:
            sibling = control.replace("mi_03", "mi_00")
            impostor = control.replace("mi_03", "mi_01")
            with (
                patch.object(src.hid_backend, "_WindowsApi") as api,
                patch.object(
                    src,
                    "container_id",
                    side_effect=lambda p, other=impostor: (
                        b"other" if p == other else b"matched"
                    ),
                ),
            ):
                api.return_value.enumerate_hid_paths.return_value = [
                    control,
                    sibling,
                    impostor,
                    _RAW,
                ]
                self.assertEqual(src.keyboards(("USB", control)), {sibling})

    def test_registration_is_foreground_only_and_removed_with_null_target(self):
        seen = []

        def register(ptr, count, size):
            dev = ptr._obj
            seen.append((dev.page, dev.usage, dev.flags, dev.wnd))
            return 1

        with patch.object(src, "_api") as api:
            api.return_value.RegisterRawInputDevices.side_effect = register
            self.assertTrue(src.register(177))
            self.assertTrue(src.register(None))
        self.assertEqual(seen, [(1, 6, 0, 177), (1, 6, 1, None)])

    def test_raw_messages_require_a_matching_foreground_keyboard(self):
        msg = w.MSG()
        msg.message = 0xFF
        data = src._Input()
        data.head.kind = 1
        data.head.device = 33
        data.key.scan = 0x4D
        data.key.flags = 2
        data.key.vkey = 0x27

        def fill(_, cmd, dest, size, header):
            ct.memmove(dest, ct.byref(data), ct.sizeof(data))
            return ct.sizeof(data)

        def named(_, cmd, name, size):
            name.value = _RAW.upper() + "#{class}"
            return len(name.value)

        def parsed():
            return src.key_from_message(ct.addressof(msg), {_RAW})

        with patch.object(src, "_api") as api:
            api.return_value.GetRawInputData.side_effect = fill
            api.return_value.GetRawInputDeviceInfoW.side_effect = named
            self.assertEqual(parsed(), (102, False))
            self.assertIsNone(src.key_from_message(ct.addressof(msg), {"other"}))
            data.key.flags |= 1
            self.assertEqual(parsed(), (102, True))
            msg.wParam = 1
            self.assertIsNone(parsed())
            msg.wParam = 0
            data.head.kind = 0
            self.assertIsNone(parsed())
            data.head.kind = 1
            data.head.device = None
            self.assertIsNone(parsed())


@unittest.skipUnless(QApplication, "Requires optional desktop dependencies")
class ForegroundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.register = stack.enter_context(
            patch.object(src, "register", return_value=True)
        )
        self.find = stack.enter_context(
            patch.object(src, "keyboards", return_value={_RAW})
        )
        self.raw = stack.enter_context(
            patch.object(src, "key_from_message", return_value=(56, False))
        )
        self.window = QWidget()
        self.addCleanup(self.window.close)
        layout = QVBoxLayout(self.window)
        self.board = QWidget()
        self.board.testing = True
        self.board.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.board)
        self.seen = []
        self.keys = KeyDetection(self.window, self.board, self.seen.append)
        self.keys.sourceChanged.connect(self.seen.clear)
        layout.addWidget(self.keys.source_button)
        self.keys.set_connection(_BT1)
        self.keys.set_active(True)
        self.window.show()
        self.board.setFocus()
        self.app.processEvents()

    def generic(self):
        QApplication.sendEvent(
            self.board, QKeyEvent(QEvent.KeyPress, Qt.Key_A, Qt.NoModifier, 0x1E, 65, 0)
        )

    def test_opt_in_clears_previous_data_and_ignores_generic_and_repeats(self):
        self.generic()
        self.assertEqual(self.seen, [56])
        self.find.assert_not_called()
        self.register.assert_not_called()
        self.keys.source_button.click()
        self.assertTrue(self.keys.source_button.isChecked())
        self.generic()
        self.assertEqual(self.seen, [])
        self.keys._message(1)
        self.keys._message(1)
        self.raw.return_value = (56, True)
        self.keys._message(1)
        self.raw.return_value = (112, True)
        self.keys._message(1)
        self.assertEqual(self.seen, [56, 112])
        self.keys.source_button.click()
        self.register.assert_called_with(None)
        self.generic()
        self.assertEqual(self.seen, [56])

    def test_page_focus_and_wrong_source_never_fall_back_to_other_devices(self):
        self.keys.source_button.click()
        self.assertTrue(self.keys._registered)
        self.keys.set_active(False)
        self.keys._message(1)
        self.keys.set_active(True)
        self.assertTrue(self.keys._registered)
        other = QWidget()
        self.addCleanup(other.close)
        other.show()
        self.app.processEvents()
        self.register.assert_called_with(None)
        self.keys._message(1)
        other.close()
        self.window.activateWindow()
        self.board.setFocus()
        self.app.processEvents()
        self.assertTrue(self.keys._registered)
        self.find.return_value = {"different"}
        self.keys.set_connection(_BT1)
        self.keys._message(1)
        self.generic()
        self.assertFalse(self.keys._registered)
        self.keys.set_connection({"bluetooth": {"available": True, "connected": [2]}})
        self.keys._message(1)
        self.generic()
        self.raw.assert_not_called()
        self.assertEqual(self.seen, [])
        self.assertIn("暂停", self.keys.source_button.text())

    def test_registration_failure_leaves_filter_paused(self):
        self.register.return_value = False
        self.keys.source_button.click()
        self.assertIn("暂停", self.keys.source_button.text())
        self.keys._message(1)
        self.generic()
        self.raw.assert_not_called()
        self.assertEqual(self.seen, [])
