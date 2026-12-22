"""Native Windows desktop for the FIRE-100 lighting controller."""

import json
from datetime import datetime
from pathlib import Path
from threading import Event
from time import monotonic

from PySide6.QtCore import (
    QIODevice,
    QSaveFile,
    QSettings,
    QSize,
    QStandardPaths,
    Qt,
    QThread,
    QTimer,
    Signal,
)
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from . import desktop_backend as backend
from . import (
    login_startup,
    music_restore,
    music_transport,
    screen_clock,
    screen_upload,
    usb_battery,
    wireless,
)
from .battery_watch import BatteryWatch
from .clock_schedule import ClockSchedule
from .diagnostics_view import DiagnosticsDialog
from .effects import REACTIVE
from .key_detection import KeyDetection
from .key_editor import KeyEditor
from .keyboard_view import FINISHES, Keyboard
from .keymap import KEYS
from .lcd_log import LcdLog
from .lcd_log_view import LcdLogDialog
from .lighting_options import MODES, normalize_lighting
from .lighting_panel import LightingPanel, Swatch
from .manual_view import FN_HINTS, ManualPage
from .music_style import EFFECTS
from .music_tray import FrameRate, MusicTray
from .music_view import MusicPage
from .palette import PRESETS, is_key_palette, lighting_colors, palette_title
from .palette_view import PaletteDialog
from .screen_view import ScreenPage
from .status_view import ConnectionStrip, MusicStrip, bluetooth_label
from .zone_view import ZoneDialog

ICONS = {
    "fire": '<path fill="currentColor" stroke="none" d="M5 3h18l-3 5H8l-2 3h12l-3 5H8l-3 5H0l5-9H0z"/>',
    "light": '<circle cx="12" cy="12" r="4"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/>',
    "keys": '<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M6 9h.3M10 9h.3M14 9h.3M18 9h.3M6 12h.3M10 12h.3M14 12h.3M18 12h.3M8 15h8"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.4"/>',
    "screen": '<rect x="2" y="4" width="20" height="14" rx="3"/><path d="M8 21h8m-4-3v3"/>',
    "book": '<path d="M12 6Q8 3 2 5v14q5-2 10 1 5-3 10-1V5q-6-2-10 1v14"/>',
    "refresh": '<path d="M3 9a9 9 0 0 1 16-3l2 3m-5 0h5V4M3 15l2 3a9 9 0 0 0 16-3M8 15H3v5"/>',
    "edit": '<path d="M3 6h9m5 0h4M3 18h4m5 0h9M3 12h2m5 0h11"/><circle cx="14.5" cy="6" r="2.5"/><circle cx="7.5" cy="12" r="2.5"/><circle cx="9.5" cy="18" r="2.5"/>',
    "tray": '<path d="M4 13H2v7h20v-7h-2m-8-10v12m-5-5 5 5 5-5"/>',
    "music": '<path d="M3 10v4M7 6v12M12 3v18M17 7v10M21 9v6"/>',
    "import": '<path d="M12 3v12m-5-5 5 5 5-5M3 15v5h18v-5"/>',
    "export": '<path d="M12 16V3m-5 5 5-5 5 5M3 15v5h18v-5"/>',
    "add": '<path d="M5 12h14M12 5v14"/>',
    "save": '<path d="M4 3h13l4 4v14H3V3zm3 0v6h9V3M7 20v-7h10v7"/>',
    "trash": '<path d="M3 6h18M9 6V3h6v3M5 6l1 14a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1l1-14M10 10v7m4-7v7"/>',
    "layers": '<path d="M2 8l10-5 10 5-10 5zM2 12l10 5 10-5M2 16l10 5 10-5"/>',
}


def icon(name, color="#d2d4db", size=20):
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
        + ICONS[name]
        + "</svg>"
    ).replace("currentColor", color)
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    QSvgRenderer(svg.encode()).render(p)
    p.end()
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


def label(text, kind=""):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(kind)
    return w


def button(text, kind, glyph=None, hint="", color="#d2d4db"):
    b = QPushButton(text)
    b.setObjectName(kind)
    b.setFocusPolicy(Qt.TabFocus)
    b.setCursor(Qt.PointingHandCursor)
    if glyph:
        b.setIcon(icon(glyph, color))
        b.setIconSize(QSize(18, 18))
    if hint:
        b.setToolTip(hint)
        b.setAccessibleName(hint)
    return b


def box(direction, parent=None, margins=(0, 0, 0, 0), gap=0):
    layout = (QVBoxLayout if direction == "v" else QHBoxLayout)(parent)
    layout.setContentsMargins(*margins)
    layout.setSpacing(gap)
    return layout


def line(vertical=False):
    w = QFrame()
    w.setObjectName("rule")
    if vertical:
        w.setFixedWidth(1)
    else:
        w.setFixedHeight(1)
    return w


STYLE = """
QWidget {font: 14px "Microsoft YaHei UI"; color: #eceef3; background: transparent;}
QWidget#root, QDialog {background: #101114;}
QFrame#side {background: #17181c; border-right:1px solid #292b30;}
QFrame#profiles {background:#17181c; border-left:1px solid #292b30;}
QFrame#panel {background: #1a1b20; border: 1px solid #2c2d33; border-radius:14px;}
QFrame#rule {background: #303137;}
QLabel#title {font: bold 23px "Microsoft YaHei UI";}
QLabel#brand {font: bold 22px "Segoe UI"; color:#ffffff;}
QLabel#model {font: bold 20px "Segoe UI"; color:#fff;}
QLabel#sub {font: bold 15px "Microsoft YaHei UI";}
QLabel#info {font-size:13px; color:#b6b9c3;}
QLabel#small {font-size:12px; color:#9fa4b0;}
QPushButton {outline:none; background:#26272d; padding:9px 15px; border-radius:8px; color:#e5e6eb; border:1px solid transparent;}
QPushButton:hover {background:#36373d;}
QPushButton:pressed {background:#43434a;}
QPushButton#nav,QPushButton#preset {background:transparent; color:#bfc2cd; padding:7px 11px; text-align:left;}
QPushButton#nav {font-weight:bold;}
QPushButton#nav:hover, QPushButton#preset:hover, QPushButton#flat:hover {background:#24252b;}
QPushButton#nav:checked {background:#303034;color:#ffda63;}
QPushButton#preset {padding:6px 7px;}
QPushButton#preset:checked {background:#363125; color:#ffda63; border:1px solid #655430;}
QPushButton#removePreset {padding:0; background:transparent; border-radius:6px;}
QPushButton#removePreset:hover {background:#572e34;}
QPushButton#removePreset:pressed {background:#753941;}
QPushButton#flat {background:transparent; padding:6px;}
QPushButton#option {padding:0 2px; font-size:13px; background:#25262b;border:1px solid #34353c;}
QPushButton#option:hover {background:#303139;}
QPushButton#option:checked, QPushButton#choice:checked {color:#ffda63; background:#393327; border:1px solid #e3bd51;}
QPushButton#main {background:#ffda63;color:#19191b;font-weight:bold; padding:11px 23px;}
QPushButton#main:hover {background:#ffe184;}
QPushButton#main:pressed {background:#e7bf43;}
QPushButton:focus, QPushButton#option:focus {border:1px solid #b9c7e9;}
QPushButton:disabled, QPushButton#option:disabled, QPushButton#main:disabled {color:#9799a4;background:#303137;}
QPushButton#option:checked:disabled {border-color:transparent;}
QLineEdit {background:#222329; padding:10px; border:1px solid #494b53; border-radius:7px;}
QProgressBar {background:#303239;border:0;border-radius:6px;text-align:center;color:#fff;font-size:12px;}
QProgressBar::chunk {background:#296a65;border-radius:6px;}
QMessageBox {background:#191a1e;}
QScrollArea {border:none;}
QScrollBar:vertical {background:transparent; width:6px;}
QScrollBar::handle:vertical {background:#41434b; border-radius:3px;min-height:36px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QToolTip {background:#292a30; color:#f4f4f8; border:1px solid #50525c; padding:5px;}
"""
DEFAULTS = [
    ["日常照明", 1, 5, None, 3],
    ["按键反馈", 2, 5, None, 3],
    ["夜间微光", 1, 1, None, 3],
]


class Job(QThread):
    def __init__(self, parent, action, *args):
        super().__init__(parent)
        self.action, self.args = action, args
        self.result, self.error = None, ""
        self.trace = None

    def run(self):
        try:
            if self.trace is None:
                self.result = self.action(*self.args)
            else:
                with self.trace:
                    self.result = self.action(*self.args, trace=self.trace)
        except Exception as exc:  # noqa: BLE001 - always report worker failures to the UI thread.
            self.error = str(exc) or "操作失败，请检查连接。"


def parse_presets(path):
    if path.stat().st_size > 65536:
        raise ValueError
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, list) or not 1 <= len(data) <= 12:
        raise ValueError
    names = set()
    for entry in data:
        if not (
            isinstance(entry, list)
            and len(entry) in (3, 5, 6)
            and isinstance(entry[0], str)
            and entry[0].isprintable()
            and 0 < len(entry[0].strip()) <= 10
            and entry[0].strip() not in names
        ):
            raise ValueError
        entry[0] = entry[0].strip()
        names.add(entry[0])
        if len(entry) == 3:
            entry.extend([None, 3])
        normalize_lighting(*entry[1:5])
        if len(entry) == 6:
            if entry[1] != 1 or entry[3] is not None or entry[4] != 3:
                raise ValueError("自定义多色方案需使用静态恒亮。")
            lighting_colors(entry[5])
    return data


def _read_presets(path):
    """Only a missing file permits a fresh, writable list of defaults."""
    try:
        return parse_presets(path), False
    except FileNotFoundError:
        failed = path.is_symlink()
    except (OSError, ValueError, RecursionError):
        failed = True
    return [p.copy() for p in DEFAULTS], failed


def load_presets(path):
    return _read_presets(path)[0]


def write_presets(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    f = QSaveFile(str(path))
    data = json.dumps(entries, ensure_ascii=False).encode()
    if not f.open(QIODevice.WriteOnly) or f.write(data) != len(data) or not f.commit():
        raise OSError


def confirmed(parent, title, detail, verb, *, preview=None):
    dialog = QMessageBox(parent)
    dialog.setTextFormat(Qt.PlainText)
    dialog.setWindowTitle(title)
    dialog.setText(detail)
    if preview is not None:
        dialog.setIconPixmap(QPixmap.fromImage(preview))
    yes = dialog.addButton(verb, QMessageBox.AcceptRole)
    cancel = dialog.addButton("取消", QMessageBox.RejectRole)
    dialog.setDefaultButton(cancel)
    dialog.exec()
    return dialog.clickedButton() == yes


class Studio(QWidget):
    uploadProgress = Signal(int, int)
    musicProgress = Signal(int)

    def __init__(self, *, auto_scan=True):
        super().__init__()
        self.setWindowTitle("FIRE Studio   /   AULA FIRE-100")
        self.setWindowIcon(icon("fire", "#ffda63", 48))
        self.setObjectName("root")
        self.setStyleSheet(STYLE)
        self.setMinimumSize(990, 630)
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(
            min(1320, available.width() - 50), min(850, available.height() - 60)
        )
        self.state = {}
        self.job = None
        self.pending = None
        self.closing = False
        self.debounce = QTimer(self, singleShot=True, interval=160)
        self.debounce.timeout.connect(self._flush)
        self.presets_path = (
            Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
            / "presets.json"
        )
        self.presets_backup = self.presets_path.with_name("presets.previous.json")
        self.presets, self.presets_read_only = _read_presets(self.presets_path)
        if self.presets_read_only:
            try:
                self.presets = parse_presets(self.presets_backup)
                source = "备份"
            except (OSError, ValueError, RecursionError):
                source = "默认方案"
            self.preset_warning = label(f"读取失败 · {source}只读", "small")
            self.preset_warning.setWordWrap(True)
            self.preset_warning.setStyleSheet("color:#ffbf83; padding-left:10px;")
            self.preset_warning.setToolTip(
                f"未改动原文件或备份。可另行导出{source}。\n"
                f"请修复以下文件后重启程序。\n{self.presets_path}"
            )
        self.prefs = QSettings(
            str(self.presets_path.with_name("appearance.ini")), QSettings.IniFormat
        )
        self.battery_watch = BatteryWatch(self.prefs)
        self.lcd_log = LcdLog(self.presets_path.with_name("lcd-usb.log"))
        self.battery_icon = QSystemTrayIcon(self.windowIcon(), self)
        self.battery_icon.setToolTip("FIRE Studio · 电量提醒")
        self.battery_timer = QTimer(self, singleShot=True, interval=12000)
        self.battery_timer.timeout.connect(self.battery_icon.hide)
        self.current = 0
        self.use_qt_dialogs = QApplication.testAttribute(Qt.AA_DontUseNativeDialogs)
        self.quitting = False
        self.frame_rate = FrameRate()
        self.source_failure = ""
        self.clock_notice = ""
        self.clock_schedule = ClockSchedule()
        self.clock_tray_status = ""
        self.upload_notice = ""
        self.screen_error = ""
        self.rx_notice = ""
        self.rx_online = False
        self.rx_battery = None
        self.usb_battery = None
        self.usb_battery_notice = ""
        self.usb_battery_expiry = QTimer(self, singleShot=True, interval=60000)
        self.usb_battery_expiry.timeout.connect(self._expire_usb_battery)
        self.next_rx_check = 0.0
        self.probed_path = None
        self.music_frames = 0
        self.preview_before_stream = False
        self.wide = False
        self.applied = None
        self.restore_choice = None
        self.restore_history = None
        self.music_stop = Event()
        self._audio_sample = (0.0, (0,) * 20)
        self.music_notice = ""
        self.dirty = False
        self.editing_color = False
        self.color_target_changed = False
        self.notice = ""
        self.page = 0
        self.root = root = box("h", self)
        root.addWidget(self._sidebar())
        self.body = body = box("v", margins=(23, 16, 23, 14), gap=9)
        root.addLayout(body, 1)
        header = box("h", gap=12)
        self.title = label("灯效设置", "title")
        header.addWidget(self.title)
        header.addStretch()
        self.live_music = MusicStrip()
        self.live_music.open.setIcon(icon("music", "#ffda63", 17))
        self.live_music.open.clicked.connect(lambda: self.navigate(6))
        self.live_music.stop.clicked.connect(lambda: self._music_switch(False))
        header.addWidget(self.live_music)
        self.tray = MusicTray(self, self.prefs)
        self.tray.restoreRequested.connect(self._restore_window)
        self.tray.stopRequested.connect(lambda: self._music_switch(False))
        self.tray.exitRequested.connect(self._tray_exit)
        self.background = button(
            "  后台运行", "minor", "tray", "收至系统托盘，右键托盘图标可停止或退出"
        )
        self.background.setStyleSheet("padding: 5px 9px; font-size:13px;")
        self.background.clicked.connect(self._background)
        self.background.setContextMenuPolicy(Qt.CustomContextMenu)
        self.background.customContextMenuRequested.connect(
            lambda pos: self.tray.menu.popup(self.background.mapToGlobal(pos))
        )
        header.addWidget(self.background)
        self.lcd_logs = button(
            "通信日志", "minor", hint="记录或查看 USB 小屏的校时和图片传输回应"
        )
        self.lcd_logs.setStyleSheet("padding: 5px 9px; font-size:13px;")
        self.lcd_logs.clicked.connect(self._show_lcd_log)
        header.addWidget(self.lcd_logs)
        self.battery_history = button(
            "电量记录", "minor", hint="无线电量记录和低电量提醒"
        )
        self.battery_history.setStyleSheet("padding: 5px 9px; font-size:13px;")
        self.battery_history.clicked.connect(self._battery_history)
        header.addWidget(self.battery_history)
        self.diagnose = button(
            "  连接诊断", "minor", "info", "查看蓝牙槽位、驱动占用及 Windows 键盘设置"
        )
        self.diagnose.setStyleSheet("padding: 5px 9px; font-size:13px;")
        self.diagnose.clicked.connect(self._diagnose)
        header.addWidget(self.diagnose)
        self.connection = ConnectionStrip()
        self.connection.receiver.clicked.connect(self.query_status)
        header.addWidget(self.connection)
        self.reload = button("", "flat", "refresh", "重新检测设备")
        self.reload.clicked.connect(self.refresh)
        header.addWidget(self.reload)
        body.addLayout(header)
        self.board = Keyboard()
        self.board.activity.connect(self._activity)
        self.board.screenClicked.connect(lambda: self.navigate(3))
        self.key_detection = KeyDetection(self, self.board, self.board.physical)
        body.addWidget(self.board, 5)
        self.caption = label("", "info")
        self.caption.setAlignment(Qt.AlignCenter)
        body.addWidget(self.caption)
        self.pages = QStackedWidget()
        self.lights = LightingPanel()
        self.palette_preview = None
        self.lights.paletteRequested.connect(self._choose_palette)
        self.lights.edited.connect(self.edit_lighting)
        self.lights.colorEditing.connect(self._begin_color)
        self.lights.colorFinished.connect(self._finish_color)
        self.lights.previewed.connect(self._preview)
        self.lights.invalid.connect(self._invalid_color)
        self.editor = KeyEditor(self.presets_path.parent)
        self.music = MusicPage(self.prefs)
        self.music.restore_button.clicked.connect(self._choose_restore)
        self.music_style = self.music.style_snapshot()
        self.music.styleChanged.connect(self._style_changed)
        self.music_switch = button(
            "启动键盘律动", "main", hint="开始音频分析并发送频谱，停止后恢复普通灯效"
        )
        self.music.toggle.setObjectName("minor")
        self.musicProgress.connect(self._music_progress)
        self.music_switch.setCheckable(True)
        self.music_switch.clicked.connect(self._music_switch)
        self.music.toggle.clicked.connect(self._status)
        self.music.controls.addWidget(self.music_switch)
        self.close_to_tray = QCheckBox("律动时关闭到托盘")
        self.close_to_tray.setChecked(self.tray.on_close.isChecked())
        self.close_to_tray.setCursor(Qt.PointingHandCursor)
        self.close_to_tray.setStyleSheet("""
            QCheckBox { color:#c5c9d4; padding:3px 4px; spacing:6px; }
            QCheckBox::indicator { width:13px; height:13px; border:1px solid #818695;
                                      background:#26282f; border-radius:4px; }
            QCheckBox::indicator:checked { background:#ffda63; border:3px solid #665935;
                                              width:9px; height:9px; }
            QCheckBox:checked, QCheckBox:hover, QCheckBox:focus { color:#ffda63; }
        """)
        self.close_to_tray.setToolTip(
            "勾选后，律动或预览期间点 × 会收至托盘。右键托盘图标可彻底退出。"
        )
        self.close_to_tray.toggled.connect(self.tray.on_close.setChecked)
        self.tray.on_close.toggled.connect(self.close_to_tray.setChecked)
        self.music.controls.addWidget(self.close_to_tray)
        self.music.stopped.connect(self._music_stopped)
        self.music.sourceError.connect(self._audio_error)
        self.music_timer = QTimer(self, interval=500)
        self.music_timer.timeout.connect(self._audio_status)
        self.music.levelsChanged.connect(self._levels)
        self.screen = ScreenPage(self.prefs)
        self.screen.auto_clock.setChecked(
            self.prefs.value("clock/autoUSB", False, type=bool)
        )
        self.screen.auto_clock.clicked.connect(self._toggle_clock)
        try:
            self.screen.login_start.setChecked(login_startup.is_enabled())
        except OSError as exc:
            self.screen.login_start.setEnabled(False)
            self.screen.login_start.setToolTip(f"无法读取启动项。{exc}")
        self.screen.login_start.clicked.connect(self._toggle_login)
        self.screen.set_battery_history(self.battery_watch.records)
        self.battery_watch.changed.connect(
            lambda: self.screen.set_battery_history(self.battery_watch.records)
        )
        self.sync = button(
            "USB 校时", "main", hint="只校准键盘内置时钟的日期和时间，字体和配色不变"
        )
        self.sync.clicked.connect(self.sync_clock)
        self.upload = button(
            "上传到小屏", "minor", hint="覆盖小屏唯一图片槽位，上传前会提示确认"
        )
        self.upload.clicked.connect(self._upload)
        self.snapshot = button(
            "USB 上传静态快照…",
            "minor",
            hint="发送这一刻的画面到图片页。时间不会更新，会覆盖原图。",
        )
        self.snapshot.clicked.connect(lambda: self._upload(snapshot=True))
        self.progress = QProgressBar()
        self.progress.setFixedHeight(20)
        self.progress.hide()
        self.uploadProgress.connect(self._upload_progress)
        self.screen.controls.addWidget(self.progress)
        self.screen.controls.addWidget(self.upload)
        self.screen.controls.addWidget(self.snapshot)
        self.screen.time_controls.addWidget(self.sync)
        self.screen.controlsChanged.connect(self._screen_changed)
        self.screen.frameChanged.connect(self._frame)
        self._frame(self.screen.frame)
        for panel in (
            self.lights,
            self._testing(),
            self._device(),
            self.screen,
            ManualPage(),
            self.editor,
            self.music,
        ):
            self.pages.addWidget(panel)
        body.addWidget(self.pages)
        body.addWidget(line())
        footer = box("h", gap=10)
        self.message = label("", "info")
        self.message.setWordWrap(True)
        footer.addWidget(self.message, 1)
        self.save = button(
            "  保存本地方案", "minor", "save", "仅保存方案到本机，不影响键盘"
        )
        self.save.clicked.connect(lambda: self.store(self.current))
        self.retry = button("同步当前预览", "main")
        self.retry.clicked.connect(self._sync_preview)
        self.zones = button(
            "  分区调色", "minor", "keys", "为单键或区域选色，支持拖动框选"
        )
        self.zones.clicked.connect(self._choose_zones)
        footer.addWidget(self.zones)
        footer.addWidget(self.retry)
        footer.addWidget(self.save)
        body.addLayout(footer)
        self._presets_ui()
        last = self.prefs.value("lighting/lastPreset", "")
        selected = next((i for i, p in enumerate(self.presets) if p[0] == last), 0)
        self.pick(selected, send=False)
        self.set_finish(self.prefs.value("finish", "贵族银"))
        self.periodic = QTimer(self)
        self.periodic.timeout.connect(self.scan)
        if auto_scan:
            self.scan()
            self.periodic.start(6000)

    def _sidebar(self):
        side = QFrame(objectName="side")
        side.setFixedWidth(212)
        v = box("v", side, (17, 17, 17, 14), 4)
        brand = box("h", margins=(7, 0, 0, 0), gap=9)
        mark = label("")
        mark.setPixmap(icon("fire", "#ffda63", 30).pixmap(30, 30))
        brand.addWidget(mark)
        brand.addWidget(label("FIRE Studio", "brand"), 1)
        v.addLayout(brand)
        v.addSpacing(13)
        device = box("v", margins=(10, 0, 0, 0), gap=5)
        device.addWidget(label("AULA FIRE-100", "model"))
        self.finish_name = label("", "info")
        device.addWidget(self.finish_name)
        palette = box("h", gap=8)
        self.finishes = {}
        for name, values in FINISHES.items():
            swatch = Swatch(name, int(values[0][1:], 16))
            swatch.setToolTip(f"{name} · 仅更改软件中的键盘外观")
            swatch.clicked.connect(lambda checked, key=name: self.set_finish(key))
            palette.addWidget(swatch)
            self.finishes[name] = swatch
        palette.addStretch()
        device.addLayout(palette)
        v.addLayout(device)
        v.addSpacing(7)
        v.addWidget(line())
        v.addSpacing(6)
        self.nav = QButtonGroup(self)
        self.sections = [
            ("light", "灯效设置"),
            ("keys", "键位检测"),
            ("info", "设备信息"),
            ("screen", "小屏幕"),
            ("book", "使用说明"),
            ("edit", "改键与宏"),
            ("music", "音乐律动"),
        ]
        for idx in (0, 5, 3, 6, 1, 2, 4):
            glyph, name = self.sections[idx]
            b = button("   " + name, "nav", glyph)
            b.setCheckable(True)
            self.nav.addButton(b, idx)
            v.addWidget(b)
        self.nav.idClicked.connect(self.navigate)
        v.addSpacing(7)
        v.addWidget(line())
        v.addSpacing(8)
        self.sidebar_layout = v
        self.profile_panel = QFrame()
        self.profile_layout = box("v", self.profile_panel, gap=6)
        heading = box("h", margins=(11, 0, 0, 0))
        heading.addWidget(label("灯效方案", "small"))
        heading.addStretch()
        for key, title in (("import", "导入灯效方案"), ("export", "导出灯效方案")):
            action = button("", "flat", key, title)
            if key == "import" and self.presets_read_only:
                action.setEnabled(False)
                action.setToolTip(self.preset_warning.toolTip())
            action.clicked.connect(
                self.import_presets if key == "import" else self.export_presets
            )
            action.setFixedSize(30, 30)
            heading.addWidget(action)
        self.plus = button("", "flat", "add", "将当前预览另存为新方案")
        self.plus.clicked.connect(lambda: self.store(None))
        heading.addWidget(self.plus)
        self.profile_layout.addLayout(heading)
        if self.presets_read_only:
            self.profile_layout.addWidget(self.preset_warning)
            self.plus.setToolTip(self.preset_warning.toolTip())
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        self.presets_box = box("v", holder, gap=3)
        scroll.setWidget(holder)
        self.profile_layout.addWidget(scroll, 1)
        v.addWidget(self.profile_panel, 1)
        v.addStretch(0)
        v.addWidget(label("   FIRE Studio   0.7.4", "small"))
        return side

    def set_finish(self, name):
        if not isinstance(name, str) or name not in FINISHES:
            name = "贵族银"
        self.board.finish = FINISHES[name]
        self.editor.set_finish(name)
        for key, swatch in self.finishes.items():
            swatch.setChecked(key == name)
        self.finish_name.setText(
            name + ("   /   220 目阳极" if name == "贵族银" else "   /   阳极")
        )
        if self.prefs.value("finish", "贵族银") != name:
            self.prefs.setValue("finish", name)
        self.board.update()
        if self.page == 2:
            self.caption.setText(self._hint())

    def _frame(self, frame):
        self.board.frame = None if frame.isNull() else frame
        self.board.update()

    def _testing(self):
        panel = QFrame(objectName="panel")
        v = box("v", panel, (23, 16, 23, 16), 10)
        top = box("h", gap=15)
        self.counter = label("已检测 0 / 99 键", "sub")
        top.addWidget(self.counter, 1)
        top.addWidget(self.key_detection.source_button)
        self.key_detection.sourceChanged.connect(self.clear_test)
        clear = button("清空记录", "minor")
        clear.clicked.connect(self.clear_test)
        top.addWidget(clear)
        v.addLayout(top)
        text = label(
            "按下实体键，已检测的键会变绿。点击键帽可查看 Fn 功能，不计入检测。"
            "Fn 键由键盘自行处理，系统快捷键也可能被拦截。",
            "info",
        )
        text.setWordWrap(True)
        v.addWidget(text)
        return panel

    def _battery_history(self):
        dialog = self.battery_watch.dialog(self)
        dialog.exec()
        dialog.deleteLater()

    def _battery_reading(self, bt, wireless_active):
        slots = bt.get("connected") or []
        if wireless_active:
            source, level = "2.4G", self.rx_battery
        elif (
            len(slots) == 1
            and not bt.get("unknown")
            and not self.state.get("usb")
            and not self.state.get("wired_present")
        ):
            source, level = f"BT{slots[0]}", bt.get("battery")
        else:
            source, level = "", None
        notice = self.battery_watch.observe(source, level)
        if notice and QSystemTrayIcon.isSystemTrayAvailable():
            self.battery_icon.show()
            self.battery_icon.showMessage(
                "FIRE Studio", notice, QSystemTrayIcon.Information, 8000
            )
            self.battery_timer.start()

    def _show_lcd_log(self):
        dialog = LcdLogDialog(self.lcd_log, self)
        dialog.exec()
        dialog.deleteLater()
        self.lcd_logs.setText("通信日志 · 已开" if self.lcd_log.enabled else "通信日志")

    def _diagnose(self):
        scanning = self.periodic.isActive()
        self.periodic.stop()
        try:
            dialog = DiagnosticsDialog(self)
            dialog.exec()
            dialog.deleteLater()
        finally:
            if scanning and not self.closing:
                self.periodic.start()

    def _device(self):
        panel = QFrame(objectName="panel")
        v = box("h", panel, (15, 14, 15, 14), 12)
        self.details = []
        for i, title in enumerate(
            ("USB 有线", "2.4G 接收器", "蓝牙", "原厂保存的灯效")
        ):
            if i:
                v.addWidget(line(True))
            part = box("v", gap=10)
            part.addWidget(label(title, "sub"))
            text = label("正在检测…", "info")
            text.setWordWrap(True)
            if i in (0, 1):
                text.setMinimumHeight(2 * text.fontMetrics().lineSpacing())
            part.addWidget(text)
            if i == 0:
                self.usb_probe = button(
                    "查询 USB 电量",
                    "minor",
                    hint="实验性查询，仅请求一次。若返回 FF，请以键盘小屏为准。",
                )
                self.usb_probe.setStyleSheet("padding:5px;")
                self.usb_probe.clicked.connect(self.query_usb_battery)
                part.addWidget(self.usb_probe)
            if i == 2:
                hint = label(
                    "可检测按键和预览\nFn + 1 / 2 / 3 切换槽位",
                    "small",
                )
                hint.setWordWrap(True)
                part.addWidget(hint)
            if i == 1:
                self.probe = button(
                    "查询连接与电量", "minor", hint="主动查询 2.4G 接收器状态"
                )
                self.probe.clicked.connect(self.query_status)
                self.probe.setStyleSheet("padding: 5px;")
                part.addWidget(self.probe)
            part.addStretch()
            self.details.append(text)
            v.addLayout(part, 1)
        return panel

    def _presets_ui(self):
        v = self.presets_box
        while v.count():
            item = v.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.preset_buttons = []
        self.delete_buttons = []
        for i, entry in enumerate(self.presets):
            name, mode, brightness = entry[:3]
            effect = palette_title(entry[5]) if len(entry) == 6 else MODES[mode]
            row = QWidget()
            layout = box("h", row, gap=3)
            b = button("", "preset", "layers", f"{name} · {effect} · {brightness} 档")
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            b.setCheckable(True)
            if not self.presets_read_only:
                b.setToolTip(b.toolTip() + " · 右键复制或重命名")
                b.setContextMenuPolicy(Qt.CustomContextMenu)
                b.customContextMenuRequested.connect(
                    lambda pos, idx=i: self._preset_menu(idx, pos)
                )
            b.clicked.connect(lambda _, idx=i: self.pick(idx))
            layout.addWidget(b, 1)
            remove = button(
                "", "removePreset", "trash", f"删除本地方案「{name}」", "#a9acb8"
            )
            remove.setFixedSize(28, 28)
            remove.setIconSize(QSize(16, 16))
            remove.clicked.connect(lambda _, idx=i: self.remove_preset(idx))
            if self.presets_read_only:
                remove.setEnabled(False)
                remove.setToolTip(self.preset_warning.toolTip())
            elif len(self.presets) == 1:
                remove.setEnabled(False)
                remove.setToolTip("需保留一套方案，请先新增方案。")
            layout.addWidget(remove)
            v.addWidget(row)
            self.preset_buttons.append(b)
            self.delete_buttons.append(remove)
        self._preset_names()
        v.addStretch()
        self.plus.setEnabled(not self.presets_read_only and len(self.presets) < 12)

    def _preset_names(self):
        for b, entry in zip(self.preset_buttons, self.presets):
            title = b.fontMetrics().elidedText(
                entry[0], Qt.ElideRight, 127 if self.wide else 92
            )
            b.setText("  " + title.replace("&", "&&"))

    def _preset_menu(self, idx, pos):
        # Manage the saved row without activating it or applying the open draft.
        button = self.preset_buttons[idx]
        menu = QMenu(self)
        menu.setStyleSheet(self.tray.menu.styleSheet())
        duplicate = menu.addAction("复制方案…")
        duplicate.setEnabled(len(self.presets) < 12)
        rename = menu.addAction("重命名…")
        menu.addSeparator()
        remove = menu.addAction("删除方案…")
        remove.setEnabled(len(self.presets) > 1)
        action = menu.exec(button.mapToGlobal(pos))
        menu.deleteLater()
        if action == duplicate:
            self.store(None, saved_from=idx)
        elif action == rename:
            self.store(idx, saved_from=idx)
        elif action == remove:
            self.remove_preset(idx)

    def _remember_preset(self):
        if self.presets_read_only:
            return
        if self.current is None:
            self.prefs.remove("lighting/lastPreset")
        else:
            self.prefs.setValue("lighting/lastPreset", self.presets[self.current][0])

    def remove_preset(self, idx):
        if self.presets_read_only:
            return
        if len(self.presets) <= 1 or not 0 <= idx < len(self.presets):
            return
        name = self.presets[idx][0]
        if not confirmed(
            self,
            "删除灯效方案",
            f"删除本地方案「{name}」？键盘灯效和当前预览保持不变。",
            "删除",
        ):
            return
        updated = self.presets.copy()
        updated.pop(idx)
        try:
            write_presets(self.presets_backup, self.presets)
            write_presets(self.presets_path, updated)
        except OSError:
            self.message.setText("无法备份或删除方案，请检查目录权限。")
            return
        if self.current == idx:
            self.current = None
        elif self.current is not None and self.current > idx:
            self.current -= 1
        self.presets = updated
        self._remember_preset()
        self._presets_ui()
        self._mark_preset()
        self.notice = f"已删除「{name}」，原列表已备份到 presets.previous.json。"
        self._status()
        self.message.setText(self.notice)

    def _draft(self):
        draft = list(self.lights.raw())
        if self.lights.palette_colors:
            draft.append(list(self.lights.palette_colors))
        return draft

    def store(self, idx, *, saved_from=None):
        if self.presets_read_only:
            return
        if idx is None and len(self.presets) >= 12:
            self.message.setText("方案已满。请先删除一套，或选中要更新的方案。")
            return
        title = "保存本地方案" if idx is not None else "新增本地方案"
        proposed = self.presets[idx][0] if idx is not None else ""
        if saved_from is None:
            if self.lights.fields.commit_pending() is False:
                return
            draft = self._draft()
            caption = self._description()
        else:
            old, *draft = self.presets[saved_from]
            title = "重命名方案" if idx is not None else "复制方案"
            caption = f"原方案「{old}」  ·  保留原设置，键盘灯效不变"
            if idx is None:
                proposed = old[:7] + " 副本"
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.setMinimumWidth(370)
        form = box("v", dialog, (22, 22, 22, 22), 14)
        form.addWidget(label(caption, "sub"))
        name = QLineEdit(proposed)
        name.selectAll()
        name.setMaxLength(10)
        name.setPlaceholderText("方案名称（最多 10 个字）")
        form.addWidget(name)
        actions = box("h", gap=8)
        actions.addStretch()
        cancel = button("取消", "minor")
        cancel.clicked.connect(dialog.reject)
        actions.addWidget(cancel)
        ok = button("保存", "main")
        ok.clicked.connect(dialog.accept)
        ok.setDefault(True)
        actions.addWidget(ok)
        form.addLayout(actions)

        def validate():
            used = [p[0] for i, p in enumerate(self.presets) if i != idx]
            ok.setEnabled(
                name.text().strip().isprintable()
                and bool(name.text().strip())
                and name.text().strip() not in used
            )

        name.textChanged.connect(validate)
        validate()
        choice = dialog.exec()
        if not choice:
            return
        updated = self.presets.copy()
        entry = [name.text().strip(), *draft]
        if idx is None:
            idx = len(updated)
            updated.append(entry)
        else:
            updated[idx] = entry
        try:
            write_presets(self.presets_path, updated)
        except OSError:
            self.message.setText("无法保存本地方案，请检查文件权限。")
            return
        self.presets = updated
        self._presets_ui()
        if saved_from is None:
            self.current = idx
        self._remember_preset()
        self._mark_preset()
        self.notice = f"「{entry[0]}」已保存到本机。"
        self._status()

    def export_presets(self):
        name, _ = QFileDialog.getSaveFileName(
            self, "导出灯效方案", "FIRE-100-灯效.json", "JSON (*.json)"
        )
        if name:
            try:
                path = Path(name)
                if path.resolve() in {
                    self.presets_path.resolve(),
                    self.presets_backup.resolve(),
                }:
                    self.message.setText("请另选文件导出，避免覆盖本地方案及其备份。")
                    return
                write_presets(path, self.presets)
                self.message.setText("已导出本地灯效方案。")
            except (OSError, RuntimeError):
                self.message.setText("无法写入备份，请选择其他目录。")

    def import_presets(self):
        if self.presets_read_only:
            return
        name, _ = QFileDialog.getOpenFileName(self, "导入灯效方案", "", "JSON (*.json)")
        if not name:
            return
        try:
            data = parse_presets(Path(name))
            if not confirmed(
                self,
                "导入灯效方案",
                f"用文件中的 {len(data)} 套方案替换本地列表？当前列表将备份到 presets.previous.json，键盘灯光不变。",
                "导入",
            ):
                return
            write_presets(self.presets_backup, self.presets)
            write_presets(self.presets_path, data)
        except (OSError, ValueError, RecursionError):
            self.message.setText("无法导入，请检查灯效方案文件和目录权限。")
            return
        self.presets = data
        self.current = None
        self._remember_preset()
        self._presets_ui()
        self._mark_preset()
        self._status()
        self.message.setText("已导入本地灯效方案，点击方案即可使用。")

    def _mark_preset(self):
        for i, b in enumerate(self.preset_buttons):
            b.setChecked(i == self.current and self.presets[i][1:] == self._draft())
        if self.presets_read_only:
            self.save.setToolTip(self.preset_warning.toolTip())
            return
        self.save.setToolTip(
            f"保存到本地方案「{self.presets[self.current][0]}」"
            if self.current is not None
            else "另存为新的本地方案"
        )

    def pick(self, idx, send=True):
        self.current = idx
        if send:
            self._remember_preset()
        entry = self.presets[idx]
        self.lights.select(*entry[1:5])
        self.lights.set_palette(tuple(entry[5]) if len(entry) == 6 else ())
        self.navigate(0)
        if send:
            self.edit_lighting()
        else:
            self._preview()
            self.dirty = bool(self.lights.palette_colors)
            self._status()

    def navigate(self, idx):
        self.page = idx
        self.title.setText(self.sections[idx][1])
        self.nav.button(idx).setChecked(True)
        for i, (glyph, _) in enumerate(self.sections):
            self.nav.button(i).setIcon(
                icon(glyph, "#ffda63" if i == idx else "#bfc2cd")
            )
            policy = QSizePolicy.Preferred if i == idx else QSizePolicy.Ignored
            self.pages.widget(i).setSizePolicy(policy, policy)
        self.save.setVisible(idx == 0)
        self.zones.setVisible(idx == 0)
        self.board.setVisible(idx < 3)
        self.caption.setVisible(idx < 3)
        self.pages.setCurrentIndex(idx)
        self._fit_workspace()
        self.board.testing = idx == 1
        self.key_detection.set_active(idx == 1)
        self.board.show_lights = idx == 0
        self._draw_spectrum()
        self.board.animate()
        self.caption.setText(self._hint())
        if idx == 1:
            self.board.setFocus()
        self._status()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_workspace()

    def _fit_workspace(self):
        wide = self.width() >= 1820
        if wide != self.wide:
            self.wide = wide
            self._preset_names()
            panel = self.profile_panel
            side = self.sidebar_layout
            if wide:
                side.removeWidget(panel)
                self.root.addWidget(panel)
                panel.setFixedWidth(246)
            else:
                self.root.removeWidget(panel)
                panel.setMinimumWidth(0)
                panel.setMaximumWidth(16777215)
                side.insertWidget(side.count() - 2, panel, 1)
            side.setStretch(side.count() - 2, int(wide))
            self.profile_layout.setContentsMargins(
                *((18, 20, 18, 16) if wide else (0, 0, 0, 0))
            )
            panel.setObjectName("profiles" if wide else "")
            panel.style().unpolish(panel)
            panel.style().polish(panel)
            panel.show()
        available = self.width() - 212 - (246 if wide else 0)
        center_limit = 2440 if self.page < 3 else 1970
        inset = max(23, (available - center_limit) // 2)
        self.body.setContentsMargins(
            inset, 20 if wide else 16, inset, 18 if wide else 14
        )
        self.body.setSpacing(15 if wide and self.height() >= 940 else 9)
        if self.page == 0:
            height = max(
                228, min(418, int(self.height() * 0.30), int(available * 0.224))
            )
            self.body.setStretchFactor(self.pages, 3)
            self.pages.setMaximumHeight(height)
        else:
            self.body.setStretchFactor(self.pages, 5 if self.page >= 3 else 0)
            self.pages.setMaximumHeight(166 if self.page in (1, 2) else 16777215)

    def _hint(self):
        if self.page == 0 and self._streaming():
            return (
                "键盘律动中    ·    点击顶部律动按钮调色    ·    停止后可切换普通灯效"
            )
        if self.page == 1:
            return "按下实体键或点击键帽，查看键名、编号和 Fn 功能"
        if self.page == 2:
            return (
                "AULA FIRE-100     /     "
                + self.finish_name.text()
                + "     /     100 键"
            )
        if self.lights.palette_colors:
            return f"{palette_title(self.lights.palette_colors)}    ·    可调亮度    ·    选择灯光模式或单色可退出"
        action = (
            "点击键帽触发效果" if self.board.mode in REACTIVE else "点击键帽查看键位"
        )
        return f"{MODES[self.board.mode]}预览    ·    {action}    ·    点击小屏打开设置"

    def _description(self):
        if self.lights.palette_colors:
            return f"{palette_title(self.lights.palette_colors)}  ·  {self.board.level * 20}%"
        mode = self.board.mode
        if not mode:
            return MODES[mode]
        return f"{MODES[mode]}  ·  {self.lights.color_label.text()}  ·  {self.board.level * 20}%"

    def _choose_zones(self):
        if self._streaming() or self.lights.fields.commit_pending() is False:
            return
        before = self._candidate()
        _, brightness, color, _ = self.lights.raw()
        # Always edit full-brightness values. Scaling is applied once in _gradient.
        if self.lights.palette_colors:
            initial = lighting_colors(self.lights.palette_colors)
        elif color is not None:
            initial = {k.index: color for k in KEYS}
        else:
            initial = lighting_colors(PRESETS["彩虹光谱"])
        dialog = ZoneDialog(initial, self)
        usb = bool(before and before[0] == "usb")
        dialog.use.setText("应用 USB 临时配色" if usb else "仅预览 · 同步需 USB")
        try:
            if dialog.exec():
                self.lights.select(1, brightness, None, 3)
                self.lights.set_palette(dialog.colors)
                self.edit_lighting(preview_only=not usb or before != self._candidate())
        finally:
            dialog.deleteLater()

    def _choose_palette(self):
        if self._streaming() or self.lights.fields.commit_pending() is False:
            return
        before = self._candidate()
        colors = self.lights.palette_colors
        dialog = PaletteDialog(
            self.prefs, () if is_key_palette(colors) else colors, self
        )
        dialog.use.setText(
            "应用 USB 临时渐变"
            if before and before[0] == "usb"
            else "预览配色 · 同步需 USB"
        )
        dialog.single.setVisible(bool(before and before[0] == "receiver"))
        try:
            selection = dialog.exec()
            if not selection:
                return
            single = selection == 2
            self.lights.select(
                1,
                self.lights.raw()[1],
                dialog.colors[dialog.index] if single else None,
                3,
            )
            self.lights.set_palette(() if single else dialog.colors)
            self.edit_lighting(preview_only=before != self._candidate())
        finally:
            dialog.deleteLater()

    def _gradient(self):
        return music_restore.scaled_palette(
            self.lights.palette_colors, self.lights.raw()[1]
        )

    def _preview(self):
        values = self.lights.settings()
        self.board.mode, self.board.level = values["mode"], values["brightness"]
        self.board.color, self.board.speed = values["color"], values["speed"]
        colors = self._gradient()
        self.palette_preview = lighting_colors(colors) if colors else None
        self.board.music_colors = self.palette_preview
        self._mark_preset()
        self.caption.setText(self._hint())
        self.board.animate()

    def _activity(self, idx, name):
        fn = FN_HINTS.get(idx)
        suffix = f"    ·    Fn + {name}    {fn}" if fn else ""
        self.caption.setText(f"{name}    ·    键位编号 {idx}{suffix}")
        self.counter.setText(f"已检测 {len(self.board.seen)} / 99 键")

    def clear_test(self):
        self.board.seen.clear()
        self.board._clear()
        self.counter.setText("已检测 0 / 99 键")
        self.caption.setText(self._hint())
        self.board.setFocus()

    def _bt_connected(self):
        return bool(self.state.get("bluetooth", {}).get("connected"))

    def _candidate(self):
        """The only route eligible for a fresh check on an explicit edit."""
        if self.state.get("oem"):
            return None
        if self.state.get("ready"):
            return ("usb", self.state["path"])
        if (
            self.state.get("receiver_path")
            and not self.state.get("wired_present")
            and not self.state.get("usb")
            and not self._bt_connected()
        ):
            return ("receiver", self.state["receiver_path"])
        return None

    def _target(self):
        route = self._candidate()
        return route if route and (route[0] == "usb" or self.rx_online) else None

    def _streaming(self):
        return self.job is not None and self.job.action in (
            music_transport.stream_music,
            music_transport.stream_wireless,
        )

    def _status(self):
        usb = self.state.get("ready", False)
        target = self._target()
        idle = self.job is None and self.pending is None
        action = self.job.action if self.job else None
        writing = action in (
            backend.apply_lighting,
            wireless.apply_lighting,
            music_transport.display_palette,
        )
        gradient = bool(self.lights.palette_colors)
        uploading = action is screen_upload.upload_media
        streaming = self._streaming()
        active = self.music.playing or streaming
        # On Windows a native file dialog blocks the Qt timer feeding the stream.
        if (
            not self.use_qt_dialogs
            and QApplication.testAttribute(Qt.AA_DontUseNativeDialogs) != active
        ):
            QApplication.setAttribute(Qt.AA_DontUseNativeDialogs, active)
        self.lcd_logs.setVisible(self.page == 3)
        syncing = action in (screen_clock.sync_time, screen_clock.sync_automatically)
        self.lcd_logs.setEnabled(not uploading and not syncing)
        self.screen.auto_clock.setEnabled(not syncing)
        self.battery_history.setVisible(self.page == 2)
        self.diagnose.setVisible(self.page == 2)
        self.diagnose.setEnabled(idle)
        clock_active = self.screen.auto_clock.isChecked()
        self.background.setVisible(active or self.page == 6 or clock_active)
        self.background.setEnabled(
            (self.music.playing or clock_active) and not self.closing
        )
        self.background.setText(
            "  后台预览" if self.music.playing and not streaming else "  后台运行"
        )
        if (active or self.tray.background) != self.music_timer.isActive():
            if active or self.tray.background:
                self.music_timer.start()
            else:
                self.music_timer.stop()
        self._tray_status()
        self.live_music.setVisible(active and self.page != 6)
        if active:
            source = ("USB" if usb else "2.4G") if streaming else "仅预览"
            self.live_music.open.setText(
                f"  {source} · {EFFECTS[self.music_style.effect]}"
            )
            self.live_music.stop.setEnabled(self.music.playing)
        self.zones.setEnabled(not streaming and not uploading)
        self.save.setEnabled(
            not self.presets_read_only
            and not streaming
            and (self.current is not None or len(self.presets) < 12)
        )
        media = self.screen.sources.checkedId() == 1
        self.sync.setVisible(not media)
        self.sync.setEnabled(usb and idle and not media and not self.screen.busy)
        self.snapshot.setVisible(not media and not uploading)
        self.snapshot.setEnabled(
            self.sync.isEnabled() and not self.screen.frame.isNull()
        )
        self.upload.setText(
            "USB 上传静态图片"
            if media and self.screen.media and self.screen.media.artwork
            else "上传到小屏"
        )
        self.upload.setVisible(media and not uploading)
        self.upload.setEnabled(usb and idle and self.screen.upload_ready)
        self.progress.setVisible(uploading)
        self.screen.setEnabled(not uploading)
        self.reload.setEnabled(idle)
        self.retry.setVisible(
            self.page == 0
            and self.dirty
            and (usb if gradient else bool(self._candidate()))
            and idle
        )
        self.usb_probe.setEnabled(bool(usb and idle and not self.closing))
        self.probe.setEnabled(
            idle
            and bool(self.state.get("receiver_path"))
            and not self.state.get("oem")
            and not self._bt_connected()
        )
        self.connection.receiver.setEnabled(
            idle and self._candidate() is not None and not usb
        )
        self.music_switch.setEnabled(
            (streaming and not self.music_stop.is_set())
            or (idle and bool(self._candidate()))
        )
        reconnect = self._candidate() is not None and not target
        self.music_switch.setText(
            "停止键盘律动"
            if streaming
            else ("重连并启动律动" if reconnect else "启动键盘律动")
        )
        self._restore_status(streaming)
        self.music.toggle.setVisible(not streaming)
        self.lights.setEnabled(not uploading and not streaming)
        self.profile_panel.setEnabled(not uploading and not streaming)
        self.findChild(QFrame, "side").setEnabled(not uploading)
        blocked = self.state.get("error") or "正在检测设备…"
        if self.state.get("oem"):
            blocked = "仅预览 · 原厂驱动仍在运行。请从系统托盘退出 DeviceDriver.exe，然后刷新。"
        elif self._bt_connected() and not usb:
            blocked = (
                "蓝牙已连接 · 可检测按键和预览。同步灯效请切换到 USB 或 2.4G 后刷新。"
            )
        elif (
            self.state.get("receiver_path")
            and not self.state.get("wired_present")
            and not usb
        ):
            blocked = (
                self.rx_notice
                or "接收器已插入 · 请按键唤醒 2.4G 键盘，再点选灯效或右上角无线图标。"
            )
        elif (
            self.state.get("receiver")
            and not self.state.get("receiver_path")
            and not usb
        ):
            blocked = "仅预览 · 检测到多个接收器，请只保留一个 FIRE-100 接收器。"
        elif self.state and not target:
            blocked = "仅预览 · " + blocked
        if streaming:
            feedback = "音乐律动中\n停止后可切换灯效"
            color = "#ffda63"
        elif gradient and not usb:
            feedback = "多色预览\n同步需 USB"
            color = "#ffb479"
        elif not target:
            feedback = (
                "原厂驱动占用\n退出后刷新"
                if self.state.get("oem")
                else "仅预览\n尚未同步到键盘"
            )
            color = "#ffb479"
        elif self.pending or writing:
            feedback = "正在同步…"
            color = "#ffda63"
        elif self.dirty or (gradient and self.applied != self._gradient()):
            feedback = "本地预览\n尚未同步"
            color = "#ffb479"
        else:
            feedback = (
                "USB · 临时配色已回应"
                if gradient
                else ("USB" if usb else "2.4G") + " · 选中即同步"
            )
            color = "#73deba"
        self.lights.feedback.setText(feedback)
        self.lights.feedback.setStyleSheet("color:" + color)
        if self.closing:
            message = (
                "小屏上传完成后将自动退出，请勿拔线。"
                if uploading
                else "正在结束本次通信，请保持连接…"
            )
        elif uploading:
            message = "正在覆盖小屏图片，请保持 USB 连接，不要退出。"
        elif streaming and self.page in (0, 6):
            message = self._music_message()
        elif streaming and self.page == 3:
            message = "请先停止键盘律动，再同步时间或上传图片。"
        elif self.page == 6 and self.music.playing:
            if self.music_notice and self.preview_before_stream:
                message = "仅音频预览 · " + self.music_notice
            elif reconnect:
                message = "仅音频预览 · 请轻按 Shift 唤醒键盘，点击「重连并启动律动」。"
            else:
                message = (
                    "仅音频预览 · 点击「启动键盘律动」将频谱同步到键盘。"
                    if target
                    else "音频预览中 · " + blocked.removeprefix("仅预览 · ")
                )
        elif syncing:
            message = "正在同步小屏时间，请保持 USB 连接…"
        elif action is usb_battery.query_usb_battery:
            message = "正在查询 USB 电量…"
        elif action is wireless.query_status:
            message = "正在查询 2.4G 连接和电量…"
        elif self.pending or writing:
            message = "正在同步灯效，请保持连接…"
        elif self.page == 1:
            message = "仅检测前台输入。默认接收所有键盘，点「仅测」按来源过滤。切换来源会清空记录。"
        elif self.page == 2:
            message = (
                self.usb_battery_notice
                or self.rx_notice
                or (
                    "蓝牙可检测按键。控制灯效请切换至有线或接收器模式。"
                    if self._bt_connected() and not usb
                    else "有线优先 · 使用 2.4G 时请拔下键盘端数据线，切换到 2.4G 后按键唤醒。"
                )
            )
        elif self.page == 3:
            message = (
                (
                    self.upload_notice
                    or "上传会覆盖唯一的图片槽，内置时钟不变。请保留原始素材。"
                )
                if media
                else (
                    self.clock_notice
                    or "可打开桌面悬浮钟实时显示当前样式。USB 校时仅更新键盘日期和时间。"
                )
            )
            if not usb:
                message = (
                    blocked
                    if self.state.get("oem")
                    else "小屏校时和图片上传需要 USB 有线连接。可在电脑上预览和导出。"
                )
            if self.screen_error:
                message = self.screen_error
        elif self.page == 4:
            message = "快捷键需在实体键盘上操作。"
        elif self.page == 5:
            message = "当前编辑的是本地方案。导入或保存不会修改键盘和原厂数据库。"
        elif self.page == 6:
            if self.music_notice:
                message = self.music_notice
            elif reconnect:
                message = "已检测到接收器。请轻按 Shift 唤醒 2.4G 键盘，点击「重连并启动律动」。"
            elif not target:
                message = blocked
            elif self.restore_choice is not None or self.applied is not None:
                message = (
                    "停止时恢复「"
                    + music_restore.describe(self.restore_choice or self.applied)
                    + "」。通过 Fn 改动的灯效无法读取。"
                )
            elif self.restore_history is not None:
                message = (
                    "上次应用过「"
                    + music_restore.describe(self.restore_history)
                    + "」。可在「停止后」选用这条本机记录。"
                )
            else:
                message = "请在「停止后」选择灯效，或先应用一次想恢复的灯效。切页或收至托盘后仍会律动。"
        elif gradient and not usb:
            message = "自定义多色仅预览，连接 USB 可同步。2.4G 可选单色或内置多彩。"
        else:
            message = (
                (
                    self.notice
                    or "初始画面来自本地方案。点选即同步，拖动取色时松开同步。"
                )
                if target
                else blocked
            )
        self.message.setStyleSheet(
            "color:#ffbf83" if not target and self.page == 0 else ""
        )
        self.message.setText(message)

    def _invalid_color(self, notice):
        self.editing_color = False
        self.message.setText(notice)

    def refresh(self):
        self.probed_path = None
        self.scan()

    def scan(self):
        if self.job is None and self.pending is None and not self.closing:
            self._start(backend.scan)

    def _begin_color(self):
        if not self.editing_color:
            self.editing_color = True
            self.color_target_changed = False

    def _finish_color(self):
        self.edit_lighting(
            preview_only=self.editing_color and self.color_target_changed
        )

    def _sync_preview(self):
        # An explicit retry applies the displayed draft to the current device.
        self.editing_color = False
        if self.lights.fields.commit_pending() is None:
            self.edit_lighting()

    def edit_lighting(self, *, preview_only=False):
        if self._streaming():
            return
        self.editing_color = False
        self._preview()
        self.dirty = True
        self.notice = ""
        target = self._candidate()
        # An explicit newer edit supersedes any unsent ordinary/gradient draft.
        self.pending = None
        self.debounce.stop()
        if self.lights.palette_colors and not self.state.get("ready"):
            self.notice = "自定义多色仅预览，同步需要 USB。"
        elif preview_only:
            self.notice = "调色期间连接已变化，仅在本机预览。请手动同步。"
        elif target and not self.closing:
            self.pending = (
                target,
                self._gradient() or self.lights.settings(),
            )
            self.debounce.start()
        else:
            self.notice = "仅在本机预览。连接后重新选择即可同步。"
        self._status()

    def _flush(self):
        if self.pending is None or self.job is not None or self.debounce.isActive():
            return
        target, settings = self.pending
        if (
            target == self._candidate()
            and target[0] == "receiver"
            and not self.rx_online
        ):
            # This intent expires on the first negative probe or route change.
            self._start(wireless.query_status, target[1])
            return
        self.pending = None
        if self._target() == target:
            kind, path = target
            if isinstance(settings, tuple):
                if kind == "usb":
                    self._start(music_transport.display_palette, path, settings)
                return
            self._start(
                backend.apply_lighting if kind == "usb" else wireless.apply_lighting,
                path,
                settings["mode"],
                settings["brightness"],
                settings["color"],
                settings["speed"],
            )
        else:
            self.notice = "设备状态已变化，未发送。请重新选择灯效。"
            self._status()

    def query_status(self):
        if (
            self.probe.isEnabled()
            and self.job is None
            and not self.pending
            and not self.closing
        ):
            self._start(wireless.query_status, self.state["receiver_path"])

    def _expire_usb_battery(self):
        self.usb_battery = None
        self.usb_battery_notice = ""
        self._detected(self.state)
        self._status()

    def query_usb_battery(self):
        if (
            self.usb_probe.isEnabled()
            and self.job is None
            and not self.pending
            and self.state.get("ready")
            and not self.closing
        ):
            self._start(usb_battery.query_usb_battery, self.state["path"])

    def _toggle_login(self, checked):
        try:
            login_startup.set_enabled(checked)
        except OSError as exc:
            self.screen.login_start.setChecked(not checked)
            QMessageBox.warning(self, "登录后静默启动", f"无法更新启动项。{exc}")
            return
        self._status()

    def _toggle_clock(self, checked):
        self.prefs.setValue("clock/autoUSB", checked)
        self.clock_schedule.changed()
        self.screen_error = ""
        self.clock_notice = (
            "已开启 USB 自动校时。连接、唤醒和每小时同步一次。点「后台运行」可收至托盘。"
            if checked
            else "已关闭 USB 自动校时。仍可手动校时。"
        )
        self.clock_tray_status = ""
        self._status()
        if checked:
            self.scan()

    def nativeEvent(self, event_type, message):
        # Never touch HID from the Windows message loop. A normal scan must
        # first revalidate the connection, even when the main window is hidden.
        if bytes(event_type) == b"windows_generic_MSG" and hasattr(
            self, "clock_schedule"
        ):
            from ctypes import wintypes

            msg = wintypes.MSG.from_address(int(message))
            if (msg.message == 0x0218 and msg.wParam == 0x12) or msg.message == 0x001E:
                # WM_POWERBROADCAST / PBT_APMRESUMEAUTOMATIC or WM_TIMECHANGE
                self.clock_schedule.changed()
        return super().nativeEvent(event_type, message)

    def _maybe_sync_clock(self, route):
        path = route[1] if route and route[0] == "usb" else None
        if (
            self.screen.auto_clock.isChecked()
            and self.clock_schedule.due(path, monotonic())
            and not self.closing
            and not self.quitting
            and self.job is None
            and self.pending is None
            and not self.editing_color
            and not self.screen.busy
            and not self.music.playing
            and QApplication.activeModalWidget() is None
        ):
            self._start(screen_clock.sync_automatically, path)

    def sync_clock(self):
        if (
            self.sync.isEnabled()
            and self.screen.sources.checkedId() == 0
            and self.state.get("ready")
            and self.job is None
            and self.pending is None
            and not self.closing
        ):
            self.screen_error = ""
            self._start(screen_clock.sync_time, self.state["path"])

    def _screen_changed(self):
        self.upload_notice = ""
        self.screen_error = ""
        self._status()

    def _upload_progress(self, done, total):
        if self.job and self.job.action is screen_upload.upload_media:
            self.progress.setRange(0, total)
            self.progress.setValue(done)
            if done == 1:
                self.transfer_started = monotonic()
            if done >= total:
                self.progress.setFormat("等待设备确认…")
            elif done < 4:
                self.progress.setFormat("%v / %m 包")
            else:
                remaining = round(
                    (monotonic() - self.transfer_started) * (total - done) / (done - 1)
                )
                self.progress.setFormat(
                    f"%v / %m 包  ·  约 {remaining // 60}:{remaining % 60:02d}"
                )

    def _upload(self, *, snapshot=False):
        page = self.screen
        trigger = self.snapshot if snapshot else self.upload
        if not trigger.isEnabled() or self.closing or not self.state.get("ready"):
            return
        path = self.state["path"]
        media = page.media
        scale = page.scaling.checkedId()
        if snapshot:
            if page.sources.checkedId() != 0 or page.frame.isNull():
                return
            frames = [page.frame.copy()]
            durations = [100]
            name = "静态表盘快照"
        else:
            if media is None or not page.upload_ready:
                return
            frames = [pair[scale] for pair in media.frames]
            durations = media.durations
            name = media.name
        section = (
            "快照中的时间、电量和图标不会更新。"
            if snapshot or media.artwork == "snapshot"
            else ""
        ) + "仅替换图片页，内置时钟不变。"
        scanning = self.periodic.isActive()
        self.periodic.stop()
        try:
            accepted = confirmed(
                self,
                "上传到小屏",
                f"将「{name}」的 {len(frames)} 帧画面上传到 FIRE-100？\n\n{section}\n这会覆盖键盘上唯一的图片槽位，当前图片无法从设备备份。请先保留原始素材，上传期间不要拔线。",
                "覆盖并上传",
                **({"preview": frames[0]} if snapshot else {}),
            )
        finally:
            if scanning and not self.closing:
                self.periodic.start()
        if not accepted:
            return
        if (
            not trigger.isEnabled()
            or self.state.get("path") != path
            or page.media is not media
            or page.scaling.checkedId() != scale
            or self.job is not None
            or self.pending is not None
            or self.closing
        ):
            self.message.setText("连接已变化，请重新确认上传。")
            return
        page._pause()
        self.upload_notice = ""
        self.screen_error = ""
        self.transfer_started = monotonic()
        self.progress.reset()
        self.progress.setRange(0, 0)
        self.progress.setFormat("准备图像…")
        self._start(
            screen_upload.upload_media,
            path,
            frames,
            durations,
            self.uploadProgress.emit,
        )

    def _background(self):
        if self.closing or not (
            self.music.playing or self.screen.auto_clock.isChecked()
        ):
            return
        self.start_in_tray()

    def start_in_tray(self):
        if self.tray.enter():
            self.hide()
        else:
            # Keep a taskbar entry on desktops without a working tray.
            self.showMinimized()
        self._status()

    def _restore_window(self):
        if self.closing or self.quitting:
            return
        self.tray.leave()
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()
        self._draw_spectrum()
        self._status()

    def _tray_exit(self):
        self.quitting = True
        self.tray.exit.setEnabled(False)
        self.close()

    def _tray_status(self):
        if self._streaming():
            link = "USB" if self.state.get("ready") else "2.4G"
            detail = (
                f"近 1 秒回应 {self.frame_rate.recent()} 帧"
                if any(self.latest_levels)
                else "等待声音"
            )
            status = f"{link} · {detail}" if self.music.playing else "正在恢复灯效…"
        elif self.music.playing:
            status = "仅音频预览 · 未同步键盘"
        elif self.screen.auto_clock.isChecked():
            status = self.clock_tray_status or "等待 USB 自动校时"
            if not self.state.get("ready"):
                status = "自动校时 · 等待可用的 USB 连接"
        else:
            status = "后台待机"
        self.tray.update(status, self.music.playing)

    def _audio_status(self):
        self._tray_status()
        if self._streaming() and self.page in (0, 6) and not self.closing:
            self.message.setText(self._music_message())
        if self.tray.background and not self.tray.available():
            self._restore_window()
            self.showMinimized()

    def _audio_error(self, reason):
        self.source_failure = reason
        self.music_notice = reason
        if self.page == 6:
            self.message.setText(reason)
        self.tray.warn(reason)

    def _style_changed(self, style):
        # Only the GUI thread reads Qt widgets. Workers see immutable snapshots.
        self.music_style = style
        self._draw_spectrum()

    def _draw_spectrum(self):
        if (
            (self.tray.background or self.isMinimized())
            and self._streaming()
            and self.music.playing
        ):
            return
        if self.page == 0 and self._streaming() and self.music.playing:
            self.board.music_colors = music_transport.spectrum_colors(
                self.latest_levels,
                self.music_style,
                monotonic(),
                wireless=self.job.action is music_transport.stream_wireless,
            )
            self.board.update()
        elif self.board.music_colors is not self.palette_preview:
            self.board.music_colors = self.palette_preview
            self.board.animate()

    @property
    def latest_levels(self):
        return self._audio_sample[1]

    def _levels(self, levels):
        started = not any(self.latest_levels) and any(levels)
        self._audio_sample = (monotonic(), tuple(levels))
        if (
            started
            and self._streaming()
            and not self.music_frames
            and self.page in (0, 6)
        ):
            self.message.setText(self._music_message())
        self._draw_spectrum()

    def _music_frames(self):
        while not self.music_stop.is_set():
            stamp, levels = self._audio_sample
            yield levels if monotonic() - stamp <= 1 else (0,) * 20

    def _music_message(self):
        if self.music_stop.is_set():
            return "正在结束律动，检查灯效恢复状态…"
        transport = "USB" if self.state.get("ready") else "2.4G"
        if not self.music_frames:
            if not any(self.latest_levels):
                return f"{transport} · 正在等声音。请播放音乐，有声音后才会发送首帧。"
            return (
                "正在确认 2.4G 连接，请轻按 Shift 唤醒键盘…"
                if transport == "2.4G"
                else "USB · 等待首帧回应…"
            )
        activity = (
            f"近 1 秒回应 {self.frame_rate.recent()} 帧"
            if any(self.latest_levels)
            else "静音中 · 暂停发帧"
        )
        return f"{transport} · 键盘已回应 {self.music_frames} 帧    ·    {activity}"

    def _music_progress(self, frames):
        if self.job and self.job.action in (
            music_transport.stream_music,
            music_transport.stream_wireless,
        ):
            self.frame_rate.add()
            self.music_frames = frames
            if (
                frames == 1
                and self.job.action is music_transport.stream_wireless
                and not self.rx_online
            ):
                self.rx_online = True
                self.rx_notice = "2.4G 律动帧已回应"
                self._detected(self.state)
            if self.page in (0, 6) and (frames == 1 or frames % 5 == 0):
                self.message.setText(self._music_message())

    def _restore_status(self, streaming):
        picker = self.music.restore_button
        route = self._candidate()
        picker.setEnabled(
            bool(route) and not streaming and not self.closing and not self.pending
        )
        snapshot = (
            self.job.args[2] if streaming else (self.restore_choice or self.applied)
        )
        if snapshot is None:
            title = "选择灯效" if not self.restore_history else "选择上次记录或方案"
            detail = "选择停止后的灯效，不会立即更改键盘。"
        else:
            title = (
                palette_title(snapshot)
                if isinstance(snapshot, tuple)
                else MODES[snapshot["mode"]]
            )
            detail = music_restore.describe(snapshot)
            if self.restore_choice is None and self.applied is not None:
                title = "恢复" + title
                detail = "本次已应用 · " + detail
            else:
                detail = "指定灯效 · " + detail
        text = "停止后 · " + title
        picker.setText(text if streaming else text + "  ▾")
        picker.setAccessibleName(text)
        picker.setToolTip(detail + "\n记录来自 FIRE Studio，无法识别 Fn 的改动。")

    def _choose_restore(self):
        route = self._candidate()
        if not route or self._streaming() or self.closing or self.pending:
            return
        menu = QMenu(self)
        menu.setStyleSheet(self.tray.menu.styleSheet())
        choices = {}

        def add(name, snapshot):
            title = name.replace("&", "&&") + "    " + music_restore.describe(snapshot)
            action = menu.addAction(title)
            choices[action] = snapshot

        if self.applied is not None:
            add("本次已应用", self.applied)
        elif self.restore_history is not None:
            kind = "USB" if route[0] == "usb" else "2.4G"
            add(f"上次 {kind} 记录", self.restore_history)
        if not self.lights.palette_colors or route[0] == "usb":
            add("灯效页预览", self._gradient() or self.lights.settings())
        menu.addSeparator()
        for entry in self.presets:
            snapshot = music_restore.preset_snapshot(entry, route[0])
            if snapshot is not None:
                add(entry[0], snapshot)
        picker = self.music.restore_button
        selected = menu.exec(picker.mapToGlobal(picker.rect().bottomLeft()))
        menu.deleteLater()
        if (
            selected in choices
            and route == self._candidate()
            and not self._streaming()
            and not self.closing
        ):
            self.restore_choice = choices[selected]
            self.music_notice = ""
            self._status()

    def _remember_lighting(self, path):
        route = self._candidate()
        self.restore_choice = None
        if self.applied is not None and route and route[1] == path:
            self.restore_history = self.applied
            music_restore.remember(self.prefs, route, self.applied)

    def _reflect_restored_light(self):
        # A chosen stop preset may differ from the preview. Preserve unsent edits.
        if (self._gradient() or self.lights.settings()) == self.applied:
            self.dirty = False
            return
        route = self._candidate()
        if self.dirty or self.editing_color or route is None:
            return
        self.current = next(
            (
                i
                for i, entry in enumerate(self.presets)
                if music_restore.preset_snapshot(entry, route[0]) == self.applied
            ),
            None,
        )
        if self.current is not None:
            entry = self.presets[self.current]
            self.lights.select(*entry[1:5])
            self.lights.set_palette(tuple(entry[5]) if len(entry) == 6 else ())
        elif isinstance(self.applied, tuple):
            # The stored palette already contains the final brightness.
            self.lights.select(1, 5, None, 3)
            self.lights.set_palette(self.applied)
        else:
            s = self.applied
            self.lights.select(s["mode"], s["brightness"], s["color"], s["speed"])
            self.lights.set_palette(())
        self._preview()

    def _music_switch(self, on):
        if not on:
            self.music_stop.set()
            self.music.stop()
            self._status()
            return
        # stream_wireless checks the link before its first audible frame.
        target = self._candidate()
        if self.job or not target or self.pending or self.closing:
            self.music_switch.setChecked(False)
            return
        self.music_notice = ""
        self.source_failure = ""
        if self.music.sources.checkedId() == 1 and not self.music.path:
            self.music_switch.setChecked(False)
            self.music_notice = "请先选择 PCM WAV 文件。"
            self._status()
            return
        restore = self.restore_choice or self.applied
        if restore is None:
            source = "上次本机记录" if self.restore_history else "灯效页预览"
            restore = (
                self.restore_history
                or (target[0] == "usb" and self._gradient())
                or self.lights.settings()
            )
            description = music_restore.describe(restore)
            if not confirmed(
                self,
                "选择结束灯效",
                f"停止后使用{source}「{description}」？\n\n"
                "无法读取键盘当前的灯效模式。也可取消后在「停止后」选择其他方案。",
                "启动键盘律动",
            ):
                self.music_switch.setChecked(False)
                return
        if self.job or self.pending or self.closing or target != self._candidate():
            self.music_switch.setChecked(False)
            self.message.setText("连接状态已变化，请稍后重新启动。")
            return
        self.preview_before_stream = self.music.playing
        if not self.music.playing:
            self.music._toggle()
        if not self.music.playing:
            self.music_switch.setChecked(False)
            self.music_notice = self.source_failure or "音源未能启动，未发送频谱。"
            self._status()
            return
        self.music_frames = 0
        self.frame_rate = FrameRate()
        self.music_stop.clear()
        self._start(
            music_transport.stream_music
            if target[0] == "usb"
            else music_transport.stream_wireless,
            target[1],
            self._music_frames(),
            restore if isinstance(restore, tuple) else restore.copy(),
            self.musicProgress.emit,
            lambda: self.music_style,
            *((self.music_stop.is_set,) if target[0] == "receiver" else ()),
        )

    def _music_stopped(self):
        self.music_stop.set()
        self.preview_before_stream = False
        self._audio_sample = (0.0, (0,) * 20)
        self._draw_spectrum()
        self.music_switch.setChecked(False)
        self._status()

    def _start(self, action, *args):
        if action is wireless.query_status:
            self.probed_path = args[0]
            self.next_rx_check = monotonic() + 30
        self.job = Job(self, action, *args)
        clock = action in (screen_clock.sync_time, screen_clock.sync_automatically)
        if clock:
            self.clock_schedule.started(args[0], monotonic())
            self.clock_tray_status = "正在同步小屏时间…"
        if clock or action is screen_upload.upload_media:
            self.job.trace = self.lcd_log.trace(clock=clock, style=self.screen._style())
        self.job.finished.connect(self._done)
        self._status()
        self.job.start()

    def _done(self):
        job, self.job = self.job, None
        job.deleteLater()
        action = job.action
        automatic = action is screen_clock.sync_automatically
        if job.error and action is not backend.scan and not automatic:
            self.pending = None
            self.debounce.stop()
        if action is backend.scan:
            self._detected(job.result or {"error": job.error})
            route = self._candidate()
            if (
                route
                and route[0] == "receiver"
                and not self.tray.background
                and (
                    route[1] != self.probed_path
                    or (
                        monotonic() >= self.next_rx_check
                        and self.isVisible()
                        and not self.isMinimized()
                        and not self.editing_color
                        and not self.pending
                    )
                )
                and not self.closing
            ):
                self._start(wireless.query_status, route[1])
            self._maybe_sync_clock(route)
        elif action is usb_battery.query_usb_battery:
            if self._candidate() == ("usb", job.args[0]):
                self.usb_battery = None if job.error else job.result
                self.usb_battery_notice = job.error or (
                    "键盘返回 FF，未提供电量百分比。请看键盘小屏，或切换到 2.4G 后查询。"
                    if self.usb_battery is None
                    else f"USB 电量参考值 {self.usb_battery}% · 请与键盘小屏核对，1 分钟后清除。"
                )
                self.usb_battery_expiry.start()
                self._detected(self.state)
        elif action is wireless.query_status:
            self.rx_online = bool(not job.error and job.result.get("online"))
            if not self.rx_online and not self.state.get("ready"):
                if self.editing_color:
                    self.color_target_changed = True
                self.pending = self.applied = None
                self.restore_choice = None
                self.debounce.stop()
                self.notice = ""
            charge = job.result.get("battery") if self.rx_online else None
            self.rx_battery = charge
            self.rx_notice = job.error or (
                ("接收器有回应" + (f" · 电量 {charge}%" if charge else " · 电量未知"))
                if self.rx_online
                else "2.4G 未回应，未发送灯效。请按键唤醒后重新选择灯效，或点击无线图标重查。"
            )
            self.rx_notice += "    " + datetime.now().strftime("%H:%M:%S")
            self._detected(self.state)
        elif action in (music_transport.stream_music, music_transport.stream_wireless):
            self.music_stop.set()
            if not (
                job.error and self.preview_before_stream and not self.tray.background
            ):
                self.music.stop()
            self.music_switch.setChecked(False)
            self._draw_spectrum()
            if self.page == 0:
                self.caption.setText(self._hint())
            restored_effect = (
                "USB " + palette_title(job.args[2])
                if isinstance(job.args[2], tuple)
                else "普通灯效"
            )
            self.music_notice = job.error or (
                f"已停止同步 · {job.result.get('frames', 0)} 帧 · {restored_effect}已获设备回应。"
                if job.result["restored"]
                else "本次没有发送非静音频谱。"
            )
            if job.error:
                self.music_notice += f" · 已确认 {self.music_frames} 帧。"
                if action is music_transport.stream_wireless:
                    self.music_notice += "轻按 Shift 唤醒后可重连。"
                self.applied = None
                self.restore_choice = None
                self.dirty = True
                self.notice = self.music_notice
                if action is music_transport.stream_wireless:
                    self._wireless_lost(job.error)
            elif job.result["restored"]:
                if job.result.get("rejected"):
                    self.music_notice = (
                        f"已确认 {job.result['frames']} 帧，跳过 {job.result['rejected']} 帧"
                        f" · {restored_effect}已获设备回应。"
                    )
                self.applied = (
                    job.args[2]
                    if isinstance(job.args[2], tuple)
                    else job.args[2].copy()
                )
                self._remember_lighting(job.args[0])
                self.music_notice += "  " + music_restore.describe(self.applied)
                if action is music_transport.stream_wireless:
                    self.next_rx_check = 0
                self.notice = self.music_notice
                self._reflect_restored_light()
            if self.source_failure:
                self.music_notice = self.source_failure + " · " + self.music_notice
                self.notice = self.music_notice
            if job.error:
                self.tray.warn(self.music_notice)
        elif action is music_transport.display_palette:
            self.applied = None if job.error else job.args[1]
            self._remember_lighting(job.args[0])
            self.music_notice = ""
            self.dirty = bool(job.error or self.pending)
            self.notice = (
                job.error
                or f"USB 已回应{palette_title(job.args[1])}。选择普通灯效可切回。"
            )
        elif action is screen_upload.upload_media:
            self.screen_error = job.error
            self.upload_notice = (
                ""
                if job.error
                else f"已传输 {job.result['frames']} 帧、{job.result['packets']} 包。用 Fn + PgUp / PgDn 选图片页，Fn + Enter 确认。"
            )
            if self.screen.sources.checkedId() == 0:
                self.clock_notice = (
                    ("静态快照不会走时。" + self.upload_notice) if not job.error else ""
                )
        elif action in (screen_clock.sync_time, screen_clock.sync_automatically):
            self.screen_error = job.error
            self.clock_tray_status = (
                "校时未确认 · 请检查 USB 连接"
                if job.error
                else f"校时已回应 · {job.result['time']}"
            )
            self.clock_notice = (
                job.error
                if job.error
                else ("自动校时 · " if automatic else "")
                + f"收到校时回应，请核对键盘显示时间 {job.result['time']}。键盘内置时钟的字体和配色不变。"
            )
        elif job.error:
            self.applied = None
            self.restore_choice = None
            self.notice = job.error
            if action is wireless.apply_lighting:
                self._wireless_lost(job.error)
        else:
            _path, mode, brightness, color, speed = job.args
            if action in (backend.apply_lighting, wireless.apply_lighting):
                self.applied = normalize_lighting(mode, brightness, color, speed)
                self._remember_lighting(job.args[0])
                self.music_notice = ""
            if self.pending is None:
                self.dirty = False
                label = MODES[mode]
                if mode:
                    label += (
                        "  ·  "
                        + ("多彩" if color is None else f"#{color:06X}")
                        + f"  ·  {brightness * 20}%"
                    )
                self.notice = "键盘已回应    ·    " + label
        self._flush()
        self._status()
        if job.error and action is not backend.scan:
            self.message.setText(
                self.music_notice
                if action
                in (music_transport.stream_music, music_transport.stream_wireless)
                else job.error
            )
        if self.closing and not self.job and not self.pending:
            self.close()
        elif job.error and action is not backend.scan:
            self.scan()

    def _wireless_lost(self, error):
        self.next_rx_check = monotonic() + 30
        self.rx_online = False
        self.rx_notice = error
        self.rx_battery = None
        self._detected(self.state)

    def _detected(self, state):
        previous_route = self._candidate()
        receiver_changed = self.state.get("receiver_path") != state.get("receiver_path")
        self.state = state
        route = self._candidate()
        self.music.set_transport(route[0] if route else None)
        if receiver_changed or previous_route != route or state.get("oem"):
            self.rx_notice = ""
            self.rx_battery = None
            self.rx_online = False
            self.probed_path = None
        if previous_route != route or state.get("oem"):
            self.clock_tray_status = ""
            self.usb_battery_expiry.stop()
            self.usb_battery = None
            self.usb_battery_notice = ""
            self.applied = None
            self.restore_choice = None
            self.restore_history = (
                music_restore.previous(self.prefs, route) if route else None
            )
            if self.lights.palette_colors:
                self.dirty = True
            self.music_notice = ""
            self.clock_notice = ""
            self.upload_notice = ""
            self.notice = ""
            if self.editing_color:
                self.color_target_changed = True
        if self.pending and self.pending[0] != route:
            self.pending = None
            self.debounce.stop()
        usb, rx = bool(state.get("usb")), bool(state.get("receiver"))
        wireless_active = bool(
            self.rx_online and rx and not usb and not state.get("wired_present")
        )
        bt = state.get("bluetooth", {})
        self._battery_reading(bt, wireless_active)
        self.key_detection.set_connection(state)
        self.screen.battery = self.rx_battery if wireless_active else None
        self.screen.set_connection(
            usb,
            wireless_active,
            self._bt_connected(),
            bt.get("battery"),
            usb_battery=self.usb_battery,
        )
        self.connection.set_status(
            usb,
            rx,
            wireless_active,
            state.get("oem"),
            self.rx_battery,
            bt,
            usb_battery=self.usb_battery,
        )
        usb_detail = (
            "已检测到控制接口\n0C45 : 800A   /   MI_03"
            if usb
            else "未检测到唯一控制接口"
        )
        if state.get("oem"):
            usb_detail += "\n原厂程序运行中"
        elif self.usb_battery is not None:
            usb_detail = f"USB 参考值 {self.usb_battery}%\n请与键盘小屏核对"
        elif self.usb_battery_notice:
            usb_detail = "未返回电量百分比\n请查看键盘小屏"
        self.details[0].setText(usb_detail)
        self.details[1].setText(
            (
                (
                    "接收器已响应"
                    + (
                        f" · 电量 {self.rx_battery}%"
                        if self.rx_battery
                        else " · 电量未知"
                    )
                )
                if self.rx_online
                else (
                    "接收器已插入 · 待机"
                    if usb or self._bt_connected()
                    else "已插入 · 连接未确认"
                )
            )
            if rx
            else "未检测到接收器"
        )
        saved = state.get("saved") or {}
        light = saved.get("active_light") or {}
        profile = (saved.get("active_profile") or {}).get("name", "")
        name = light.get("label") or MODES.get(
            light.get("mode"), "模式 " + str(light.get("mode"))
        )
        self.details[2].setText(bluetooth_label(bt))
        self.details[3].setText(
            f"{profile}\n{name}    ·    亮度 {light['brightness']} 档"
            if light
            else state.get("saved_error") or "无保存记录"
        )

    def closeEvent(self, event):
        if (
            not self.closing
            and not self.quitting
            and self.music.playing
            and self.tray.on_close.isChecked()
            and not QApplication.instance().isSavingSession()
        ):
            event.ignore()
            self._background()
            return
        self.periodic.stop()
        self.music_stop.set()
        self.music.stop()
        if self.pending and self._target() is None:
            self.pending = None
            self.debounce.stop()
        if self.job or self.pending:
            self.closing = True
            self.setEnabled(False)
            self._status()
            event.ignore()
            return
        self.screen.close_floating()
        self.key_detection.set_active(False)
        self.battery_icon.hide()
        was_hidden = self.tray.background
        self.tray.leave()
        event.accept()
        if was_hidden and self.quitting:
            # Qt only automatically quits when the last visible window closes.
            QTimer.singleShot(0, QApplication.quit)
