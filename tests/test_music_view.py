"""Synthetic audio only. Neither Windows mixer nor speakers are opened."""

import ctypes as ct
import json
import math
import os
import struct
import sys
import unittest
import wave
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
try:
    from PySide6.QtCore import QEventLoop, QSettings, Qt, QTimer
    from PySide6.QtWidgets import QApplication

    from fire100_inspector import music_view as music
    from fire100_inspector.music_style import (
        WIRELESS_PRESETS,
        MusicStyle,
        render_spectrum,
    )
    from fire100_inspector.palette import DEFAULT_COLORS
    from fire100_inspector.palette_view import PaletteDialog
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None


def tone(hz, length=2048):
    return [0.6 * math.sin(math.tau * hz * i / 48000) for i in range(length)]


@unittest.skipUnless(QApplication, "Requires PySide6")
class MusicViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.play = stack.enter_context(patch.object(music, "_play_wav"))
        self.ole = stack.enter_context(patch.object(music.ct, "WinDLL", create=True))
        self.com = stack.enter_context(patch.object(music, "_call"))
        self.page = music.MusicPage()
        self.page.setAttribute(Qt.WA_DontShowOnScreen)
        stack.callback(self.page.close)
        stack.callback(self.page.stop)
        self.levels = []
        self.stopped = Mock()
        self.page.stopped.connect(self.stopped)
        self.page.levelsChanged.connect(self.levels.append)

    def test_fft_bands_and_range(self):
        self.assertEqual(music._levels([0.0] * 2048, 48000), (0,) * 20)
        for frequency, band in [(50, 0), (440, 7), (8000, 17)]:
            with self.subTest(frequency=frequency):
                values = music._levels(tone(frequency), 48000)
                self.assertEqual(len(values), 20)
                self.assertEqual(values.index(max(values)), band)
                self.assertTrue(all(type(x) is int and 0 <= x <= 6 for x in values))

    def test_pcm_sample_formats(self):
        for width, data in (
            (1, b"\x80\xc0"),
            (2, bytes.fromhex("0000 0040")),
            (3, bytes.fromhex("000000 000040")),
            (4, bytes.fromhex("00000000 00000040")),
        ):
            self.assertEqual(music._pcm(data, 2, width, False), [0.25])
        self.assertEqual(
            music._pcm(struct.pack("<ff", 0.5, float("nan")), 1, 4, True), [0.5, 0]
        )

    def test_gain_and_bass_only_boost_eligible_bands(self):
        quiet = [v / 100 for v in tone(80)]
        high = [v / 100 for v in tone(3500)]
        self.assertGreater(
            max(music._levels(quiet, 48000, bass_db=16)),
            max(music._levels(quiet, 48000)),
        )
        self.assertEqual(
            music._levels(high, 48000, bass_db=16), music._levels(high, 48000)
        )
        self.assertGreater(
            max(music._levels(high, 48000, gain_db=24)), max(music._levels(high, 48000))
        )
        self.assertEqual(music._levels([0.0] * 2048, 48000, 24, 18), (0,) * 20)

    def test_live_tuning_when_hidden_and_preference_restore(self):
        with (
            TemporaryDirectory() as folder,
            patch.object(music, "_Loopback") as open_stream,
        ):
            prefs = QSettings(str(Path(folder) / "sound.ini"), QSettings.IniFormat)
            prefs.setValue("music/gain_db", 200)
            prefs.setValue("music/bass_db", "bad")
            page = music.MusicPage(prefs)
            self.addCleanup(page.close)
            source = music._Source()
            source._format(48000, 1, 2)
            source.read = Mock(side_effect=[(6,) * 20, (0,) * 20, (0,) * 20])
            source.close = Mock()
            open_stream.return_value = source
            page.levelsChanged.connect(self.levels.append)
            page._toggle()
            page.hide()
            page._tick()
            self.assertEqual((source.gain_db, source.bass_db), (0, 0))
            page.tuning.gain.setValue(15)
            page.tuning.bass.setValue(8)
            page.tuning.release.setValue(3)
            page._tick()
            self.assertEqual((source.gain_db, source.bass_db), (15, 8))
            self.assertEqual(self.levels[-1], (4,) * 20)
            page.tuning.release.setValue(0)
            page._tick()
            self.assertEqual(self.levels[-1], (0,) * 20)
            open_stream.assert_called_once_with()
            page.stop()
            other = music.MusicPage(prefs)
            self.addCleanup(other.close)
            t = other.tuning
            self.assertEqual(
                (t.gain.value(), t.bass.value(), t.release.value()), (15, 8, 0)
            )
            t.reset()
            self.assertEqual(
                (t.gain.value(), t.bass.value(), t.release.value()), (0, 0, 6)
            )

    def test_hidden_default_switch_and_fixed_output_loss(self):
        page = self.page
        errors = []
        page.sourceError.connect(errors.append)
        first, second, fixed = [Mock(duration=None) for _ in range(3)]
        first.read.side_effect = music._EndpointChanged()
        second.read.return_value = (4,) * 20
        fixed.read.side_effect = music._EndpointChanged()
        with patch.object(
            music, "_Loopback", side_effect=[first, second, fixed]
        ) as open_stream:
            page._toggle()
            page.hide()
            page._tick()
            first.close.assert_called_once()
            page._tick()
            self.assertEqual(self.levels[-1], (4,) * 20)
            with patch.object(
                music, "_playback_devices", return_value=[("A", "USB 声卡")]
            ):
                page.output.refresh()
                page.output.setCurrentIndex(1)
            self.assertEqual(open_stream.call_args_list, [call(), call(), call("A")])
            second.close.assert_called_once()
            with patch.object(music, "_playback_devices", return_value=[]):
                page.output.refresh()
                self.assertEqual(page.output.currentData(), "A")
            self.stopped.assert_not_called()
            self.assertTrue(page.timer.isActive())
            page._tick()
            self.assertFalse(page.timer.isActive())
            self.stopped.assert_called_once()
            fixed.close.assert_called_once()
            self.assertEqual(len(errors), 1)
            self.assertIn("中断", errors[0])
            self.assertEqual(open_stream.call_count, 3)

    def test_qt_timer_delivers_frames_and_eof_while_page_is_hidden(self):
        page = self.page
        page.show()
        page.sources.button(2).click()
        page.toggle.click()
        page.hide()
        page.source.read = Mock(side_effect=[(3,) * 20, (5,) * 20, None])
        loop = QEventLoop()
        timeout = QTimer(singleShot=True)
        timeout.timeout.connect(loop.quit)
        page.stopped.connect(loop.quit)
        timeout.start(1500)
        loop.exec()
        timeout.stop()
        self.assertEqual(self.levels, [(3,) * 20, (5,) * 20])
        self.stopped.assert_called_once()
        self.assertFalse(page.timer.isActive())
        self.ole.assert_not_called()
        self.play.assert_not_called()

    def test_repeated_invalidations_stop_instead_of_busy_loop(self):
        errors = []
        self.page.sourceError.connect(errors.append)
        streams = [Mock(duration=None), Mock(duration=None)]
        for stream in streams:
            stream.read.side_effect = music._EndpointChanged()
        with (
            patch.object(music, "_Loopback", side_effect=streams) as open_stream,
            patch.object(music.time, "monotonic", return_value=10.0),
        ):
            self.page._toggle()
            self.page._tick()
            self.page._tick()
            self.assertEqual(open_stream.call_count, 2)
            self.assertEqual(len(errors), 1)
            self.stopped.assert_called_once()
            for stream in streams:
                stream.close.assert_called_once()

    def test_output_enumeration_is_render_only_and_frees_names(self):
        ole = self.ole.return_value
        ole.CoInitializeEx.return_value = ole.CoCreateInstance.return_value = 0
        ident = ct.create_unicode_buffer("fake-id")
        name = ct.create_unicode_buffer("USB 模拟声卡")

        def fake(obj, index, *args):
            key = obj.value, index
            if index == 2:
                return
            if key == (None, 3):
                self.assertEqual((args[0].value, args[1].value), (0, 1))
                args[2]._obj.value = 101
            elif key == (101, 3):
                args[0]._obj.value = 1
            elif key == (101, 4):
                args[1]._obj.value = 102
            elif key == (102, 5):
                args[0]._obj.value = ct.addressof(ident)
            elif key == (102, 4):
                args[1]._obj.value = 103
            elif key == (103, 5):
                args[1]._obj.vt = 31
                args[1]._obj.value = ct.addressof(name)
            else:
                self.fail(f"unexpected COM method {key}")

        self.com.side_effect = fake
        with patch.object(music, "os") as fake_os:
            fake_os.name = "nt"
            self.assertEqual(music._playback_devices(), [("fake-id", "USB 模拟声卡")])
            with self.assertRaises(OSError):
                music._Loopback("missing-id")
        self.assertEqual(ole.CoTaskMemFree.call_count, 2)
        self.assertEqual(ole.CoUninitialize.call_count, 2)
        ole.PropVariantClear.assert_called_once()

    def test_device_follow_check_is_throttled_and_releases_new_output(self):
        source = music._Loopback.__new__(music._Loopback)
        source.follow, source.next_check = True, 1.0
        source.enum, source.device, source.stream = object(), object(), object()
        source.ole = Mock()
        with patch.object(music, "_device_id", side_effect=["new", "old"]) as identify:
            self.assertEqual(source.read(0.99), (0,) * 20)
            identify.assert_not_called()
            with self.assertRaises(music._EndpointChanged):
                source.read(1.0)
            self.assertEqual(self.com.call_args.args[1], 2)
            with self.assertRaises(music._EndpointChanged):
                music._check(ct.c_int32(0x88890004).value)

    def test_selecting_file_never_starts_playback_and_eof_stops_once(self):
        with TemporaryDirectory() as folder:
            path = str(Path(folder) / "合成.wav")
            with wave.open(path, "wb") as audio:
                audio.setparams((1, 2, 48000, 0, "NONE", ""))
                audio.writeframes(
                    struct.pack("<4800h", *(int(x * 32767) for x in tone(440, 4800)))
                )
            self.page.sources.button(1).click()
            self.assertFalse(self.page.toggle.isEnabled())
            with patch.object(
                music.QFileDialog, "getOpenFileName", return_value=(path, "")
            ):
                self.page.choose.click()
            self.play.assert_not_called()
            with patch.object(music.time, "monotonic", side_effect=[0.0, 0.05, 0.11]):
                self.page.toggle.click()
                self.assertTrue(self.page.playing)
                self.page._tick()
                self.assertEqual(self.levels[0].index(max(self.levels[0])), 7)
                self.page._tick()
            self.assertFalse(self.page.playing)
            self.assertFalse(self.page.timer.isActive())
            self.assertEqual(self.play.call_args_list, [call(path), call(None)])
            self.page.stop()
            self.stopped.assert_called_once_with()
            self.ole.assert_not_called()

    def test_invalid_file_does_not_fall_back_to_system(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "broken.wav"
            path.write_bytes(b"broken")
            self.page.sources.button(1).click()
            self.page.path = str(path)
            self.page._toggle()
            self.assertFalse(self.page.playing)
            self.assertIn("无法播放", self.page.note.text())
            self.play.assert_not_called()
            self.ole.assert_not_called()

    def test_default_render_endpoint_only_and_release_buffers(self):
        ole = self.ole.return_value
        ole.CoInitializeEx.return_value = ole.CoCreateInstance.return_value = 0
        fmt = ct.create_string_buffer(
            struct.pack("<HHIIHHHHI", 0xFFFE, 2, 48000, 384000, 8, 32, 22, 32, 3)
            + UUID("00000003-0000-0010-8000-00aa00389b71").bytes_le
        )
        samples = ct.create_string_buffer(
            b"".join(struct.pack("<ff", x, x) for x in tone(440))
        )
        packets = iter((2048, 0, 0))
        events = []

        def fake_call(obj, index, *args):
            events.append(index)
            if index == 4 and len(args) == 3:
                self.assertEqual([a.value for a in args[:2]], [0, 1])  # eRender
            if index == 8:
                args[0]._obj.value = ct.addressof(fmt)
            if index == 3 and len(args) == 6:
                self.assertEqual([a.value for a in args[:2]], [0, 0x20000])
            if index == 5:
                args[0]._obj.value = next(packets)
            if index == 3 and len(args) == 5:
                args[0]._obj.value = ct.addressof(samples)
                args[1]._obj.value = 2048
            if index == 4 and len(args) == 1:
                self.assertEqual(args[0].value, 2048)

        self.com.side_effect = fake_call
        with patch.object(music, "os", name="nt") as mock_os:
            mock_os.name = "nt"
            source = music._Loopback()
            self.addCleanup(source.close)
            levels = source.read(0.05)
            self.assertEqual(levels.index(max(levels)), 7)
            self.assertEqual(source.read(0.10), (0,) * 20)
            source.close()
        self.assertEqual(events, [4, 3, 8, 3, 14, 10, 5, 3, 4, 5, 5, 11, 2, 2, 2, 2])
        ole.CoUninitialize.assert_called_once()
        ole.CoTaskMemFree.assert_called_once()

    def test_hiding_page_keeps_stream_but_audio_error_stops_once(self):
        with patch.object(music, "_Loopback") as open_stream:
            self.page.resize(732, 500)
            self.page.show()
            self.app.processEvents()
            open_stream.assert_not_called()
            self.assertFalse(self.page.playing)
            stream = open_stream.return_value
            stream.duration = None
            stream.read.side_effect = [(4,) * 20, OSError()]
            self.page.toggle.click()
            self.page._tick()
            self.assertEqual(self.levels, [(4,) * 20])
            self.page.hide()
            self.assertEqual(self.page.spectrum.levels, (4,) * 20)
            self.assertTrue(self.page.playing)
            self.assertTrue(self.page.timer.isActive())
            self.stopped.assert_not_called()
            stream.close.assert_not_called()
            self.page._tick()
            self.assertFalse(self.page.playing)
            self.assertEqual(self.page.spectrum.levels, (0,) * 20)
            stream.close.assert_called_once_with()
            self.stopped.assert_called_once_with()
            self.assertIn("中断", self.page.note.text())

    def test_live_color_changes_do_not_restart_or_transform_the_source(self):
        page = self.page
        page.set_transport("usb")
        page.sources.button(2).click()
        page.toggle.click()
        source = page.source
        page._tick()
        levels = page.spectrum.levels
        snapshots = []
        page.styleChanged.connect(snapshots.append)
        panel = page.style_panel
        panel.effects["mirror"].click()
        panel.palettes["duo"].click()
        panel.brightness[3].click()
        panel.colors["secondary"].click()
        panel.swatches[1].click()
        panel.colors["primary"].click()
        field = panel.fields.fields[0]
        field.setText("#10AC69")
        field.setModified(True)
        field.editingFinished.emit()
        self.assertEqual(
            snapshots[-1], MusicStyle("mirror", "duo", 0x10AC69, 0xFF0000, 3)
        )
        self.assertEqual(page.style_snapshot(), snapshots[-1])
        self.assertEqual(snapshots[0], MusicStyle(effect="mirror"))
        self.assertEqual(page.spectrum.selection, snapshots[-1])
        self.assertEqual(page.spectrum.levels, levels)
        self.assertIs(page.source, source)
        self.assertTrue(page.playing)
        self.play.assert_not_called()
        self.ole.assert_not_called()
        self.stopped.assert_not_called()

    def test_picker_input_and_invalid_hex(self):
        panel = self.page.style_panel
        panel.custom.moved.emit(1, 0)
        panel.hue.moved.emit(0, 120 / 359)
        panel.hue.released.emit()
        self.assertEqual(
            self.page.style_snapshot(), MusicStyle(palette="solid", primary=0x00FF00)
        )
        field = panel.fields.fields[0]
        field.setText("#1234")
        field.setModified(True)
        field.editingFinished.emit()
        self.assertIn("HEX", panel.hint.text())
        self.assertEqual(self.page.style_snapshot().primary, 0x00FF00)
        self.assertEqual(field.text(), "#00FF00")
        self.assertFalse(self.page.playing)

    def test_wireless_presets_survive_without_overwriting_usb_settings(self):
        with TemporaryDirectory() as folder:
            prefs = QSettings(str(Path(folder) / "view.ini"), QSettings.IniFormat)
            prefs.setValue("music/palette", "invalid")
            prefs.setValue("music/brightness", -3)
            prefs.setValue("music/wireless_mode", 99)
            page = music.MusicPage(prefs)
            self.addCleanup(page.close)
            panel = page.style_panel
            self.assertEqual(page.style_snapshot(), MusicStyle())
            panel.effects["pulse"].click()
            panel.brightness[2].click()
            panel.custom.moved.emit(1, 0)
            panel.hue.moved.emit(0, 240 / 359)
            panel.hue.released.emit()
            usb = page.style_snapshot()
            self.assertEqual(
                usb,
                MusicStyle(
                    effect="pulse", palette="solid", primary=0x0000FF, brightness=2
                ),
            )
            page.set_transport("receiver")
            self.assertEqual(page.style_snapshot().wireless_mode, 1)
            self.assertIn("2.4G", panel.hint.text())
            self.assertEqual(len(panel.wireless), 11)
            for mode in WIRELESS_PRESETS:
                panel.wireless[mode].click()
                self.assertEqual(page.style_snapshot().wireless_mode, mode)
            radio = page.style_snapshot()
            page.set_transport(None)
            self.assertEqual(page.style_snapshot(), usb)
            prefs.sync()
            other = music.MusicPage(QSettings(prefs.fileName(), QSettings.IniFormat))
            self.addCleanup(other.close)
            self.assertEqual(other.style_snapshot(), usb)
            other.set_transport("receiver")
            self.assertEqual(other.style_snapshot(), radio)
            other.set_transport("usb")
            self.assertEqual(other.style_snapshot(), usb)
            self.play.assert_not_called()
            self.ole.assert_not_called()

    def test_multicolor_dialog_and_live_edits_keep_audio_running(self):
        page = self.page
        panel = page.style_panel
        page.set_transport("usb")
        page.sources.button(2).click()
        page.toggle.click()
        source = page.source
        styles = []
        page.styleChanged.connect(styles.append)
        panel.palettes["custom"].click()
        self.assertEqual(styles[-1], MusicStyle(palette="custom", stops=DEFAULT_COLORS))
        colors = (0x153358, 0x73ABFE, 0x9EDEA9, 0xDF1241, 0x9C2130, 0xFEFDEF)

        def use(dialog):
            page._tick()
            dialog.colors = colors
            dialog.accept()
            return dialog.result()

        with patch.object(PaletteDialog, "exec", use):
            panel.library.click()
        self.assertEqual(styles[-1].stops, colors)
        self.assertEqual(len(self.levels), 1)
        panel.stops[5].click()
        panel.swatches[1].click()
        self.assertEqual(styles[-1].stops, colors[:5] + (0xFF0000,))
        self.assertEqual(styles[-2].stops, colors)
        self.assertEqual(page.spectrum.selection, styles[-1])
        self.assertEqual(len(styles), 3)
        with patch.object(PaletteDialog, "exec", return_value=0):
            panel.library.click()
        self.assertEqual(len(styles), 3)
        self.assertTrue(page.playing)
        self.assertIs(page.source, source)
        self.stopped.assert_not_called()
        self.play.assert_not_called()
        self.ole.assert_not_called()

    def test_multicolor_prefs_and_wireless_separation(self):
        with TemporaryDirectory() as folder:
            prefs = QSettings(str(Path(folder) / "colors.ini"), QSettings.IniFormat)
            prefs.setValue("music/stops", "[false, 17]")
            page = music.MusicPage(prefs)
            page.setAttribute(Qt.WA_DontShowOnScreen)
            self.addCleanup(page.close)
            page.resize(732, 524)
            page.show()
            panel = page.style_panel
            panel.palettes["custom"].click()
            self.assertEqual(page.style_snapshot().stops, DEFAULT_COLORS)
            panel.stops[1].click()
            panel.custom.moved.emit(1, 0)
            panel.hue.moved.emit(0, 120 / 359)
            panel.hue.released.emit()
            stops = page.style_snapshot().stops
            self.assertEqual(stops[1], 0x00FF00)
            self.assertEqual(json.loads(prefs.value("music/stops")), list(stops))
            page.set_transport("receiver")
            panel.wireless[8].click()
            self.assertFalse(panel.library.isVisible())
            self.assertFalse(panel.palettes["custom"].isVisible())
            self.assertFalse(any(swatch.isVisible() for swatch in panel.stops))
            page.set_transport("usb")
            self.assertTrue(panel.library.isVisible())
            self.assertEqual(page.style_snapshot().stops, stops)
            prefs.sync()
            other = music.MusicPage(QSettings(prefs.fileName(), QSettings.IniFormat))
            self.addCleanup(other.close)
            self.assertEqual(
                other.style_snapshot(), MusicStyle(palette="custom", stops=stops)
            )
            other.set_transport("receiver")
            self.assertEqual(other.style_snapshot().wireless_mode, 8)

    def test_preview_uses_shared_renderer_at_small_and_wide_sizes(self):
        page = self.page
        panel = page.style_panel
        page.show()
        for size, kind in (
            ((732, 524), "receiver"),
            ((732, 524), "usb"),
            ((1700, 880), None),
        ):
            page.set_transport(kind)
            page.resize(*size)
            self.app.processEvents()
            self.assertEqual(page.size().toTuple(), size)
            self.assertEqual(panel.fields.isVisible(), kind != "receiver")
            self.assertEqual(panel.brightness[5].isVisible(), kind != "receiver")
            self.assertEqual(panel.wireless[11].isVisible(), kind == "receiver")
            page.spectrum.levels = (6,) * 20
            if kind == "receiver":
                panel.wireless[7].click()
            else:
                panel.palettes["rainbow"].click()
            graph = page.spectrum
            graph.elapsed = 1.25
            image = graph.grab().toImage()
            grid = render_spectrum(
                graph.levels,
                page.style_snapshot(),
                graph.elapsed,
                wireless=kind == "receiver",
            )
            for j in (0, 3, 5):
                for i in (0, 9, 19):
                    x = round(
                        (15 + (i + 0.5) * (graph.width() - 30) / 20)
                        * image.devicePixelRatio()
                    )
                    y = round(
                        ((j + 0.5) * (graph.height() - 30) / 6)
                        * image.devicePixelRatio()
                    )
                    self.assertEqual(
                        image.pixelColor(x, y).rgb() & 0xFFFFFF, grid[j][i]
                    )
            self.assertFalse(page.playing)
