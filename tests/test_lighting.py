from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector.lighting import build_lighting_reports


_CURRENT_SETTINGS = {
    "mode": 2,
    "color_value": 255,
    "colorful": 1,
    "brightness": 5,
    "speed": 3,
    "direction": 0,
}


class BuildLightingReportsTests(unittest.TestCase):
    def test_exact_current_reports_and_ack_flags(self):
        reports = build_lighting_reports(_CURRENT_SETTINGS)

        self.assertEqual(reports, [
            {"name": "start", "report": bytes.fromhex("00 04 18") + bytes(62), "expect_ack": True},
            {
                "name": "initialize",
                "report": bytes.fromhex("00 04 13 00 00 00 00 00 00 01") + bytes(55),
                "expect_ack": True,
            },
            {
                "name": "lighting_data",
                "report": bytes.fromhex("00 02 FF 00 00 00 00 00 00 01 05 03 00 00 00 AA 55") + bytes(48),
                "expect_ack": False,
            },
            {"name": "apply", "report": bytes.fromhex("00 04 02") + bytes(62), "expect_ack": True},
            {"name": "end", "report": bytes.fromhex("00 04 F0") + bytes(62), "expect_ack": False},
        ])

    def test_brightness_four_changes_only_the_data_report_brightness_byte(self):
        original = build_lighting_reports(_CURRENT_SETTINGS)
        dimmed = build_lighting_reports(dict(_CURRENT_SETTINGS, brightness=4))
        data_report = original[2]["report"]
        original[2]["report"] = data_report[:10] + b"\x04" + data_report[11:]
        self.assertEqual(dimmed, original)

    def test_multi_byte_color_is_little_endian_and_setting_offsets_are_independent(self):
        reports = build_lighting_reports({
            "mode": 19,
            "color_value": 0x123456,
            "colorful": 0,
            "brightness": 0,
            "speed": 5,
            "direction": 255,
        })
        self.assertEqual(
            reports[2]["report"],
            bytes.fromhex("00 13 56 34 12 00 00 00 00 00 00 05 FF 00 00 AA 55") + bytes(48),
        )

    def test_every_required_field_must_be_present(self):
        for field in _CURRENT_SETTINGS:
            with self.subTest(field=field):
                settings = _CURRENT_SETTINGS.copy()
                del settings[field]
                with self.assertRaisesRegex(ValueError, field):
                    build_lighting_reports(settings)

    def test_invalid_inputs_are_rejected_before_encoding(self):
        for field, upper_bound in {
            "mode": 19,
            "color_value": 0xFFFFFF,
            "colorful": 1,
            "brightness": 5,
            "speed": 5,
            "direction": 255,
        }.items():
            for value in (-1, upper_bound + 1, True, 1.0, "1", None):
                with self.subTest(field=field, value=value):
                    with self.assertRaisesRegex(ValueError, field):
                        build_lighting_reports(dict(_CURRENT_SETTINGS, **{field: value}))
