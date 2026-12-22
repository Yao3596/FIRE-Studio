"""Offline LCD clip editing and theme regression tests."""

import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
try:
    from PIL import Image
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton

    from fire100_inspector.clock_colors import ClockColorsDialog
    from fire100_inspector.clock_design import ArtworkDialog
    from fire100_inspector.screen_upload import encode_media
    from fire100_inspector.screen_view import (
        Media,
        ScreenPage,
        export_media,
        load_media,
    )
except ModuleNotFoundError as exc:
    if exc.name not in ("PIL", "PySide6"):
        raise
    QApplication = None


@unittest.skipUnless(QApplication, "Requires PySide6 and Pillow")
class ScreenEditingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.settings = QSettings(str(self.folder / "preview.ini"), QSettings.IniFormat)
        self.settings.setValue("screen/clockTheme", "invalid")
        locks = patch(
            "fire100_inspector.screen_view._locks", return_value=(False, True)
        )
        locks.start()
        self.addCleanup(locks.stop)
        self.page = self.new_page()
        path = self.folder / "square.gif"
        frames = [
            Image.new("RGB", (16, 16), color)
            for color in ("white", "red", "lime", "blue", "black")
        ]
        frames[0].save(
            path,
            save_all=True,
            append_images=frames[1:],
            duration=[20, 80, 80, 80, 120],
        )
        self.source = load_media(path)

    def new_page(self):
        page = ScreenPage(self.settings)
        self.addCleanup(page.close)
        self.addCleanup(page.clock.stop)
        self.addCleanup(page.player.stop)
        return page

    def export(self):
        target = self.folder / "out"
        with (
            patch.object(
                QFileDialog, "getSaveFileName", return_value=(str(target), "")
            ),
            patch.object(
                self.page, "_run", side_effect=lambda action, *args: action(*args)
            ) as task,
        ):
            self.page.save_button.click()
        action, path, frames, durations = task.call_args.args
        self.assertIs(action, export_media)
        return path, frames, durations

    def test_chosen_range_speed_and_scaling_reach_preview_export_and_encoder(self):
        page = self.page
        page._finish(self.source, "")
        page.scaling.button(1).click()
        page.first_frame.setValue(2)
        page.last_frame.setValue(4)
        page.speed.setCurrentIndex(page.speed.findData(150))
        self.assertEqual(page.media.durations, [50, 60, 50])
        self.assertEqual(page.media.frames, self.source.frames[1:4])
        self.assertEqual(page.player.interval(), 50)
        page._next()
        self.assertEqual(page.player.interval(), 60)
        self.assertEqual(page.frame, self.source.frames[2][1])
        page._next()
        page._next()
        self.assertEqual(page.seek.value(), 0)
        page._pause()
        path, frames, delays = self.export()
        self.assertEqual(path.suffix, ".gif")
        self.assertEqual(
            frames, [pair[page.scaling.checkedId()] for pair in page.media.frames]
        )
        self.assertEqual(delays, page.media.durations)
        with Image.open(path) as gif:
            self.assertEqual(gif.n_frames, 3)
            for i, color in enumerate(((255, 0, 0), (0, 255, 0), (0, 0, 255))):
                page.seek.setValue(i)
                self.assertEqual(page.frame.pixelColor(0, 0).getRgb()[:3], color)
                gif.seek(i)
                self.assertEqual(gif.info["duration"], delays[i])
                self.assertEqual(gif.convert("RGB").getpixel((0, 0)), color)
        payload = encode_media(frames, delays)
        self.assertEqual(payload[:4], bytes((3, 25, 30, 25)))
        for index, pixel in enumerate((b"\x00\xf8", b"\xe0\x07", b"\x1f\x00")):
            start = 256 + index * 64800
            self.assertEqual(payload[start : start + 2], pixel)

    def test_single_frame_reset_mode_switch_and_failed_import(self):
        page = self.page
        page._finish(self.source, "")
        page._pause()
        page.speed.setCurrentIndex(page.speed.findData(200))
        self.assertEqual(page.media.durations[0], 20)
        self.assertFalse(page.playing)
        page.first_frame.setValue(4)
        page.last_frame.setValue(3)
        self.assertEqual(page.first_frame.value(), 3)
        self.assertTrue(page.timeline.isHidden())
        self.assertFalse(page.player.isActive())
        self.assertFalse(page.speed.isEnabled())
        self.assertEqual(page.frame, self.source.frames[2][0])
        self.assertEqual(self.export()[0].suffix, ".png")
        page.first_frame.setValue(5)
        self.assertEqual(page.last_frame.value(), 5)
        page.sources.button(0).click()
        self.assertFalse(page.upload_ready)
        page.sources.button(1).click()
        page._finish(None, "导入失败")
        self.assertEqual(page.media.frames, self.source.frames[4:])
        page.reset_clip.click()
        self.assertEqual(page.media, self.source)
        self.assertEqual(page.speed.currentData(), 100)
        self.assertTrue(page.speed.isEnabled())
        page._finish(Media("still.png", self.source.frames[:1], [100]), "")
        self.assertTrue(page.clip_options.isHidden())
        self.assertTrue(page.timeline.isHidden())
        self.assertTrue(page.upload_ready)

    def test_slow_holds_show_capacity_limit_before_upload(self):
        page = self.page
        page._finish(Media("slow.gif", [self.source.frames[1]] * 71, [300] * 71), "")
        page.speed.setCurrentIndex(page.speed.findData(50))
        self.assertEqual(page.media.upload_frames, 142)
        self.assertFalse(page.upload_ready)
        self.assertIn("超过", page.note.text())
        page.last_frame.setValue(70)
        self.assertEqual(page.media.upload_frames, 140)
        self.assertTrue(page.upload_ready)
        page.last_frame.setValue(2)
        payload = encode_media([p[0] for p in page.media.frames], page.media.durations)
        self.assertEqual(payload[0], page.media.upload_frames)
        self.assertEqual(sum(payload[1:5]) * 2, 1200)

    def test_theme_survives_reopen_and_export(self):
        page = self.page
        self.assertEqual(page.themes.checkedId(), 0)
        colors = []
        for index in range(3):
            page.themes.button(index).click()
            colors.append(page.frame.pixel(0, 0))
        self.assertEqual(len(set(colors)), 3)
        path, _, _ = self.export()
        with Image.open(path) as png:
            self.assertEqual(
                png.getpixel((0, 0)), page.frame.pixelColor(0, 0).getRgb()[:3]
            )
        reopened = self.new_page()
        self.assertEqual(reopened.themes.checkedId(), 2)
        self.assertEqual(reopened.frame.pixel(0, 0), colors[2])

    def test_custom_theme_survives_presets_cancel_and_reopen(self):
        page = self.page
        custom = ("#010203", "#fedcba", "#ccddee")
        seen = []

        def edit(dialog):
            dialog._update_colors(custom)
            seen.append(page.frame.pixelColor(0, 0).name())
            return 1

        with patch.object(ClockColorsDialog, "exec", edit):
            page.custom_button.click()
        self.assertEqual(seen, [custom[0]])
        self.assertEqual(page._colors(), custom)
        self.assertTrue(page.custom_button.isChecked())
        page.themes.button(1).click()
        active = page._colors()

        def cancel(dialog):
            seen.append(dialog.colors)
            dialog._paint(0xABCDEF)
            return 0

        with patch.object(ClockColorsDialog, "exec", cancel):
            page.custom_button.click()
        self.assertEqual(seen[-1], custom)
        self.assertEqual(page._colors(), active)
        self.assertFalse(page.custom_button.isChecked())
        self.assertEqual(self.new_page()._colors(), active)
        with patch.object(ClockColorsDialog, "exec", return_value=1):
            page.custom_button.click()
        self.assertEqual(self.new_page()._colors(), custom)
        path, _, _ = self.export()
        with Image.open(path) as png:
            self.assertEqual(png.getpixel((0, 0)), (1, 2, 3))

    def test_digital_and_installed_font_selection_restore(self):
        page = self.page
        page.styles.button(2).click()
        self.assertEqual(self.new_page()._style(), "digital")
        self.assertNotEqual(page.frame, self.source.frames[0][0])
        if page.font_list.count() > 1:
            page.font_list.setCurrentIndex(1)
            page.font_list.activated.emit(1)
            self.assertEqual(page.styles.checkedId(), -1)
            self.assertEqual(
                self.new_page()._style(), "font:" + page.font_list.currentText()
            )
            page.styles.button(0).click()
            self.assertEqual(self.new_page()._style(), "song")
        self.settings.setValue("screen/clockStyle", "font:uninstalled-test-font")
        self.settings.setValue("screen/clockTheme", "custom")
        self.settings.setValue("screen/colors", "#000000,bad,#900000")
        reopened = self.new_page()
        self.assertEqual(reopened._style(), "song")
        self.assertEqual(reopened.themes.checkedId(), 0)

    def test_snapshot_captures_on_selection_and_stays_frozen(self):
        page = self.page
        dialog = ArtworkDialog(
            lambda: page.frame.copy(), "digital", page._colors(), page
        )
        dialog.title.setText(" ")
        self.assertFalse(dialog.use.isEnabled())
        dialog.title.setText("0123456789")
        self.assertTrue(dialog.use.isEnabled())
        page.themes.button(1).click()
        dialog.tabs.button(1).click()
        frame = page.frame.copy()
        self.assertEqual(dialog.image, frame)
        page.themes.button(2).click()
        self.assertEqual(dialog.image, frame)
        self.assertNotEqual(dialog.image, page.frame)
        dialog.tabs.button(1).click()
        self.assertEqual(dialog.image, page.frame)
        dialog.close()

    def test_compact_and_wide_layouts_allow_an_extra_usb_control(self):
        page = self.page
        page.setAttribute(Qt.WA_DontShowOnScreen)
        extra = QPushButton("USB 同步电脑时间")
        page.controls.addWidget(extra)
        page.show()
        for media in (None, self.source):
            if media:
                page._finish(media, "")
                extra.setText("上传到小屏")
            for width, height in ((732, 500), (1970, 1120)):
                page.resize(width, height)
                self.app.processEvents()
                self.assertLessEqual(page.minimumSizeHint().height(), height)
                self.assertLessEqual(page.minimumSizeHint().width(), width)
                self.assertEqual(page.clip_options.isVisible(), bool(media))
                self.assertEqual(page.clock_options.isVisible(), not media)
                self.assertLess(extra.geometry().bottom(), page.save_button.y())
                self.assertGreaterEqual(page.display.height(), 160)
