"""Offline UI integration. No real HID paths, settings or user files."""

import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from threading import Event
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
try:
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from fire100_inspector import music_view, screen_view, studio
    from fire100_inspector.keymap import KEYS, WINDOWS_SCANS
except ModuleNotFoundError as exc:
    if exc.name not in ("PySide6", "PIL"):
        raise
    QApplication = None


@unittest.skipUnless(QApplication, "Requires optional desktop dependencies")
class StudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        folder = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(
            patch.object(studio.QStandardPaths, "writableLocation", return_value=folder)
        )
        self.ready = {"ready": True, "path": "usb1", "usb": True}
        self.scan = stack.enter_context(
            patch.object(studio.backend, "scan", side_effect=lambda: dict(self.ready))
        )
        self.apply = stack.enter_context(patch.object(studio.backend, "apply_lighting"))
        self.query = stack.enter_context(
            patch.object(
                studio.wireless,
                "query_status",
                return_value={"online": True, "battery": 67},
            )
        )
        self.wireless = stack.enter_context(
            patch.object(studio.wireless, "apply_lighting")
        )
        self.upload = stack.enter_context(
            patch.object(studio.screen_upload, "upload_media")
        )
        self.gradient = stack.enter_context(
            patch.object(
                studio.music_transport,
                "display_palette",
                return_value={"frames": 1, "restored": False},
            )
        )
        self.stream = stack.enter_context(
            patch.object(studio.music_transport, "stream_music")
        )
        self.radio_stream = stack.enter_context(
            patch.object(studio.music_transport, "stream_wireless")
        )
        self.loopback = stack.enter_context(patch.object(music_view, "_Loopback"))
        self.wave = stack.enter_context(patch.object(music_view, "_Wave"))
        stack.enter_context(
            patch.object(screen_view, "_locks", return_value=(False, False))
        )
        self.confirm = stack.enter_context(
            patch.object(studio, "confirmed", return_value=False)
        )
        self.clock = stack.enter_context(
            patch.object(
                studio.screen_clock,
                "sync_time",
                return_value={"time": "2026-12-13 09:30:01"},
            )
        )
        self.auto_sync = stack.enter_context(
            patch.object(
                studio.screen_clock,
                "sync_automatically",
                return_value=self.clock.return_value,
            )
        )
        stack.enter_context(
            patch.object(studio.login_startup, "is_enabled", return_value=False)
        )
        self.set_login = stack.enter_context(
            patch.object(studio.login_startup, "set_enabled")
        )
        self.w = studio.Studio()
        self.w.periodic.stop()
        self.w.show()
        self.idle()
        self.w.debounce.setInterval(10)
        self.addCleanup(self.dispose)

    def dispose(self):
        self.idle()
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def idle(self):
        end = time.monotonic() + 4
        while time.monotonic() < end:
            self.app.processEvents()
            if self.w.job is None and self.w.pending is None:
                return
            time.sleep(0.005)
        self.fail("UI did not become idle")

    def test_navigation_appearance_refresh_and_local_save_never_send(self):
        w = self.w
        for i in (1, 2, 3, 4, 5, 6, 0):
            w.nav.button(i).click()
            self.assertEqual(w.page, i)
        for color in w.finishes.values():
            color.click()
        self.assertEqual(w.prefs.value("finish"), "紫罗兰")
        with patch.object(studio.QDialog, "exec", return_value=1):
            w.save.click()
        self.assertTrue(w.presets_path.is_file())
        w.reload.click()
        self.idle()
        self.apply.assert_not_called()
        self.clock.assert_not_called()
        self.query.assert_not_called()
        self.wireless.assert_not_called()
        self.upload.assert_not_called()
        self.stream.assert_not_called()
        self.loopback.assert_not_called()
        self.wave.assert_not_called()
        self.assertEqual(len(w.lights.modes.buttons()), 20)
        self.assertEqual(len(w.lights.swatches), 9)
        self.assertEqual(len(studio.FN_HINTS), 18)

    def test_login_checkbox_and_usb_clock_have_independent_consent(self):
        w = self.w
        w.navigate(3)
        self.assertFalse(w.screen.auto_clock.isChecked())
        self.assertFalse(w.screen.login_start.isChecked())
        self.set_login.assert_not_called()
        w.screen.login_start.click()
        self.set_login.assert_called_once_with(True)
        w.refresh()
        self.idle()
        self.auto_sync.assert_not_called()
        self.set_login.side_effect = OSError("无法设置")
        with patch.object(studio.QMessageBox, "warning") as warn:
            w.screen.login_start.click()
            warn.assert_called_once()
        self.assertTrue(w.screen.login_start.isChecked())
        self.set_login.side_effect = None
        w.screen.login_start.click()
        self.set_login.assert_called_with(False)

    def test_clock_on_connect_hour_resume_and_manual_reset(self):
        w = self.w
        w.navigate(3)
        with patch.object(studio, "monotonic", return_value=1) as timer:
            w.screen.auto_clock.click()
            self.idle()
            self.auto_sync.assert_called_once_with("usb1")
            self.assertTrue(w.prefs.value("clock/autoUSB", type=bool))
            self.assertIn("自动校时", w.clock_notice)
            w.clock_schedule.changed()
            timer.return_value = 20
            w.scan()
            self.idle()
            self.assertEqual(self.auto_sync.call_count, 1)
            timer.return_value = 40
            w.scan()
            self.idle()
            self.assertEqual(self.auto_sync.call_count, 2)
            timer.return_value = 3600
            w.sync.click()
            self.idle()
            self.clock.assert_called_once_with("usb1")
            for instant, count in ((3640, 2), (7199, 2), (7200, 3)):
                timer.return_value = instant
                w.scan()
                self.idle()
                self.assertEqual(self.auto_sync.call_count, count)
            w.screen.auto_clock.click()
            timer.return_value = 15000
            w.scan()
            self.idle()
            self.assertEqual(self.auto_sync.call_count, 3)
        self.set_login.assert_not_called()
        self.upload.assert_not_called()
        self.apply.assert_not_called()

    def test_automatic_sync_defers_for_busy_or_missing_usb_and_stays_in_tray(self):
        w = self.w
        self.ready.clear()
        self.ready.update(receiver=True, receiver_path="rx")
        w.screen.auto_clock.click()
        self.idle()
        self.auto_sync.assert_not_called()
        with patch.object(w.tray, "available", return_value=True):
            w.background.click()
            self.assertTrue(w.tray.background)
            self.assertFalse(w.isVisible() or w.music.playing)
            for state in (
                {"bluetooth": {"connected": [1], "battery": 83, "paired": [1]}},
                {"usb": True, "oem": True},
            ):
                self.ready.clear()
                self.ready.update(state)
                w.scan()
                self.idle()
            self.ready.clear()
            self.ready.update(usb=True, ready=True, path="usb1")
            w.editing_color = True
            w.scan()
            self.idle()
            self.auto_sync.assert_not_called()
            w.editing_color = False
            w.scan()
            self.idle()
            self.auto_sync.assert_called_once_with("usb1")
            self.assertIn("校时已回应", w.tray.status.text())
            w.tray.open.trigger()
        self.assertTrue(w.isVisible())
        self.loopback.assert_not_called()
        self.clock.assert_not_called()
        self.upload.assert_not_called()

    def test_unattended_clock_failure_does_not_loop_on_rescan(self):
        w = self.w
        self.auto_sync.side_effect = RuntimeError("未找到唯一的小屏")
        w.screen.auto_clock.click()
        self.idle()
        w.refresh()
        self.idle()
        self.auto_sync.assert_called_once_with("usb1")
        self.assertIn("未找到", w.clock_notice)
        self.apply.assert_not_called()
        self.upload.assert_not_called()

    def test_background_login_never_starts_audio_or_writes_by_default(self):
        w = self.w
        with patch.object(w.tray, "available", return_value=True):
            w.start_in_tray()
            self.assertTrue(w.tray.background)
            self.assertFalse(w.isVisible())
            w.scan()
            self.idle()
            self.auto_sync.assert_not_called()
            self.loopback.assert_not_called()
            self.upload.assert_not_called()
            self.apply.assert_not_called()
            w.tray.open.trigger()
        with patch.object(w.tray, "available", return_value=False):
            w.start_in_tray()
            self.assertTrue(w.isMinimized())

    def test_auto_clock_survives_restart_and_only_syncs_after_fresh_usb_scan(self):
        self.w.prefs.setValue("clock/autoUSB", True)
        self.w.prefs.sync()
        other = studio.Studio(auto_scan=False)
        self.addCleanup(other.deleteLater)
        self.addCleanup(other.close)
        self.assertTrue(other.screen.auto_clock.isChecked())
        other._detected(dict(self.ready))
        self.auto_sync.assert_not_called()
        other.scan()
        end = time.monotonic() + 4
        while other.job and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertIsNone(other.job)
        self.auto_sync.assert_called_once_with("usb1")
        self.set_login.assert_not_called()

    def test_only_last_rapid_edit_is_sent_and_preset_sends_directly(self):
        light = self.w.lights
        light.modes.button(19).click()
        light.level.button(2).click()
        light.speed.button(5).click()
        light.swatches[1].click()
        self.idle()
        self.apply.assert_called_once_with("usb1", 19, 2, 0xFF0000, 5)
        self.assertFalse(any(b.isChecked() for b in self.w.preset_buttons))
        self.w.preset_buttons[1].click()
        self.idle()
        self.apply.assert_called_with("usb1", 2, 5, None, 3)
        self.assertTrue(self.w.preset_buttons[1].isChecked())
        self.assertIn("键盘已回应", self.w.message.text())
        self.clock.assert_not_called()

    def test_unavailable_controls_and_no_offline_replay(self):
        w = self.w
        w._detected({"ready": False, "error": "offline"})
        for mode in studio.MODES:
            w.lights.modes.button(mode).click()
            self.assertEqual(w.board.mode, mode)
            self.assertEqual(w.lights.custom.isEnabled(), mode not in (0, 6, 8))
            self.assertEqual(w.lights.level.button(2).isEnabled(), bool(mode))
            self.assertEqual(w.lights.speed.button(2).isEnabled(), mode not in (0, 1))
            self.assertFalse(w.board.grab().isNull())
        w.scan()
        self.idle()
        self.apply.assert_not_called()
        w.lights.modes.button(6).click()
        w._detected(dict(self.ready, path="new"))
        self.idle()
        self.apply.assert_not_called()

    def test_failed_transaction_drops_queued_edits_without_retry(self):
        gate = Event()

        def fail(*args):
            gate.wait(2)
            raise RuntimeError("通信失败")

        self.apply.side_effect = fail
        self.w.lights.modes.button(2).click()
        self.w.debounce.stop()
        self.w._flush()
        self.w.lights.modes.button(3).click()
        gate.set()
        self.idle()
        self.apply.assert_called_once()
        self.assertIn("通信失败", self.w.message.text())

    def test_busy_device_serializes_edits_and_clock_is_explicit(self):
        w = self.w
        gate = Event()
        self.apply.side_effect = lambda *args: gate.wait(2)
        w.lights.modes.button(2).click()
        w.debounce.stop()
        w._flush()
        w.lights.modes.button(3).click()
        w.lights.modes.button(4).click()
        w.navigate(3)
        self.assertFalse(w.sync.isEnabled())
        gate.set()
        self.idle()
        self.assertEqual(
            self.apply.call_args_list,
            [call("usb1", 2, 5, None, 3), call("usb1", 4, 5, None, 3)],
        )
        self.clock.assert_not_called()
        w.sync.click()
        self.idle()
        self.clock.assert_called_once_with("usb1")
        self.assertIn("09:30:01", w.message.text())

    def test_click_brightness_after_typing_hex_preserves_unsubmitted_color(self):
        panel = self.w.lights
        field = panel.fields.fields[0]
        QTest.mouseClick(field, studio.Qt.LeftButton)
        QTest.keyClicks(field, "#1234AB")
        self.assertTrue(field.isModified())
        QTest.mouseClick(panel.level.button(4), studio.Qt.LeftButton)
        self.idle()
        self.assertEqual(field.text(), "#1234AB")
        self.apply.assert_called_once_with("usb1", 1, 4, 0x1234AB, 3)

    def test_invalid_hex_then_clicking_level_does_not_send_a_stale_color(self):
        w = self.w
        field = w.lights.fields.fields[0]
        QTest.mouseClick(field, studio.Qt.LeftButton)
        QTest.keyClicks(field, "#ffee")
        QTest.mouseClick(w.lights.level.button(1), studio.Qt.LeftButton)
        self.idle()
        self.assertIn("HEX", w.message.text())
        self.assertEqual(w.lights.level.checkedId(), 5)
        self.assertEqual(w.board.level, 5)
        self.apply.assert_not_called()

    def test_reconnect_between_typing_and_focus_loss_does_not_write(self):
        w = self.w
        w._detected(dict(self.ready, ready=False, oem=True))
        field = w.lights.fields.fields[0]
        QTest.mouseClick(field, studio.Qt.LeftButton)
        QTest.keyClicks(field, "#ff1122")
        w.scan()
        self.idle()
        field.clearFocus()
        self.idle()
        self.apply.assert_not_called()
        self.assertTrue(w.retry.isVisible())
        self.assertEqual(w.board.color, 0xFF1122)
        QTest.mouseClick(field, studio.Qt.LeftButton)
        field.selectAll()
        QTest.keyClicks(field, "#222222")
        QTest.mouseClick(w.retry, studio.Qt.LeftButton)
        self.idle()
        self.apply.assert_called_once_with("usb1", 1, 5, 0x222222, 3)

    def test_device_change_mid_drag_does_not_write_to_another_keyboard(self):
        w = self.w
        w.lights.custom.moved.emit(0.6, 0.5)
        w._detected(dict(self.ready, path="usb2"))
        w.lights.custom.moved.emit(0.9, 0.4)
        w.lights.custom.released.emit()
        self.idle()
        self.apply.assert_not_called()
        self.assertTrue(w.retry.isVisible())
        w.lights.swatches[4].click()
        self.idle()
        self.apply.assert_called_once_with("usb2", 1, 5, 0x00FF00, 3)

    def test_color_drag_updates_preview_only_until_release(self):
        w = self.w
        panel = w.lights
        panel.custom.moved.emit(0.7, 0.2)
        panel.custom.moved.emit(0.8, 0.1)
        self.idle()
        self.assertIsNotNone(w.board.color)
        self.apply.assert_not_called()
        panel.custom.released.emit()
        self.idle()
        self.apply.assert_called_once_with("usb1", 1, 5, w.board.color, 3)
        self.assertIn(f"#{w.board.color:06X}", w.message.text())

    def test_hex_and_rgb_editing_round_trip_and_reject_invalid_values(self):
        fields = self.w.lights.fields.fields

        def enter(i, value):
            fields[i].setText(value)
            fields[i].setModified(True)
            fields[i].editingFinished.emit()
            self.idle()

        enter(0, "#1234ab")
        self.apply.assert_called_once_with("usb1", 1, 5, 0x1234AB, 3)
        self.assertEqual([x.text() for x in fields], ["#1234AB", "18", "52", "171"])
        for i, bad in ((1, "256"), (2, "-1"), (0, "#zz1234"), (0, "#fff")):
            enter(i, bad)
            self.assertIn("HEX", self.w.message.text())
            self.assertEqual(fields[0].text(), "#1234AB")
        self.apply.assert_called_once()
        enter(2, "0")
        self.apply.assert_called_with("usb1", 1, 5, 0x1200AB, 3)
        enter(0, "000000")
        self.apply.assert_called_with("usb1", 1, 5, 0, 3)
        self.assertEqual(self.w.board.color, 0)
        self.assertFalse(self.w.lights.swatches[0].isChecked())

    def test_oem_guard_requires_deliberate_sync_after_exit(self):
        w = self.w
        w._detected(dict(self.ready, ready=False, oem=True))
        w.lights.swatches[6].click()
        self.assertIn("原厂", w.lights.feedback.text())
        self.assertFalse(w.retry.isVisible())
        self.assertEqual(w.board.color, 0x0000FF)
        w.reload.click()
        self.idle()
        self.apply.assert_not_called()
        self.assertTrue(w.retry.isVisible())
        w.retry.click()
        self.idle()
        self.apply.assert_called_once_with("usb1", 1, 5, 0x0000FF, 3)
        self.assertFalse(w.retry.isVisible())

    def test_silver_animation_preview_does_not_upload_or_overwrite_clock(self):
        w = self.w
        w.navigate(3)
        w.sync.click()
        self.idle()
        w.screen.example_button.click()
        end = time.monotonic() + 5
        while w.screen.busy and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertFalse(w.screen.busy)
        self.assertEqual(len(w.screen.media.frames), 32)
        self.assertEqual(w.screen.media.durations, [80] * 32)
        self.assertTrue(w.upload.isEnabled())
        self.assertNotIn("09:30:01", w.message.text())
        self.upload.assert_not_called()
        self.confirm.assert_not_called()
        w.screen.sources.button(0).click()
        self.assertIn("09:30:01", w.message.text())

    def test_direct_snapshot_freezes_the_confirmed_frame_and_keeps_editor(self):
        w = self.w
        self.show_media()
        media = w.screen.media
        w.screen.sources.button(0).click()
        w.screen.styles.button(2).click()
        self.assertTrue(w.snapshot.isEnabled())
        w.snapshot.click()
        self.assertIn("不会更新", self.confirm.call_args.args[2])
        self.assertIn("唯一", self.confirm.call_args.args[2])
        self.upload.assert_not_called()
        frozen = w.screen.frame.copy()

        def finish_dialog(*args, preview):
            self.assertEqual(preview, frozen)
            w.screen.frame.fill(0)
            return True

        self.confirm.side_effect = finish_dialog
        self.upload.return_value = {"frames": 1, "packets": 16}
        w.snapshot.click()
        self.idle()
        self.assertEqual(self.upload.call_args.args[:3], ("usb1", [frozen], [100]))
        self.assertIn("不会走时", w.message.text())
        self.assertIs(w.screen.media, media)
        self.clock.assert_not_called()
        self.use_receiver()
        self.assertFalse(w.snapshot.isEnabled())
        w.snapshot.click()
        self.upload.assert_called_once()

    def test_direct_snapshot_aborts_on_path_change_and_history_is_cleared(self):
        w = self.w
        self.use_receiver()
        self.ready = {"usb": True, "ready": True, "path": "usb2"}
        w._detected(dict(self.ready))
        w.navigate(3)
        self.assertIsNone(w.screen.battery)
        self.assertIn("67%", w.screen.battery_history.text())
        w.battery_watch.clear()
        self.assertFalse(w.screen.battery_history.isVisible())

        def change(*args, **kwargs):
            w._detected(dict(self.ready, path="usb3"))
            return True

        self.confirm.side_effect = change
        w.snapshot.click()
        self.upload.assert_not_called()
        self.assertIn("连接已变化", w.message.text())

    def test_lcd_logging_is_opt_in_and_does_not_initiate_usb(self):
        w = self.w
        w.navigate(3)
        self.assertTrue(w.lcd_logs.isVisible())
        self.assertFalse(w.lcd_log.enabled)
        with patch.object(studio.LcdLogDialog, "exec", lambda dlg: dlg.toggle.click()):
            w.lcd_logs.click()
        self.assertTrue(w.lcd_log.enabled)
        self.assertEqual(w.lcd_log.read_text(), "")
        w.screen.styles.button(2).click()
        self.clock.assert_not_called()
        self.upload.assert_not_called()
        w.sync.click()
        self.idle()
        self.clock.assert_called_once()
        self.assertIn("数码", w.lcd_log.read_text())
        self.assertIn("不传字体", w.lcd_log.read_text())
        w.navigate(0)
        self.assertFalse(w.lcd_logs.isVisible())

    def test_clock_snapshot_uses_confirmed_image_not_the_clock_command(self):
        w = self.w
        w.navigate(3)
        page = w.screen
        page.styles.button(2).click()
        page.themes.button(1).click()
        frozen = page.frame.copy()
        with patch.object(
            screen_view.ArtworkDialog,
            "exec",
            lambda dialog: dialog.tabs.button(1).click() or 1,
        ):
            page.make_art.click()
        self.assertEqual(page.media.artwork, "snapshot")
        self.assertEqual(page.frame, frozen)
        self.assertFalse(page.clock.isActive() or page.player.isActive())
        self.assertFalse(w.sync.isEnabled() or w.sync.isVisible())
        self.assertTrue(w.upload.isEnabled())
        self.confirm.assert_not_called()
        self.upload.assert_not_called()
        w.upload.click()
        self.assertIn("不会更新", self.confirm.call_args.args[2])
        self.assertIn("唯一", self.confirm.call_args.args[2])
        self.upload.assert_not_called()
        self.confirm.return_value = True
        self.upload.return_value = {"frames": 1, "packets": 16}
        w.upload.click()
        self.idle()
        path, frames, delays, _ = self.upload.call_args.args
        self.assertEqual((path, frames, delays), ("usb1", [frozen], [100]))
        payload = studio.screen_upload.encode_media(frames, delays)
        self.assertEqual(payload[0], 1)
        self.assertEqual(
            bytes(page.display.image.constBits()), payload[256 : 256 + 240 * 135 * 2]
        )
        self.clock.assert_not_called()
        page.sources.button(0).click()
        self.assertTrue(w.sync.isEnabled())
        w.sync.click()
        self.idle()
        self.clock.assert_called_once_with("usb1")
        self.assertIn("字体和配色不变", w.message.text())
        self.upload.assert_called_once()

    def test_nameplate_preserves_import_settings_and_never_uploads_automatically(self):
        w = self.w
        media = self.show_media()
        page = w.screen
        page.first_frame.setValue(2)
        page.speed.setCurrentIndex(page.speed.findData(200))
        page.sources.button(0).click()
        with patch.object(screen_view.ArtworkDialog, "exec", return_value=0):
            page.make_art.click()
        self.assertEqual(page.sources.checkedId(), 0)
        with patch.object(screen_view.ArtworkDialog, "exec", return_value=1):
            page.make_art.click()
        self.assertEqual(page.media.artwork, "nameplate")
        self.assertTrue(page.restore_import.isVisible())
        page.restore_import.click()
        self.assertEqual(page.media, media.clip(2, 2, 200))
        self.assertEqual(page.frame, media.frames[1][1])
        self.assertFalse(page.restore_import.isVisible())
        self.upload.assert_not_called()
        self.clock.assert_not_called()

    def test_bt_clock_and_artwork_are_local_while_filter_and_battery_follow_source(
        self,
    ):
        w = self.w
        self.ready = {
            "ready": False,
            "bluetooth": {
                "available": True,
                "connected": [1],
                "paired": [1],
                "battery": 71,
                "unknown": [],
            },
        }
        w.scan()
        self.idle()
        w.navigate(1)
        self.assertIn("BT1", w.key_detection.source_button.text())
        self.assertFalse(w.key_detection.source_button.isChecked())
        self.assertEqual(w.battery_watch.current, ("BT1", 71))
        w.navigate(2)
        self.assertTrue(w.battery_history.isVisible())
        w.navigate(3)
        page = w.screen
        self.assertFalse(w.sync.isEnabled())
        page.sources.button(1).click()
        self.assertFalse(w.upload.isEnabled() or page.save_button.isEnabled())
        self.assertIsNone(w.board.frame)
        page.sources.button(0).click()
        with patch.object(screen_view.ArtworkDialog, "exec", return_value=1):
            page.make_art.click()
        self.assertFalse(w.upload.isEnabled())
        self.assertTrue(page.save_button.isEnabled())
        w.upload.click()
        self.upload.assert_not_called()
        self.clock.assert_not_called()
        self.query.assert_not_called()
        self.ready["bluetooth"]["connected"] = [1, 2]
        w.scan()
        self.idle()
        self.assertIsNone(w.battery_watch.current)
        self.assertFalse(w.key_detection.source_button.isEnabled())

    def test_desktop_clock_keeps_time_across_pages_and_closes_with_studio(self):
        w = self.w
        w.navigate(3)
        page = w.screen
        page.float_button.click()
        clock = page.floating
        self.assertTrue(clock.timer.isActive())
        self.assertTrue(clock.isVisible())
        page.themes.button(1).click()
        self.assertEqual(clock.image.pixelColor(0, 0).name(), "#1c1008")
        page.sources.button(1).click()
        w.navigate(0)
        self.assertTrue(clock.timer.isActive())
        self.assertFalse(page.clock.isActive())
        w.close()
        self.assertFalse(clock.timer.isActive() or clock.isVisible())
        self.upload.assert_not_called()
        self.clock.assert_not_called()

    def test_upload_failure_stays_visible_after_disconnect(self):
        self.show_media()
        self.confirm.return_value = True
        self.upload.side_effect = RuntimeError("第 3 包失败")
        self.ready = {"ready": False, "usb": False, "path": ""}
        self.w.upload.click()
        self.idle()
        self.assertIn("第 3 包失败", self.w.message.text())
        self.assertFalse(self.w.upload.isEnabled())

    def test_legacy_presets_migrate_and_invalid_file_falls_back(self):
        path = self.w.presets_path
        path.write_text(json.dumps([["旧版", 2, 4]]), encoding="utf-8")
        self.assertEqual(studio.load_presets(path), [["旧版", 2, 4, None, 3]])
        path.write_text(json.dumps([["损坏", 2, 4, 0, -1]]), encoding="utf-8")
        self.assertEqual(studio.load_presets(path), studio.DEFAULTS)

    def use_receiver(self):
        self.ready = {
            "ready": False,
            "path": "",
            "usb": False,
            "receiver": True,
            "receiver_path": "rx1",
        }
        self.w.reload.click()
        self.idle()

    def test_wireless_auto_probe_once_and_never_replay_a_preview(self):
        w = self.w
        self.use_receiver()
        self.query.assert_called_once_with("rx1")
        self.assertIn("67%", w.details[1].text())
        self.assertEqual(w.screen.battery, 67)
        self.assertEqual(w.battery_watch.current, ("2.4G", 67))
        self.assertEqual(w.connection.charge.text().strip(), "67%")
        self.wireless.assert_not_called()
        w.preset_buttons[1].click()
        self.idle()
        self.wireless.assert_called_once_with("rx1", 2, 5, None, 3)
        self.apply.assert_not_called()
        w.scan()
        self.idle()
        self.query.assert_called_once()
        self.assertEqual(w.applied["mode"], 2)
        self.ready["receiver_path"] = "rx2"
        self.query.return_value = {"online": False, "battery": None}
        w.scan()
        self.idle()
        self.assertIsNone(w.screen.battery)
        self.assertIsNone(w._target())
        self.assertIsNone(w.applied)
        self.assertEqual(self.query.call_args_list, [call("rx1"), call("rx2")])
        w.lights.modes.button(3).click()
        self.idle()
        self.assertEqual(self.query.call_count, 3)
        self.wireless.assert_called_once()
        self.query.return_value = {"online": True, "battery": 74}
        w.connection.receiver.click()
        self.idle()
        self.assertEqual(w.screen.battery, 74)
        self.wireless.assert_called_once()
        self.assertTrue(w.retry.isVisible())
        w.retry.click()
        self.idle()
        self.assertEqual(self.wireless.call_args.args[:2], ("rx2", 3))

    def test_first_explicit_edit_after_wake_probes_and_sends_latest_only(self):
        self.query.return_value = {"online": False, "battery": None}
        self.use_receiver()
        w = self.w
        self.query.return_value = {"online": True, "battery": 84}
        w.lights.modes.button(3).click()
        w.lights.modes.button(4).click()
        self.idle()
        self.assertEqual(self.query.call_count, 2)
        self.wireless.assert_called_once_with("rx1", 4, 5, None, 3)
        self.assertIn("键盘已回应", w.message.text())

    def test_radio_failure_does_not_retry_and_forgets_confirmed_state(self):
        self.use_receiver()
        self.wireless.side_effect = RuntimeError("接收器回应超时")
        self.w.preset_buttons[1].click()
        self.idle()
        self.assertIsNone(self.w._target())
        self.assertIsNone(self.w.applied)
        self.assertIsNone(self.w.screen.battery)
        self.assertIn("回应超时", self.w.message.text())
        self.query.assert_called_once()
        self.wireless.assert_called_once()

    def test_wide_layout_docks_presets_and_resizes_after_shrinking(self):
        w = self.w
        w.resize(3440, 1392)
        self.app.processEvents()
        self.assertTrue(w.wide)
        self.assertGreater(w.board._view()[0], 2.5)
        self.assertGreater(w.lights.height(), 355)
        self.assertGreater(w.profile_panel.x(), w.pages.geometry().right())
        w.resize(990, 630)
        self.app.processEvents()
        self.assertFalse(w.wide)
        self.assertTrue(w.preset_buttons[1].isVisible())
        self.assertLessEqual(w.lights.height(), 228)
        self.assertTrue(
            w.findChild(studio.QFrame, "side").isAncestorOf(w.profile_panel)
        )

    def test_usb_battery_query_is_explicit_transient_and_ignores_ff(self):
        w = self.w
        with patch.object(
            studio.usb_battery, "query_usb_battery", side_effect=[None, 63, 74]
        ) as read:
            w.navigate(2)
            w.scan()
            self.idle()
            read.assert_not_called()
            w.usb_probe.click()
            self.idle()
            read.assert_called_once_with("usb1")
            self.assertIn("FF", w.message.text())
            self.assertIsNone(w.screen.battery)
            self.assertFalse(w.connection.charge.text())
            w.usb_probe.click()
            self.idle()
            self.assertEqual(w.screen.battery, 63)
            self.assertIn("63%", w.connection.charge.text())
            self.assertFalse(w.battery_watch.records)
            w._expire_usb_battery()
            self.assertIsNone(w.screen.battery)
            w.usb_probe.click()
            self.idle()
            self.assertEqual(w.screen.battery, 74)
            self.query.assert_not_called()
            self.use_receiver()
            self.assertIsNone(w.usb_battery)
            self.assertEqual(w.screen.battery, 67)
            self.assertFalse(w.usb_probe.isEnabled())

    def test_usb_has_priority_even_after_wireless_query(self):
        w = self.w
        self.ready.update(receiver=True, receiver_path="rx1", wired_present=True)
        w.reload.click()
        self.idle()
        w.navigate(2)
        w.probe.click()
        self.idle()
        self.query.assert_called_once_with("rx1")
        self.assertTrue(w.rx_online)
        w.preset_buttons[1].click()
        self.idle()
        self.apply.assert_called_once_with("usb1", 2, 5, None, 3)
        self.wireless.assert_not_called()

    def test_unanswered_probe_clears_wireless_target_and_battery(self):
        w = self.w
        self.ready = {
            "ready": False,
            "path": "",
            "usb": False,
            "receiver": True,
            "receiver_path": "rx1",
        }
        w.reload.click()
        self.idle()
        w.navigate(2)
        w.probe.click()
        self.idle()
        self.query.return_value = {"online": False, "battery": None}
        w.probe.click()
        self.idle()
        self.assertIsNone(w.screen.battery)
        self.assertIsNone(w._target())
        w.preset_buttons[1].click()
        self.idle()
        self.wireless.assert_not_called()
        self.apply.assert_not_called()

    def show_media(self):
        self.w.navigate(3)
        frames = []
        for i in range(2):
            fit = screen_view.QImage(240, 135, screen_view.QImage.Format_RGB888)
            fit.fill(0xFF0000 + i)
            fill = fit.copy()
            fill.fill(0x00FF00 + i)
            frames.append((fit, fill))
        media = screen_view.Media("测试.gif", frames, [100, 200])
        self.w.screen._finish(media, "")
        self.w.screen.scaling.button(1).click()
        return media

    def test_upload_cancel_then_confirm_tracks_progress_and_selected_scaling(self):
        w = self.w
        media = self.show_media()
        self.assertTrue(w.upload.isVisible())
        self.assertFalse(w.sync.isVisible())
        w.upload.click()
        self.confirm.assert_called_once()
        self.assertIn("测试.gif", self.confirm.call_args.args[2])
        self.upload.assert_not_called()
        progress = []

        def transfer(path, frames, durations, callback):
            callback(1, 3)
            callback(3, 3)
            return {"frames": 2, "packets": 3}

        self.confirm.return_value = True
        self.upload.side_effect = transfer
        w.progress.valueChanged.connect(
            lambda value: progress.append(
                (value, w.progress.maximum(), w.progress.isVisible())
            )
        )
        w.upload.click()
        self.assertFalse(w.screen.isEnabled())
        self.assertFalse(w.reload.isEnabled())
        self.idle()
        self.upload.assert_called_once()
        path, frames, durations, _ = self.upload.call_args.args
        self.assertEqual(path, "usb1")
        self.assertEqual(frames, [pair[1] for pair in media.frames])
        self.assertEqual(durations, media.durations)
        self.assertIn((1, 3, True), progress)
        self.assertIn((3, 3, True), progress)
        self.assertFalse(w.progress.isVisible())
        self.assertTrue(w.screen.isEnabled())
        self.assertIn("2 帧", w.message.text())
        self.clock.assert_not_called()

    def test_upload_rechecks_path_after_confirmation_and_unblocks_on_error(self):
        w = self.w
        self.show_media()

        def switch_device(*args):
            self.ready["path"] = "usb2"
            w._detected(dict(self.ready))
            return True

        self.confirm.side_effect = switch_device
        w.upload.click()
        self.upload.assert_not_called()
        self.confirm.side_effect = None
        self.confirm.return_value = True
        self.upload.side_effect = RuntimeError("小屏传输异常")
        w.upload.click()
        self.idle()
        self.upload.assert_called_once()
        self.assertIn("小屏传输异常", w.message.text())
        self.assertTrue(w.screen.isEnabled())
        self.assertTrue(w.upload.isEnabled())
        self.assertFalse(w.progress.isVisible())
        self.assertTrue(w.nav.button(0).isEnabled())

    def test_preset_import_backs_up_before_replacing_and_does_not_apply(self):
        w = self.w
        old, preview = [p.copy() for p in w.presets], w.lights.raw()
        new = [["绿光", 2, 3, 0x00FF00, 2]]
        source = w.presets_path.with_name("import.json")
        backup = source.with_name("presets.previous.json")
        source.write_text(json.dumps(new), encoding="utf-8")
        with (
            patch.object(
                studio.QFileDialog, "getOpenFileName", return_value=(str(source), "")
            ),
            patch.object(studio, "write_presets", wraps=studio.write_presets) as write,
        ):
            w.import_presets()
            write.assert_not_called()
            self.confirm.return_value = True
            w.import_presets()
            self.assertEqual(
                write.call_args_list, [call(backup, old), call(w.presets_path, new)]
            )
        self.idle()
        self.assertEqual(studio.parse_presets(backup), old)
        self.assertEqual(studio.parse_presets(w.presets_path), new)
        self.assertEqual(w.presets, new)
        self.assertEqual(w.lights.raw(), preview)
        self.apply.assert_not_called()
        self.wireless.assert_not_called()

    def test_stream_survives_navigation_and_uses_confirmed_usb_restore_snapshot(self):
        w = self.w
        w.navigate(6)
        self.assertTrue(w.music_switch.isEnabled())
        w.music_switch.click()
        self.confirm.assert_called_once()
        self.stream.assert_not_called()
        self.assertFalse(w.music_switch.isChecked())
        w.preset_buttons[1].click()
        self.idle()
        w.navigate(6)
        audio = self.loopback.return_value
        audio.duration = None
        audio.read.return_value = (3,) * 20
        w.music.toggle.click()
        w.music.timer.stop()
        w.music._tick()
        consumed = Event()
        received = []

        def stream(path, frames, restore, progress, style):
            received.append(next(frames))
            consumed.set()
            if w.music_stop.wait(2):
                received.append(next(frames, None))
            return {"frames": 1, "restored": True}

        self.stream.side_effect = stream
        w.music_switch.click()
        self.assertTrue(consumed.wait(2))
        for page in (0, 3, 2, 6, 1, 0):
            w.nav.button(page).click()
            self.assertTrue(w.music.playing)
            self.assertEqual(w.live_music.isVisible(), page != 6)
            self.assertFalse(w.music_stop.is_set())
        self.assertTrue(w.board.music_colors)
        w.showMinimized()
        self.app.processEvents()
        self.assertTrue(w.music.playing)
        w.showNormal()
        w.live_music.open.click()
        self.assertEqual(w.page, 6)
        w.music.style_panel.effects["mirror"].click()
        self.assertEqual(self.stream.call_args.args[4]().effect, "mirror")
        w.navigate(0)
        w.live_music.stop.click()
        self.idle()
        self.stream.assert_called_once()
        path, _, restore, _, _ = self.stream.call_args.args
        self.assertEqual(path, "usb1")
        self.assertEqual(
            restore, {"mode": 2, "brightness": 5, "color": None, "speed": 3}
        )
        self.assertIsNot(restore, w.applied)
        self.assertEqual(received, [(3,) * 20, None])
        self.assertEqual(w.latest_levels, (0,) * 20)
        self.assertFalse(w.music.playing or w.music_switch.isChecked())
        audio.close.assert_called_once()
        self.assertIn("普通灯效", w.music_notice)
        self.apply.assert_called_once()

    def choose_restore(self, title):
        menu = studio.QMenu(self.w)

        def choose(*args):
            return next(a for a in menu.actions() if a.text().startswith(title))

        with (
            patch.object(studio, "QMenu", return_value=menu),
            patch.object(menu, "exec", choose),
        ):
            self.w.music.restore_button.click()

    def test_pick_ending_preset_without_applying_it_until_music_stops(self):
        w = self.w
        w.navigate(6)
        self.choose_restore("按键反馈")
        self.assertIn("单点亮", w.music.restore_button.text())
        self.assertIsNone(w.applied)
        self.assertIsNone(w.restore_history)
        self.apply.assert_not_called()
        w.music.sources.button(2).click()
        self.stream.return_value = {"frames": 2, "restored": True}
        w.music_switch.click()
        self.idle()
        self.assertEqual(self.stream.call_args.args[2], studio.normalize_lighting(2, 5))
        self.confirm.assert_not_called()
        self.assertEqual(w.applied, studio.normalize_lighting(2, 5))
        self.assertEqual(w.board.mode, 2)
        self.assertFalse(w.dirty)
        self.assertEqual(w.applied, w.restore_history)
        self.assertIsNone(w.restore_choice)
        self.assertIn("单点亮", w.music_notice)
        self.apply.assert_not_called()

    def test_previous_light_is_opt_in_on_same_path_and_never_sent_on_reconnect(self):
        w = self.w
        w.preset_buttons[1].click()
        self.idle()
        expected = w.applied.copy()
        w._detected({})
        w._detected(dict(self.ready, path="usb2"))
        self.assertIsNone(w.restore_history)
        w._detected(dict(self.ready))
        self.assertIsNone(w.applied)
        self.assertEqual(w.restore_history, expected)
        self.apply.assert_called_once()
        w.navigate(6)
        w.music.sources.button(2).click()
        w.music_switch.click()
        self.assertIn("上次本机记录", self.confirm.call_args.args[2])
        self.stream.assert_not_called()
        self.choose_restore("上次 USB 记录")
        self.stream.return_value = {"frames": 0, "restored": False}
        w.music_switch.click()
        self.idle()
        self.confirm.assert_called_once()
        self.assertEqual(self.stream.call_args.args[2], expected)
        self.assertIsNone(w.applied)
        self.use_receiver()
        self.assertIsNone(w.restore_history)
        self.assertIsNone(w.restore_choice)
        self.wireless.assert_not_called()

    def test_restart_offers_saved_light_without_assuming_it_is_still_active(self):
        w = self.w
        w.preset_buttons[1].click()
        self.idle()
        w.prefs.sync()
        self.assertIsNotNone(w.applied)
        other = studio.Studio(auto_scan=False)
        self.addCleanup(other.deleteLater)
        self.addCleanup(other.close)
        other._detected(dict(self.ready))
        self.assertEqual(other.restore_history, w.applied)
        self.assertIsNone(other.applied)
        self.assertIsNone(other.restore_choice)
        self.apply.assert_called_once()
        self.stream.assert_not_called()

    def test_invalid_stop_history_is_ignored(self):
        w = self.w
        w.preset_buttons[1].click()
        self.idle()
        key = "music/last-light-v1-usb"
        raw = w.prefs.value(key)
        self.assertNotIn(self.ready["path"], raw)
        identity, snapshot = json.loads(raw)
        for invalid in (
            raw[:-1],
            json.dumps([identity, dict(snapshot, brightness=8)]),
            json.dumps([identity, dict(snapshot, color=True)]),
            json.dumps([identity, [0xFFFFFF]]),
            json.dumps([identity, [0xFFFFFF, -1]]),
        ):
            with self.subTest(invalid=invalid):
                w.prefs.setValue(key, invalid)
                self.assertIsNone(
                    studio.music_restore.previous(w.prefs, w._candidate())
                )
        self.apply.assert_called_once()

    def test_failed_lighting_or_restore_never_replaces_last_confirmed_record(self):
        w = self.w
        w.preset_buttons[1].click()
        self.idle()
        original = w.applied.copy()
        self.apply.side_effect = RuntimeError("写入失败")
        w.preset_buttons[0].click()
        self.idle()
        self.assertIsNone(w.applied)
        w.navigate(6)
        self.choose_restore("夜间微光")
        w.music.sources.button(2).click()
        self.stream.side_effect = RuntimeError("未确认恢复")
        w.music_switch.click()
        self.idle()
        self.assertIsNone(w.applied)
        self.assertIsNone(w.restore_choice)
        self.assertEqual(w.restore_history, original)
        self.assertEqual(
            studio.music_restore.previous(w.prefs, w._candidate()), original
        )

    def test_palette_history_scaled_once_and_not_eligible_for_wireless(self):
        w = self.w
        w.presets.append(["分区", 1, 2, None, 3, [0xFF0000] * 100])
        w.navigate(6)
        self.choose_restore("分区")
        expected = (0x660000,) * 100
        self.assertEqual(w.restore_choice, expected)
        self.assertIsNone(
            studio.music_restore.preset_snapshot(w.presets[-1], "receiver")
        )
        w.music.sources.button(2).click()
        self.stream.return_value = {"frames": 2, "restored": True}
        w.music_switch.click()
        self.idle()
        self.assertEqual(self.stream.call_args.args[2], expected)
        self.assertEqual(
            studio.music_restore.previous(w.prefs, w._candidate()), expected
        )
        self.assertIn("逐键", w.music.restore_button.text())

    def test_stream_does_not_keep_sending_obsolete_levels(self):
        w = self.w
        frames = w._music_frames()
        w.music_stop.clear()
        with patch.object(studio, "monotonic", return_value=12) as now:
            w._levels((3,) * 20)
            self.assertEqual(next(frames), (3,) * 20)
            now.return_value = 13.01
            self.assertEqual(next(frames), (0,) * 20)
            w._levels((1,) * 20)
            self.assertEqual(next(frames), (1,) * 20)
            w.music_stop.set()
            self.assertIsNone(next(frames, None))

    def test_recent_ack_count_expires_at_one_second(self):
        rate = studio.FrameRate()
        with patch(
            "fire100_inspector.music_tray.monotonic",
            side_effect=[0.1, 0.8, 1.05, 1.15, 1.9],
        ):
            rate.add()
            rate.add()
            self.assertEqual(rate.recent(), 2)
            self.assertEqual(rate.recent(), 1)
            self.assertEqual(rate.recent(), 0)

    def test_background_stream_keeps_ticking_and_stops_from_tray(self):
        w = self.w
        w.preset_buttons[1].click()
        self.idle()
        w.navigate(6)
        audio = self.loopback.return_value
        audio.read.return_value = (4,) * 20
        audio.duration = None
        stopped = Event()

        def stream(path, frames, restore, progress, style):
            progress(1)
            if w.music_stop.wait(3):
                stopped.set()
            return {"frames": 1, "restored": True}

        self.stream.side_effect = stream
        w.music_switch.click()
        w.navigate(0)
        with patch.object(w.tray, "available", return_value=True):
            w.background.click()
            try:
                self.assertTrue(w.tray.background)
                self.assertFalse(w.isVisible())
                # Wait for both asynchronous callbacks, independent of UI load.
                deadline = time.monotonic() + 2
                while (
                    not (any(w.latest_levels) and w.music_frames)
                    and time.monotonic() < deadline
                ):
                    QTest.qWait(10)
                self.assertTrue(w.music.playing)
                self.assertTrue(any(w.latest_levels))
                self.assertFalse(w.music_stop.is_set())
                self.assertGreater(audio.read.call_count, 0)
                w._audio_status()
                self.assertIn("近 1 秒回应 1 帧", w.tray.status.text())
            finally:
                w.tray.stop.trigger()
                self.idle()
            self.assertTrue(stopped.is_set())
            self.assertFalse(w.tray.stop.isEnabled())
            self.assertFalse(w.music.playing)
            self.assertEqual(w.applied["mode"], 2)
            self.assertIsNone(w.board.music_colors)
            self.assertTrue(w.tray.background)
            w.tray.open.trigger()
            self.assertTrue(w.isVisible())
            self.assertFalse(w.tray.background or w.music_timer.isActive())
        self.stream.assert_called_once()
        audio.close.assert_called_once()

    def test_close_to_tray_is_opt_in_and_keeps_preview_distinct(self):
        w = self.w
        w.navigate(6)
        w.music.sources.button(2).click()
        w.music.toggle.click()
        self.assertFalse(w.close_to_tray.isChecked())
        w.close_to_tray.click()
        self.assertTrue(w.prefs.value("music/closeToTray", False, type=bool))
        with patch.object(w.tray, "available", return_value=True):
            self.assertFalse(w.close())
            self.assertTrue(w.tray.background and w.music.playing)
            self.assertIn("预览", w.tray.status.text())
            w.tray.open.trigger()
            self.assertTrue(w.music.playing and w.isVisible())
            w.tray.on_close.trigger()
            self.assertFalse(w.close_to_tray.isChecked())
            self.assertTrue(w.close())
            self.assertFalse(w.music.playing or w.tray.background)
        self.stream.assert_not_called()

    def test_missing_tray_minimizes_and_recovers_without_losing_session(self):
        w = self.w
        w.navigate(6)
        w.music.sources.button(2).click()
        w.music.toggle.click()
        with patch.object(w.tray, "available", return_value=False):
            w.background.click()
            self.assertTrue(w.isMinimized() and w.music.playing)
            self.assertFalse(w.tray.background)
        w.showNormal()
        with patch.object(w.tray, "available", return_value=True):
            w.background.click()
        with patch.object(w.tray, "available", return_value=False):
            w._audio_status()
            self.assertTrue(w.isMinimized() and w.music.playing)
            self.assertFalse(w.tray.background)
        w.music.stop()

    def test_hidden_source_error_is_reported_and_audio_released(self):
        w = self.w
        w.navigate(6)
        audio = self.loopback.return_value
        audio.read.side_effect = OSError("device removed")
        w.music.toggle.click()
        with (
            patch.object(w.tray, "available", return_value=True),
            patch.object(w.tray.tray, "showMessage") as notice,
        ):
            w.background.click()
            w.music._tick()
            w._audio_status()
            notice.assert_called_once()
            self.assertIn("需要检查", w.tray.status.text())
            self.assertFalse(w.music.playing)
            w.tray.open.trigger()
            self.assertIn("音频流已中断", w.message.text())
            audio.close.assert_called_once()

    def test_wireless_music_one_click_progress_restore_and_failure(self):
        self.use_receiver()
        w = self.w
        w.preset_buttons[1].click()
        self.idle()
        w.scan()
        self.idle()
        w.navigate(6)
        w.music.sources.button(2).click()

        def stream(path, frames, restore, progress, style, cancelled):
            progress(1)
            w.music_stop.wait(2)
            return {"frames": 1, "restored": True}

        self.radio_stream.side_effect = stream
        w.music_switch.click()
        end = time.monotonic() + 1
        while w.music_frames != 1 and time.monotonic() < end:
            self.app.processEvents()
        self.assertIn("已回应 1 帧", w.message.text())
        self.assertTrue(w.music.playing)
        w.music_switch.click()
        self.idle()
        self.assertEqual(self.radio_stream.call_args.args[0], "rx1")
        self.assertEqual(self.radio_stream.call_args.args[2]["mode"], 2)
        self.assertEqual(w.applied["mode"], 2)
        self.assertFalse(w.music.playing)
        self.stream.assert_not_called()
        self.loopback.assert_not_called()
        self.confirm.assert_not_called()
        self.radio_stream.side_effect = RuntimeError("频谱通信中断")
        w.music_switch.click()
        self.idle()
        self.assertIsNone(w.applied)
        self.assertIsNone(w._target())
        self.assertFalse(w.music.playing or w.music_switch.isChecked())
        self.assertIn("频谱通信中断", w.message.text())

    def test_retry_from_system_preview_after_receiver_timeout(self):
        self.query.return_value = {"online": False, "battery": None}
        self.use_receiver()
        w = self.w
        w.navigate(6)
        self.assertTrue(w.music_switch.isEnabled())
        self.assertIn("重连", w.music_switch.text())
        self.assertIsNone(w._target())
        self.confirm.return_value = True
        audio = self.loopback.return_value
        audio.read.return_value = (2, 3) * 10
        audio.duration = None
        w.music.toggle.click()
        w.music.timer.stop()
        w.music._tick()
        self.radio_stream.side_effect = RuntimeError("2.4G 连接查询超时")
        w.music_switch.click()
        self.idle()
        self.assertTrue(w.music.playing)
        self.assertIn("超时", w.message.text())
        self.assertTrue(w.music_switch.isEnabled())
        self.assertIn("重连", w.music_switch.text())
        observed = []

        def stream(path, frames, restore, progress, style, cancelled):
            observed.append(next(frames))
            progress(1)
            w.music_stop.wait(2)
            observed.append(cancelled())
            return {"frames": 1, "restored": True}

        self.radio_stream.side_effect = stream
        w.music_switch.click()
        deadline = time.monotonic() + 1
        while w.music_frames == 0 and time.monotonic() < deadline:
            self.app.processEvents()
        self.assertEqual(w._target(), ("receiver", "rx1"))
        w.music_switch.click()
        self.idle()
        self.assertEqual(observed, [(2, 3) * 10, True])
        self.loopback.assert_called_once()
        self.assertFalse(w.music.playing)
        self.query.return_value = {"online": True, "battery": 53}
        w.scan()
        self.idle()
        self.assertEqual(w.screen.battery, 53)
        self.wireless.assert_not_called()

    def test_bt1_with_parked_receiver_has_no_automatic_or_click_device_calls(self):
        self.ready = {
            "usb": False,
            "ready": False,
            "wired_present": False,
            "receiver": True,
            "receiver_path": "rx1",
            "bluetooth": {
                "available": True,
                "paired": [1],
                "connected": [1],
                "unknown": [],
                "battery": 100,
            },
        }
        w = self.w
        for _ in range(2):
            w.scan()
            self.idle()
            w.navigate(2)
            self.assertIn("待机", w.details[1].text())
            self.assertIn("BT1 已连接", w.details[2].text())
            self.assertEqual(w.connection.charge.text().strip(), "100%")
            self.assertFalse(w.probe.isEnabled() or w.connection.receiver.isEnabled())
            w.navigate(3)
            self.assertTrue(w.screen.bluetooth)
            self.assertEqual(w.screen.battery, 100)
            self.assertFalse(w.sync.isEnabled() or w.upload.isEnabled())
            w.navigate(6)
            self.assertFalse(w.music_switch.isEnabled())
            w.music_switch.click()
            w.pick(1)
            w.lights.change_color(0x123456)
            self.idle()
            self.assertIsNone(w._candidate())
            self.assertIsNone(w.pending)
            self.assertIsNone(w.applied)
        for operation in (
            self.query,
            self.apply,
            self.wireless,
            self.clock,
            self.upload,
            self.stream,
            self.radio_stream,
            self.gradient,
        ):
            operation.assert_not_called()

    def test_connected_bluetooth_blocks_receiver_and_music(self):
        self.use_receiver()
        self.ready["bluetooth"] = {"connected": [1], "battery": 83, "paired": [1]}
        self.w.scan()
        self.idle()
        w = self.w
        self.assertIsNone(w._candidate())
        self.assertIsNone(w.rx_battery)
        w.navigate(6)
        self.assertFalse(w.music_switch.isEnabled())
        w.music_switch.click()
        self.radio_stream.assert_not_called()
        self.loopback.assert_not_called()
        w.pick(1)
        self.idle()
        self.wireless.assert_not_called()

    def test_preset_row_deletion_is_local_confirmed_and_backed_up(self):
        w = self.w
        w.pick(1, send=False)
        current = w.lights.raw()
        old = w.presets.copy()
        w.delete_buttons[0].click()
        self.assertEqual(w.presets, old)
        self.confirm.return_value = True
        with patch.object(studio, "write_presets", side_effect=OSError):
            w.delete_buttons[0].click()
        self.assertEqual(w.presets, old)
        w.delete_buttons[0].click()
        self.assertEqual(w.current, 0)
        self.assertTrue(w.preset_buttons[0].isChecked())
        self.assertEqual(
            studio.parse_presets(w.presets_path.with_name("presets.previous.json")), old
        )
        self.assertEqual(studio.parse_presets(w.presets_path), old[1:])
        w.delete_buttons[0].click()
        self.assertIsNone(w.current)
        self.assertEqual(w.lights.raw(), current)
        self.assertFalse(w.delete_buttons[0].isEnabled())
        self.assertFalse(w.preset_buttons[0].isChecked())
        self.apply.assert_not_called()

    def test_full_import_protects_against_a_thirteenth_entry(self):
        w = self.w
        source = w.presets_path.with_name("full.json")
        rows = [[str(i), 1, 4, None, 3] for i in range(12)]
        studio.write_presets(source, rows)
        self.confirm.return_value = True
        with patch.object(
            studio.QFileDialog, "getOpenFileName", return_value=(str(source), "")
        ):
            w.import_presets()
        self.assertFalse(w.save.isEnabled())
        self.assertFalse(w.plus.isEnabled())
        with patch.object(studio.QDialog, "exec") as opened:
            w.store(None)
            opened.assert_not_called()
        self.assertEqual(studio.parse_presets(w.presets_path), rows)
        self.apply.assert_not_called()

    def test_receiver_can_use_one_explicitly_selected_stop(self):
        self.use_receiver()
        w = self.w
        with patch.object(studio, "PaletteDialog") as dialog:
            dialog.return_value.colors = (0x112233, 0xABCDEF)
            dialog.return_value.index = 1
            dialog.return_value.exec.return_value = 2
            w.lights.palette_button.click()
        self.idle()
        self.wireless.assert_called_once_with("rx1", 1, 5, 0xABCDEF, 3)
        self.assertFalse(w.lights.palette_colors)
        self.gradient.assert_not_called()

    def test_gradient_preview_brightness_storage_and_plain_lighting(self):
        w = self.w
        colors = (0xFF0000, 0x00FF00, 0x0000FF)
        with patch.object(studio, "PaletteDialog") as dialog:
            dialog.return_value.colors = colors
            dialog.return_value.exec.return_value = 1
            w.lights.palette_button.click()
        self.idle()
        self.gradient.assert_called_once_with("usb1", colors)
        self.apply.assert_not_called()
        self.assertEqual(len(w.board.music_colors), 100)
        self.assertEqual(w.applied, colors)
        w.lights.level.button(2).click()
        self.idle()
        self.gradient.assert_called_with("usb1", (0x660000, 0x006600, 0x000066))
        with patch.object(studio.QDialog, "exec", return_value=1):
            w.save.click()
        self.assertEqual(studio.parse_presets(w.presets_path)[0][5], list(colors))
        w.lights.swatches[0].click()
        self.idle()
        self.assertIsNone(w.board.music_colors)
        self.apply.assert_called_once()
        w.pick(0)
        self.idle()
        self.assertEqual(w.lights.palette_colors, colors)
        w.navigate(6)
        w.music.sources.button(2).click()
        self.stream.return_value = {"frames": 1, "restored": True}
        w.music_switch.click()
        self.idle()
        self.assertEqual(w.applied, (0x660000, 0x006600, 0x000066))
        w.navigate(0)
        self.assertEqual(w.board.music_colors, w.palette_preview)
        self.confirm.assert_not_called()
        w.navigate(6)
        self.stream.side_effect = RuntimeError("无法确认恢复")
        w.music_switch.click()
        self.idle()
        w.navigate(0)
        self.assertTrue(w.retry.isVisible())
        self.assertIsNone(w.applied)

    def test_gradient_never_sends_a_fallback_to_receiver_or_new_device(self):
        w = self.w
        self.use_receiver()
        w.presets[1] = ["多色", 1, 4, None, 3, [0x11, 0x2200]]
        w.pick(0)
        w.pick(1)
        self.idle()
        self.assertIn("仅预览", w.message.text())
        self.assertFalse(w.retry.isVisible())
        self.ready = {"ready": True, "path": "usb2", "usb": True}
        w.scan()
        self.idle()
        self.assertTrue(w.retry.isVisible())
        self.gradient.assert_not_called()
        self.wireless.assert_not_called()
        self.apply.assert_not_called()
        w.retry.click()
        self.idle()
        self.gradient.assert_called_once()

    def test_zone_edit_uses_raw_values_and_recovers_after_usb_music(self):
        w = self.w
        w.lights.select(1, 2, 0xFF0000, 3)
        keys = tuple(
            0x00FF00 if k.label in ("W", "A", "S", "D") else 0xFF0000 for k in KEYS
        )
        with patch.object(studio, "ZoneDialog") as dlg:
            dlg.return_value.exec.return_value = 1
            dlg.return_value.colors = keys
            w.zones.click()
            self.assertEqual(set(dlg.call_args.args[0].values()), {0xFF0000})
        self.idle()
        expected = tuple(0x006600 if c == 0x00FF00 else 0x660000 for c in keys)
        self.gradient.assert_called_once_with("usb1", expected)
        self.assertEqual(w.board.music_colors[39], 0x006600)
        self.assertIn("逐键", w.lights.color_label.text())
        with patch.object(studio.QDialog, "exec", return_value=1):
            w.save.click()
        self.assertEqual(studio.parse_presets(w.presets_path)[0][5], list(keys))
        w.navigate(6)
        w.music.sources.button(2).click()
        self.stream.return_value = {"frames": 1, "restored": True}
        w.music_switch.click()
        self.idle()
        self.assertEqual(self.stream.call_args.args[2], expected)
        self.assertEqual(w.applied, expected)
        self.apply.assert_not_called()

    def test_zone_edits_never_fall_back_after_a_route_change_or_on_radio(self):
        w = self.w
        with patch.object(studio, "ZoneDialog") as dlg:
            dlg.return_value.colors = (0x123456,) * 100
            dlg.return_value.exec.return_value = 0
            before = w._draft()
            w.zones.click()
            self.assertEqual(w._draft(), before)

            def switch_usb():
                w._detected(dict(self.ready, path="other_usb"))
                return 1

            dlg.return_value.exec.side_effect = switch_usb
            w.zones.click()
            self.idle()
            self.assertTrue(w.dirty)
            self.assertTrue(w.retry.isVisible())
            self.use_receiver()
            dlg.return_value.exec.side_effect = None
            dlg.return_value.exec.return_value = 1
            w.zones.click()
            self.idle()
            self.assertIn("仅预览", w.message.text())
        self.apply.assert_not_called()
        self.gradient.assert_not_called()
        self.wireless.assert_not_called()

    def test_profile_context_actions_preserve_unsaved_values_and_selection(self):
        w = self.w
        original = w.presets[1]
        w.lights.select(1, 2, 0x123456, 3)
        draft = w._draft()
        with patch.object(studio.QDialog, "exec", return_value=1):
            w.store(None, saved_from=1)
        self.assertEqual(w.presets[-1][1:], original[1:])
        self.assertNotEqual(w.presets[-1][0], original[0])

        def rename(dialog):
            dialog.findChild(studio.QLineEdit).setText("已重命名")
            return 1

        with patch.object(studio.QDialog, "exec", rename):
            w.store(1, saved_from=1)
        self.assertEqual(w.current, 0)
        self.assertEqual(w._draft(), draft)
        self.assertEqual(
            studio.parse_presets(w.presets_path)[1], ["已重命名", *original[1:]]
        )
        self.apply.assert_not_called()
        w.pick(1)
        self.idle()
        self.apply.assert_called_once()
        new = studio.Studio(auto_scan=False)
        try:
            self.assertEqual(new.current, 1)
            self.assertIsNone(new.pending)
            self.assertIsNone(new.applied)
            self.apply.assert_called_once()
        finally:
            new.close()
            new.deleteLater()

    def test_radio_tray_quit_waits_for_restore(self):
        self.use_receiver()
        w = self.w
        w.preset_buttons[1].click()
        self.idle()
        w.navigate(6)
        w.music.sources.button(2).click()
        stopped = Event()

        def send(path, frames, restore, progress, style, cancelled):
            if w.music_stop.wait(2) and cancelled():
                stopped.set()
            return {"frames": 3, "restored": True}

        self.radio_stream.side_effect = send
        w.music_switch.click()
        with (
            patch.object(w.tray, "available", return_value=True),
            patch.object(studio.QTimer, "singleShot") as defer,
        ):
            w.close_to_tray.click()
            w.background.click()
            self.assertTrue(w.tray.background)
            w.tray.exit.trigger()
            self.assertTrue(w.closing and w.quitting)
            self.idle()
            defer.assert_any_call(0, studio.QApplication.quit)
        self.assertTrue(stopped.is_set())
        self.assertEqual(w.applied["mode"], 2)
        self.assertFalse(w.tray.background or w.music.playing)
        self.radio_stream.assert_called_once()

    def test_99_unique_host_keys_excluding_fn(self):
        self.assertEqual(len(KEYS), 100)
        self.assertEqual(len(WINDOWS_SCANS), 99)
        self.assertEqual(
            set(WINDOWS_SCANS.values()), {k.index for k in KEYS if k.label != "Fn"}
        )
