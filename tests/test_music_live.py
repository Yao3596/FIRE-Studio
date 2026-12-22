"""Offline USB and 2.4G spectrum tests. No device or audio endpoint is opened."""

import math
import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector import music_transport as music
from fire100_inspector import wireless
from fire100_inspector.music_style import MusicStyle

try:
    from fire100_inspector import music_view
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    music_view = None

USB = r"\\?\hid#vid_0c45&pid_800a&mi_03#8&control#{guid}"
RADIO = r"\\?\hid#vid_05ac&pid_024f&mi_03#8&receiver#{guid}"
PRESET = {"mode": 2, "brightness": 5, "speed": 3, "color": None}
FULL = (6,) * 20
SILENT = (0,) * 20
LOW = (0,) * 7 + (1,) + (0,) * 12


def reply(hex_text, size=33):
    return bytes.fromhex(hex_text).ljust(size, b"\0")


ONLINE = reply("00 02")
ACK = reply("00 0B 1C")
PRESET_ACK = reply("00 05 10")
DOWN = reply("00 05 A6 FE 02")


class SpectrumTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(music.time, "sleep"))
        self.clock = stack.enter_context(
            patch.object(music.time, "monotonic", return_value=0.0)
        )
        api = stack.enter_context(patch.object(music.hid, "_WindowsApi")).return_value
        self.paths = api.enumerate_hid_paths
        self.paths.return_value = [RADIO]
        stack.enter_context(
            patch.object(music.desktop, "_oem_running", return_value=False)
        )
        stack.enter_context(
            patch.object(
                music.desktop, "_connection", return_value={"ready": True, "path": USB}
            )
        )
        stack.enter_context(
            patch.object(wireless, "report_descriptor", return_value=wireless._RECEIVER)
        )
        self.bluetooth = stack.enter_context(
            patch.object(music.desktop, "scan_bluetooth", return_value={})
        )
        self.radio = stack.enter_context(patch.object(wireless, "ReportPort"))
        self.port = self.radio.return_value.__enter__.return_value
        self.usb = stack.enter_context(patch.object(music.hid, "WiredControl"))
        self.progress = []

    def tearDown(self):
        self.assertFalse(music.desktop._WRITE_LOCK.locked())

    def sent(self):
        return [call.args[0] for call in self.port.write.call_args_list]

    def stream(self, frames, preset=PRESET):
        return music.stream_wireless(RADIO, frames, preset, self.progress.append)

    def test_level_one_can_light_a_real_key_in_every_column(self):
        for i in range(20):
            with self.subTest(column=i):
                keys = music.spectrum_colors([int(j == i) for j in range(20)])
                self.assertEqual(sum(bool(color) for color in keys.values()), 1)
        self.assertEqual([k for k, v in music.spectrum_colors(LOW).items() if v], [79])

    @unittest.skipUnless(music_view, "Requires PySide6")
    def test_quiet_440hz_tone_at_bottom_row_gap(self):
        tone = [0.005 * math.sin(math.tau * 440 * i / 48000) for i in range(2048)]
        levels = music_view._levels(tone, 48000)
        self.assertEqual(levels, LOW)
        self.assertTrue(any(music.spectrum_colors(levels).values()))

    @unittest.skipUnless(music_view, "Requires PySide6")
    def test_synthetic_beat_crosses_keyboard_then_stops_without_audio(self):
        with (
            patch.object(music_view, "_Loopback") as loop,
            patch.object(music_view, "_play_wav") as play,
        ):
            beat = music_view._TestBeat()
            levels = [beat.read(i / 20) for i in range(160)]
            self.assertTrue(all(any(column) for column in zip(*levels)))
            self.assertEqual(levels[0][0], 6)
            self.assertEqual(levels[80][-1], 6)
            self.assertEqual(levels[-1][0], 6)
            self.assertTrue(
                all(any(music.spectrum_colors(row).values()) for row in levels)
            )
            self.assertIsNone(beat.read(8))
            beat.close()
            loop.assert_not_called()
            play.assert_not_called()

    def test_usb_progress_after_apply_only_and_stage_on_bad_ack(self):
        port = self.usb.return_value.__enter__.return_value
        port.get_feature.side_effect = [
            reply("00 04 20 00 01", 65),
            reply("00 04 02 00 01", 65),
            reply("00 04 20 00 01", 65),
            reply("00 04 02 00 00", 65),
            reply("00 04 02 00 00", 65),  # unchanged echo after one delayed read
        ]
        with self.assertRaisesRegex(RuntimeError, "04 02.*状态 00"):
            music.stream_music(USB, [SILENT, LOW, FULL], PRESET, self.progress.append)
        self.assertEqual(port.set_feature.call_count, 20)
        self.assertEqual(self.progress, [1])
        self.radio.assert_not_called()

    def test_receiver_uses_21_heights_checksum_and_restores_once(self):
        self.port.read.side_effect = [ONLINE, ACK, ACK, ONLINE, PRESET_ACK]
        initial = dict(PRESET)

        def frames():
            self.assertTrue(music.desktop._WRITE_LOCK.locked())
            yield SILENT
            yield LOW
            initial["mode"] = 0
            yield FULL
            yield SILENT

        result = self.stream(frames(), initial)
        self.assertEqual(result, {"frames": 2, "restored": True})
        self.assertEqual(self.progress, [1, 2])
        self.usb.assert_not_called()
        self.radio.assert_called_once_with(RADIO, wireless._RECEIVER)
        probe, single, full, reprobe, restore = self.sent()
        self.assertEqual(probe, wireless._PROBE)
        self.assertEqual(reprobe, probe)
        self.assertEqual(restore, wireless._lighting_report(PRESET))
        prefix = bytes.fromhex("00 0B 1C 00 01 00 64")
        self.assertEqual(single, prefix + bytes(7) + b"\x02" + bytes(17) + b"\x8e")
        self.assertEqual(full[7:27], bytes([6] * 13 + [5, 5, 6, 6, 6, 6, 4]))
        for frame in (single, full):
            self.assertEqual(len(frame), 33)
            self.assertEqual(frame[:7], prefix)
            self.assertEqual(frame[27:32], bytes(5))
            self.assertEqual(frame[32], sum(frame[:32]) & 255)

    def test_receiver_styles_change_only_mode_and_checksum(self):
        modes = [*range(1, 12), 100, -1]
        changes = iter(
            MusicStyle(
                palette="duo",
                primary=0x010203,
                secondary=0x123456,
                brightness=1,
                wireless_mode=mode,
            )
            for mode in modes
        )
        self.port.read.side_effect = (
            [ONLINE] + [ACK] * len(modes) + [ONLINE, PRESET_ACK]
        )
        result = music.stream_wireless(
            RADIO, [FULL] * len(modes), PRESET, self.progress.append, changes.__next__
        )
        self.assertEqual(result, {"frames": len(modes), "restored": True})
        frames = self.sent()[1:-2]
        self.assertEqual([frame[4] for frame in frames], [*range(1, 12), 1, 1])
        for frame in frames:
            self.assertEqual(len(frame), 33)
            self.assertEqual(frame[:4], bytes.fromhex("00 0B 1C 00"))
            self.assertEqual(frame[5:32], frames[0][5:32])
            self.assertEqual(frame[5:7], bytes.fromhex("00 64"))
            self.assertEqual(frame[32], sum(frame[:32]) & 0xFF)
        self.assertEqual(self.sent()[-1], wireless._lighting_report(PRESET))

    def test_cancel_during_first_probe_skips_frame_and_restore(self):
        self.port.read.side_effect = [ONLINE]
        result = music.stream_wireless(
            RADIO,
            [FULL, FULL],
            PRESET,
            self.progress.append,
            None,
            lambda: self.port.read.called,
        )
        self.assertEqual(result, {"frames": 0, "restored": False})
        self.assertEqual(self.sent(), [wireless._PROBE])
        self.assertEqual(self.progress, [])

    def test_cancel_before_probe_sends_nothing(self):
        result = music.stream_wireless(
            RADIO, [FULL], PRESET, self.progress.append, cancelled=lambda: True
        )
        self.assertEqual(result, {"frames": 0, "restored": False})
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.progress, [])

    def test_receiver_mirror_and_pulse_update_physical_heights(self):
        styles = iter((MusicStyle(effect="mirror"), MusicStyle(effect="pulse")))
        self.port.read.side_effect = [ONLINE, ACK, ACK, ONLINE, PRESET_ACK]
        music.stream_wireless(
            RADIO, [(3,) + (0,) * 19] * 2, PRESET, style_provider=styles.__next__
        )
        _, mirror, pulse, _, _ = self.sent()
        self.assertEqual(mirror[7:27], bytes(9) + bytes([3, 3]) + bytes(9))
        # Column 12 has a gap at height 3 and a real key (84) at height 2.
        self.assertEqual(pulse[7:27], bytes([3] * 12 + [2, 3, 3, 3, 3, 3, 2, 4]))

    def test_no_probe_for_silence_no_writes_for_invalid_inputs(self):
        self.assertEqual(
            self.stream([SILENT, SILENT]), {"frames": 0, "restored": False}
        )
        for levels in ([0] * 19, [-1] * 20, [7] * 20, [False] * 20):
            with self.assertRaises(ValueError):
                self.stream([levels])
        with self.assertRaises(ValueError):
            self.stream([FULL], {})
        with self.assertRaises(ValueError):
            music.stream_wireless(USB, [FULL], PRESET)
        with music.desktop._WRITE_LOCK, self.assertRaises(RuntimeError):
            self.stream([FULL])
        self.port.write.assert_not_called()
        self.assertEqual(self.progress, [])

    def test_bad_ack_or_disconnect_never_retried_or_counted(self):
        for bad in (TimeoutError(), DOWN, PRESET_ACK, reply("00 0B 1C 01"), bytes(32)):
            with self.subTest(bad=bad):
                self.progress.clear()
                self.port.reset_mock()
                self.port.read.side_effect = [ONLINE, ACK, bad]
                with self.assertRaisesRegex(RuntimeError, "0B 1C"):
                    self.stream([LOW, FULL, FULL])
                self.assertEqual(self.progress, [1])
                self.assertEqual(len(self.sent()), 3)

    def test_changed_connection_after_probe_stops_before_stream(self):
        self.paths.side_effect = [[RADIO], [RADIO, USB]]
        self.port.read.return_value = ONLINE
        with self.assertRaises(RuntimeError):
            self.stream([FULL])
        self.assertEqual(self.sent(), [wireless._PROBE])

    def test_probe_timeout_blocks_all_frames(self):
        self.port.read.side_effect = TimeoutError()
        with self.assertRaisesRegex(RuntimeError, "超时"):
            self.stream([LOW, FULL])
        self.assertEqual(
            self.sent(), [wireless._PROBE, wireless._BATTERY, wireless._PROBE]
        )
        self.assertEqual(self.progress, [])

    @unittest.skipUnless(music_view, "Requires PySide6")
    def test_quiet_mixed_audio_after_wake_sends_frames_and_restores(self):
        self.port.read.side_effect = [
            TimeoutError(),
            TimeoutError(),
            ONLINE,
            ACK,
            ACK,
            ONLINE,
            PRESET_ACK,
        ]
        tones = [
            music_view._levels(
                [0.04 * math.sin(math.tau * hz * i / 48000) for i in range(2048)], 48000
            )
            for hz in (220, 880)
        ]
        self.assertEqual(self.stream([SILENT, *tones])["frames"], 2)
        discovery, battery, retry, low, high, check, restore = self.sent()
        self.assertEqual(
            (discovery, battery, retry, check),
            (wireless._PROBE, wireless._BATTERY, wireless._PROBE, wireless._PROBE),
        )
        self.assertNotEqual(low[7:27], high[7:27])
        self.assertEqual(restore, wireless._lighting_report(PRESET))

    def test_bluetooth_appearing_midstream_stops_writes_including_restore(self):
        self.port.read.side_effect = [ONLINE, ACK]

        def frames():
            yield FULL
            self.bluetooth.return_value = {"connected": [1]}
            self.clock.return_value = 1.1
            yield FULL

        with self.assertRaisesRegex(RuntimeError, "蓝牙"):
            self.stream(frames())
        self.assertEqual(len(self.sent()), 2)
        self.assertEqual(self.progress, [1])

    def test_usb_appearing_midstream_stops_writes_including_restore(self):
        self.port.read.side_effect = [ONLINE, ACK]

        def frames():
            yield FULL
            self.paths.return_value = [RADIO, USB]
            self.clock.return_value = 1.1
            yield FULL

        with self.assertRaisesRegex(RuntimeError, "USB"):
            self.stream(frames())
        self.assertEqual(len(self.sent()), 2)
        self.assertEqual(self.progress, [1])

    def test_unconfirmed_restore_raises_and_does_not_retry(self):
        self.port.read.side_effect = [ONLINE, ACK, ONLINE, DOWN]
        with self.assertRaisesRegex(RuntimeError, "未确认恢复"):
            self.stream([LOW])
        self.assertEqual(self.progress, [1])
        self.assertEqual(len(self.sent()), 4)

    def test_source_failure_restores_before_propagation(self):
        def frames():
            yield FULL
            raise ValueError("source error")

        self.port.read.side_effect = [ONLINE, ACK, ONLINE, PRESET_ACK]
        with self.assertRaisesRegex(ValueError, "source error"):
            self.stream(frames())
        self.assertEqual(self.sent()[-1], wireless._lighting_report(PRESET))
        self.assertEqual(self.progress, [1])
