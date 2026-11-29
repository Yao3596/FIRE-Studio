import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from plan_lighting import main


SAVED = {
    "source": "software_database",
    "active_profile": {"profile": 1, "name": "我的专属配置 1"},
    "active_light": {
        "mode": 2,
        "color_value": 255,
        "colorful": 1,
        "brightness": 5,
        "speed": 3,
        "direction": 0,
    },
}


class PlanLightingTests(unittest.TestCase):
    def test_plans_current_saved_light_without_hardware_write(self):
        out = io.StringIO()
        with patch("plan_lighting.read_saved_profiles", return_value=SAVED):
            code = main(["--db", "dummy.db"], stdout=out, stderr=io.StringIO())

        self.assertEqual(code, 0)
        plan = json.loads(out.getvalue())
        self.assertIn("status", plan)
        self.assertEqual(plan["status"], "offline_unverified")
        self.assertEqual(plan["source"], "software_database")
        self.assertFalse(plan["hardware_write"])
        self.assertEqual(plan["original"]["brightness"], 5)
        self.assertEqual(plan["proposed"]["brightness"], 5)
        self.assertEqual(len(plan["reports"]), 5)
        self.assertTrue(all(len(bytes.fromhex(item["hex"])) == 65 for item in plan["reports"]))

    def test_brightness_override_changes_only_proposed_value(self):
        out = io.StringIO()
        with patch("plan_lighting.read_saved_profiles", return_value=SAVED):
            code = main(["--brightness", "4", "--db", "dummy.db"], stdout=out, stderr=io.StringIO())

        self.assertEqual(code, 0)
        plan = json.loads(out.getvalue())
        self.assertIn("original", plan)
        self.assertEqual(plan["original"]["brightness"], 5)
        self.assertEqual(plan["proposed"]["brightness"], 4)
        self.assertEqual(bytes.fromhex(plan["reports"][2]["hex"])[10], 4)
        self.assertEqual(SAVED["active_light"]["brightness"], 5)

    def test_no_active_light_is_an_error(self):
        out = io.StringIO()
        err = io.StringIO()
        saved = {**SAVED, "active_light": None}
        with patch("plan_lighting.read_saved_profiles", return_value=saved):
            code = main(["--db", "dummy.db"], stdout=out, stderr=err)

        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("启用灯效", err.getvalue())

    def test_out_of_range_brightness_is_rejected(self):
        out = io.StringIO()
        err = io.StringIO()
        with patch("plan_lighting.read_saved_profiles", return_value=SAVED):
            code = main(["--brightness", "6", "--db", "dummy.db"], stdout=out, stderr=err)

        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("brightness", err.getvalue())

    def test_override_does_not_hide_invalid_saved_brightness(self):
        out = io.StringIO()
        err = io.StringIO()
        saved = {**SAVED, "active_light": {**SAVED["active_light"], "brightness": 99}}
        with patch("plan_lighting.read_saved_profiles", return_value=saved):
            code = main(["--brightness", "4", "--db", "dummy.db"], stdout=out, stderr=err)

        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("brightness", err.getvalue())

    def test_override_rejects_non_json_saved_brightness_cleanly(self):
        out = io.StringIO()
        err = io.StringIO()
        saved = {**SAVED, "active_light": {**SAVED["active_light"], "brightness": b"\x05"}}
        with patch("plan_lighting.read_saved_profiles", return_value=saved):
            code = main(["--brightness", "4", "--db", "dummy.db"], stdout=out, stderr=err)

        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("brightness", err.getvalue())


if __name__ == "__main__":
    unittest.main()
