"""Synthetic Feature replies only. No sound source or HID device is opened."""

import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector import music_transport as music
from fire100_inspector.music_style import MusicStyle
from fire100_inspector.palette import DEFAULT_COLORS, palette_blocks

USB = r"\\?\hid#vid_0c45&pid_800a&mi_03#8&control#{guid}"
RECEIVER = r"\\?\hid#vid_05ac&pid_024f&mi_03#8&receiver#{guid}"
READY = {"ready": True, "path": USB}
SNAPSHOT = {"mode": 2, "brightness": 5, "speed": 3, "color": None}
FULL = (6,) * 20
SILENT = (0,) * 20


def report(prefix):
    return bytes.fromhex(prefix).ljust(65, b"\0")


OK = [report("00 04 20 00 01"), report("00 04 02 00 01")]
RESTORE = [
    report("00 04 18 00 01"),
    report("00 04 13 00 01"),
    report("00 04 02 00 01 09 02"),
]


class MusicTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.check = stack.enter_context(
            patch.object(music.desktop, "_connection", return_value=READY)
        )
        self.control = stack.enter_context(patch.object(music.hid, "WiredControl"))
        self.port = self.control.return_value.__enter__.return_value
        self.port.get_feature.side_effect = OK + RESTORE
        self.sleep = stack.enter_context(patch.object(music.time, "sleep"))
        self.now = stack.enter_context(
            patch.object(music.time, "monotonic", return_value=0.0)
        )

    def tearDown(self):
        self.assertFalse(music.desktop._WRITE_LOCK.locked())

    def test_twenty_bands_address_factory_keys_bottom_up(self):
        self.assertEqual(len(music.spectrum_colors(SILENT)), 100)
        self.assertFalse(any(music.spectrum_colors(SILENT).values()))
        self.assertTrue(all(music.spectrum_colors(FULL).values()))
        self.assertEqual(
            list(music.spectrum_colors(FULL)), [key.index for key in music.KEYS]
        )
        levels = [0] * 20
        levels[0] = 2
        levels[6] = 1
        levels[19] = 4
        lit = {k for k, v in music.spectrum_colors(levels).items() if v}
        self.assertEqual(lit, {91, 73, 94, 123})
        for wrong in ([], [2] * 21, [7] * 20, [-1] * 20, [True] * 20, [0.1] * 20):
            with self.assertRaises(ValueError):
                music.spectrum_colors(wrong)

    def test_payload_contains_100_contiguous_index_rgb_records_and_zero_padding(self):
        colors = dict.fromkeys(music.spectrum_colors(FULL), 0x1234AB)
        blocks = music._color_blocks(colors)
        self.assertEqual(len(blocks), 8)
        self.assertTrue(all(len(packet) == 65 and packet[0] == 0 for packet in blocks))
        data = b"".join(packet[1:] for packet in blocks)
        self.assertEqual(data[:8], bytes.fromhex("01 12 34 AB 02 12 34 AB"))
        self.assertEqual(data[52:56], bytes.fromhex("70 12 34 AB"))
        self.assertEqual(data[396:400], bytes.fromhex("69 12 34 AB"))
        self.assertEqual(data[400:], bytes(112))

    def test_two_frames_only_restore_once_at_end_using_original_snapshot(self):
        snapshot = dict(SNAPSHOT)

        def frames():
            self.assertTrue(music.desktop._WRITE_LOCK.locked())
            yield FULL
            snapshot["mode"] = 1
            yield SILENT
            yield (3,) * 20

        self.port.get_feature.side_effect = OK * 2 + RESTORE
        self.assertEqual(
            music.stream_music(USB, frames(), snapshot), {"frames": 2, "restored": True}
        )
        writes = [args.args[0] for args in self.port.set_feature.call_args_list]
        self.assertEqual(len(writes), 25)
        for i in (0, 10):
            self.assertEqual(writes[i], report("00 04 20 00 00 00 00 00 00 08"))
            self.assertEqual(writes[i + 9], report("00 04 02"))
        self.assertEqual(
            writes[20:],
            [
                report("00 04 18"),
                report("00 04 13 00 00 00 00 00 00 01"),
                report("00 02 FF 00 00 00 00 00 00 01 05 03 00 00 00 AA 55"),
                report("00 04 02"),
                report("00 04 F0"),
            ],
        )
        self.assertEqual(self.port.get_feature.call_count, 7)
        self.assertEqual(self.sleep.call_args_list.count(call(0.002)), 16)
        self.assertEqual(self.sleep.call_args_list.count(call(0.005)), 8)
        self.check.assert_called()
        self.control.assert_called_once_with(USB)

    def test_temporary_palette_uses_exactly_one_confirmed_usb_burst(self):
        self.port.get_feature.side_effect = OK
        response = music.display_palette(USB, DEFAULT_COLORS)
        self.assertEqual(response, {"frames": 1, "restored": False})
        self.control.assert_called_once_with(USB)
        writes = [args.args[0] for args in self.port.set_feature.call_args_list]
        self.assertEqual(
            writes, [music._BEGIN, *palette_blocks(DEFAULT_COLORS), music._APPLY]
        )
        self.assertEqual(self.port.get_feature.call_count, 2)
        self.assertEqual(self.sleep.call_args_list.count(call(0.002)), 8)

    def test_palette_checks_input_device_and_exclusive_lock_before_write(self):
        for stops in ((), (1,), (False, 2), (0x1000000, 1), (-1, 0)):
            with self.assertRaises(ValueError):
                music.display_palette(USB, stops)
            with self.assertRaises(ValueError):
                music.stream_music(USB, [FULL], stops)
        with self.assertRaisesRegex(ValueError, "USB"):
            music.display_palette(RECEIVER, DEFAULT_COLORS)
        with (
            music.desktop._WRITE_LOCK,
            self.assertRaisesRegex(RuntimeError, "正在通信"),
        ):
            music.display_palette(USB, DEFAULT_COLORS)
        self.check.return_value = dict(READY, path="changed")
        with self.assertRaisesRegex(RuntimeError, "已变化"):
            music.display_palette(USB, DEFAULT_COLORS)
        self.check.return_value = {"ready": False, "error": "OEM"}
        with self.assertRaisesRegex(RuntimeError, "OEM"):
            music.display_palette(USB, DEFAULT_COLORS)
        self.control.assert_not_called()

    def test_palette_rejection_and_partial_burst_never_trigger_other_writes(self):
        busy = report("00 04 02 00 FF")
        self.port.get_feature.side_effect = [OK[0], busy, busy]
        with self.assertRaisesRegex(RuntimeError, "04 02.*FF"):
            music.display_palette(USB, DEFAULT_COLORS)
        self.assertEqual(self.port.set_feature.call_count, 11)
        self.port.reset_mock()
        self.port.get_feature.side_effect = OK
        self.port.set_feature.side_effect = [None, None, OSError("disconnect")]
        with self.assertRaisesRegex(RuntimeError, "配色.*2/8"):
            music.display_palette(USB, DEFAULT_COLORS)
        self.assertEqual(self.port.set_feature.call_count, 3)

    def test_custom_usb_spectrum_and_restoration_use_same_handle(self):
        self.port.get_feature.side_effect = OK * 2
        style = MusicStyle(palette="custom", stops=(0xAB12FF, 0x112233, 0x00FF00))
        result = music.stream_music(
            USB, [FULL], DEFAULT_COLORS, style_provider=lambda: style
        )
        self.assertEqual(result, {"frames": 1, "restored": True})
        self.control.assert_called_once_with(USB)
        writes = [c.args[0] for c in self.port.set_feature.call_args_list]
        self.assertEqual(len(writes), 20)
        self.assertEqual(writes[1][1:5], bytes.fromhex("01 AB 12 FF"))
        self.assertEqual(
            writes[1:9], list(music._color_blocks(music.spectrum_colors(FULL, style)))
        )
        self.assertEqual(
            writes[10:], [music._BEGIN, *palette_blocks(DEFAULT_COLORS), music._APPLY]
        )

    def test_temporary_restore_must_be_confirmed(self):
        self.port.get_feature.side_effect = [*OK, OK[0], report("00 04 02 00 02")]
        with self.assertRaisesRegex(RuntimeError, "未确认恢复"):
            music.stream_music(USB, [FULL], DEFAULT_COLORS)
        self.assertEqual(self.port.set_feature.call_count, 20)

    def test_only_final_double_ff_is_dropped_then_next_fresh_frame_counts(self):
        busy = report("00 04 02 00 FF")
        self.port.get_feature.side_effect = [OK[0], busy, busy, *OK, *RESTORE]
        progress = []
        result = music.stream_music(USB, [FULL, (1,) * 20], SNAPSHOT, progress.append)
        self.assertEqual(result, {"frames": 1, "restored": True, "rejected": 1})
        self.assertEqual(progress, [1])
        calls = [c.args[0] for c in self.port.set_feature.call_args_list]
        self.assertEqual(len(calls), 26)
        self.assertEqual(calls[11], music._BEGIN)
        self.assertNotEqual(calls[1], calls[12])

    def test_repeated_final_ff_stops_and_restores_only_after_complete_bursts(self):
        busy = report("00 04 02 00 FF")
        self.port.get_feature.side_effect = [OK[0], busy, busy] * 3 + RESTORE
        progress = []
        with self.assertRaisesRegex(RuntimeError, "连续 3 帧"):
            music.stream_music(USB, [FULL] * 6, SNAPSHOT, progress.append)
        self.assertEqual(progress, [])
        self.assertEqual(self.port.set_feature.call_count, 38)
        self.port.set_feature.assert_called_with(report("00 04 F0"))

    def test_echo_is_read_once_more_without_an_additional_write(self):
        self.port.get_feature.side_effect = [
            music._BEGIN,
            OK[0],
            music._APPLY,
            OK[1],
            *RESTORE,
        ]
        self.assertEqual(music.stream_music(USB, [FULL], SNAPSHOT)["frames"], 1)
        self.assertEqual(self.port.set_feature.call_count, 15)
        self.port.reset_mock()
        self.port.get_feature.side_effect = [music._BEGIN] * 2
        with self.assertRaisesRegex(RuntimeError, "状态 00"):
            music.stream_music(USB, [FULL], SNAPSHOT)
        self.assertEqual(self.port.set_feature.call_count, 1)

    def test_silent_or_empty_sources_do_not_write_or_restore(self):
        for frames in ([], [SILENT, SILENT]):
            self.assertEqual(
                music.stream_music(USB, frames, SNAPSHOT),
                {"frames": 0, "restored": False},
            )
        self.port.set_feature.assert_not_called()
        self.port.get_feature.assert_not_called()

    def test_usb_style_snapshots_change_real_records_before_next_frame(self):
        styles = iter(
            (
                MusicStyle(palette="solid", primary=0xA0F032, brightness=2),
                MusicStyle(palette="duo", primary=0xFF0000, secondary=0x0000FF),
                MusicStyle(effect="pulse", palette="solid", primary=0xF0C060),
                MusicStyle(palette="rainbow"),
            )
        )
        self.now.return_value = 2.0
        self.port.get_feature.side_effect = OK * 4 + RESTORE
        result = music.stream_music(
            USB, [FULL, FULL, (1,) * 20, FULL], SNAPSHOT, None, styles.__next__
        )
        self.assertEqual(result, {"frames": 4, "restored": True})
        writes = [c.args[0] for c in self.port.set_feature.call_args_list]
        self.assertEqual(len(writes), 45)

        def decoded(frame):
            data = b"".join(
                block[1:] for block in writes[10 * frame + 1 : 10 * frame + 9]
            )
            self.assertEqual(data[400:], bytes(112))
            return {
                data[i]: int.from_bytes(data[i + 1 : i + 4], "big")
                for i in range(0, 400, 4)
            }

        self.assertEqual(set(decoded(0).values()), {0x406014})
        self.assertEqual(decoded(1)[1], 0xFF0000)
        self.assertEqual(decoded(1)[123], 0x0000FF)
        self.assertEqual(set(decoded(2).values()), {0x282010})
        self.assertEqual(decoded(3)[1], 0x00FF00)
        self.assertEqual(writes[-1], report("00 04 F0"))

    def test_invalid_style_provider_restores_last_completed_frame(self):
        styles = iter((MusicStyle(), {}))
        with self.assertRaisesRegex(TypeError, "样式"):
            music.stream_music(
                USB, [FULL, FULL], SNAPSHOT, style_provider=styles.__next__
            )
        self.assertEqual(self.port.set_feature.call_count, 15)
        self.port.set_feature.assert_called_with(report("00 04 F0"))

    def test_no_usable_restore_snapshot_or_no_usb_prevents_stream(self):
        for invalid in (
            None,
            {},
            dict(SNAPSHOT, mode=20),
            dict(SNAPSHOT, mode=6, color=0x1234AB),
        ):
            with self.assertRaises(ValueError):
                music.stream_music(USB, [FULL], invalid)
        with self.assertRaises(ValueError):
            music.stream_music(RECEIVER, [FULL], SNAPSHOT)
        with music.desktop._WRITE_LOCK, self.assertRaises(RuntimeError):
            music.stream_music(USB, [FULL], SNAPSHOT)
        for state in ({"ready": False, "error": "OEM"}, dict(READY, path="changed")):
            self.check.return_value = state
            with self.assertRaises(RuntimeError):
                music.stream_music(USB, [FULL], SNAPSHOT)
        self.control.assert_not_called()

    def test_source_error_and_keyboard_interrupt_restore_before_propagation(self):
        for error in (RuntimeError("source"), KeyboardInterrupt()):
            self.port.reset_mock()
            self.port.get_feature.side_effect = OK + RESTORE

            def frames(error=error):
                yield FULL
                raise error

            with self.assertRaises(type(error)):
                music.stream_music(USB, frames(), SNAPSHOT)
            self.assertEqual(self.port.set_feature.call_count, 15)
            self.port.set_feature.assert_called_with(report("00 04 F0"))

    def test_explicit_busy_retries_command_once_but_not_payload(self):
        busy = report("00 04 20 00 FF")
        self.port.get_feature.side_effect = [busy, *OK, *RESTORE]
        self.assertTrue(music.stream_music(USB, [FULL], SNAPSHOT)["restored"])
        self.assertEqual(self.port.set_feature.call_count, 16)
        self.port.reset_mock()
        self.port.get_feature.side_effect = [busy, busy]
        with self.assertRaisesRegex(RuntimeError, "通信中断"):
            music.stream_music(USB, [FULL], SNAPSHOT)
        self.assertEqual(self.port.set_feature.call_count, 2)

    def test_bad_reply_or_partial_burst_is_not_followed_by_more_commands(self):
        for bad in (bytes(64), report("00 04 13 00 01"), report("00 04 20 00 00")):
            self.port.reset_mock()
            self.port.get_feature.side_effect = [bad]
            with self.assertRaises(RuntimeError):
                music.stream_music(USB, [FULL], SNAPSHOT)
            self.assertEqual(self.port.set_feature.call_count, 1)
        self.port.reset_mock()
        self.port.get_feature.side_effect = OK * 2
        self.port.set_feature.side_effect = [None] * 12 + [OSError("device removed")]
        with self.assertRaises(RuntimeError):
            music.stream_music(USB, [FULL, FULL], SNAPSHOT)
        self.assertEqual(self.port.set_feature.call_count, 13)

    def test_burst_budget_and_connection_change_stop_writes(self):
        self.now.side_effect = [0, 0, 0, 0.101]
        with self.assertRaises(RuntimeError):
            music.stream_music(USB, [FULL], SNAPSHOT)
        self.assertEqual(self.port.set_feature.call_count, 2)
        self.port.reset_mock()
        self.now.side_effect = None
        self.check.side_effect = [READY, dict(READY, path="other")]
        self.port.get_feature.side_effect = OK
        with self.assertRaisesRegex(RuntimeError, "未确认恢复"):
            music.stream_music(USB, [FULL], SNAPSHOT)
        self.assertEqual(self.port.set_feature.call_count, 10)

    def test_bad_restore_checksum_is_not_reported_as_success(self):
        self.port.get_feature.side_effect = (
            OK + RESTORE[:2] + [report("00 04 02 00 01 FF FF")]
        )
        with self.assertRaisesRegex(RuntimeError, "未确认恢复"):
            music.stream_music(USB, [FULL], SNAPSHOT)
        self.assertEqual(self.port.set_feature.call_count, 14)


if __name__ == "__main__":
    unittest.main()
