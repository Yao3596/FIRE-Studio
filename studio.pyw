"""Start the standalone Windows configuration tool."""

import ctypes
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from PySide6.QtCore import QLockFile, QStandardPaths, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from fire100_inspector.studio import Studio


def main():
    app = QApplication(sys.argv)
    if sys.argv[1:] == ["--check-ui"]:
        # Packaged smoke test. Do not take the user's lock or access any HID.
        from fire100_inspector.clock_colors import ClockColorsDialog
        from fire100_inspector.clock_design import ArtworkDialog
        from fire100_inspector.lcd_log_view import LcdLogDialog
        from fire100_inspector.manual_view import GUIDE_PDF
        from fire100_inspector.palette import DEFAULT_COLORS, lighting_colors
        from fire100_inspector.palette_view import PaletteDialog
        from fire100_inspector.screen_view import SILVER_ANIMATION, load_media
        from fire100_inspector.zone_view import ZoneDialog

        if not GUIDE_PDF.is_file():
            return 6
        app.setApplicationName("FIRE Studio UI Check")
        window = Studio(auto_scan=False)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()
        for page in range(window.pages.count()):
            window.navigate(page)
            app.processEvents()
            if window.grab().isNull():
                return 2
        media = load_media(SILVER_ANIMATION)
        if len(media.frames) != 32 or media.durations != [80] * 32:
            return 3
        window.navigate(3)
        page = window.screen
        if (
            window.lcd_log.enabled
            or LcdLogDialog(window.lcd_log, window).grab().isNull()
        ):
            return 17
        colors = ClockColorsDialog(page._colors(), page)
        artwork = ArtworkDialog(
            lambda: page.frame.copy(), "digital", colors.colors, page
        )
        if colors.grab().isNull() or artwork.image.isNull():
            return 14
        artwork.tabs.button(1).click()
        if artwork.image != page.frame or window.sync.isEnabled():
            return 15
        if window.battery_watch.dialog(window).grab().isNull():
            return 16
        window.screen._finish(media, "")
        app.processEvents()
        if window.screen.frame.isNull() or window.upload.isEnabled():
            return 4
        window.navigate(0)
        window.lights.change_color(0x1234AB)
        if window.board.color != 0x1234AB or window.pending is not None:
            return 5
        dialog = PaletteDialog(window.prefs, DEFAULT_COLORS, window)
        if dialog.grab().isNull() or dialog.colors != DEFAULT_COLORS:
            return 7
        window.lights.select(1, 5, None, 3)
        window.lights.set_palette(dialog.colors)
        window.edit_lighting()
        if len(window.board.music_colors or {}) != 100 or window.pending is not None:
            return 8
        zones = ZoneDialog(lighting_colors(dialog.colors), window)
        if zones.grab().isNull() or len(zones.colors) != 100:
            return 11
        zones.groups["WASD"].click()
        zones._paint(0xFFD052)
        zones.accept()
        window.lights.set_palette(zones.colors)
        window.edit_lighting()
        if window.board.music_colors.get(39) != 0xFFD052 or window.pending is not None:
            return 12
        window.navigate(6)
        window.music.sources.button(2).click()
        window.music.toggle.click()
        window.navigate(0)
        if not window.music.playing or not window.live_music.isVisible():
            return 9
        if not window.background.isEnabled() or not window.music_timer.isActive():
            return 13
        window.live_music.stop.click()
        if window.music.playing:
            return 10
        window.close()
        return 0
    app.setApplicationName("FIRE Studio")
    background = sys.argv[1:] == ["--background"]
    folder = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
    folder.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(folder / "session.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        if background:
            return 0
        QMessageBox.information(
            None,
            "FIRE Studio",
            "请先检查系统托盘，点击 FIRE Studio 图标可重新打开窗口。若程序未运行，请检查本地配置目录的权限。",
        )
        return 1
    window = Studio()
    if os.name == "nt":
        dark = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(int(window.winId())), 20, ctypes.byref(dark), 4
        )
    if background:
        window.start_in_tray()
    else:
        window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
