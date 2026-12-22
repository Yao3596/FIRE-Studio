"""A local palette library. Only accepting the dialog hands colors to Studio."""

from __future__ import annotations

import json

from PySide6.QtCore import QRectF, QSettings, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .color_picker import ColorFields, PickerSurface
from .keymap import KEYS
from .lighting_panel import Swatch
from .palette import (
    DEFAULT_COLORS,
    PRESETS,
    gradient_colors,
    sample_color,
    validate_colors,
)

LIBRARY_KEY = "palettes/library-v1"

_STYLE = """
QDialog#paletteDialog {background:#101114;}
QWidget {color:#edf0f5; font:13px "Microsoft YaHei UI";background:transparent;}
QFrame#library {background:#191a1f; border-right:1px solid #2e3037;}
QLabel#heading {font-size:17px; font-weight:bold;}
QLabel#muted {color:#b1b5c1; font-size:12px;}
QLabel#caption {color:#dddfe8; font-weight:bold;}
QListWidget {border:none; outline:none; padding:0;}
QListWidget::item {border:1px solid transparent; padding:4px; border-radius:7px;}
QListWidget::item:hover {background:#28292f;}
QListWidget::item:selected {background:#333137;border:1px solid #b29b59;color:#ffdf78;}
QScrollBar:vertical {width:5px; background:transparent;}
QScrollBar::handle:vertical {background:#45474f; border-radius:2px;min-height:16px;}
QScrollBar::sub-line:vertical, QScrollBar::add-line:vertical {height:0;}
QPushButton {background:#26282f;padding:5px 10px;border-radius:6px;
             border:1px solid #373941;outline:none;}
QPushButton:hover {background:#363840;}
QPushButton:checked {color:#ffda63;background:#3c3526;border-color:#cda94a;}
QPushButton:disabled {color:#737681;background:#1c1d21;border-color:#28292d;}
QPushButton:focus {border-color:#b9c7e9;}
QPushButton#use {background:#ffda63;color:#18191c;font-weight:bold;padding:8px 21px;}
QPushButton#use:hover {background:#ffe48b;}
QPushButton#delete:enabled:hover {color:#ff939a;}
QLineEdit#name {background:#101115; padding:7px; border:1px solid #393b44;border-radius:6px;}
QLineEdit#name:focus {border-color:#ffda63;}
"""


def _button(title, slot, kind=""):
    button = QPushButton(title, objectName=kind)
    button.setCursor(Qt.PointingHandCursor)
    button.setAutoDefault(False)
    button.setFocusPolicy(Qt.TabFocus)
    button.clicked.connect(slot)
    return button


def _gradient(colors, x1, x2):
    ramp = QLinearGradient(x1, 0, x2, 0)
    for i, rgb in enumerate(colors):
        ramp.setColorAt(i / (len(colors) - 1), QColor.fromRgb(rgb))
    return ramp


def _sample_icon(colors):
    pixmap = QPixmap(144, 36)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(255, 255, 255, 35), 1))
    p.setBrush(_gradient(colors, 0, 132))
    p.drawRoundedRect(QRectF(1, 1, 131, 34), 8, 8)
    p.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


class _Preview(QWidget):
    """Use true key colors so adjacent shades remain distinguishable."""

    def __init__(self):
        super().__init__()
        self.leds = {}
        self.setMinimumHeight(112)
        self.setAccessibleName("FIRE-100 逐键渐变预览")

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        scale = min(self.width() / 800, self.height() / 273)
        p.translate(self.width() / 2 - 399 * scale, self.height() / 2 - 152 * scale)
        p.scale(scale, scale)
        p.setPen(QPen(QColor("#414550"), 1.8))
        p.setBrush(QColor("#1b1d24"))
        p.drawRoundedRect(QRectF(5, 20, 788, 264), 15, 15)
        p.setPen(Qt.NoPen)
        for key in KEYS:
            color = QColor.fromRgb(self.leds.get(key.index, 0))
            p.setBrush(color)
            p.drawRoundedRect(QRectF(key.x, key.y, key.w, key.h), 4, 4)
            if key.index in (59, 62, 69):
                ink = "#161820" if color.lightness() > 115 else "#ffffff"
                p.fillRect(
                    QRectF(key.x + key.w / 2 - 4, key.y + key.h - 6, 8, 2), QColor(ink)
                )
        screen = QRectF(547, 38, 71, 32)
        p.setBrush(QColor("#0b0c0f"))
        p.drawRoundedRect(screen, 4, 4)
        p.setPen(QColor("#eceef5"))
        font = p.font()
        font.setPixelSize(15)
        font.setBold(True)
        p.setFont(font)
        p.drawText(screen, Qt.AlignCenter, "FIRE")
        p.end()


class _Stops(QWidget):
    """Each handle is a focusable button at its actual color position."""

    def __init__(self, select):
        super().__init__()
        self.setFixedHeight(38)
        self.colors = ()
        self.buttons = []
        for i in range(6):
            button = Swatch("", 0)
            button.setParent(self)
            button.setFixedSize(36, 36)
            button.clicked.connect(lambda _, n=i: select(n))
            self.buttons.append(button)

    def refresh(self, colors, selected):
        self.colors = colors
        for i, button in enumerate(self.buttons):
            button.setVisible(i < len(colors))
            if i < len(colors):
                button.value = colors[i]
                button.setChecked(i == selected)
                button.setAccessibleName(f"色点 {i + 1} · #{colors[i]:06X}")
                button.setToolTip(button.accessibleName())
                button.update()
        self._place()
        self.update()

    def _place(self):
        for i in range(len(self.colors)):
            x = round(i * (self.width() - 36) / (len(self.colors) - 1))
            self.buttons[i].move(x, 1)

    def resizeEvent(self, event):
        self._place()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(_gradient(self.colors, 18, self.width() - 18))
        p.drawRoundedRect(QRectF(18, 13, self.width() - 36, 12), 6, 6)
        p.setBrush(QColor("#101114"))
        for button in self.buttons[: len(self.colors)]:
            p.drawEllipse(QRectF(button.x(), 1, 36, 36))
        p.end()


class PaletteDialog(QDialog):
    def __init__(self, prefs: QSettings | None, colors: tuple[int, ...], parent=None):
        super().__init__(parent)
        self.setObjectName("paletteDialog")
        self.setWindowTitle("FIRE Studio  ·  多色渐变")
        self.setStyleSheet(_STYLE)
        self.prefs = prefs
        self.colors = validate_colors(colors or DEFAULT_COLORS)
        self._original = self.colors
        self.index = 0
        self.custom = {}
        self.active_name = ""
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._library())
        layout.addLayout(self._editor(), 1)
        self._load()
        show_custom = self.colors in self.custom.values()
        self._populate(show_custom)
        self._refresh()
        self.resize(860, 550)

    def _library(self):
        side = QFrame(objectName="library")
        side.setFixedWidth(214)
        box = QVBoxLayout(side)
        box.setContentsMargins(14, 17, 14, 16)
        box.setSpacing(9)
        box.addWidget(QLabel("配色库", objectName="heading"))
        tabs = QHBoxLayout()
        tabs.setSpacing(5)
        self.tabs = QButtonGroup(self)
        for i, title in enumerate(("内置", "我的")):
            tab = _button(title, lambda _, n=i: self._populate(bool(n)))
            tab.setCheckable(True)
            self.tabs.addButton(tab, i)
            tabs.addWidget(tab, 1)
        box.addLayout(tabs)
        self.listing = QListWidget()
        self.listing.setIconSize(QSize(72, 18))
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.listing.setAccessibleName("可选配色")
        self.listing.currentItemChanged.connect(self._recall)
        self.listing.itemClicked.connect(self._recall)
        box.addWidget(self.listing, 1)
        self.empty = QLabel(
            "还没有保存的配色\n编辑颜色并命名后即可保存", objectName="muted"
        )
        self.empty.setAlignment(Qt.AlignCenter)
        box.addWidget(self.empty, 1)
        self.name = QLineEdit(objectName="name")
        self.name.setPlaceholderText("为配色命名")
        self.name.setAccessibleName("自定义配色名称")
        self.name.setMaxLength(32)
        self.name.returnPressed.connect(self._save)
        self.name.textChanged.connect(self._actions)
        box.addWidget(self.name)
        actions = QHBoxLayout()
        self.save = _button("保存到我的", self._save)
        self.delete = _button("删除", self._delete, "delete")
        actions.addWidget(self.save, 1)
        actions.addWidget(self.delete)
        box.addLayout(actions)
        return side

    def _editor(self):
        box = QVBoxLayout()
        box.setContentsMargins(20, 17, 20, 15)
        box.setSpacing(9)
        top = QHBoxLayout()
        top.addWidget(QLabel("多色渐变", objectName="heading"))
        top.addStretch()
        self.reset = _button("还原初始配色", self._reset)
        top.addWidget(self.reset)
        box.addLayout(top)
        self.preview = _Preview()
        box.addWidget(self.preview, 5)
        line = QHBoxLayout()
        self.position = QLabel(objectName="caption")
        line.addWidget(self.position)
        line.addStretch()
        self.reverse = _button("反转", self._reverse)
        self.remove = _button("−  移除色点", self._remove)
        self.add = _button("＋  添加色点", self._add)
        for button in (self.reverse, self.remove, self.add):
            line.addWidget(button)
        box.addLayout(line)
        self.stops = _Stops(self._select)
        box.addWidget(self.stops)
        controls = QHBoxLayout()
        controls.setSpacing(10)
        self.sv, self.hue = PickerSurface(), PickerSurface(True)
        self.sv.moved.connect(self._move_sv)
        self.hue.moved.connect(self._move_hue)
        controls.addWidget(self.sv, 6)
        controls.addWidget(self.hue)
        detail = QVBoxLayout()
        detail.setSpacing(4)
        self.chip = QFrame()
        self.chip.setMinimumHeight(18)
        detail.addWidget(self.chip, 1)
        self.hsv = QLabel(objectName="muted")
        self.hsv.setAlignment(Qt.AlignCenter)
        detail.addWidget(self.hsv)
        labels = QHBoxLayout()
        labels.setSpacing(4)
        for name in ("HEX", "R", "G", "B"):
            label = QLabel(name, objectName="muted")
            label.setAlignment(Qt.AlignCenter)
            labels.addWidget(label, 2 if name == "HEX" else 1)
        detail.addLayout(labels)
        self.fields = ColorFields()
        self.fields.changed.connect(self._edit)
        detail.addWidget(self.fields)
        controls.addLayout(detail, 5)
        box.addLayout(controls, 3)
        footer = QHBoxLayout()
        self.status = QLabel(objectName="muted")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.status.setWordWrap(True)
        self.fields.invalid.connect(self.status.setText)
        footer.addWidget(self.status, 1)
        self.cancel = _button("取消", self.reject)
        self.use = _button("使用配色", self.accept, "use")
        self.single = _button("应用选中色点", self._use_single)
        self.single.setToolTip("把当前色点作为 2.4G 静态恒亮的单色发送")
        self.single.hide()
        footer.addWidget(self.single)
        footer.addWidget(self.cancel)
        footer.addWidget(self.use)
        box.addLayout(footer)
        return box

    def _load(self):
        if self.prefs is None:
            return
        try:
            data = json.loads(self.prefs.value(LIBRARY_KEY, "{}"))
            if not isinstance(data, dict):
                raise TypeError
            self.custom = {name: validate_colors(stops) for name, stops in data.items()}
        except (TypeError, ValueError, RecursionError):
            self.save.setDisabled(True)
            self.name.setDisabled(True)
            self.status.setText("本地配色库无法读取，已保留原数据。")

    def _populate(self, custom):
        self.tabs.button(int(custom)).setChecked(True)
        self.tabs.button(1).setText(f"我的 ({len(self.custom)})")
        items = self.custom if custom else PRESETS
        self.listing.blockSignals(True)
        self.listing.clear()
        self.listing.setVisible(bool(items))
        self.empty.setVisible(not items)
        selected = None
        for name, stops in items.items():
            item = QListWidgetItem(_sample_icon(stops), name, self.listing)
            item.setSizeHint(QSize(168, 37))
            item.setToolTip(name + " · " + "  ".join(f"#{c:06X}" for c in stops))
            if stops == self.colors and (selected is None or name == self.active_name):
                selected = item
        self.listing.setCurrentItem(selected)
        self.listing.blockSignals(False)
        self.active_name = selected.text() if selected and custom else ""
        self.name.setText(self.active_name)
        self._actions()

    def _recall(self, item):
        if not item:
            return
        custom = self.tabs.checkedId() == 1
        self.colors = (self.custom if custom else PRESETS)[item.text()]
        self.active_name = item.text() if custom else ""
        self.name.setText(self.active_name)
        self.index = 0
        self.status.clear()
        self._refresh()

    def _actions(self):
        selected = bool(
            self.active_name and self.active_name == self.name.text().strip()
        )
        self.delete.setEnabled(selected)
        self.save.setText("更新配色" if selected else "保存到我的")
        self.save.setEnabled(self.name.isEnabled() and bool(self.name.text().strip()))

    def _persist(self, updated, selected):
        if self.prefs is not None:
            self.prefs.setValue(LIBRARY_KEY, json.dumps(updated, ensure_ascii=False))
            self.prefs.sync()
            if self.prefs.status() != QSettings.NoError:
                self.status.setText("配色库保存失败，请检查本地设置。")
                return False
        self.custom = updated
        self.active_name = selected
        self._populate(True)
        return True

    def _save(self):
        if not self.save.isEnabled() or self.fields.commit_pending() is False:
            return
        name = self.name.text().strip()
        if name in self.custom and name != self.active_name:
            self.status.setText("同名配色已存在。请选择它后更新，或换个名称。")
            return
        if self._persist({**self.custom, name: self.colors}, name):
            self.status.setText(
                "已保存到「我的」，可随时选用。"
                if self.prefs is not None
                else "本次编辑期间可选用此配色。"
            )

    def _delete(self):
        name = self.active_name
        if not name or not self.delete.isEnabled():
            return
        confirm = QMessageBox(self)
        confirm.setWindowTitle("删除配色")
        confirm.setTextFormat(Qt.PlainText)
        confirm.setText(f"从「我的」删除「{name}」？")
        remove = confirm.addButton("删除", QMessageBox.DestructiveRole)
        cancel = confirm.addButton("取消", QMessageBox.RejectRole)
        confirm.setDefaultButton(cancel)
        confirm.exec()
        if confirm.clickedButton() == remove:
            updated = self.custom.copy()
            del updated[name]
            if self._persist(updated, ""):
                self.status.setText("已删除本地配色，仍可使用当前预览。")

    def _reset(self):
        self.colors, self.index = self._original, 0
        self._populate(self.colors in self.custom.values())
        self._refresh()

    def _select(self, index):
        self.fields.commit_pending()
        self.index = index
        self._refresh()

    def _add(self):
        self.fields.commit_pending()
        if len(self.colors) >= 6:
            return
        i = min(self.index + 1, len(self.colors) - 1)
        middle = sample_color(self.colors[i - 1 : i + 1], 0.5)
        self.colors = self.colors[:i] + (middle,) + self.colors[i:]
        self.index = i
        self._refresh()

    def _remove(self):
        self.fields.commit_pending()
        if len(self.colors) <= 2:
            return
        self.colors = self.colors[: self.index] + self.colors[self.index + 1 :]
        self.index = min(self.index, len(self.colors) - 1)
        self._refresh()

    def _reverse(self):
        self.fields.commit_pending()
        self.colors = self.colors[::-1]
        self.index = len(self.colors) - self.index - 1
        self._refresh()

    def _move_sv(self, x, y):
        self.sv.sat, self.sv.val = x, 1 - y
        self._drag()

    def _move_hue(self, x, y):
        self.sv.hue = self.hue.hue = round(359 * y)
        if not self.sv.sat or not self.sv.val:
            self.sv.sat = self.sv.val = 1.0
        self._drag()

    def _drag(self):
        c = QColor.fromHsv(
            self.sv.hue, round(self.sv.sat * 255), round(self.sv.val * 255)
        )
        self._edit(c.rgb() & 0xFFFFFF, drag=True)

    def _edit(self, rgb, *, drag=False):
        self.colors = self.colors[: self.index] + (rgb,) + self.colors[self.index + 1 :]
        self._refresh(drag)

    def _refresh(self, drag=False):
        rgb = self.colors[self.index]
        if not drag:
            h, s, v, _ = QColor.fromRgb(rgb).getHsv()
            self.sv.hue = self.hue.hue = max(0, h)
            self.sv.sat, self.sv.val = s / 255, v / 255
        self.sv.update()
        self.hue.update()
        self.hsv.setText(
            f"H {self.sv.hue}°     S {self.sv.sat:.0%}     V {self.sv.val:.0%}"
        )
        self.chip.setStyleSheet(f"background:#{rgb:06x};border-radius:5px;")
        self.fields.show_color(rgb, False)
        self.preview.leds = gradient_colors(self.colors)
        self.preview.update()
        self.stops.refresh(self.colors, self.index)
        self.position.setText(f"色点  {self.index + 1} / {len(self.colors)}")
        self.add.setEnabled(len(self.colors) < 6)
        self.remove.setEnabled(len(self.colors) > 2)
        self.reset.setEnabled(self.colors != self._original)
        self._actions()
        if self.name.isEnabled():
            self.status.setText(
                "点击色点调色，沿键盘从左到右渐变。"
                if any(self.colors)
                else "所有色点都是黑色，键盘灯光将熄灭。"
            )

    def _use_single(self):
        if self.fields.commit_pending() is not False:
            self.done(2)

    def accept(self):
        if self.fields.commit_pending() is not False:
            super().accept()

    def reject(self):
        self.colors = self._original
        self.index = 0
        # Hiding the dialog finishes a focused QLineEdit. Discard text still
        # being typed so its editingFinished signal cannot reapply a draft.
        self.fields.show_color(self.colors[0], False)
        super().reject()
