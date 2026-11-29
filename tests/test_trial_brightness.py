import io
import subprocess
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from trial_brightness import is_oem_running, main


SAVED = {
    "source": "software_database",
    "active_light": {
        "mode": 2,
        "color_value": 255,
        "colorful": 1,
        "brightness": 5,
        "speed": 3,
        "direction": 0,
    },
}


class TrialCliTests(unittest.TestCase):
    def test_process_guard_recognizes_only_the_oem_executable(self):
        running = subprocess.CompletedProcess([], 0, '"DeviceDriver.exe","33284","Console"\n', "")
        absent = subprocess.CompletedProcess([], 0, "INFO: No tasks are running which match the specified criteria.\n", "")
        with patch("trial_brightness.subprocess.run", return_value=running):
            self.assertTrue(is_oem_running())
        with patch("trial_brightness.subprocess.run", return_value=absent):
            self.assertFalse(is_oem_running())

    def test_process_guard_rejects_empty_or_unexpected_success_output(self):
        for output in ("", '"Other.exe","123","Console"\n', "unexpected output\n"):
            with self.subTest(output=output), patch(
                "trial_brightness.subprocess.run",
                return_value=subprocess.CompletedProcess([], 0, output, ""),
            ):
                with self.assertRaisesRegex(RuntimeError, "无法确认"):
                    is_oem_running()

    def test_process_guard_fails_closed_when_tasklist_fails(self):
        failure = subprocess.CompletedProcess([], 1, "", "access denied")
        with patch("trial_brightness.subprocess.run", return_value=failure):
            with self.assertRaisesRegex(RuntimeError, "access denied"):
                is_oem_running()

    def test_no_trial_flag_never_opens_hardware(self):
        out = io.StringIO()
        with patch("trial_brightness.find_wired_control_path") as find_path, patch(
            "trial_brightness.WiredControl"
        ) as backend:
            code = main(["--brightness", "4", "--db", "dummy.db"], stdout=out, stderr=io.StringIO())

        self.assertEqual(code, 1)
        self.assertIn("--trial", out.getvalue())
        find_path.assert_not_called()
        backend.assert_not_called()

    def test_oem_process_running_blocks_hardware_access(self):
        err = io.StringIO()
        with patch("trial_brightness.is_oem_running", return_value=True), patch(
            "trial_brightness.find_wired_control_path"
        ) as find_path:
            code = main(["--trial", "--brightness", "4", "--db", "dummy.db"], stdout=io.StringIO(), stderr=err)

        self.assertEqual(code, 1)
        self.assertIn("DeviceDriver.exe", err.getvalue())
        find_path.assert_not_called()

    def test_success_reports_restoration(self):
        out = io.StringIO()
        with patch("trial_brightness.is_oem_running", return_value=False), patch(
            "trial_brightness.read_saved_profiles", return_value=SAVED
        ), patch("trial_brightness.find_wired_control_path", return_value="hid-path"), patch(
            "trial_brightness.WiredControl", return_value=nullcontext(object())
        ), patch("trial_brightness.run_trial", return_value={
            "target_errors": [], "restore_errors": [], "interrupted": False, "restore_sequence_ok": True
        }):
            code = main(["--trial", "--brightness", "4", "--db", "dummy.db"], stdout=out, stderr=io.StringIO())

        self.assertEqual(code, 0)
        self.assertIn("恢复报文", out.getvalue())
        self.assertIn("目视确认", out.getvalue())
        self.assertNotIn("原值已恢复", out.getvalue())

    def test_restoration_failure_is_prominent(self):
        err = io.StringIO()
        with patch("trial_brightness.is_oem_running", return_value=False), patch(
            "trial_brightness.read_saved_profiles", return_value=SAVED
        ), patch("trial_brightness.find_wired_control_path", return_value="hid-path"), patch(
            "trial_brightness.WiredControl", return_value=nullcontext(object())
        ), patch("trial_brightness.run_trial", return_value={
            "target_errors": [], "restore_errors": ["USB disconnected"], "interrupted": False, "restore_sequence_ok": False
        }):
            code = main(["--trial", "--brightness", "4", "--db", "dummy.db"], stdout=io.StringIO(), stderr=err)

        self.assertEqual(code, 2)
        self.assertIn("恢复失败", err.getvalue())
        self.assertIn("原厂软件", err.getvalue())

    def test_invalid_saved_brightness_blocks_hardware_access(self):
        saved = {**SAVED, "active_light": {**SAVED["active_light"], "brightness": 99}}
        err = io.StringIO()
        with patch("trial_brightness.is_oem_running", return_value=False), patch(
            "trial_brightness.read_saved_profiles", return_value=saved
        ), patch("trial_brightness.find_wired_control_path") as find_path:
            code = main(["--trial", "--brightness", "4", "--db", "dummy.db"], stdout=io.StringIO(), stderr=err)

        self.assertEqual(code, 1)
        self.assertIn("brightness", err.getvalue())
        find_path.assert_not_called()


if __name__ == "__main__":
    unittest.main()
