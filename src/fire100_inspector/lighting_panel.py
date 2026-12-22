"""Direct-selection controls; only explicit user gestures emit edited."""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QIcon,
    QLinearGradient,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStyle,
    QStyleOptionButton,
    QVBoxLayout,
    QWidget,
)

from .color_picker import ColorFields, PickerSurface
from .lighting_icons import mode_icon
from .lighting_options import (
    COLORS,
    MODES,
    normalize_lighting,
    supports_brightness,
    supports_color,
    supports_speed,
)
from .palette import is_key_palette


class Swatch(QPushButton):
    def __init__(self, name, value):
        super().__init__()
        self.value = value
        self.setToolTip(name)
        self.setAccessibleName(name)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setFixedSize(26, 26)
        self.setCheckable(True)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(self.width() / 26, self.height() / 26)
        p.setPen(Qt.NoPen)
        if not self.isEnabled():
            p.setOpacity(0.42)
        if self.value is None:
            g = QConicalGradient(13, 13, 100)
            for i in range(7):
                g.setColorAt(i / 6, QColor.fromHsv(i * 60 % 360, 195, 255))
            p.setBrush(g)
        else:
            p.setBrush(QColor.fromRgb(self.value))
        p.drawEllipse(QRectF(4, 4, 18, 18))
        if self.isChecked() or self.underMouse() or self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#ffda63" if self.isChecked() else "#868996"), 1.7))
            p.drawEllipse(QRectF(1.5, 1.5, 23, 23))
        p.end()


def text(value, kind="sub"):
    return QLabel(value, objectName=kind)


def option(title):
    b = QPushButton(title, objectName="option")
    b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    b.setMinimumWidth(0)
    b.setFixedHeight(32)
    b.setCursor(Qt.PointingHandCursor)
    b.setFocusPolicy(Qt.TabFocus)
    b.setCheckable(True)
    return b


_BASE_STYLE = """
QPushButton#step {padding:0; border:1px solid transparent; border-radius:5px;
    font-size:12px; background:transparent; color:#a6aab6;}
QPushButton#step:hover {background:#2d2e34; color:white;}
QPushButton#step:checked {color:#ffda63; background:#383328; font-weight:bold;}
QPushButton#step:disabled {background:transparent; color:#717581;}
QPushButton#step:focus {border:1px solid #ffda63;}
QPushButton#palette {padding:0; background:#2a2b33; border:1px solid #464854;
    border-radius:7px; color:#f0f1f6; font-weight:bold;}
QPushButton#palette:hover {background:#363841; border-color:#9093a0;}
QPushButton#palette:checked {background:#393327; border-color:#e3bd51; color:#ffda63;}
QPushButton#palette:focus {border-color:#ffda63;}
QLabel#meter {font-weight:bold; font-size:14px; color:#ffda63;}
QLabel#meter:disabled {font-weight:normal; font-size:12px; color:#9296a3;}
"""


class _Mode(QPushButton):
    """Keep the marks aligned in each column even for short mode names."""

    def __init__(self, mode):
        super().__init__(MODES[mode], objectName="option")
        self.setIcon(mode_icon(mode))
        self.setToolTip(self.text())
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.setMinimumHeight(25)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCheckable(True)

    def paintEvent(self, event):
        p = QPainter(self)
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        opt.text, opt.icon = "", QIcon()
        self.style().drawControl(QStyle.CE_PushButton, opt, p, self)
        w, h = self.width(), self.height()
        font = self.font()
        size = 12 if w < 90 else (15 if w >= 155 and h >= 43 else 13)
        font.setPixelSize(size)
        font.setBold(self.isChecked())
        p.setFont(font)
        gap = 3 if w < 90 else 7 if w < 155 else 11
        side = min(23, max(12, w - size * 4 - gap - 5), round(size * 1.4))
        left = max(2, (w - 4 * size - gap - side) // 2)
        state = QIcon.On if self.isChecked() else QIcon.Off
        if not self.isEnabled():
            p.setOpacity(0.47)
        self.icon().paint(
            p, left, (h - side) // 2, side, side, Qt.AlignCenter, QIcon.Normal, state
        )
        p.setPen(QColor("#ffda63" if self.isChecked() else "#e0e2e9"))
        start = left + side + gap
        p.drawText(
            QRectF(start, 0, w - start, h), Qt.AlignLeft | Qt.AlignVCenter, self.text()
        )


class _PaletteButton(QPushButton):
    """The palette is edited by Studio. The button never changes it on its own."""

    def __init__(self):
        super().__init__("多色配色", objectName="palette")
        self.setAccessibleName(self.text())
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMinimumWidth(87)
        self.setFixedHeight(31)
        self.colors = ()
        self.setCheckable(True)

    def nextCheckState(self):
        pass

    def paintEvent(self, event):
        p = QPainter(self)
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        opt.text = ""
        self.style().drawControl(QStyle.CE_PushButton, opt, p, self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.45)
        w, h = self.width(), self.height()
        font = self.font()
        font.setPixelSize(12 if w < 105 else 14)
        p.setFont(font)
        title = self.text()
        gap = 5
        strip = min(
            45, max(19, w - p.fontMetrics().horizontalAdvance(title) - 2 * gap - 12)
        )
        x = (w - strip - gap - p.fontMetrics().horizontalAdvance(title)) / 2
        y = h / 2 - 5
        gradient = QLinearGradient(x, 0, x + strip, 0)
        colors = self.colors or (0xFA6FA0, 0xFFDC63, 0x69EDBD, 0x6096FF, 0xCB73FF)
        for i, color in enumerate(colors):
            gradient.setColorAt(i / max(1, len(colors) - 1), QColor.fromRgb(color))
        p.setBrush(gradient)
        p.setPen(QPen(QColor(255, 255, 255, 56), 1))
        p.drawRoundedRect(QRectF(x, y, strip, 10), 5, 5)
        p.setPen(QColor("#ffda63" if self.colors else "#eceef4"))
        start = x + strip + gap
        p.drawText(
            QRectF(start, 0, w - start, h), Qt.AlignLeft | Qt.AlignVCenter, title
        )


class _Rail(QSlider):
    """Absolute five-stop slider. Click the track, drag, or use the arrow keys."""

    chosen = Signal(int)

    def __init__(self, title):
        super().__init__(Qt.Horizontal)
        self.setRange(1, 5)
        self.setAccessibleName(title)
        self.setToolTip(f"{title}共 5 档，拖动预览，松开选定")
        self.setFocusPolicy(Qt.TabFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(24)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        top = self.height() / 2
        step = self.width() / 5
        cx = step * (self.value() - 0.5)
        active = QColor("#ffda63")
        p.setPen(QPen(QColor("#444751"), 4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(step / 2, top), QPointF(step * 4.5, top))
        if self.isEnabled():
            p.setPen(QPen(active, 4, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(step / 2, top), QPointF(cx, top))
        for i in range(1, 6):
            x = step * (i - 0.5)
            p.setPen(Qt.NoPen)
            p.setBrush(
                active if i <= self.value() and self.isEnabled() else QColor("#717684")
            )
            p.drawEllipse(QPointF(x, top), 3, 3)
        if self.isEnabled():
            p.setBrush(QColor("#1b1c22"))
            p.setPen(QPen(active, 3))
            size = 7.5 if self.isSliderDown() or self.underMouse() else 6
            p.drawEllipse(QPointF(cx, top), size, size)
            if self.hasFocus():
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor("#fdf1cb"), 1))
                p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)

    def _position(self, event):
        self.setSliderPosition(
            max(1, min(5, 1 + int(event.position().x() * 5 / self.width())))
        )

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setSliderDown(True)
            self._position(event)
            self.update()

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self._position(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.isSliderDown():
            self._position(event)
            self.setSliderDown(False)
            self.update()

    def wheelEvent(self, event):
        event.ignore()

    def keyPressEvent(self, event):
        value = self.value()
        target = {
            Qt.Key_Left: value - 1,
            Qt.Key_Down: value - 1,
            Qt.Key_PageDown: value - 1,
            Qt.Key_Right: value + 1,
            Qt.Key_Up: value + 1,
            Qt.Key_PageUp: value + 1,
            Qt.Key_Home: 1,
            Qt.Key_End: 5,
        }.get(event.key())
        if target is not None:
            self.chosen.emit(min(5, max(1, target)))
        else:
            event.ignore()


class LightingPanel(QFrame):
    edited = Signal()
    colorEditing = Signal()
    colorFinished = Signal()
    previewed = Signal()
    invalid = Signal(str)
    paletteRequested = Signal()

    def __init__(self):
        super().__init__(objectName="panel")
        self.color = None
        self.rgb = 0xFFA732
        self.palette_colors = ()
        self._large = None
        self.setStyleSheet(_BASE_STYLE)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 10, 10, 10)
        row.setSpacing(7)
        left = QVBoxLayout()
        left.setSpacing(8)
        row.addLayout(left, 44)
        left.addWidget(text("灯光模式"))
        self.mode_grid = QGridLayout()
        self.mode_grid.setSpacing(4)
        left.addLayout(self.mode_grid, 1)
        self.modes = QButtonGroup(self)
        for i, mode in enumerate(MODES):
            b = _Mode(mode)
            self.modes.addButton(b, mode)
            self.mode_grid.addWidget(b, i // 4, i % 4)
        self.modes.idClicked.connect(lambda: self._option_selected(mode_selected=True))
        self._divider(row)
        sliders = QVBoxLayout()
        sliders.setSpacing(3)
        row.addLayout(sliders, 21)
        self.level, self.percent, self.level_slider = self._steps(sliders, "亮度")
        sliders.addStretch(1)
        self.speed, self.rate, self.speed_slider = self._steps(sliders, "速度")
        sliders.addStretch(1)
        self.feedback = text("", "small")
        self.feedback.setWordWrap(True)
        self.feedback.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.feedback.setFixedHeight(37)
        self.feedback.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        sliders.addWidget(self.feedback)
        self._divider(row)
        right = QVBoxLayout()
        right.setSpacing(6)
        row.addLayout(right, 35)
        title = QHBoxLayout()
        title.addWidget(text("灯光颜色"), 1)
        self.chip = QLabel()
        self.chip.setFixedSize(16, 16)
        title.addWidget(self.chip)
        self.color_label = text("", "info")
        title.addWidget(self.color_label)
        right.addLayout(title)
        picker = QHBoxLayout()
        picker.setSpacing(7)
        self.custom = PickerSurface()
        self.hue = PickerSurface(True)
        for control in (self.custom, self.hue):
            picker.addWidget(control)
            control.released.connect(self.colorFinished)
        self.custom.moved.connect(self._sv)
        self.hue.moved.connect(self._hue)
        self.presets = QWidget()
        presets = QGridLayout(self.presets)
        presets.setContentsMargins(0, 0, 0, 0)
        for col in range(3):
            presets.setColumnStretch(col, 1)
        presets.setHorizontalSpacing(2)
        presets.setVerticalSpacing(1)
        self.swatches = []
        for i, (name, value) in enumerate(COLORS.items()):
            b = Swatch(name, value)
            b.clicked.connect(lambda checked, v=value: self.change_color(v))
            presets.addWidget(b, i // 3, i % 3, Qt.AlignCenter)
            self.swatches.append(b)
        self.palette_button = _PaletteButton()
        self.palette_button.clicked.connect(self.paletteRequested)
        presets.addWidget(self.palette_button, 3, 0, 1, 3)
        picker.addWidget(self.presets)
        self.picker = picker
        right.addLayout(picker, 1)
        self.fields = ColorFields()
        for field in self.fields.fields:
            field.textEdited.connect(lambda: self.colorEditing.emit())
        self.fields.changed.connect(
            lambda value: self.change_color(value, from_field=True)
        )
        self.fields.invalid.connect(self.invalid)
        legends = QHBoxLayout()
        legends.setSpacing(4)
        for title in ("HEX", "R", "G", "B"):
            legend = text(title, "small")
            legend.setAlignment(Qt.AlignCenter)
            legends.addWidget(legend, 2 if title == "HEX" else 1)
        right.addLayout(legends)
        right.addWidget(self.fields)
        self.select(1, 5, None, 3)
        self.set_palette(())

    def minimumSizeHint(self):
        # The wide preset grid and larger controls shrink in resizeEvent.
        return QSize(680, 210)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        w, h = self.width(), self.height()
        large = w >= 1250 and h >= 285
        margin = 10 if w < 900 or h <= 228 else min(26, h // 16)
        gap = 7 if w < 900 else min(30, w // 78)
        self.layout().setContentsMargins(margin, margin, margin, margin)
        self.layout().setSpacing(gap)
        self.mode_grid.setSpacing(4 if w < 900 else min(12, h // 40))
        self.picker.setSpacing(min(18, max(6, w // 125)))
        if self._large != large:
            self._large = large
            self.setStyleSheet(
                _BASE_STYLE
                + (
                    """
                QLabel#sub {font-size:17px;}
                QLabel#info {font-size:14px;}
                QLabel#meter {font-size:17px;}
                QPushButton#step {font-size:15px;}
            """
                    if large
                    else ""
                )
            )
        cap = min(50, max(25, (h - 145) // 4))
        cap = min(cap, max(26, w // 34))
        for item in self.swatches:
            item.setFixedSize(cap, cap)
        self.palette_button.setFixedHeight(min(44, max(30, h // 8)))
        self.presets.setFixedWidth(max(87, 3 * cap + min(42, w // 64)))
        for button in self.level.buttons() + self.speed.buttons():
            button.setFixedHeight(min(34, max(20, h // 11)))
        for slider in (self.level_slider, self.speed_slider):
            slider.setFixedHeight(min(42, max(24, h // 10)))
        for field in self.fields.fields:
            field.setFixedHeight(min(36, max(26, h // 11)))

    def _divider(self, row):
        sep = QFrame(objectName="rule")
        sep.setFixedWidth(1)
        row.addWidget(sep)

    def _steps(self, layout, title):
        row = QHBoxLayout()
        row.addWidget(text(title), 1)
        value = text("", "meter")
        row.addWidget(value)
        layout.addLayout(row)
        rail = _Rail(title)
        layout.addWidget(rail)
        steps = QHBoxLayout()
        steps.setSpacing(0)
        group = QButtonGroup(self)
        for i in range(1, 6):
            b = QPushButton(str(i), objectName="step")
            b.setAccessibleName(f"{title}第 {i} 档")
            b.setToolTip(f"{title} {i * 20}%")
            b.setFocusPolicy(Qt.TabFocus)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            b.setCursor(Qt.PointingHandCursor)
            b.setCheckable(True)
            b.setFixedHeight(20)
            group.addButton(b, i)
            steps.addWidget(b, 1)
        group.idClicked.connect(self._option_selected)
        rail.chosen.connect(lambda n: group.button(n).click())
        rail.sliderPressed.connect(self.colorEditing)
        rail.sliderMoved.connect(lambda n: self._preview_step(group, n))
        rail.sliderReleased.connect(self._finish_step)
        layout.addLayout(steps)
        return group, value, rail

    def _preview_step(self, group, value):
        group.button(value).setChecked(True)
        if group is self.level:
            self.percent.setText(f"{value * 20}%")
        else:
            self.rate.setText(f"{value} 档")
        self.previewed.emit()

    def _finish_step(self):
        committed = self.fields.commit_pending()
        if committed is False:
            self.select(*self.last_valid)
            self.previewed.emit()
        elif committed is None:
            self.refresh()
            self.colorFinished.emit()

    def set_palette(self, colors: tuple[int, ...]):
        """An external, local preview indicator. No edit or hardware signal."""
        self.palette_colors = tuple(colors)
        by_key = is_key_palette(colors)
        self.palette_button.colors = () if by_key else self.palette_colors
        self.palette_button.setChecked(bool(colors) and not by_key)
        self.palette_button.setToolTip(
            f"正在预览 {len(colors)} 色配色，点击编辑"
            if colors and not by_key
            else "选择多种颜色搭配"
        )
        self.palette_button.update()
        self._check_swatches()
        self._color_summary()

    def change_surface(self, rgb):
        self.rgb = rgb
        hue, sat, val, _ = QColor.fromRgb(rgb).getHsv()
        if hue >= 0:
            self.custom.hue = self.hue.hue = hue
        self.custom.sat = sat / 255
        self.custom.val = val / 255

    def _sv(self, x, y):
        self.custom.sat = x
        self.custom.val = 1 - y
        self._drag()

    def _hue(self, x, y):
        self.custom.hue = self.hue.hue = round(y * 359)
        if not self.custom.sat or not self.custom.val:
            self.custom.sat = self.custom.val = 1.0
        self._drag()

    def _drag(self):
        if self.palette_colors:
            self.set_palette(())
        self.colorEditing.emit()
        p = self.custom
        self.color = self.rgb = (
            QColor.fromHsv(p.hue, round(p.sat * 255), round(p.val * 255)).rgb()
            & 0xFFFFFF
        )
        self.refresh()
        self.previewed.emit()

    def change_color(self, value, *, from_field=False):
        if self.palette_colors:
            self.set_palette(())
        self.color = value
        if value is not None:
            self.change_surface(value)
        self.refresh()
        if from_field:
            self.colorFinished.emit()
        else:
            self.edited.emit()

    def _option_selected(self, *, mode_selected=False):
        # The new mode or level is already checked. A pending field will
        # refresh and submit the combined values in a single transaction.
        committed = self.fields.commit_pending()
        if committed is False:
            self.select(*self.last_valid)
            return
        if committed:
            return
        if mode_selected and self.palette_colors:
            self.set_palette(())
        self.refresh()
        self.edited.emit()

    def select(self, mode, level, color, speed):
        for group, key in (
            (self.modes, mode),
            (self.level, level),
            (self.speed, speed),
        ):
            group.button(key).setChecked(True)
        self.color = color
        if color is not None:
            self.change_surface(color)
        self.refresh()

    def raw(self):
        return (
            self.modes.checkedId(),
            self.level.checkedId(),
            self.color,
            self.speed.checkedId(),
        )

    def settings(self):
        return normalize_lighting(*self.raw())

    def refresh(self):
        self.last_valid = self.raw()
        mode, level, color, speed = self.last_valid
        for group, slider, label, on in (
            (self.level, self.level_slider, self.percent, supports_brightness(mode)),
            (self.speed, self.speed_slider, self.rate, supports_speed(mode)),
        ):
            slider.setEnabled(on)
            label.setEnabled(on)
            slider.setValue(group.checkedId())
            for b in group.buttons():
                b.setEnabled(on)
        self.percent.setText(
            f"{20 * level}%" if supports_brightness(mode) else "已关闭"
        )
        self.rate.setText(f"{speed} 档" if supports_speed(mode) else "无需调速")
        enabled = supports_color(mode)
        self._check_swatches()
        for child in (self.custom, self.hue, self.fields):
            child.setEnabled(enabled)
            child.update()
        self.fields.show_color(self.rgb, not enabled or color is None)
        self._color_summary()

    def _check_swatches(self):
        mode = self.modes.checkedId()
        enabled = supports_color(mode)
        for b in self.swatches:
            b.setEnabled(enabled)
            b.setChecked(
                not self.palette_colors
                and mode != 0
                and b.value == (self.color if enabled else None)
            )

    def _color_summary(self):
        mode, _, color, _ = self.raw()
        enabled = supports_color(mode)
        colors = self.palette_colors
        if colors:
            by_key = is_key_palette(colors)
            if by_key:
                colors = tuple(dict.fromkeys(colors))[:6]
            entries = ",".join(
                f"stop:{i / max(1, len(colors) - 1):.4f} #{v:06x}"
                for i, v in enumerate(colors)
            )
            self.chip.setFixedWidth(56)
            self.chip.setStyleSheet(
                f"background:qlineargradient(x1:0,y1:0,x2:1,y2:0,{entries}); border-radius:5px;"
            )
            self.color_label.setText(
                "逐键分区" if by_key else f"自定义 · {len(colors)} 色"
            )
            return
        self.chip.setFixedWidth(16)
        fill = "qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #f95f75,stop:.33 #ffd549,stop:.65 #27d784,stop:1 #8253ff)"
        if not mode:
            fill = "#353841"
        elif enabled and color is not None:
            fill = f"#{color:06x}"
        self.chip.setStyleSheet(
            f"background:{fill}; border:1px solid #565964; border-radius:4px;"
        )
        name = next((name for name, v in COLORS.items() if v == color), None)
        self.color_label.setText(
            (name or f"#{color:06X}") if enabled else ("固定多彩" if mode else "已关闭")
        )
