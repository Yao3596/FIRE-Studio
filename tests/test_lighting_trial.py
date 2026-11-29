import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector.lighting_trial import run_mode_trial, run_trial


ORIGINAL = {
    "mode": 2,
    "color_value": 255,
    "colorful": 1,
    "brightness": 5,
    "speed": 3,
    "direction": 0,
}


class RecordingTransport:
    def __init__(self, ack_values=None):
        self.reports = []
        self.ack_values = iter(ack_values if ack_values is not None else [1] * 6)

    def set_feature(self, report):
        self.reports.append(report)

    def get_feature(self):
        response = bytearray(65)
        response[4] = next(self.ack_values)
        return bytes(response)


class LightingTrialTests(unittest.TestCase):
    def test_mode_trial_changes_only_mode_and_restores_after_five_seconds(self):
        transport = RecordingTransport()
        sleeps = []

        result = run_mode_trial(ORIGINAL, 1, transport, sleep=sleeps.append)

        self.assertEqual(len(transport.reports), 10)
        self.assertEqual(transport.reports[2][1], 1)
        self.assertEqual(transport.reports[7][1], 2)
        target_reports = b"".join(transport.reports[:5])
        restore_reports = b"".join(transport.reports[5:])
        differing_positions = [
            index for index, (target, original) in enumerate(zip(target_reports, restore_reports))
            if target != original
        ]
        self.assertEqual(differing_positions, [2 * 65 + 1])
        self.assertEqual(sleeps, [0.035] * 8 + [5.0] + [0.035] * 8)
        self.assertEqual(result["target_errors"], [])
        self.assertEqual(result["restore_errors"], [])
        self.assertTrue(result["restore_sequence_ok"])

    def test_mode_trial_restores_after_target_write_error(self):
        class FailModeWrite(RecordingTransport):
            def set_feature(self, report):
                super().set_feature(report)
                if len(self.reports) == 3:
                    raise OSError("mode write failed")

        transport = FailModeWrite()

        result = run_mode_trial(ORIGINAL, 1, transport, hold_seconds=0, sleep=lambda _: None)

        self.assertEqual(len(transport.reports), 10)
        self.assertEqual(transport.reports[7][1], 2)
        self.assertEqual(len(result["target_errors"]), 1)
        self.assertTrue(result["restore_sequence_ok"])

    def test_mode_trial_restores_after_interrupt_during_hold(self):
        transport = RecordingTransport()

        def interrupt_hold(seconds):
            if seconds == 5.0:
                raise KeyboardInterrupt

        result = run_mode_trial(ORIGINAL, 1, transport, sleep=interrupt_hold)

        self.assertEqual(len(transport.reports), 10)
        self.assertEqual(transport.reports[7][1], 2)
        self.assertTrue(result["interrupted"])
        self.assertTrue(result["restore_sequence_ok"])

    def test_mode_trial_rejects_invalid_or_unchanged_mode_before_write(self):
        transport = RecordingTransport()

        with self.assertRaisesRegex(ValueError, "mode"):
            run_mode_trial(ORIGINAL, 20, transport, sleep=lambda _: None)
        with self.assertRaisesRegex(ValueError, "mode"):
            run_mode_trial(ORIGINAL, 2, transport, sleep=lambda _: None)

        self.assertEqual(transport.reports, [])

    def test_successful_trial_sends_target_then_original_and_checks_acks(self):
        transport = RecordingTransport()
        sleeps = []

        result = run_trial(ORIGINAL, 4, transport, hold_seconds=3.0, sleep=sleeps.append)

        self.assertEqual(len(transport.reports), 10)
        self.assertEqual([r[1:3] for r in transport.reports[:2]], [b"\x04\x18", b"\x04\x13"])
        self.assertEqual(transport.reports[2][10], 4)
        self.assertEqual(transport.reports[7][10], 5)
        self.assertEqual(transport.reports[4][1:3], b"\x04\xf0")
        self.assertEqual(transport.reports[9][1:3], b"\x04\xf0")
        self.assertEqual(sleeps, [0.035] * 8 + [3.0] + [0.035] * 8)
        self.assertEqual(result["target_errors"], [])
        self.assertEqual(result["restore_errors"], [])
        self.assertFalse(result["interrupted"])
        self.assertTrue(result["restore_sequence_ok"])

    def test_bad_target_ack_still_sends_full_restore_sequence(self):
        transport = RecordingTransport([0, 1, 1, 1, 1, 1])

        result = run_trial(ORIGINAL, 4, transport, hold_seconds=0, sleep=lambda _: None)

        self.assertEqual(len(transport.reports), 10)
        self.assertEqual(len(result["target_errors"]), 1)
        self.assertEqual(result["restore_errors"], [])
        self.assertTrue(result["restore_sequence_ok"])

    def test_keyboard_interrupt_during_hold_still_restores(self):
        transport = RecordingTransport()

        def interrupt_hold(seconds):
            if seconds == 3.0:
                raise KeyboardInterrupt

        result = run_trial(ORIGINAL, 4, transport, hold_seconds=3.0, sleep=interrupt_hold)

        self.assertEqual(len(transport.reports), 10)
        self.assertEqual(transport.reports[7][10], 5)
        self.assertTrue(result["interrupted"])
        self.assertTrue(result["restore_sequence_ok"])

    def test_restore_ack_failure_is_reported(self):
        transport = RecordingTransport([1, 1, 1, 0, 1, 1])

        result = run_trial(ORIGINAL, 4, transport, hold_seconds=0, sleep=lambda _: None)

        self.assertEqual(len(transport.reports), 10)
        self.assertEqual(result["target_errors"], [])
        self.assertEqual(len(result["restore_errors"]), 1)
        self.assertFalse(result["restore_sequence_ok"])

    def test_invalid_target_sends_nothing(self):
        transport = RecordingTransport()

        with self.assertRaisesRegex(ValueError, "brightness"):
            run_trial(ORIGINAL, 6, transport, sleep=lambda _: None)

        self.assertEqual(transport.reports, [])

    def test_unchanged_brightness_sends_nothing(self):
        transport = RecordingTransport()

        with self.assertRaisesRegex(ValueError, "brightness"):
            run_trial(ORIGINAL, 5, transport, sleep=lambda _: None)

        self.assertEqual(transport.reports, [])

    def test_target_write_error_is_recorded_and_restore_still_runs(self):
        class FailOneWrite(RecordingTransport):
            def set_feature(self, report):
                super().set_feature(report)
                if len(self.reports) == 3:
                    raise OSError("USB write failed")

        transport = FailOneWrite()
        result = run_trial(ORIGINAL, 4, transport, hold_seconds=0, sleep=lambda _: None)

        self.assertEqual(len(transport.reports), 10)
        self.assertEqual(len(result["target_errors"]), 1)
        self.assertEqual(result["restore_errors"], [])
        self.assertTrue(result["restore_sequence_ok"])


if __name__ == "__main__":
    unittest.main()
