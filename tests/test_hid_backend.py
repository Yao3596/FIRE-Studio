"""Contract tests for the wired FIRE-100 HID boundary."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector.hid_backend import WiredControl, find_wired_control_path


WIRED = r"\\?\hid#vid_0c45&pid_800a&mi_03#8&control#{guid}"
KEYBOARD = r"\\?\hid#vid_0c45&pid_800a&mi_00#8&keyboard#{guid}\kbd"
SCREEN = r"\\?\hid#vid_0c45&pid_800a&mi_02#8&screen#{guid}"
RECEIVER = r"\\?\hid#vid_05ac&pid_024f&mi_03#8&receiver#{guid}"


class FakeApi:
    """The external Windows API boundary; all selection logic stays real."""

    def __init__(self, descriptions=None):
        self.descriptions = descriptions or {}
        self.paths = list(self.descriptions)
        self.calls = []
        self.response = bytes([0, 1]) + bytes(63)
        self.error = None

    def enumerate_hid_paths(self):
        if self.error == "enumerate":
            raise OSError(5, "enumeration denied")
        return self.paths

    def describe(self, path):
        self.calls.append(("describe", path))
        if self.error == "describe":
            raise OSError(5, "metadata denied")
        return self.descriptions[path]

    def open_control(self, path):
        self.calls.append(("open", path))
        if self.error == "open":
            raise OSError(5, "open denied")
        return 42

    def close(self, handle):
        self.calls.append(("close", handle))

    def set_feature(self, handle, report):
        self.calls.append(("set", handle, report))
        if self.error == "set":
            raise OSError(5, "set denied")

    def get_feature(self, handle):
        self.calls.append(("get", handle))
        if self.error == "get":
            raise OSError(5, "get denied")
        return self.response


class FindWiredControlPathTests(unittest.TestCase):
    def test_selects_only_wired_mi03_control_collection(self):
        api = FakeApi({
            KEYBOARD: (0x0C45, 0x800A, 0x0001, 0x0006, 0),
            SCREEN: (0x0C45, 0x800A, 0xFF68, 0x0061, 0),
            RECEIVER: (0x05AC, 0x024F, 0xFF60, 0x0061, 0),
            WIRED: (0x0C45, 0x800A, 0xFF13, 0x0001, 65),
        })

        self.assertEqual(find_wired_control_path(_api=api), WIRED)
        self.assertEqual(api.calls, [("describe", WIRED)])

    def test_rejects_wrong_attributes_usage_and_report_length(self):
        wrong = {
            WIRED + "wrongvid": (0x05AC, 0x800A, 0xFF13, 0x0001, 65),
            WIRED + "wrongpid": (0x0C45, 0x024F, 0xFF13, 0x0001, 65),
            WIRED + "wrongpage": (0x0C45, 0x800A, 0xFF68, 0x0001, 65),
            WIRED + "wrongusage": (0x0C45, 0x800A, 0xFF13, 0x0061, 65),
            WIRED + "wronglength": (0x0C45, 0x800A, 0xFF13, 0x0001, 64),
        }
        with self.assertRaisesRegex(RuntimeError, "not found"):
            find_wired_control_path(_api=FakeApi(wrong))

    def test_rejects_matching_caps_on_wrong_interface(self):
        api = FakeApi({SCREEN: (0x0C45, 0x800A, 0xFF13, 0x0001, 65)})
        with self.assertRaisesRegex(RuntimeError, "not found"):
            find_wired_control_path(_api=api)
        self.assertEqual(api.calls, [])

    def test_rejects_ambiguous_exact_matches(self):
        api = FakeApi({
            WIRED: (0x0C45, 0x800A, 0xFF13, 0x0001, 65),
            WIRED.replace("control", "second"): (0x0C45, 0x800A, 0xFF13, 0x0001, 65),
        })
        with self.assertRaisesRegex(RuntimeError, "multiple"):
            find_wired_control_path(_api=api)

    def test_reports_enumeration_and_metadata_errors(self):
        api = FakeApi({WIRED: (0x0C45, 0x800A, 0xFF13, 0x0001, 65)})
        api.error = "enumerate"
        with self.assertRaisesRegex(RuntimeError, "enumeration"):
            find_wired_control_path(_api=api)
        api.error = "describe"
        with self.assertRaisesRegex(RuntimeError, "metadata"):
            find_wired_control_path(_api=api)


class WiredControlTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeApi({WIRED: (0x0C45, 0x800A, 0xFF13, 0x0001, 65)})

    def test_context_does_not_send_automatically_and_always_closes(self):
        with WiredControl(WIRED, _api=self.api):
            self.assertEqual(self.api.calls, [("describe", WIRED), ("open", WIRED)])
        self.assertEqual(self.api.calls[-1], ("close", 42))

    def test_set_feature_requires_65_bytes_and_report_id_zero(self):
        valid = bytes([0, 3]) + bytes(63)
        with WiredControl(WIRED, _api=self.api) as control:
            with self.assertRaises(ValueError):
                control.set_feature(valid[:-1])
            with self.assertRaises(ValueError):
                control.set_feature(bytes([1]) + valid[1:])
            self.assertFalse(any(call[0] == "set" for call in self.api.calls))
            control.set_feature(valid)
        self.assertIn(("set", 42, valid), self.api.calls)

    def test_get_feature_returns_full_report_and_rejects_malformed_response(self):
        with WiredControl(WIRED, _api=self.api) as control:
            self.assertEqual(control.get_feature(), self.api.response)
            self.api.response = bytes(64)
            with self.assertRaises(OSError):
                control.get_feature()
            self.api.response = bytes([1]) + bytes(64)
            with self.assertRaises(OSError):
                control.get_feature()

    def test_wrong_collection_is_rejected_before_open(self):
        self.api.descriptions[WIRED] = (0x0C45, 0x800A, 0xFF68, 0x0061, 65)
        with self.assertRaisesRegex(RuntimeError, "control collection"):
            with WiredControl(WIRED, _api=self.api):
                pass
        self.assertFalse(any(call[0] == "open" for call in self.api.calls))

    def test_api_failure_still_closes_open_handle(self):
        self.api.error = "set"
        with self.assertRaises(OSError):
            with WiredControl(WIRED, _api=self.api) as control:
                control.set_feature(bytes(65))
        self.assertEqual(self.api.calls[-1], ("close", 42))


if __name__ == "__main__":
    unittest.main()
