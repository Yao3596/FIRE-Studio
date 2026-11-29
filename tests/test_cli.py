import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector.cli import main


DEVICE_RESULT = [
    {
        "transport": "usb",
        "present": False,
        "meaning": "keyboard_interface_present",
        "instance_ids": [],
    },
    {
        "transport": "2.4g",
        "present": True,
        "meaning": "receiver_present_only",
        "instance_ids": ["HID\\VID_05AC&PID_024F&MI_03\\example"],
    },
]

PROFILE_RESULT = {
    "source": "software_database",
    "profiles": [
        {"profile": 1, "name": "我的专属配置 1", "status": 1},
        {"profile": 2, "name": "备用档案", "status": 0},
    ],
    "active_profile": {"profile": 1, "name": "我的专属配置 1", "status": 1},
    "config": {"fn_switch": "1"},
    "active_light": {"mode": 2, "name": "522", "label": "单点亮", "brightness": 5},
    "lights": [{"mode": 2, "name": "522", "label": "单点亮", "brightness": 5}],
}


class CliTests(unittest.TestCase):
    def test_json_identifies_device_and_saved_config_sources(self):
        out = io.StringIO()
        err = io.StringIO()
        with patch("fire100_inspector.cli.detect_transports", return_value=DEVICE_RESULT), patch(
            "fire100_inspector.cli.read_saved_profiles", return_value=PROFILE_RESULT
        ):
            code = main(["--json", "--db", "dummy.db"], stdout=out, stderr=err)

        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertIn("device", payload)
        self.assertEqual(payload["device"]["source"], "windows_pnp")
        self.assertEqual(payload["device"]["transports"][1]["meaning"], "receiver_present_only")
        self.assertEqual(payload["saved_configuration"]["source"], "software_database")
        self.assertEqual(payload["saved_configuration"]["active_light"]["label"], "单点亮")
        self.assertEqual(payload["errors"], [])
        self.assertEqual(err.getvalue(), "")

    def test_text_does_not_present_saved_profile_as_live_device_state(self):
        out = io.StringIO()
        with patch("fire100_inspector.cli.detect_transports", return_value=DEVICE_RESULT), patch(
            "fire100_inspector.cli.read_saved_profiles", return_value=PROFILE_RESULT
        ):
            code = main(["--db", "dummy.db"], stdout=out, stderr=io.StringIO())

        self.assertEqual(code, 0)
        self.assertIn("2.4G 接收器", out.getvalue())
        self.assertIn("原厂软件保存的配置", out.getvalue())
        self.assertIn("单点亮", out.getvalue())
        self.assertIn("备用档案", out.getvalue())
        self.assertNotIn("设备实时配置", out.getvalue())

    def test_json_can_be_redirected_to_a_cp1252_stream(self):
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
        with patch("fire100_inspector.cli.detect_transports", return_value=DEVICE_RESULT), patch(
            "fire100_inspector.cli.read_saved_profiles", return_value=PROFILE_RESULT
        ):
            code = main(["--json", "--db", "dummy.db"], stdout=out, stderr=io.StringIO())

        out.flush()
        payload = json.loads(raw.getvalue().decode("cp1252"))
        self.assertEqual(code, 0)
        self.assertEqual(payload["saved_configuration"]["active_light"]["label"], "单点亮")

    def test_missing_database_still_reports_device(self):
        out = io.StringIO()
        err = io.StringIO()
        with patch("fire100_inspector.cli.detect_transports", return_value=DEVICE_RESULT), patch(
            "fire100_inspector.cli.read_saved_profiles", side_effect=FileNotFoundError("missing")
        ):
            code = main(["--db", "missing.db"], stdout=out, stderr=err)

        self.assertEqual(code, 0)
        self.assertIn("2.4G 接收器", out.getvalue())
        self.assertIn("配置库读取失败", err.getvalue())

    def test_both_sources_failing_returns_nonzero(self):
        out = io.StringIO()
        with patch("fire100_inspector.cli.detect_transports", side_effect=RuntimeError("pnp failed")), patch(
            "fire100_inspector.cli.read_saved_profiles", side_effect=FileNotFoundError("db missing")
        ):
            code = main(["--json", "--db", "missing.db"], stdout=out, stderr=io.StringIO())

        self.assertEqual(code, 1)
        payload = json.loads(out.getvalue())
        self.assertIsNone(payload["device"])
        self.assertIsNone(payload["saved_configuration"])
        self.assertEqual(len(payload["errors"]), 2)


if __name__ == "__main__":
    unittest.main()
