"""Live music controls. Keep separate USB and 2.4G color selections."""

import json
from dataclasses import replace

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .color_picker import ColorFields, PickerSurface
from .lighting_options import COLORS
from .lighting_panel import Swatch, option, text
from .music_style import (
    EFFECTS,
    PALETTES,
    WIRELESS_PRESETS,
    MusicStyle,
    render_spectrum,
    wireless_notice,
)
from .palette import validate_colors
from .palette_view import PaletteDialog


def _icon(style):
    """Use the same renderer for button samples and the live graph."""
    grid = render_spectrum((6,) * 20, style, wireless=style.wireless_mode is not None)
    pixels = b"".join(rgb.to_bytes(3, "big") for row in grid for rgb in row)
    image = QImage(pixels, 20, 6, 60, QImage.Format_RGB888)
    sample = QPixmap(40, 24)
    sample.fill(Qt.transparent)
    painter = QPainter(sample)
    painter.drawImage(QRect(0, 0, 30, 24), image)
    painter.end()
    sample.setDevicePixelRatio(2)
    return QIcon(sample)


def _row(title=""):
    row = QHBoxLayout()
    row.setSpacing(5)
    if title:
        label = text(title)
        label.setMinimumWidth(68)
        row.addWidget(label)
    return row


def _layout(widget):
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(7)
    return layout


class StylePanel(QFrame):
    changed = Signal(object)

    def __init__(self, prefs=None):
        super().__init__(objectName="panel")
        self.prefs = prefs
        self.transport = None
        self.editing = "primary"
        self.stop_index = 0
        self._style = MusicStyle()
        self.wireless_mode = 1
        if prefs is not None:
            raw = prefs.value("music/stops")
            if isinstance(raw, str) and len(raw) <= 256:
                try:
                    self._style = replace(
                        self._style, stops=validate_colors(json.loads(raw))
                    )
                except ValueError:
                    pass  # Preserve valid settings and default only the damaged palette.
            for name, choices in (("effect", EFFECTS), ("palette", PALETTES)):
                value = prefs.value("music/" + name)
                if isinstance(value, str) and value in choices:
                    self._style = replace(self._style, **{name: value})
            for name in ("primary", "secondary", "brightness", "wireless_mode"):
                try:
                    value = int(str(prefs.value("music/" + name)))
                    if name == "wireless_mode":
                        if value in WIRELESS_PRESETS:
                            self.wireless_mode = value
                    else:
                        self._style = replace(self._style, **{name: value})
                except ValueError:
                    continue

        layout = _layout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        row = _row("律动效果")
        self.effects = self._choices(row, EFFECTS, "effect")
        self.hint = text("", "small")
        self.hint.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.hint, 3)
        layout.addLayout(row)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages)
        self.pages.addWidget(self._usb_page())
        self.pages.addWidget(self._wireless_page())
        self._refresh()

    def _choices(self, row, choices, field):
        group = QButtonGroup(self)
        buttons = {}
        for key, title in choices.items():
            button = option(title)
            button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            group.addButton(button)
            button.clicked.connect(lambda _, key=key: self._select(field, key))
            buttons[key] = button
            row.addWidget(button, 1)
        return buttons

    def _usb_page(self):
        page = QWidget()
        box = QHBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(12)
        left = _layout(None)
        box.addLayout(left, 56)
        row = _row("配色方案")
        self.palettes = self._choices(row, PALETTES, "palette")
        left.addLayout(row)
        row = _row("律动亮度")
        self.brightness = self._choices(
            row, {i: f"{i * 20}%" for i in range(1, 6)}, "brightness"
        )
        left.addLayout(row)
        self.color_rows = QStackedWidget()
        self.color_rows.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.color_rows.setFixedHeight(32)
        left.addWidget(self.color_rows)

        def color_row():
            widget = QWidget()
            row = _row("编辑颜色")
            row.setContentsMargins(0, 0, 0, 0)
            widget.setLayout(row)
            self.color_rows.addWidget(widget)
            return row

        row = color_row()
        self.colors = {}
        for key, title in (("primary", "主色"), ("secondary", "副色")):
            button = option(title)
            button.clicked.connect(lambda _, key=key: self._edit_color(key))
            self.colors[key] = button
            row.addWidget(button, 1)
        row = color_row()
        self.stops = []
        for index in range(6):
            swatch = Swatch("", 0)
            swatch.clicked.connect(lambda _, i=index: self._select_stop(i))
            row.addWidget(swatch)
            self.stops.append(swatch)
        self.library = option("配色库…")
        self.library.setCheckable(False)
        self.library.setToolTip("从配色库中选择或编辑 2 至 6 个色点")
        self.library.clicked.connect(self._edit_palette)
        row.addWidget(self.library, 1)
        rule = QFrame(objectName="rule")
        rule.setFixedWidth(1)
        box.addWidget(rule)
        right = _layout(None)
        box.addLayout(right, 44)
        row = _row()
        self.custom = PickerSurface()
        self.hue = PickerSurface(True)
        for control in (self.custom, self.hue):
            control.setMinimumHeight(72)
            control.setToolTip(control.accessibleName() + " · 拖动即可调整")
            row.addWidget(control)
            control.released.connect(self._save_color)
        self.custom.moved.connect(self._sv)
        self.hue.moved.connect(self._hue)
        self.swatches = []
        grid = QGridLayout()
        grid.setSpacing(0)
        for i, (name, value) in enumerate(COLORS.items()):
            swatch = Swatch(name if value is not None else "彩虹", value)
            swatch.setFixedSize(25, 25)
            swatch.clicked.connect(lambda _, v=value: self._preset(v))
            grid.addWidget(swatch, i // 3, i % 3)
            self.swatches.append(swatch)
        row.addLayout(grid)
        right.addLayout(row, 1)
        self.fields = ColorFields()
        self.fields.changed.connect(self._color)
        self.fields.invalid.connect(self.hint.setText)
        right.addWidget(self.fields)
        return page

    def _wireless_page(self):
        page = QWidget()
        layout = _layout(page)
        self.wireless = {}
        group = QButtonGroup(self)
        for heading, single in (("无线多彩", False), ("无线单色", True)):
            row = _row(heading)
            for key, title in WIRELESS_PRESETS.items():
                if (key >= 6) != single:
                    continue
                button = option(title)
                button.setIcon(_icon(MusicStyle(wireless_mode=key)))
                button.clicked.connect(
                    lambda _, mode=key: self._select("wireless_mode", mode)
                )
                group.addButton(button)
                row.addWidget(button, 1)
                self.wireless[key] = button
            layout.addLayout(row)
        note = text(
            "2.4G 仅支持键盘内置配色，不能自定义 RGB 或调节律动亮度。切回 USB 后保留原配色。",
            "small",
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        return page

    def set_transport(self, kind):
        if kind == self.transport:
            return
        self.transport = kind
        radio = kind == "receiver"
        self.pages.setCurrentIndex(int(radio))
        self._update(wireless_mode=self.wireless_mode if radio else None, save=False)

    def snapshot(self):
        return self._style

    def _select(self, field, value):
        self.fields.commit_pending()
        if field == "palette":
            self.editing = "primary"
        if field == "wireless_mode":
            self.wireless_mode = value
        self._update(**{field: value})

    def _edit_color(self, key):
        self.fields.commit_pending()
        self.editing = key
        self._update(
            palette="duo"
            if key == "secondary" or self._style.palette == "duo"
            else "solid"
        )

    def _select_stop(self, index):
        self.fields.commit_pending()
        self.stop_index = index
        self._refresh()

    def _edit_palette(self):
        if self.transport == "receiver":
            return
        self.fields.commit_pending()
        dialog = PaletteDialog(self.prefs, self._style.stops, self)
        # The nested event loop continues to process audio and device changes.
        accepted = dialog.exec()
        colors = dialog.colors
        dialog.deleteLater()
        if accepted and self.transport != "receiver":
            self.stop_index = 0
            self._update(palette="custom", stops=validate_colors(colors))

    def _preset(self, value):
        if value is None:
            self._select("palette", "rainbow")
        else:
            self._color(value)

    def _color(self, value, *, drag=False):
        if self._style.palette == "custom":
            stops = list(self._style.stops)
            stops[self.stop_index] = value
            self._update(stops=tuple(stops), save=not drag, drag=drag)
            return
        palette = "duo" if self._style.palette == "duo" else "solid"
        self._update(palette=palette, **{self.editing: value}, save=not drag, drag=drag)

    def _sv(self, x, y):
        self.custom.sat, self.custom.val = x, 1 - y
        self._drag()

    def _hue(self, x, y):
        self.custom.hue = self.hue.hue = round(y * 359)
        if not self.custom.sat or not self.custom.val:
            self.custom.sat = self.custom.val = 1.0
        self._drag()

    def _drag(self):
        picker = self.custom
        color = QColor.fromHsv(
            picker.hue, round(picker.sat * 255), round(picker.val * 255)
        )
        self._color(color.rgb() & 0xFFFFFF, drag=True)

    def _save_color(self):
        field = "stops" if self._style.palette == "custom" else self.editing
        self._save(("palette", field))

    def _save(self, fields):
        if self.prefs is None:
            return
        for name in fields:
            value = getattr(self._style, name)
            self.prefs.setValue(
                "music/" + name, json.dumps(value) if name == "stops" else value
            )

    def _update(self, *, save=True, drag=False, **changes):
        previous = self._style
        self._style = replace(previous, **changes)
        self._refresh(drag)
        if self._style != previous:
            if save:
                self._save(changes)
            self.changed.emit(self._style)

    def _refresh(self, drag=False):
        style = self._style
        self.effects[style.effect].setChecked(True)
        if self.transport == "receiver":
            self.wireless[self.wireless_mode].setChecked(True)
            self.hint.setText(wireless_notice(style) or "2.4G · 颜色以键盘内置效果为准")
            return
        multi = style.palette == "custom"
        if (multi and not any(style.stops)) or (
            style.palette in ("solid", "duo")
            and not (style.primary or (style.palette == "duo" and style.secondary))
        ):
            self.hint.setText("当前配色为全黑，请调高颜色明度。")
        elif multi:
            self.hint.setText(
                f"正在编辑色点 {self.stop_index + 1} / {len(style.stops)}  ·  在配色库增删色点"
            )
        elif style.palette in ("solid", "duo"):
            self.hint.setText("可直接拖动选色，或输入 HEX、R、G、B")
        else:
            self.hint.setText("选色自动切为单色，点副色可编辑双色")
        self.palettes[style.palette].setChecked(True)
        self.brightness[style.brightness].setChecked(True)
        for name, button in self.palettes.items():
            button.setIcon(
                _icon(replace(style, palette=name, brightness=5, effect="spectrum"))
            )
        self.color_rows.setCurrentIndex(int(multi))
        for key, button in self.colors.items():
            value = getattr(style, key)
            label = "主色" if key == "primary" else "副色"
            button.setIcon(_icon(MusicStyle(palette="solid", primary=value)))
            button.setText(f"{label}  #{value:06X}")
            button.setChecked(style.palette in ("solid", "duo") and key == self.editing)
        for i, swatch in enumerate(self.stops):
            visible = i < len(style.stops)
            swatch.setVisible(visible)
            if visible:
                swatch.value = style.stops[i]
                swatch.setChecked(i == self.stop_index)
                swatch.setAccessibleName(f"色点 {i + 1} · #{swatch.value:06X}")
                swatch.setToolTip(swatch.accessibleName())
                swatch.update()
        rgb = style.stops[self.stop_index] if multi else getattr(style, self.editing)
        if not drag:
            hue, sat, val, _ = QColor.fromRgb(rgb).getHsv()
            if hue >= 0:
                self.custom.hue = self.hue.hue = hue
            self.custom.sat, self.custom.val = sat / 255, val / 255
        self.custom.update()
        self.hue.update()
        self.fields.show_color(rgb, False)
        for swatch in self.swatches:
            swatch.setChecked(
                (style.palette == "rainbow" and swatch.value is None)
                or (style.palette in ("solid", "duo", "custom") and swatch.value == rgb)
            )
