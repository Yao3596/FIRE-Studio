import io
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from trial_mode import main


SAVED = {
    "active_light": {
        "profile": 1, "mode": 2, "color_value": 255, "colorful": 1,
        "brightness": 5, "speed": 3, "direction": 0,
    },
    "lights": [
        {
            "profile": 1, "mode": 1, "color_value": 255, "colorful": 1,
            "brightness": 5, "speed": 3, "direction": 0,
        },
    ],
}


class TrialModeCliTests(unittest.TestCase):
    def test_no_trial_flag_never_opens_hardware(self):
        out = io.StringIO()
        with patch("trial_mode.find_wired_control_path") as find_path:
            code = main(["--mode", "1", "--db", "dummy.db"], stdout=out, stderr=io.StringIO())
        self.assertEqual(code, 1)
        self.assertIn("--trial", out.getvalue())
        find_path.assert_not_called()

    def test_oem_running_blocks_hardware(self):
        err = io.StringIO()
        with patch("trial_mode.is_oem_running", return_value=True), patch(
            "trial_mode.find_wired_control_path"
        ) as find_path:
            code = main(["--trial", "--mode", "1", "--db", "dummy.db"], stdout=io.StringIO(), stderr=err)
        self.assertEqual(code, 1)
        self.assertIn("DeviceDriver.exe", err.getvalue())
        find_path.assert_not_called()

    def test_changed_active_mode_blocks_hardware(self):
        saved = {**SAVED, "active_light": {**SAVED["active_light"], "mode": 3}}
        with patch("trial_mode.is_oem_running", return_value=False), patch(
            "trial_mode.read_saved_profiles", return_value=saved
        ), patch("trial_mode.find_wired_control_path") as find_path:
            code = main(["--trial", "--mode", "1", "--db", "dummy.db"], stdout=io.StringIO(), stderr=io.StringIO())
        self.assertEqual(code, 1)
        find_path.assert_not_called()

    def test_missing_or_different_target_row_blocks_hardware(self):
        cases = [
            {**SAVED, "lights": []},
            {**SAVED, "lights": [{**SAVED["lights"][0], "brightness": 4}]},
        ]
        for saved in cases:
            with self.subTest(saved=saved), patch("trial_mode.is_oem_running", return_value=False), patch(
                "trial_mode.read_saved_profiles", return_value=saved
            ), patch("trial_mode.find_wired_control_path") as find_path:
                code = main(["--trial", "--mode", "1", "--db", "dummy.db"], stdout=io.StringIO(), stderr=io.StringIO())
            self.assertEqual(code, 1)
            find_path.assert_not_called()

    def test_success_reports_only_transport_result_and_visual_check(self):
        out = io.StringIO()
        with patch("trial_mode.is_oem_running", return_value=False), patch(
            "trial_mode.read_saved_profiles", return_value=SAVED
        ), patch("trial_mode.find_wired_control_path", return_value="hid-path"), patch(
            "trial_mode.WiredControl", return_value=nullcontext(object())
        ), patch("trial_mode.run_mode_trial", return_value={
            "target_errors": [], "restore_errors": [], "interrupted": False,
            "restore_sequence_ok": True,
        }) as trial:
            code = main(["--trial", "--mode", "1", "--db", "dummy.db"], stdout=out, stderr=io.StringIO())
        self.assertEqual(code, 0)
        self.assertIn("恢复报文", out.getvalue())
        self.assertIn("目视确认", out.getvalue())
        self.assertNotIn("已恢复", out.getvalue())
        trial.assert_called_once()
        self.assertEqual(trial.call_args.args[1], 1)

    def test_restore_failure_is_prominent(self):
        err = io.StringIO()
        with patch("trial_mode.is_oem_running", return_value=False), patch(
            "trial_mode.read_saved_profiles", return_value=SAVED
        ), patch("trial_mode.find_wired_control_path", return_value="hid-path"), patch(
            "trial_mode.WiredControl", return_value=nullcontext(object())
        ), patch("trial_mode.run_mode_trial", return_value={
            "target_errors": [], "restore_errors": ["USB disconnected"], "interrupted": False,
            "restore_sequence_ok": False,
        }):
            code = main(["--trial", "--mode", "1", "--db", "dummy.db"], stdout=io.StringIO(), stderr=err)
        self.assertEqual(code, 2)
        self.assertIn("恢复失败", err.getvalue())
        self.assertIn("原厂软件", err.getvalue())


if __name__ == "__main__":
    unittest.main()
