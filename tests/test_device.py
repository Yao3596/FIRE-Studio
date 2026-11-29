import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector.device import detect_transports


class DetectTransportsTests(unittest.TestCase):
    def detect_from(self, stdout):
        with patch("subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, stdout, "")
            return {result["transport"]: result for result in detect_transports()}

    def test_single_object_reports_receiver_presence_only(self):
        instance_id = r"hid\vid_05ac&pid_024f&mi_03\8&1234&0&0000"
        results = self.detect_from(json.dumps({"InstanceId": instance_id}))
        self.assertEqual(results["2.4g"], {
            "transport": "2.4g",
            "present": True,
            "meaning": "receiver_present_only",
            "instance_ids": [instance_id],
        })
        self.assertFalse(results["usb"]["present"])

    def test_multiple_objects_detect_usb_and_both_receiver_instance_ids(self):
        usb = r"HID\VID_0C45&PID_800A&MI_00&COL01\8&1234&0&0000"
        receiver_usb = r"USB\VID_05AC&PID_024F&MI_03\7&1234&0&0003"
        receiver_hid = r"HID\VID_05AC&PID_024F&MI_03\8&1234&0&0000"
        ids = [usb, receiver_usb, receiver_hid]
        results = self.detect_from(json.dumps([{"InstanceId": value} for value in ids]))
        self.assertEqual(results["usb"], {
            "transport": "usb",
            "present": True,
            "meaning": "keyboard_interface_present",
            "instance_ids": [usb],
        })
        self.assertTrue(results["2.4g"]["present"])
        self.assertCountEqual(results["2.4g"]["instance_ids"], [receiver_usb, receiver_hid])

    def test_unrelated_receivers_and_inexact_tokens_are_ignored(self):
        ids = [
            r"HID\VID_258A&PID_002F&MI_03\8&1234&0&0000",
            r"HID\VID_05AC&PID_024F&MI_02\8&1234&0&0000",
            r"HID\VID_05AC&PID_024F&MI_030\8&1234&0&0000",
            r"HID\VID_05AC&PID_024FF&MI_03\8&1234&0&0000",
            r"HID\VID_005AC&PID_024F&MI_03\8&1234&0&0000",
            r"HID\VID_0C45&PID_800A&MI_01\8&1234&0&0000",
            r"HID\DEVICE\VID_05AC&PID_024F&MI_03",
        ]
        results = self.detect_from(json.dumps([{"InstanceId": value} for value in ids]))
        for result in results.values():
            self.assertFalse(result["present"])
            self.assertEqual(result["instance_ids"], [])

    def test_empty_powershell_outputs_report_both_transports_absent(self):
        for stdout in ("", " \r\n", "null", "[]"):
            with self.subTest(stdout=stdout):
                results = self.detect_from(stdout)
                self.assertEqual(set(results), {"usb", "2.4g"})
                for result in results.values():
                    self.assertFalse(result["present"])
                    self.assertEqual(result["instance_ids"], [])

    def test_invalid_json_is_reported_as_an_enumeration_error(self):
        with self.assertRaisesRegex(RuntimeError, "JSON"):
            self.detect_from("unexpected output")

    def test_powershell_failure_is_reported_as_an_enumeration_error(self):
        with patch("subprocess.run", side_effect=subprocess.CalledProcessError(
            1, ["powershell.exe"], stderr="PnP access denied"
        )):
            with self.assertRaisesRegex(RuntimeError, "PnP access denied"):
                detect_transports()
