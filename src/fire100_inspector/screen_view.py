"""FIRE-100 240×135 local LCD preview and image preparation."""

from __future__ import annotations

import ctypes
import os
import re
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtCore import (
    QDateTime,
    QIODevice,
    QObject,
    QRectF,
    QRunnable,
    QSaveFile,
    QSettings,
    QSignalBlocker,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .clock_colors import ClockColorsDialog
from .clock_design import (
    ArtworkDialog,
    DesktopClock,
    draw_digital,
    face_font,
    fitted_label,
)
from .connection_icons import draw_connection_icon

SIZE = (240, 135)
MAX_FRAMES = 141
SILVER_ANIMATION = Path(__file__).with_name("silver-fire.gif")
CLOCK_STYLES = ("song", "modern", "digital")
CLOCK_THEMES = {
    # Label, background, date/battery, time. Keep the connection colors stable.
    "classic": ("经典", "#070c10", "#a2f9f5", "#f0faff"),
    "amber": ("琥珀", "#1c1008", "#ffb455", "#ffe9b3"),
    "lilac": ("暮紫", "#171330", "#bfa8ff", "#ffe4fb"),
}
SPEEDS = (50, 75, 100, 125, 150, 200)


def _locks() -> tuple[bool, bool]:
    if os.name != "nt":
        return False, False
    get_state = ctypes.windll.user32.GetKeyState
    return bool(get_state(0x14) & 1), bool(get_state(0x90) & 1)


def _wired_plug(painter: QPainter, color: QColor) -> None:
    """USB cable, deliberately distinct from an empty or charging battery."""
    painter.save()
    painter.setPen(QPen(color, 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawLine(195, 16, 204, 16)
    painter.drawRoundedRect(QRectF(204, 8, 16, 16), 3, 3)
    painter.drawRect(QRectF(220, 11, 11, 10))
    painter.drawLine(226, 14, 227, 14)
    painter.drawLine(226, 18, 227, 18)
    painter.restore()


def clock_frame(
    now: datetime,
    usb: bool,
    receiver: bool,
    caps: bool,
    num: bool,
    scale: int = 1,
    battery: int | None = None,
    style: str = "song",
    bluetooth: bool = False,
    theme: str = "classic",
    colors: tuple[str, str, str] | None = None,
) -> QImage:
    """The bottom row reflects local indicators, not a firmware status read."""
    image = QImage(240 * scale, 135 * scale, QImage.Format_RGB32)
    background, accent, foreground = (
        colors or CLOCK_THEMES.get(theme, CLOCK_THEMES["classic"])[1:]
    )
    image.fill(QColor(background))
    p = QPainter(image)
    p.scale(scale, scale)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)

    def text(rect, value, color, size, clock=False):
        if clock:
            if style == "digital" and ":" in value:
                draw_digital(p, rect, value, color)
                return
            fitted_label(p, rect, value, face_font(style), color, size)
            return
        font = QFont("Segoe UI")
        font.setStyleStrategy(QFont.NoSubpixelAntialias)
        font.setPixelSize(size)
        font.setWeight(QFont.Bold)
        p.setFont(font)
        p.setPen(QColor(color))
        p.drawText(rect, Qt.AlignCenter, value)

    if type(battery) is not int or not 0 <= battery <= 100:
        battery = None
    text(QRectF(3, 5, 104, 23), now.strftime("%Y/%m/%d"), accent, 17, True)
    if usb and battery is None:
        _wired_plug(p, QColor(accent))
    else:
        text(
            QRectF(141, 5, 55, 23),
            "--" if battery is None else f"{battery}%",
            accent,
            17,
            True,
        )
        p.setPen(QPen(QColor(accent), 1.6))
        p.drawRoundedRect(QRectF(200, 10, 28, 13), 2, 2)
        p.fillRect(QRectF(229, 13, 3, 7), QColor(accent))
        if battery is not None:
            p.fillRect(QRectF(202, 12, 24 * battery / 100, 9), QColor(accent))
    text(QRectF(0, 29, 240, 63), now.strftime("%H:%M:%S"), foreground, 44, True)

    badges = (
        ("", "#88eff3", os.name == "nt"),
        ("", "#c4d1ff", usb),
        ("", "#b3e764", receiver and not usb),
        ("", "#5bc5fe", bluetooth and not usb and not receiver),
        ("", "#f4c451", False),
        ("A", "#ffcc57", caps),
        ("1", "#ffe07b", num),
    )
    for i, (name, color, on) in enumerate(badges):
        x = 7 + i * 33
        rect = QRectF(x, 98, 28, 28)
        p.setOpacity(1.0 if on else 0.4)
        p.setPen(QPen(QColor(color), 1.6))
        p.setBrush(QColor(color).darker(480) if on else Qt.NoBrush)
        p.drawRoundedRect(rect, 3, 3)
        if i < 4:
            draw_connection_icon(p, rect.adjusted(3, 3, -3, -3), i, QColor(color))
        elif name:
            text(rect, name, color, 21)
        else:
            p.drawRoundedRect(QRectF(x + 7, 111, 14, 10), 1, 1)
            p.drawArc(QRectF(x + 9, 104, 10, 14), 0, 180 * 16)
            p.fillRect(QRectF(x + 13, 114, 2, 4), QColor(color))
    p.end()
    return image


def _render(source: Image.Image, fill: bool) -> QImage:
    fit = ImageOps.fit if fill else ImageOps.contain
    scaled = fit(source, SIZE, method=Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", SIZE)
    canvas.paste(
        scaled, ((240 - scaled.width) // 2, (135 - scaled.height) // 2), scaled
    )
    return QImage(canvas.tobytes(), 240, 135, 720, QImage.Format_RGB888).copy()


@dataclass
class Media:
    name: str
    frames: list[tuple[QImage, QImage]]
    durations: list[int]
    artwork: str = ""

    def clip(self, first: int, last: int, speed: int) -> Media:
        """Select inclusive one-based endpoints and retime from the source."""
        if not 1 <= first <= last <= len(self.frames) or speed not in SPEEDS:
            raise MediaError("请选择有效的帧范围和播放速度。")
        span = slice(first - 1, last)
        # GIF stores centiseconds and the LCD stores 2 ms ticks. Use a common
        # timeline even for non-GIF animations with sub-centisecond delays.
        # Carry the rounding error forward to preserve the overall loop time.
        remainder = speed // 2
        durations = []
        for ms in self.durations[span]:
            ticks, remainder = divmod(max(2 * speed, ms * 10) + remainder, speed)
            durations.append(ticks * 10)
        return Media(self.name, self.frames[span], durations, self.artwork)

    @property
    def upload_frames(self) -> int:
        """The encoder repeats holds longer than 255 two-millisecond ticks."""
        if len(self.frames) == 1:
            return 1
        return sum((ms // 2 + 254) // 255 for ms in self.durations)


class MediaError(ValueError):
    pass


def load_media(path: Path) -> Media:
    frames, durations = [], []
    with Image.open(path, formats=("GIF", "JPEG", "PNG", "BMP", "WEBP")) as source:
        if source.width * source.height > 32_000_000:
            raise MediaError("原图过大，请先缩小到 3200 万像素以内。")
        for index in range(MAX_FRAMES + 1):
            try:
                source.seek(index)
            except EOFError:
                break
            if index == MAX_FRAMES:
                raise MediaError("动画超过 141 帧，请先裁剪后再导入。")
            frame = ImageOps.exif_transpose(source.convert("RGBA"))
            frames.append((_render(frame, False), _render(frame, True)))
            durations.append(max(20, int(source.info.get("duration") or 100)))
    if not frames:
        raise MediaError("文件中没有可显示的图像。")
    return Media(path.name, frames, durations)


def _pil(frame: QImage) -> Image.Image:
    rgb = frame.convertToFormat(QImage.Format_RGB888)
    return Image.frombytes("RGB", SIZE, bytes(rgb.constBits()))


def export_media(path: Path, frames: list[QImage], durations: list[int]) -> None:
    if not 1 <= len(frames) <= MAX_FRAMES or len(durations) != len(frames):
        raise MediaError("帧数或时间信息异常。")
    output = BytesIO()
    if len(frames) == 1:
        _pil(frames[0]).save(output, "PNG")
    else:
        images = [_pil(frame) for frame in frames]
        images[0].save(
            output,
            "GIF",
            save_all=True,
            append_images=images[1:],
            loop=0,
            duration=durations,
            optimize=False,
        )
    f = QSaveFile(str(path))
    data = output.getvalue()
    if not f.open(QIODevice.WriteOnly) or f.write(data) != len(data) or not f.commit():
        raise OSError(f.errorString())


class _Result(QObject):
    done = Signal(object, str)


class _Task(QRunnable):
    def __init__(self, action, *args):
        super().__init__()
        self.action, self.args = action, args
        self.signal = _Result()

    def run(self):
        try:
            result = self.action(*self.args)
        except MediaError as exc:
            self.signal.done.emit(None, str(exc))
        except Exception:  # noqa: BLE001 - the Qt task must signal completion even for decoder failures.
            self.signal.done.emit(
                None,
                "读取失败，请检查图片格式。"
                if self.action is load_media
                else "导出失败，请检查保存位置。",
            )
        else:
            self.signal.done.emit(result, "")


class _Display(QWidget):
    def __init__(self):
        super().__init__()
        self.image = QImage()
        self.setMinimumSize(260, 160)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        scale = min((self.width() - 28) / 240, (self.height() - 28) / 135, 3.5)
        w, h = 240 * scale, 135 * scale
        target = QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
        p.setPen(QPen(QColor("#5c606b"), 1))
        p.setBrush(QColor("#090a0d"))
        p.drawRoundedRect(target.adjusted(-10, -10, 10, 10), 12, 12)
        if self.image.isNull():
            p.setPen(QColor("#a9aebc"))
            p.drawText(target, Qt.AlignCenter, "选择图片或 GIF 进行预览")
        else:
            p.drawImage(target, self.image)
        p.end()


def _label(text, kind="info"):
    label = QLabel(text, objectName=kind)
    label.setTextFormat(Qt.PlainText)
    return label


def _button(text, kind="minor"):
    button = QPushButton(text, objectName=kind)
    button.setCursor(Qt.PointingHandCursor)
    return button


class ScreenPage(QWidget):
    frameChanged = Signal(QImage)
    controlsChanged = Signal()

    @property
    def upload_ready(self) -> bool:
        return (
            self.sources.checkedId() == 1
            and self.media is not None
            and self.media.upload_frames <= MAX_FRAMES
            and not self.busy
        )

    def __init__(self, prefs: QSettings | None = None):
        super().__init__()
        self.prefs = prefs
        self.usb = self.receiver = self.bluetooth = False
        self.battery = None
        self._source: Media | None = None
        self.media = None
        self.playing = False
        self.busy = False
        self.frame = QImage()
        self.floating = None
        self.draft_colors = None
        self._imported = None

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(14)
        panel = QFrame(objectName="panel")
        row.addWidget(panel, 1)
        view = QVBoxLayout(panel)
        view.setContentsMargins(18, 18, 18, 18)
        header = QHBoxLayout()
        self.heading = _label("电脑时钟", "sub")
        header.addWidget(self.heading)
        header.addStretch()
        header.addWidget(_label("240 × 135 px"))
        self.float_button = _button("打开悬浮钟", "choice")
        self.float_button.setStyleSheet("padding:5px 10px")
        self.float_button.setToolTip("在 Windows 桌面上置顶显示走时的表盘")
        self.float_button.clicked.connect(self._toggle_floating)
        header.addWidget(self.float_button)
        view.addLayout(header)
        self.display = _Display()
        view.addWidget(self.display, 1)
        self.timeline = QWidget()
        playback = QHBoxLayout(self.timeline)
        playback.setContentsMargins(0, 0, 0, 0)
        self.play = _button("暂停")
        self.play.clicked.connect(self.toggle)
        playback.addWidget(self.play)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setAccessibleName("当前帧")
        self.seek.sliderPressed.connect(self._pause)
        self.seek.valueChanged.connect(self._render_media)
        playback.addWidget(self.seek, 1)
        self.count = _label("")
        self.count.setMinimumWidth(75)
        self.count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        playback.addWidget(self.count)
        view.addWidget(self.timeline)
        self.battery_history = _label("", "info")
        self.battery_history.setWordWrap(True)
        self.battery_history.setVisible(False)
        view.addWidget(self.battery_history)
        self.note = _label("", "small")
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(36)
        view.addWidget(self.note)
        self.message = _label("")
        self.message.setWordWrap(True)
        self.message.setMinimumHeight(36)
        self.message.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        view.addWidget(self.message)
        self.device_bar = QWidget()
        device_row = QHBoxLayout(self.device_bar)
        device_row.setContentsMargins(0, 4, 0, 0)
        device_note = _label("键盘内置时钟", "sub")
        device_row.addWidget(device_note)
        self.device_status = _label("", "info")
        self.device_status.setWordWrap(True)
        device_row.addWidget(self.device_status, 1)
        self.time_controls = QHBoxLayout()
        device_row.addLayout(self.time_controls)
        view.addWidget(self.device_bar)
        self.automation = QWidget()
        row_options = QHBoxLayout(self.automation)
        row_options.setContentsMargins(0, 4, 0, 0)
        row_options.setSpacing(20)
        self.auto_clock = QCheckBox("USB 自动校时")
        self.auto_clock.setToolTip(
            "连接、电脑唤醒及每小时空闲时同步内置时钟。不会上传图片或开启声音采集。"
        )
        self.login_start = QCheckBox("登录后静默启动")
        self.login_start.setToolTip(
            "登录 Windows 后在系统托盘运行。需同时勾选 USB 自动校时才能自动同步。"
        )
        row_options.addWidget(self.auto_clock)
        row_options.addWidget(self.login_start)
        row_options.addStretch()
        view.addWidget(self.automation)

        sidebar = QFrame(objectName="panel")
        sidebar.setFixedWidth(264)
        row.addWidget(sidebar)
        options = QVBoxLayout(sidebar)
        options.setContentsMargins(16, 18, 16, 18)
        options.setSpacing(7)
        options.addWidget(_label("小屏工具", "sub"))
        self.sources = QButtonGroup(self)
        sources = QHBoxLayout()
        options.addLayout(sources)
        for idx, title in enumerate(("电脑时钟", "图片 / GIF")):
            button = _button(title, "choice")
            button.setCheckable(True)
            button.setStyleSheet("padding: 8px 4px;")
            self.sources.addButton(button, idx)
            sources.addWidget(button, 1)
        self.sources.idClicked.connect(self._choose)

        self.clock_options = QWidget()
        clock_options = QVBoxLayout(self.clock_options)
        clock_options.setContentsMargins(0, 4, 0, 4)
        clock_options.setSpacing(5)
        clock_options.addWidget(_label("数字字体", "sub"))
        self.styles = QButtonGroup(self)
        fonts = QHBoxLayout()
        clock_options.addLayout(fonts)
        for idx, title in enumerate(("宋体", "现代", "数码")):
            button = _button(title, "choice")
            button.setCheckable(True)
            button.setStyleSheet("padding: 8px 4px;")
            self.styles.addButton(button, idx)
            fonts.addWidget(button, 1)
        saved = prefs.value("screen/clockStyle") if prefs is not None else None
        self.styles.button(
            CLOCK_STYLES.index(saved) if saved in CLOCK_STYLES else 0
        ).setChecked(True)
        self.styles.idClicked.connect(self._choose_style)
        self.font_list = QComboBox()
        self.font_list.setAccessibleName("本机字体")
        self.font_list.setStyleSheet("""
          QComboBox {background:#25262b;border:1px solid #42444e;border-radius:6px;padding:5px 7px;}
          QComboBox QAbstractItemView {background:#25262d;selection-background-color:#393327;}""")
        self.font_list.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.font_list.addItem("更多本机字体…")
        self.font_list.addItems(
            [
                f
                for f in QFontDatabase.families(QFontDatabase.WritingSystem.Latin)
                if not f.startswith("@")
            ]
        )
        if isinstance(saved, str) and saved.startswith("font:"):
            idx = self.font_list.findText(saved[5:])
            if idx > 0:
                self.font_list.setCurrentIndex(idx)
                self._uncheck(self.styles)
        self.font_list.activated.connect(self._custom_font)
        clock_options.addWidget(self.font_list)
        clock_options.addSpacing(3)
        clock_options.addWidget(_label("表盘配色", "sub"))
        self.themes = QButtonGroup(self)
        palette = QHBoxLayout()
        clock_options.addLayout(palette)
        selected = prefs.value("screen/clockTheme") if prefs is not None else None
        for idx, (key, (label, *_)) in enumerate(CLOCK_THEMES.items()):
            button = _button(label, "choice")
            button.setCheckable(True)
            button.setStyleSheet("padding: 6px 2px;")
            self.themes.addButton(button, idx)
            button.setChecked(key == selected)
            palette.addWidget(button, 1)
        if self.themes.checkedId() < 0:
            self.themes.button(0).setChecked(True)
        self.themes.idClicked.connect(self._choose_theme)
        self.custom_colors = None
        stored = prefs.value("screen/colors") if prefs is not None else None
        if isinstance(stored, str):
            values = stored.split(",")
            if len(values) == 3 and all(
                re.fullmatch("#[a-fA-F0-9]{6}", c) for c in values
            ):
                self.custom_colors = tuple(values)
                if selected == "custom":
                    self._uncheck(self.themes)
        self.custom_button = _button("自定义颜色…", "choice")
        self.custom_button.setCheckable(True)
        self.custom_button.setStyleSheet("padding:6px")
        self.custom_button.setChecked(self.themes.checkedId() < 0)
        self.custom_button.clicked.connect(self._edit_colors)
        clock_options.addWidget(self.custom_button)
        self.clock_info = _label(
            "字体和配色仅用于电脑时钟。传到键盘图片页后，画面不会走时。", "info"
        )
        self.clock_info.setWordWrap(True)
        clock_options.addWidget(self.clock_info)
        options.addWidget(self.clock_options)
        self.make_art = _button("制作字牌或快照…", "choice")
        self.make_art.clicked.connect(self._artwork)
        options.addWidget(self.make_art)
        self.import_button = _button("导入图片或动图…")
        self.import_button.clicked.connect(self._import_dialog)
        options.addWidget(self.import_button)
        self.example_button = _button("银白 FIRE 动图", "choice")
        self.example_button.setToolTip("预览内置动图，上传需要单独确认")
        self.example_button.clicked.connect(
            lambda: self._run(load_media, SILVER_ANIMATION)
        )
        options.addWidget(self.example_button)
        self.restore_import = _button("返回上次导入的素材")
        self.restore_import.setStyleSheet("padding:5px")
        self.restore_import.clicked.connect(self._restore_import)
        options.addWidget(self.restore_import)
        self.caption = _label("", "small")
        self.caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        options.addWidget(self.caption)
        self.scaling = QButtonGroup(self)
        fit = QHBoxLayout()
        for idx, (title, tip) in enumerate(
            (("适应", "保留完整画面，空白区域补黑"), ("填满", "居中裁剪到屏幕比例"))
        ):
            button = _button(title, "choice")
            button.setCheckable(True)
            button.setStyleSheet("padding: 8px 4px;")
            button.setToolTip(tip)
            fit.addWidget(button)
            self.scaling.addButton(button, idx)
        self.scaling.button(0).setChecked(True)
        self.scaling.idClicked.connect(self._change_scaling)
        options.addLayout(fit)
        self.clip_options = self._clip_controls()
        options.addWidget(self.clip_options)
        options.addStretch()
        self.controls = QVBoxLayout()
        options.addLayout(self.controls)
        self.save_button = _button("导出 PNG", "main")
        self.save_button.clicked.connect(self._save_dialog)
        options.addWidget(self.save_button)
        self.tip = _label("", "small")
        self.tip.setAlignment(Qt.AlignCenter)
        options.addWidget(self.tip)

        self.clock = QTimer(self, interval=1000)
        self.clock.timeout.connect(self._tick)
        self.player = QTimer(self, singleShot=True)
        self.player.timeout.connect(self._next)
        self._choose(0)

    def _clip_controls(self):
        widget = QWidget()
        widget.setStyleSheet("""
            QComboBox, QSpinBox {background:#25262b; border:1px solid #42444e;
                border-radius:6px; padding:4px; font-size:13px;}
            QComboBox:focus, QSpinBox:focus {border-color:#ffda63;}
            QComboBox QAbstractItemView {background:#25262d; selection-background-color:#393327;}
        """)
        column = QVBoxLayout(widget)
        column.setContentsMargins(0, 4, 0, 0)
        column.setSpacing(7)
        bounds = QHBoxLayout()
        column.addLayout(bounds)
        self.first_frame, self.last_frame = QSpinBox(), QSpinBox()
        for label, box in (("起帧", self.first_frame), ("末帧", self.last_frame)):
            box.setAccessibleName(label)
            box.setToolTip("按原片帧号选择，包含起帧和末帧")
            box.setRange(1, MAX_FRAMES)
            box.setButtonSymbols(QSpinBox.PlusMinus)
            box.setKeyboardTracking(False)
            box.valueChanged.connect(self._edit_clip)
            bounds.addWidget(_label(label))
            bounds.addWidget(box, 1)
        timing = QHBoxLayout()
        column.addLayout(timing)
        timing.addWidget(_label("速度"))
        self.speed = QComboBox()
        self.speed.setAccessibleName("播放速度")
        for speed in SPEEDS:
            self.speed.addItem(f"{speed / 100:g} ×", speed)
        self.speed.setCurrentIndex(SPEEDS.index(100))
        self.speed.currentIndexChanged.connect(self._edit_clip)
        timing.addWidget(self.speed, 1)
        self.reset_clip = _button("重置")
        self.reset_clip.setToolTip("恢复完整动画和原速")
        self.reset_clip.setStyleSheet("padding: 5px 12px;")
        self.reset_clip.clicked.connect(self._reset_clip)
        timing.addWidget(self.reset_clip)
        return widget

    def showEvent(self, event):
        super().showEvent(event)
        if self.sources.checkedId() == 0:
            self._tick()

    def set_connection(
        self,
        usb: bool,
        receiver: bool,
        bluetooth: bool = False,
        bt_battery=None,
        *,
        usb_battery=None,
    ):
        self.usb, self.receiver = usb, receiver and not usb
        self.bluetooth = bluetooth and not usb and not receiver
        if self.usb:
            self.battery = usb_battery
        elif not self.receiver:
            self.battery = bt_battery if self.bluetooth else None
        self._show_battery_history()
        if self.sources.checkedId() == 0:
            self._tick()
            if not self.busy:
                self._connection_text()

    def set_battery_history(self, records):
        """Keep wireless history out of the live, floating and exported clock."""
        text = ""
        if records:
            stamp, source, level = records[-1]
            date = QDateTime.fromSecsSinceEpoch(stamp).toString("yyyy-MM-dd HH:mm")
            text = f"上次电量记录    {source}  {level}%    ·    {date}"
        self.battery_history.setText(text)
        self._show_battery_history()

    def _show_battery_history(self):
        self.battery_history.setVisible(
            self.sources.checkedId() == 0
            and self.usb
            and self.battery is None
            and bool(self.battery_history.text())
        )

    def _show(self, frame):
        self.frame = frame.scaled(*SIZE, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self.display.image = frame
        self.display.update()
        self.frameChanged.emit(self.frame)

    @staticmethod
    def _uncheck(group):
        if group.checkedButton() is not None:
            group.setExclusive(False)
            group.checkedButton().setChecked(False)
            group.setExclusive(True)

    def _style(self):
        if self.font_list.currentIndex() > 0:
            return "font:" + self.font_list.currentText()
        return CLOCK_STYLES[max(0, self.styles.checkedId())]

    def _custom_font(self, index):
        if index <= 0:
            self.styles.button(0).click()
            return
        self._uncheck(self.styles)
        if self.prefs is not None:
            self.prefs.setValue("screen/clockStyle", self._style())
        self._tick()

    def _colors(self):
        if self.draft_colors:
            return self.draft_colors
        if self.themes.checkedId() < 0 and self.custom_colors:
            return self.custom_colors
        return tuple(CLOCK_THEMES.values())[max(0, self.themes.checkedId())][1:]

    def _preview_colors(self, colors):
        self.draft_colors = tuple(colors)
        self._tick()

    def _edit_colors(self):
        dialog = ClockColorsDialog(self.custom_colors or self._colors(), self)
        self._preview_colors(dialog.colors)
        dialog.changed.connect(self._preview_colors)
        try:
            if dialog.exec():
                self.custom_colors = tuple(dialog.colors)
                self._uncheck(self.themes)
                if self.prefs is not None:
                    self.prefs.setValue("screen/colors", ",".join(self.custom_colors))
                    self.prefs.setValue("screen/clockTheme", "custom")
        finally:
            self.draft_colors = None
            self.custom_button.setChecked(self.themes.checkedId() < 0)
            self._tick()
            dialog.deleteLater()

    def _artwork(self):
        if self.busy or self.sources.checkedId() != 0:
            return
        dialog = ArtworkDialog(
            lambda: self.frame.copy(), self._style(), self._colors(), self
        )
        try:
            if not dialog.exec():
                return
            kind = "snapshot" if dialog.frozen else "nameplate"
            name = "静态表盘快照" if dialog.frozen else "个性字牌"
            image = dialog.image.copy()
            if self._source and not self._source.artwork:
                self._imported = (
                    self._source,
                    self.first_frame.value(),
                    self.last_frame.value(),
                    self.speed.currentIndex(),
                    self.scaling.checkedId(),
                )
            self._finish(Media(name, [(image, image)], [100], kind), "")
        finally:
            dialog.deleteLater()

    def _restore_import(self):
        if self.busy or not self._imported:
            return
        source, first, last, speed, fit = self._imported
        self._finish(source, "")
        self.first_frame.setValue(first)
        self.last_frame.setValue(last)
        self.speed.setCurrentIndex(speed)
        self.scaling.button(fit).click()

    def _toggle_floating(self):
        if self.floating and self.floating.isVisible():
            self.floating.close()
            return
        if self.floating is None:
            self.floating = DesktopClock(self._clock_image)
            self.floating.setWindowIcon(self.window().windowIcon())
            self.floating.closed.connect(
                lambda: self.float_button.setText("打开悬浮钟")
            )
        self.floating.show()
        self.float_button.setText("关闭悬浮钟")

    def close_floating(self):
        if self.floating is not None:
            self.floating.close()

    def closeEvent(self, event):
        self.close_floating()
        super().closeEvent(event)

    def _choose_style(self, index):
        self.font_list.setCurrentIndex(0)
        if self.prefs is not None:
            self.prefs.setValue("screen/clockStyle", CLOCK_STYLES[index])
        if self.sources.checkedId() == 0:
            self._tick()

    def _choose_theme(self, index):
        self.custom_button.setChecked(False)
        if self.prefs is not None:
            self.prefs.setValue("screen/clockTheme", tuple(CLOCK_THEMES)[index])
        if self.sources.checkedId() == 0:
            self._tick()

    def _clock_image(self, scale):
        return clock_frame(
            datetime.now(),
            self.usb,
            self.receiver,
            *_locks(),
            scale=scale,
            battery=self.battery,
            bluetooth=self.bluetooth,
            style=self._style(),
            colors=self._colors(),
        )

    def _tick(self):
        if self.sources.checkedId() == 0:
            self._show(self._clock_image(3 if self.isVisible() else 1))
        if (
            self.floating
            and self.floating.isVisible()
            and self.sender() is not self.clock
        ):
            self.floating.refresh()

    def _connection_text(self):
        if self.usb:
            self._connection_label = (
                "USB 已连接 · 电量请看键盘小屏"
                if self.battery is None
                else "USB 电量参考值 · 请核对键盘小屏"
            )
        elif self.receiver:
            self._connection_label = "2.4G 无线已连接"
        elif self.bluetooth:
            self._connection_label = "蓝牙已连接 · 仅预览"
        else:
            self._connection_label = "尚未确认键盘连接"
        self.device_status.setText(self._connection_label)
        self.message.setText(self._connection_label)

    def _choose(self, source):
        self._pause()
        self.clock.stop()
        self.sources.button(source).setChecked(True)
        self.message.clear()
        loaded = bool(source and self._source)
        artwork = bool(loaded and self._source.artwork)
        self.heading.setText("图片预览" if source else "电脑时钟 · 实时预览")
        self._show_battery_history()
        self.caption.setVisible(loaded)
        self.clock_options.setVisible(not source)
        self.float_button.setVisible(not source)
        self.device_bar.setVisible(not source)
        self.automation.setVisible(not source)
        self.make_art.setVisible(not source)
        self.import_button.setVisible(bool(source))
        self.example_button.setVisible(bool(source))
        self.restore_import.setVisible(bool(artwork and self._imported))
        self.save_button.setEnabled(not source or loaded)
        self.save_button.setObjectName("main" if source else "minor")
        self.save_button.style().unpolish(self.save_button)
        self.save_button.style().polish(self.save_button)
        self.tip.setText(
            "上传将覆盖键盘上唯一的图片槽。"
            if source
            else "快照覆盖原图，PNG 只保存到电脑。"
        )
        for button in self.scaling.buttons():
            button.setVisible(loaded and not artwork)
        self.clip_options.setVisible(bool(loaded and len(self._source.frames) > 1))
        self.message.setVisible(bool(source))
        if loaded:
            self._preview_clip(autoplay=True)
        elif source:
            self.timeline.hide()
            self.frame = QImage()
            self.frameChanged.emit(self.frame)
            self.display.image = QImage()
            self.display.update()
            self.save_button.setText("导出 PNG")
            self.note.setText("支持 PNG、JPEG、BMP、WebP 和 GIF，最多 141 帧。")
            self.message.setText(
                "从右侧导入图片或选择银白 FIRE 动图，也可以在电脑时钟页制作字牌。"
            )
        else:
            self.timeline.hide()
            self.save_button.setText("导出 PNG")
            self.note.setText(
                "USB 校时只更新日期和时间，键盘内置时钟仍使用原有字体和配色。"
            )
            self._connection_text()
            self.clock.start()
            self._tick()
        self.controlsChanged.emit()

    def _set_clip_defaults(self):
        total = len(self._source.frames)
        for box, value in ((self.first_frame, 1), (self.last_frame, total)):
            with QSignalBlocker(box):
                box.setRange(1, total)
                box.setValue(value)
        with QSignalBlocker(self.speed):
            self.speed.setCurrentIndex(SPEEDS.index(100))

    def _reset_clip(self):
        self._set_clip_defaults()
        self._edit_clip()

    def _edit_clip(self):
        if self.first_frame.value() > self.last_frame.value():
            other = (
                self.last_frame
                if self.sender() is self.first_frame
                else self.first_frame
            )
            with QSignalBlocker(other):
                other.setValue(self.sender().value())
        self._preview_clip(autoplay=self.playing)
        self.controlsChanged.emit()

    def _preview_clip(self, *, autoplay):
        first, last = self.first_frame.value(), self.last_frame.value()
        self.media = self._source.clip(first, last, self.speed.currentData())
        self._pause()
        animated = first != last
        self.timeline.setVisible(animated)
        self.speed.setEnabled(animated)
        self.save_button.setText("导出 GIF" if animated else "导出 PNG")
        if self.media.artwork == "snapshot":
            self.note.setText(
                "这是静态快照。时间、电量和图标不会变化。上传仅替换图片页，内置时钟不变。"
            )
        elif self.media.artwork == "nameplate":
            self.note.setText(
                "个性字牌将显示在键盘的图片页。内置时钟继续走时，外观不变。"
            )
        else:
            self.note.setText("适应保留完整画面，填满会裁剪边缘。")
        if len(self._source.frames) > 1:
            self.note.setText(
                f"原片 {len(self._source.frames)} 帧，选取第 {first}–{last} 帧。预览、导出和上传均使用所选片段。"
            )
        count = self.media.upload_frames
        if count > MAX_FRAMES:
            self.note.setText(
                f"长帧拆分后共 {count} 帧，超过小屏上限 141 帧。请缩短片段或加快速度。"
            )
        if animated:
            self.message.setText(
                f"{len(self.media.frames)} 帧    ·    {sum(self.media.durations) / 1000:.2f} 秒    ·    上传占用 {count} / {MAX_FRAMES} 帧"
            )
        else:
            self.message.setText(
                "静态图片    ·    240 × 135 px"
                + ("    ·    RGB565 色彩预览" if self.media.artwork else "")
            )
        with QSignalBlocker(self.seek):
            self.seek.setRange(0, last - first)
            self.seek.setValue(0)
        self.playing = animated and autoplay
        self._render_media()

    def _change_scaling(self):
        self._render_media()
        self.controlsChanged.emit()

    def _render_media(self):
        if self.sources.checkedId() != 1 or not self.media:
            return
        idx = self.seek.value()
        self._show(self.media.frames[idx][self.scaling.checkedId()])
        if self.media.artwork:
            # Match the LCD's 5/6/5 color depth while retaining full RGB for PNG.
            self.display.image = self.frame.convertToFormat(
                QImage.Format_RGB16, Qt.ThresholdDither
            )
        self.count.setText(f"{idx + 1} / {len(self.media.frames)}")
        self.play.setText("暂停" if self.playing else "播放")
        if self.playing:
            self.player.start(self.media.durations[idx])

    def _next(self):
        self.seek.setValue((self.seek.value() + 1) % len(self.media.frames))

    def _pause(self):
        self.player.stop()
        self.playing = False
        self.play.setText("播放")

    def toggle(self):
        if self.playing:
            self._pause()
        else:
            self.playing = True
            self._render_media()

    def _import_dialog(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "导入图片或 GIF", "", "图片 (*.png *.jpg *.jpeg *.bmp *.webp *.gif)"
        )
        if path:
            self._run(load_media, Path(path))

    def _save_dialog(self):
        is_image = self.sources.checkedId() == 1
        if is_image and not self.media:
            return
        animated = is_image and len(self.media.frames) > 1
        ext = ".gif" if animated else ".png"
        title = "GIF 动图" if animated else "PNG 图片"
        target, _ = QFileDialog.getSaveFileName(
            self, "导出屏幕画面", "FIRE-100" + ext, f"{title} (*{ext})"
        )
        if not target:
            return
        if not target.lower().endswith(ext):
            target += ext
        if is_image:
            frames = [pair[self.scaling.checkedId()] for pair in self.media.frames]
            durations = self.media.durations
        else:
            frames, durations = [self.frame], [100]
        self._run(export_media, Path(target), frames, durations)

    def _run(self, action, *args):
        self.busy = True
        self.message.show()
        self.make_art.setEnabled(False)
        self.restore_import.setEnabled(False)
        self.controlsChanged.emit()
        self.import_button.setEnabled(False)
        self.example_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.clip_options.setEnabled(False)
        for button in self.sources.buttons() + self.scaling.buttons():
            button.setEnabled(False)
        self.message.setText("正在处理图片…" if action is load_media else "正在导出…")
        task = _Task(action, *args)
        task.signal.done.connect(self._finish, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(task)

    def _finish(self, media, error):
        self.busy = False
        self.make_art.setEnabled(True)
        self.restore_import.setEnabled(True)
        self.controlsChanged.emit()
        self.clip_options.setEnabled(True)
        for button in self.sources.buttons() + self.scaling.buttons():
            button.setEnabled(True)
        self.import_button.setEnabled(True)
        self.example_button.setEnabled(True)
        self.save_button.setEnabled(
            self.sources.checkedId() == 0 or self.media is not None
        )
        if error:
            self.message.setText(error)
        elif media:
            if not media.artwork:
                self._imported = None
            self._source = media
            self._set_clip_defaults()
            self.caption.setText(
                self.caption.fontMetrics().elidedText(media.name, Qt.ElideMiddle, 216)
            )
            self.caption.setToolTip(media.name)
            self._choose(1)
        else:
            self.message.setText("已导出 240 × 135 屏幕画面。")
        if self.sources.checkedId() == 0:
            self.message.setVisible(bool(error))
            self.tip.setText(
                "导出失败，请查看提示。" if error else "已导出 PNG 到电脑。"
            )
