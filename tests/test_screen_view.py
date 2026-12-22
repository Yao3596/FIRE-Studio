"""Offline LCD media checks with generated fixtures and no device I/O."""

import os
import sys
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
try:
    from PIL import Image
    from PySide6.QtCore import QRectF, QSettings, Qt
    from PySide6.QtGui import QColor, QFontDatabase, QImage, QPainter
    from PySide6.QtWidgets import QApplication

    from fire100_inspector.connection_icons import draw_connection_icon
    from fire100_inspector.screen_view import (
        MediaError,
        ScreenPage,
        clock_frame,
        export_media,
        load_media,
    )
except ModuleNotFoundError as exc:
    if exc.name not in ("PIL", "PySide6"):
        raise
    QApplication = None


@unittest.skipUnless(QApplication, "Requires PySide6 and Pillow")
class ScreenMediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_png_fit_and_fill_composite_transparency_on_black(self):
        source = self.folder / "半透明.png"
        Image.new("RGBA", (64, 64), (255, 0, 0, 128)).save(source)
        media = load_media(source)
        for frame, edge in zip(media.frames[0], [(0, 0, 0), (128, 0, 0)]):
            target = self.folder / "屏幕.png"
            export_media(target, [frame], media.durations)
            with Image.open(target) as result:
                self.assertEqual((result.format, result.size), ("PNG", (240, 135)))
                self.assertEqual(result.getpixel((0, 67)), edge)
                self.assertEqual(result.getpixel((120, 67)), (128, 0, 0))

    def _animation(self, count):
        source = self.folder / "source.gif"
        frames = [Image.new("RGB", (16, 9), (i, 0, 0)) for i in range(count)]
        frames[0].save(
            source,
            save_all=True,
            append_images=frames[1:],
            duration=[40 + i % 2 * 60 for i in range(count)],
            loop=0,
        )
        return source

    def test_gif_limit_playback_and_export(self):
        media = load_media(self._animation(141))
        with patch("fire100_inspector.screen_view._locks", return_value=(False, False)):
            page = ScreenPage()
        self.addCleanup(page.close)
        page._finish(media, "")
        self.assertTrue(page.playing)
        page.toggle()
        self.assertFalse(page.player.isActive())
        page.seek.setValue(140)
        self.assertEqual(page.frame.pixelColor(120, 67).red(), 140)
        target = self.folder / "result.gif"
        export_media(target, [pair[0] for pair in media.frames], media.durations)
        with Image.open(target) as result:
            self.assertEqual((result.size, result.n_frames), ((240, 135), 141))
            for index, duration in ((0, 40), (1, 100), (140, 40)):
                result.seek(index)
                self.assertEqual(result.info["duration"], duration)
                self.assertEqual(
                    result.convert("RGB").getpixel((120, 67)), (index, 0, 0)
                )

    def test_oversized_gif_is_rejected_instead_of_silently_truncated(self):
        with self.assertRaisesRegex(MediaError, "141"):
            load_media(self._animation(142))

    def test_clock_font_changes_date_and_time_and_saves_to_local_preferences(self):
        prefs = QSettings(str(self.folder / "preview.ini"), QSettings.IniFormat)
        prefs.setValue("screen/clockStyle", "unknown")
        now = datetime(2026, 12, 13, 13, 54, 29)
        with (
            patch("fire100_inspector.screen_view._locks", return_value=(False, True)),
            patch("fire100_inspector.screen_view.datetime") as clock,
            patch(
                "fire100_inspector.screen_view.clock_frame", wraps=clock_frame
            ) as render,
        ):
            clock.now.return_value = now
            page = ScreenPage(prefs)
            self.addCleanup(page.close)
            self.assertEqual(page.styles.checkedId(), 0)
            song = page.frame.copy()
            self.assertEqual(render.call_args.kwargs["style"], "song")
            self.assertEqual(song, clock_frame(now, False, False, False, True))
            page.styles.button(1).click()
            modern = page.frame.copy()
            self.assertEqual(render.call_args.kwargs["style"], "modern")
            # The Windows Qt offscreen plugin can expose an empty font database.
            if "SimSun" in QFontDatabase.families():
                self.assertNotEqual(
                    song.copy(0, 0, 110, 27), modern.copy(0, 0, 110, 27)
                )
                self.assertNotEqual(
                    song.copy(0, 30, 240, 62), modern.copy(0, 30, 240, 62)
                )
            self.assertEqual(song.copy(0, 95, 240, 40), modern.copy(0, 95, 240, 40))
            reopened = ScreenPage(prefs)
            self.addCleanup(reopened.close)
            self.assertEqual(reopened.styles.checkedId(), 1)
            self.assertEqual(reopened.frame, modern)
            reopened.styles.button(0).click()
            self.assertEqual(reopened.frame, song)
            self.assertEqual(prefs.value("screen/clockStyle"), "song")
            export_media(self.folder / "song.png", [reopened.frame], [100])
            with Image.open(self.folder / "song.png") as result:
                self.assertEqual(result.size, (240, 135))
                rgb = song.convertToFormat(QImage.Format_RGB888)
                self.assertEqual(result.tobytes(), bytes(rgb.constBits()))

    def test_only_active_connection_is_lit_and_unknown_battery_is_not_zero(self):
        now = datetime(2026, 12, 13)

        def frame(usb=False, receiver=False, battery=None):
            return clock_frame(now, usb, receiver, False, False, battery=battery)

        offline = frame()
        self.assertEqual(frame(True, True), frame(True))
        self.assertEqual(offline, frame(battery=101))
        if QFontDatabase.families():
            self.assertNotEqual(offline, frame(battery=0))
        self.assertNotEqual(
            offline.pixelColor(213, 16), frame(battery=100).pixelColor(213, 16)
        )
        for usb, receiver, active in [(True, False, 1), (False, True, 2)]:
            online = frame(usb, receiver)
            for index in range(7):
                tile = (7 + index * 33, 98, 28, 28)
                self.assertEqual(
                    offline.copy(*tile) != online.copy(*tile), index == active
                )
        with patch("fire100_inspector.screen_view._locks", return_value=(False, False)):
            page = ScreenPage()
            self.addCleanup(page.close)
            page.battery = 57
            page.set_connection(False, True)
            self.assertEqual(page.battery, 57)
            self.assertIn("2.4G", page.message.text())
            page.set_connection(True, True)
            self.assertIsNone(page.battery)
            self.assertFalse(page.receiver)
            self.assertIn("USB", page.message.text())

    def test_connection_icons_are_distinct_and_do_not_mutate_painter_state(self):
        icons = []
        for index in range(4):
            icon = QImage(32, 32, QImage.Format_ARGB32)
            icon.fill(Qt.transparent)
            painter = QPainter(icon)
            painter.setOpacity(0.6)
            pen, brush, transform = painter.pen(), painter.brush(), painter.transform()
            try:
                draw_connection_icon(
                    painter, QRectF(4, 4, 24, 24), index, QColor("white")
                )
                self.assertEqual(
                    (painter.pen(), painter.brush(), painter.transform()),
                    (pen, brush, transform),
                )
                self.assertAlmostEqual(painter.opacity(), 0.6)
            finally:
                painter.end()
            self.assertTrue(any(bytes(icon.constBits())))
            self.assertNotIn(icon, icons)
            icons.append(icon)

    def test_clock_style_hidden_while_previewing_media(self):
        with patch("fire100_inspector.screen_view._locks", return_value=(False, False)):
            page = ScreenPage()
            self.addCleanup(page.close)
            page.setAttribute(Qt.WA_DontShowOnScreen)
            page.resize(732, 500)
            page.show()
            self.app.processEvents()
            self.assertTrue(page.styles.button(0).isVisible())
            self.assertLessEqual(page.minimumSizeHint().height(), 500)
            page._finish(load_media(self._animation(2)), "")
            page._pause()
            self.assertFalse(page.styles.button(0).isVisible())
            self.assertTrue(page.scaling.button(0).isVisible())
            page.sources.button(0).click()
            self.assertTrue(page.styles.button(0).isVisible())
            self.assertFalse(page.scaling.button(0).isVisible())
            page.clock.stop()
