"""Interactive FIRE-100 reference. All controls work locally, including lighting."""

import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QIODevice, QSaveFile, Qt
from PySide6.QtWidgets import (
    QBoxLayout,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .editor_data import FN_INDEX, KEY_NAMES
from .effects import REACTIVE
from .keyboard_view import Keyboard
from .lighting_options import COLORS, supports_color
from .manual_data import (
    CARD_NAMES,
    CARD_ORDER,
    DRIVER_NOTE,
    FN_HINTS,
    LCD_NOTE,
    MENU,
    MODE_NOTE,
    SHORTCUTS,
)
from .virtual_keyboard import VirtualKeyboard

GUIDE_PDF = (
    Path(__file__).with_name("FIRE-100-guide.pdf")
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[2] / "docs" / "FIRE-100-guide.pdf"
)
_CAPS = {idx: label for _, rows in SHORTCUTS for idx, label, _ in rows}

_STYLE = """
QPushButton#guideTab {background: transparent; border:1px solid transparent;
    border-radius:8px; color:#c4c7d0; padding:8px 12px;}
QPushButton#guideTab:hover {background:#27282e;}
QPushButton#guideTab:checked {background:#393327; color:#ffda63; border-color:#b99a4c;}
QPushButton#guideTab:focus {border-color:#ffda63;}
QPushButton#zoom {padding:7px 9px;}
QPushButton#keycap {font-weight:bold; padding:5px 8px;
    background:#2d2f36; color:#f1f2f7; border-radius:5px; border-bottom:2px solid #444752;}
QPushButton#keycap:hover {background:#394349; color:#a5ffe6;}
QPushButton#keycap:focus {border-color:#ffda63;}
QPushButton#option {padding:6px;}
QLabel#guideHeading {font-weight:bold; color:#ffda63;}
QLabel#guideText {color:#e2e4ec;}
QLabel#guideNote {color:#b1b5c1;}
QLabel#strip {border-radius:4px; background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #ff5a67, stop:.2 #ffd430, stop:.4 #51e977, stop:.6 #4be0e9, stop:.8 #6d89ff, stop:1 #cd61f8);}
QScrollBar:horizontal {height:9px; background:#101114;}
QScrollBar::handle:horizontal {background:#545660; min-width:30px; border-radius:4px;}
QScrollBar::sub-line:horizontal, QScrollBar::add-line:horizontal {width:0;}
QScrollBar::add-page, QScrollBar::sub-page {background:transparent;}
"""


def _label(text, style="guideText", *, wrap=False):
    label = QLabel(text, objectName=style)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(wrap)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


def _button(name, style=""):
    button = QPushButton(name, objectName=style)
    button.setCursor(Qt.PointingHandCursor)
    return button


def _section():
    frame = QFrame(objectName="panel")
    grid = QGridLayout(frame)
    grid.setContentsMargins(16, 14, 16, 14)
    grid.setSpacing(11)
    return frame, grid


def _scroll(*widgets):
    area = QScrollArea()
    area.setWidgetResizable(True)
    inner = QWidget()
    layout = QVBoxLayout(inner)
    layout.setContentsMargins(0, 0, 6, 0)
    layout.setSpacing(12)
    for widget in widgets:
        layout.addWidget(widget)
    layout.addStretch()
    area.setWidget(inner)
    return area


def _menu():
    menu, fields = _section()
    fields.setColumnStretch(1, 1)
    fields.setHorizontalSpacing(20)
    fields.addWidget(_label("LCD 屏幕菜单", "guideHeading"), 0, 0)
    fields.addWidget(_label(LCD_NOTE, "guideNote", wrap=True), 0, 1)
    for row, (name, description) in enumerate(MENU, 1):
        fields.addWidget(_label(name), row, 0)
        fields.addWidget(_label(description, "guideNote", wrap=True), row, 1)
    return menu


class _Preview(Keyboard):
    """Pause the local animation whenever this page is hidden."""

    def showEvent(self, event):
        super().showEvent(event)
        self.animate()

    def hideEvent(self, event):
        self.motion.stop()
        super().hideEvent(event)


class ManualPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(_STYLE)
        content = QVBoxLayout(self)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(12)
        tabs = QHBoxLayout()
        tabs.setSpacing(6)
        self.group = QButtonGroup(self)
        self.sections = QStackedWidget()
        for title, section in (
            ("电子说明卡", self._card()),
            ("快捷键速查", self._shortcuts()),
            ("灯效一览", self._effects()),
        ):
            tab = _button(title, "guideTab")
            tab.setCheckable(True)
            self.group.addButton(tab, self.sections.addWidget(section))
            section.viewport().installEventFilter(self)
            tabs.addWidget(tab)
        tabs.addStretch()
        self.group.button(0).setChecked(True)
        self.group.idClicked.connect(self.sections.setCurrentIndex)

        self.smaller, self.amount, self.larger = [
            _button(text, "zoom") for text in ("−", "100%", "+")
        ]
        for button, title, change in (
            (self.smaller, "缩小文字", -10),
            (self.amount, "重置文字大小", 0),
            (self.larger, "放大文字", 10),
        ):
            button.setAccessibleName(title)
            button.setToolTip(title + "  ·  Ctrl + 滚轮缩放文字")
            button.clicked.connect(lambda checked, step=change: self._zoom(step))
            tabs.addWidget(button)
        self._zoom(0)
        export = _button("导出 PDF")
        export.clicked.connect(self._export)
        tabs.addWidget(export)
        content.addLayout(tabs)
        content.addWidget(self.sections, 1)

    def _card(self):
        header = _label("FIRE-100   /   30 秒快速操作指引", "guideHeading", wrap=True)
        intro = _label(
            "支持 USB、2.4G 和蓝牙连接。点击绿色键帽或 LCD 查阅功能，实际操作请在键盘上按住 Fn 再按对应键。",
            "guideNote",
            wrap=True,
        )
        self.board = VirtualKeyboard(guide=True)
        self.board.set_highlights({0, FN_INDEX, *FN_HINTS})
        self.board.keyClicked.connect(self._select)
        panel, grid = _section()
        self.chord = _label("", "guideHeading")
        self.action = _label("", wrap=True)
        grid.addWidget(self.chord, 0, 0)
        grid.addWidget(self.action, 0, 1)
        grid.setColumnStretch(1, 1)
        self._select(67)
        return _scroll(
            header,
            intro,
            self.board,
            panel,
            _menu(),
            _label(DRIVER_NOTE, "guideNote", wrap=True),
        )

    def _select(self, index):
        self.board.set_selected(index)
        if index == 0:
            key, action = (
                "LCD 小屏幕",
                "Fn + PgUp / PgDn 选择，Fn + Enter 确认或返回。Fn + Backspace 开关屏幕。",
            )
        elif index == FN_INDEX:
            key, action = (
                "Fn",
                "按住 Fn，再按绿色标注的按键。单独按 Fn 时，电脑可能收不到按键信号。",
            )
        elif index in FN_HINTS:
            key, action = "Fn + " + _CAPS[index], FN_HINTS[index]
            if index == 1:
                action += "。重置前请备份设置。"
        else:
            key, action = KEY_NAMES[index], "说明卡未标注此键的 Fn 组合功能。"
        self.chord.setText(key)
        self.action.setText(action)

    def _reveal(self, index):
        self.group.button(0).click()
        self.sections.currentWidget().verticalScrollBar().setValue(0)
        self._select(index)

    def _shortcuts(self):
        guide = _label(
            "点击组合键可在电子说明卡中定位按键。这里仅供查阅，不会执行配对或重置。",
            "guideNote",
            wrap=True,
        )
        self.shortcuts = QButtonGroup(self)
        self.shortcuts.idClicked.connect(self._reveal)
        panel, grid = _section()
        self.columns = QHBoxLayout()
        self.columns.setSpacing(16)
        grid.addLayout(self.columns, 0, 0)
        for title, rows in SHORTCUTS:
            group = QGridLayout()
            group.setHorizontalSpacing(9)
            group.setVerticalSpacing(10)
            group.setColumnStretch(1, 1)
            group.addWidget(_label(title, "guideHeading"), 0, 0, 1, 2)
            for row, (index, key, action) in enumerate(rows, 1):
                keycap = _button("Fn + " + key, "keycap")
                keycap.setToolTip("定位按键  ·  " + action)
                self.shortcuts.addButton(keycap, index)
                group.addWidget(keycap, row, 0)
                group.addWidget(_label(action), row, 1)
            self.columns.addLayout(group)
            self.columns.setAlignment(group, Qt.AlignTop)
        return _scroll(guide, panel, _menu())

    def _effects(self):
        intro = _label(
            "在实体键盘上按 Fn + \\ 切换灯效，按 Fn + Tab 切换颜色。下方按说明卡顺序排列，点击仅在此页预览。",
            "guideNote",
            wrap=True,
        )
        self.preview = _Preview()
        self.preview.mode = 11
        self.modes = QButtonGroup(self)
        self.palette = QButtonGroup(self)
        panel, grid = _section()
        grid.setSpacing(7)
        self.mode_note = _label("", "guideHeading", wrap=True)
        grid.addWidget(self.mode_note, 0, 0, 1, 5)
        for i, mode in enumerate(CARD_ORDER):
            item = _button(CARD_NAMES[mode], "option")
            item.setCheckable(True)
            self.modes.addButton(item, mode)
            grid.addWidget(item, 1 + i // 5, i % 5)
            grid.setColumnStretch(i % 5, 1)
        choices = QGridLayout()
        for i, (name, color) in enumerate(COLORS.items()):
            swatch = _label("", "strip")
            swatch.setFixedHeight(8)
            if color is not None:
                swatch.setStyleSheet(f"background: #{color:06x}; border-radius:4px")
            choices.addWidget(swatch, 0, i)
            choice = _button(name, "option")
            choice.setCheckable(True)
            self.palette.addButton(choice, i)
            choices.addWidget(choice, 1, i)
            choices.setColumnStretch(i, 1)
        grid.addLayout(choices, 5, 0, 1, 5)
        self.palette.button(0).setChecked(True)
        self.modes.button(11).setChecked(True)
        self.modes.idClicked.connect(self._preview)
        self.palette.idClicked.connect(self._preview)
        self._preview()
        return _scroll(
            intro, self.preview, panel, _label(MODE_NOTE, "guideNote", wrap=True)
        )

    def _preview(self):
        mode = self.modes.checkedId()
        self.preview.mode = mode
        can_choose = supports_color(mode)
        self.preview.color = (
            COLORS[self.palette.checkedButton().text()] if can_choose else None
        )
        for button in self.palette.buttons():
            button.setEnabled(can_choose)
        note = "默认灯效" if mode == 11 else "Fn + \\ 切换到下一种灯效"
        if mode in REACTIVE:
            note = "点击上方键帽触发灯光"
        if not can_choose:
            note = "背光已关闭" if mode == 0 else "自动变色，无法指定单色"
        self.mode_note.setText(f"{CARD_NAMES[mode]}    ·    {note}")
        if self.preview.isVisible():
            self.preview.animate()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._reflow()
        width = min(1360, max(640, self.width() - 14))
        self.board.setFixedHeight(round(width * 0.30))
        self.preview.setFixedHeight(min(300, round(width * 0.35)))

    def _reflow(self):
        count = self.columns.count()
        needed = sum(self.columns.itemAt(i).minimumSize().width() for i in range(count))
        # Leave room for the panel margins, column gaps and a scrollbar.
        needed += 60 + self.columns.spacing() * (count - 1)
        self.columns.setDirection(
            QBoxLayout.LeftToRight if self.width() >= needed else QBoxLayout.TopToBottom
        )

    def eventFilter(self, obj, event):
        if (
            event.type() == QEvent.Wheel
            and event.modifiers() & Qt.ControlModifier
            and event.angleDelta().y()
        ):
            self._zoom(10 if event.angleDelta().y() > 0 else -10)
            return True
        return super().eventFilter(obj, event)

    def _zoom(self, step):
        self.percent = max(80, min(180, self.percent + step)) if step else 100
        self.smaller.setEnabled(self.percent > 80)
        self.larger.setEnabled(self.percent < 180)
        self.amount.setText(f"{self.percent}%")
        self.sections.setStyleSheet(
            "QLabel#guideText,QLabel#guideNote,QPushButton#keycap,QPushButton#option"
            f"{{font-size:{round(14 * self.percent / 100)}px;}}"
            f"QLabel#guideHeading {{font-size:{round(16 * self.percent / 100)}px;}}"
        )
        self._reflow()

    def _export(self):
        name, _ = QFileDialog.getSaveFileName(
            self, "导出电子说明卡", GUIDE_PDF.name, "PDF (*.pdf)"
        )
        if not name:
            return
        path = Path(name)
        appended = path.suffix.lower() != ".pdf"
        if appended:
            path = Path(name + ".pdf")
        try:
            if path.resolve() == GUIDE_PDF.resolve():
                return
            if (
                appended
                and path.exists()
                and QMessageBox.question(
                    self, "导出电子说明卡", f"要覆盖已有的 {path.name} 吗？"
                )
                != QMessageBox.Yes
            ):
                return
            payload = GUIDE_PDF.read_bytes()
            output = QSaveFile(str(path))
            if (
                not output.open(QIODevice.WriteOnly)
                or output.write(payload) != len(payload)
                or not output.commit()
            ):
                raise OSError(output.errorString())
        except OSError as exc:
            QMessageBox.warning(self, "无法导出电子说明卡", str(exc))
