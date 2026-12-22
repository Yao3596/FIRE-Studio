"""Local mapping, macro and settings workbench. This page never sends HID data."""

from __future__ import annotations

import sqlite3
from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTabBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .cli import _default_db_path
from .editor_data import (
    FN_INDEX,
    KEY_NAMES,
    LEVELS,
    LOCKS,
    MAX_DELAY,
    MAX_EVENTS,
    MAX_REPEAT,
    MEDIA,
    MODIFIERS,
    SLEEP_MINUTES,
    TARGETS,
    compare_original,
    edit_macro,
    empty_plan,
    load_plan,
    read_original,
    save_plan,
    validate_macro,
)
from .key_actions import (
    FN_CAPS,
    FN_SYMBOLS,
    QuickActions,
    mapping_caption,
    mapping_text,
)
from .key_transport import build_key_layer, plan_single_key
from .keyboard_view import BY_ID, FINISHES, Keyboard, outline
from .virtual_keyboard import VirtualKeyboard

_STYLE = """
QPushButton, QPushButton#main {padding:6px 12px;}
QPushButton#choice {padding:6px 11px;}
QComboBox, QLineEdit, QSpinBox, QListWidget, QTableWidget {
    background:#202127; border:1px solid #393b44; border-radius:7px; padding:5px;
}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus {border-color:#ffda63;}
QComboBox:disabled, QSpinBox:disabled, QCheckBox:disabled {color:#92959c;}
QCheckBox::indicator {width:13px; height:13px; border:1px solid #7b808e; border-radius:4px; background:#24262d;}
QCheckBox::indicator:checked {border-color:#ffda63; background:#ffda63;}
QCheckBox:checked {color:#ffda63;}
QComboBox QAbstractItemView {background:#25262d; border:1px solid #393b44;}
QAbstractItemView {selection-background-color:#494131; selection-color:#ffda63; outline:none;}
QListWidget::item {padding:2px 10px;background:transparent;}
QListWidget::item:selected {background:#494131;color:#ffda63;border-radius:4px;}
QHeaderView::section {background:#2a2c33; padding:5px; border:0;}
QLabel#editorStatus {font-size:13px; color:#b6b9c3;}
QLabel#editorNote {font-size:13px; color:#ffda63;}
QTabBar::tab {background:#26272d; border:1px solid #393b44; padding:6px 11px; color:#e5e6eb;}
QTabBar::tab:first {border-top-left-radius:7px; border-bottom-left-radius:7px;}
QTabBar::tab:last {border-top-right-radius:7px; border-bottom-right-radius:7px;}
QTabBar::tab:hover {background:#36373d;}
QTabBar::tab:selected {color:#ffda63; background:#393327; border-color:#e3bd51;}
QListWidget#actionList {background:#17181c; padding:6px;}
QListWidget#actionList::item {background:#27292f; padding:0 9px; margin:3px; border-radius:6px;}
QListWidget#actionList::item:hover {background:#383a42;}
QListWidget#actionList::item:selected {background:#494131; color:#ffda63;}
"""


def _label(text, kind="info"):
    label = QLabel()
    label.setTextFormat(Qt.PlainText)
    label.setText(text)
    label.setObjectName(kind)
    return label


def _button(text, action, kind=""):
    button = QPushButton(text)
    button.setCursor(Qt.PointingHandCursor)
    button.setObjectName(kind)
    button.clicked.connect(action)
    return button


def _combo(label, choices):
    box = QComboBox()
    box.setAccessibleName(label)
    box.setMaxVisibleItems(14)
    box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(4)
    box.setMinimumWidth(92)
    for value, text in choices.items():
        box.addItem(text, value)
    return box


def _row(*items):
    layout = QHBoxLayout()
    layout.setSpacing(8)
    layout.setContentsMargins(0, 0, 0, 0)
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


def _column(widget, inset=0):
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(inset, inset, inset, inset)
    layout.setSpacing(9)
    return layout


def _panel(layout):
    panel = QFrame()
    panel.setObjectName("panel")
    layout.addWidget(panel)
    return _column(panel, 14)


def _confirm(parent, text):
    dialog = QMessageBox(parent)
    dialog.setTextFormat(Qt.PlainText)
    dialog.setWindowTitle("FIRE Studio · 本地方案")
    dialog.setText(text)
    yes = dialog.addButton("继续", QMessageBox.AcceptRole)
    no = dialog.addButton("取消", QMessageBox.RejectRole)
    dialog.setDefaultButton(no)
    dialog.exec()
    return dialog.clickedButton() == yes


class _MappingBoard(Keyboard):
    """Keep the selection separate from the green fill for saved mappings."""

    selected = None

    def show_layer(self, layer, entries):
        self.layer = layer
        self.entries = entries
        self.captions = FN_CAPS.copy() if layer == "fn" else {}
        self.symbols = {
            i: FN_SYMBOLS[i] for i in self.captions if str(i) not in entries
        }
        self.captions.update({int(i): mapping_caption(b) for i, b in entries.items()})
        self.seen = set(map(int, entries))
        self._hint()
        self.update()

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        self._hint()

    def _hint(self):
        if self.hovered:
            index = self.hovered.index
            self.setToolTip(
                mapping_text(index, self.layer, self.entries.get(str(index)))
            )
        else:
            self.setToolTip("")

    def _flash(self, key, physical):
        self.activity.emit(key.index, key.label)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.selected is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        scale, x, y = self._view()
        painter.translate(x, y)
        painter.scale(scale, scale)
        painter.setPen(QPen(QColor("#3379ec"), 2.4))
        painter.drawRoundedRect(outline(BY_ID[self.selected]), 3, 3)
        painter.end()


class _MappingCheck(QDialog):
    """Compare a single saved mapping against one OEM profile, entirely offline."""

    def __init__(self, parent, plan, layer, index, description):
        super().__init__(parent)
        self.setWindowTitle("FIRE Studio · 核对映射")
        self.setMinimumWidth(448)
        self.path = _default_db_path()
        self.layer = layer
        self.index = index
        self.plan = plan
        layout = _column(self, 20)
        label = "Fn 层" if layer == "fn" else "单键层"
        layout.addWidget(_label(f"{label}  ·  键位 {index}  ·  已保存的本地映射"))
        title = _label(description, "sub")
        title.setWordWrap(True)
        layout.addWidget(title)
        self.profile = _combo("比较用的原厂档案", {})
        self.profile.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        layout.addLayout(_row(_label("原厂档案"), self.profile))
        panel = _panel(layout)
        self.saved = _label("—", "")
        self.local = _label("—", "")
        panel.addLayout(_row(_label("原厂记录"), None, self.saved))
        panel.addLayout(_row(_label("本地记录"), None, self.local))
        self.result = _label("", "editorNote")
        self.result.setWordWrap(True)
        layout.addWidget(self.result)
        note = _label(
            "原厂软件每次发送一整层（576 字节）。本次仅离线比较此键，未读取或写入键盘。",
            "small",
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addLayout(_row(None, _button("关闭", self.accept)))
        self.profile.setEnabled(False)
        self.profile.setPlaceholderText("不可用")
        # Only this slot is under review. Unrelated local macro bindings cannot
        # be translated to OEM slots and must not block checking this key.
        single = empty_plan()
        binding = plan["layers"][layer].get(str(index))
        if binding is not None:
            single["layers"][layer][str(index)] = binding
            single["macros"] = plan["macros"]
        try:
            local = build_key_layer(single, layer)
        except ValueError as exc:
            self.result.setText(str(exc))
            return
        self.local.setText(self._record(local))
        try:
            profiles = read_original(self.path)
        except (OSError, sqlite3.Error, ValueError):
            self.result.setText("原厂数据库不可用，当前仅显示本地记录。")
            return
        if not profiles:
            self.result.setText("原厂软件暂无档案，当前仅显示本地记录。")
            return
        self.profile.setEnabled(True)
        self.profile.setPlaceholderText("选择档案")
        for profile in profiles:
            suffix = "（活动）" if profile["active"] else ""
            self.profile.addItem(
                f"{profile['id']} · {profile['name']}{suffix}", profile["id"]
            )
        active = [i for i, p in enumerate(profiles) if p["active"]]
        self.profile.setCurrentIndex(active[0] if len(active) == 1 else -1)
        self.profile.currentIndexChanged.connect(self._compare)
        self._compare()

    def _record(self, layer):
        start = 4 * self.index
        raw = layer.payload[start : start + 4]
        text = raw.hex(" ").upper()
        return text if any(raw) else f"无覆盖  ·  {text}"

    def _compare(self):
        self.saved.setText("—")
        if self.profile.currentIndex() < 0:
            self.result.setText("请选择一份原厂档案进行比较。")
            return
        try:
            change = plan_single_key(
                self.path, self.profile.currentData(), self.plan, self.layer, self.index
            )
        except ValueError as exc:
            self.result.setText(str(exc))
            return
        except (OSError, sqlite3.Error):
            self.result.setText("读取原厂档案失败，未进行比较。")
            return
        self.saved.setText(self._record(change.before))
        self.result.setText(
            "此键与原厂记录不同，模拟替换时其他键位保持原样。"
            if change.changed_indices
            else "此键与原厂记录一致。"
        )


class _Layers(QTabBar):
    def __init__(self):
        super().__init__()
        self.setAccessibleName("编辑层")
        self.setCursor(Qt.PointingHandCursor)
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setUsesScrollButtons(False)
        self.addTab("单键层")
        self.addTab("Fn 层")

    def currentData(self):
        return ("base", "fn")[self.currentIndex()]


class _Keys(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        layout = _column(self)
        self.layer = _Layers()
        self.source = _combo("原键位", KEY_NAMES)
        self.source.setMinimumWidth(122)
        self.source.setCurrentIndex(self.source.findData(56))
        self.reset_layer = _button("恢复本层", self._reset_layer)
        self.count = _label("")
        self.summary = _label("", "sub")
        self.summary.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.reset = _button("恢复此键", self._reset_one, "flat")
        self.check = _button("核对映射", self._check)
        self.check.setToolTip("离线比较此键已保存的本地映射与原厂档案")
        source_row = _row(
            self.layer,
            self.source,
            self.summary,
            self.check,
            self.reset,
            self.reset_layer,
        )
        source_row.setStretch(2, 1)
        layout.addLayout(source_row)

        self.board = _MappingBoard()
        self.board.show_lights = False
        self.board.testing = (
            True  # Reuse the marked-key rendering, with no input filter.
        )
        self.board.setFocusPolicy(Qt.NoFocus)
        self.board.setAccessibleName("点击选择键位，蓝框表示选中，绿色表示已编辑")
        self.board.setMinimumHeight(147)
        layout.addWidget(self.board, 5)
        self.kind = _combo(
            "映射类型",
            {
                "key": "单键",
                "chord": "组合键",
                "media": "多媒体",
                "macro": "宏",
                "disabled": "禁用",
            },
        )
        self.target = _combo("目标按键", TARGETS)
        self.target.setMinimumWidth(125)
        self.media = _combo("多媒体功能", MEDIA)
        self.media.setMinimumWidth(137)
        self.macro = _combo("已保存的宏", {})
        self.macro.setMinimumWidth(164)
        self.modifiers = {mod: QCheckBox(mod) for mod in MODIFIERS}
        self.quick = _button("快捷操作", self._show_controls, "choice")
        self.quick.setCheckable(True)
        self.quick.setToolTip("搜索多媒体、办公、系统快捷键和已保存的宏")
        self.assign = _button("设为映射", self._apply, "main")
        self.target_hint = _label("点击下方目标键，自动保存", "editorNote")
        self.target_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        target_row = _row(
            self.quick,
            self.kind,
            *self.modifiers.values(),
            self.target,
            self.media,
            self.macro,
            self.target_hint,
            self.count,
            self.assign,
        )
        target_row.setStretchFactor(self.target_hint, 1)
        layout.addLayout(target_row)
        self.virtual = VirtualKeyboard()
        self.actions = QuickActions()
        self.actions.picked.connect(self._pick_action)
        layout.addWidget(self.virtual, 3)
        layout.addWidget(self.actions, 3)
        self.virtual.keyClicked.connect(self._pick_target)
        self.target.currentIndexChanged.connect(self._preview_target)
        for check in self.modifiers.values():
            check.toggled.connect(self._preview_target)
        self.board.activity.connect(self._click)
        self.source.currentIndexChanged.connect(self.reload)
        self.layer.currentChanged.connect(self.reload)
        self.kind.currentIndexChanged.connect(self._show_controls)
        self.reload()

    def _click(self, idx, _label):
        self.source.setCurrentIndex(self.source.findData(idx))

    def _pick_action(self, binding):
        if self.quick.isChecked() and self.source.currentData() != FN_INDEX:
            self._update(binding)

    def _pick_target(self, idx):
        if idx not in TARGETS or self.source.currentData() == FN_INDEX:
            return
        kind = self.kind.currentData()
        if kind not in ("key", "chord"):
            return
        if kind == "chord":
            mod = BY_ID[idx].label
            if mod in self.modifiers:
                self.modifiers[mod].toggle()
                return
            if not any(check.isChecked() for check in self.modifiers.values()):
                self.editor.notice("请先点选 Ctrl、Shift、Alt 或 Win，再选主键", True)
                return
        self.target.setCurrentIndex(self.target.findData(idx))
        self._apply()

    def _preview_target(self):
        kind = self.kind.currentData()
        enabled = self.source.currentData() != FN_INDEX and kind in ("key", "chord")
        self.virtual.set_selected(self.target.currentData() if enabled else None)
        mods = {name for name, check in self.modifiers.items() if check.isChecked()}
        self.virtual.set_highlights(
            {idx for idx, key in BY_ID.items() if key.label in mods}
            if enabled and kind == "chord"
            else ()
        )

    def _check(self):
        dialog = _MappingCheck(
            self,
            self.editor.plan,
            self.layer.currentData(),
            self.source.currentData(),
            self.summary.toolTip(),
        )
        dialog.exec()
        dialog.deleteLater()

    def _show_controls(self):
        kind = self.kind.currentData()
        reserved = self.source.currentData() == FN_INDEX
        self.quick.setEnabled(not reserved)
        quick = self.quick.isChecked() and not reserved
        self.quick.setText("返回手动映射" if quick else "快捷操作")
        self.actions.setEnabled(quick)
        self.kind.setVisible(not quick)
        self.assign.setVisible(not quick)
        self.virtual.setEnabled(not reserved)
        if reserved:
            hint = "Fn 由键盘处理，请切换 Fn 层"
        elif quick:
            hint = "点击下方操作，自动保存到本地"
        elif kind == "chord":
            hint = "先修饰键，后主键"
        elif kind == "key":
            hint = "点击下方目标键，自动保存"
        else:
            hint = ""
        self.target_hint.setText(hint)
        self.target_hint.setToolTip(hint)
        self._preview_target()
        # Hide obsolete controls first so switching modes cannot enlarge the window.
        controls = {
            self.virtual: not quick and kind in ("key", "chord"),
            self.actions: quick,
            self.count: quick or kind != "chord",
            self.target: not quick and kind in ("key", "chord"),
            self.media: not quick and kind == "media",
            self.macro: not quick and kind == "macro",
            **{
                check: not quick and kind == "chord"
                for check in self.modifiers.values()
            },
        }
        for visible in (False, True):
            for widget, show in controls.items():
                if show == visible:
                    widget.setVisible(show)
        self.assign.setEnabled(
            self.source.currentData() != FN_INDEX
            and (kind != "macro" or self.macro.count() > 0)
        )

    def refresh_macros(self, renamed=None):
        self.actions.set_macros(self.editor.plan["macros"])
        choice = self.macro.currentData()
        if renamed and choice == renamed[0]:
            choice = renamed[1]
        self.macro.clear()
        self.macro.setPlaceholderText("请先编辑并保存宏")
        for name in self.editor.plan["macros"]:
            self.macro.addItem(name, name)
        if self.macro.count():
            self.macro.setCurrentIndex(max(0, self.macro.findData(choice)))
        self._show_controls()
        self._describe()

    def _describe(self):
        idx = self.source.currentData()
        layer = self.layer.currentData()
        entries = self.editor.plan["layers"][layer]
        self.board.show_layer(layer, entries)
        self.summary.setToolTip(mapping_text(idx, layer, entries.get(str(idx))))
        self._fit_summary()

    def _fit_summary(self):
        self.summary.setText(
            self.summary.fontMetrics().elidedText(
                self.summary.toolTip(), Qt.ElideRight, self.summary.width()
            )
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_summary()

    def reload(self):
        idx = self.source.currentData()
        entries = self.editor.plan["layers"][self.layer.currentData()]
        self.board.selected = idx
        self.count.setText(f"绿色已改 {len(entries)} 键")
        self.check.setEnabled(idx != FN_INDEX and not self.editor.load_failed)
        self.reset_layer.setEnabled(bool(entries))
        binding = entries.get(str(idx), {})
        self.reset.setEnabled(bool(binding))
        self.kind.setCurrentIndex(self.kind.findData(binding.get("type", "key")))
        self.refresh_macros()
        target = binding.get("target", idx)
        self.target.setCurrentIndex(max(0, self.target.findData(target)))
        self.media.setCurrentIndex(max(0, self.media.findData(target)))
        if binding.get("type") == "macro":
            self.macro.setCurrentIndex(self.macro.findData(target))
        for mod, check in self.modifiers.items():
            check.setChecked(mod in binding.get("modifiers", []))
        for widget in (
            self.kind,
            self.target,
            self.media,
            self.macro,
            *self.modifiers.values(),
        ):
            widget.setEnabled(idx != FN_INDEX)
        self._show_controls()

    def _apply(self):
        kind = self.kind.currentData()
        binding = {"type": kind}
        if kind != "disabled":
            selector = {"media": self.media, "macro": self.macro}.get(kind, self.target)
            binding["target"] = selector.currentData()
        if kind == "chord":
            binding["modifiers"] = [
                k for k, v in self.modifiers.items() if v.isChecked()
            ]
        if (
            kind == "key"
            and self.layer.currentData() == "base"
            and binding["target"] == self.source.currentData()
        ):
            self._reset_one()
            return
        self._update(binding)

    def _reset_one(self):
        self._update(None)

    def _reset_layer(self):
        if _confirm(self, "清除本层所有本地映射？其他层和宏会保留。"):
            self._update(None, whole_layer=True)

    def _update(self, binding, whole_layer=False):
        updated = deepcopy(self.editor.plan)
        entries = updated["layers"][self.layer.currentData()]
        source = str(self.source.currentData())
        if whole_layer:
            entries.clear()
        elif binding is None:
            entries.pop(source, None)
        else:
            entries[source] = binding
        if self.editor.commit(
            updated, "已恢复本地映射" if binding is None else "已保存本地映射"
        ):
            self.reload()


class _BatchDelay(QDialog):
    """Change waits in the macro draft after an explicit scope selection."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("批量延时")
        layout = _column(self, 16)
        self.scope = _combo(
            "应用范围", {"up": "松开后", "down": "按下后", "all": "全部动作后"}
        )
        self.scope.setMinimumWidth(126)
        self.wait = QSpinBox()
        self.wait.setAccessibleName("统一延时（毫秒）")
        self.wait.setRange(0, MAX_DELAY)
        self.wait.setSuffix(" ms")
        self.wait.setValue(parent.delay.value())
        self.wait.setButtonSymbols(QSpinBox.PlusMinus)
        layout.addLayout(_row(self.scope, self.wait))
        self.summary = _label("")
        layout.addWidget(self.summary)
        self.apply = _button("更新草稿", self.accept, "main")
        layout.addLayout(_row(None, _button("取消", self.reject), self.apply))
        self.scope.currentIndexChanged.connect(self._preview)
        self.wait.valueChanged.connect(self._preview)
        self._preview()

    def _preview(self):
        scope = self.scope.currentData()
        self.matches = [
            step for step in self.parent().steps if scope in ("all", step["action"])
        ]
        self.apply.setEnabled(bool(self.matches))
        self.summary.setText(
            f"将 {len(self.matches)} 步的等待时间改为 {self.wait.value()} ms"
        )


class _Macros(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        center = QHBoxLayout(self)
        center.setContentsMargins(0, 0, 0, 0)
        panel = QWidget()
        panel.setMaximumWidth(1360)
        center.addWidget(panel)
        layout = _column(panel)
        self.selector = _combo("已保存的宏", {})
        self.selector.setMinimumWidth(176)
        self.selector.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.remove_macro = _button("删除宏", self._delete_macro)
        self.batch = _button("批量延时", self._batch_delay)
        self.batch.setToolTip("按下、松开或全部动作后统一等待时间，仅修改当前草稿")
        layout.addLayout(
            _row(
                self.selector,
                _button("新建宏", self._new),
                self.batch,
                self.remove_macro,
                _button("保存宏", self._save, "main"),
            )
        )
        self.name = QLineEdit()
        self.name.setPlaceholderText("输入宏名称")
        self.name.setAccessibleName("宏名称")
        self.name.setMaxLength(32)
        self.repeat = QSpinBox()
        self.repeat.setButtonSymbols(QSpinBox.PlusMinus)
        self.repeat.setRange(1, MAX_REPEAT)
        self.repeat.setAccessibleName("宏循环次数")
        self.repeat.setSuffix(" 次")
        layout.addLayout(_row(_label("名称"), self.name, _label("循环"), self.repeat))
        self.events = QListWidget()
        self.events.setAccessibleName("宏动作序列")
        self.events.setMinimumHeight(86)
        self.events.setUniformItemSizes(True)
        self.empty = _label("点击下方虚拟键帽，开始编排动作")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setAttribute(Qt.WA_TransparentForMouseEvents)
        _column(self.events.viewport()).addWidget(self.empty)
        layout.addWidget(self.events, 2)
        self.report = _label("", "editorNote")
        self.report.setWordWrap(True)
        self.report.setMaximumHeight(45)
        self.report.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.move_up = _button("上移", lambda: self._move(-1))
        self.move_down = _button("下移", lambda: self._move(1))
        self.delete_step = _button("删除动作", self._delete_step)
        self.deselect = _button("取消选择", self._deselect)
        self.deselect.setToolTip("取消当前行的选择，恢复点击键帽直接追加动作")
        report_row = _row(
            self.report, self.move_up, self.move_down, self.delete_step, self.deselect
        )
        report_row.setStretch(0, 1)
        layout.addLayout(report_row)

        self.action = _combo("动作", {"tap": "点按", "down": "按下", "up": "松开"})
        self.action.setToolTip("点按会拆为按下、等待 40 ms、松开")
        self.key_label = _label("", "sub")
        self.key_label.setMinimumWidth(108)
        self.key_label.setAlignment(Qt.AlignCenter)
        self.key_label.setAccessibleName("动作按键")
        self.selection_hint = _label("", "editorNote")
        self.selection_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.delay = QSpinBox()
        self.delay.setButtonSymbols(QSpinBox.PlusMinus)
        self.delay.setAccessibleName("动作后延时（毫秒）")
        self.delay.setRange(0, MAX_DELAY)
        self.delay.setSuffix(" ms")
        self.delay.setMinimumWidth(110)
        self.append_step = _button("追加", self._append)
        self.replace_step = _button("替换选中", self._replace)
        edit_row = _row(
            self.action,
            self.key_label,
            _label("动作后等待"),
            self.delay,
            self.selection_hint,
            self.append_step,
            self.replace_step,
        )
        edit_row.setStretch(4, 1)
        layout.addLayout(edit_row)
        self.virtual = VirtualKeyboard()
        self.virtual.setAccessibleName("宏动作键盘")
        self.virtual.setAccessibleDescription(
            "未选择步骤时点击键帽追加动作。选中步骤后先选键帽，再点替换选中。"
        )
        self.virtual.setMaximumHeight(456)
        self.virtual.keyClicked.connect(self._pick_key)
        layout.addWidget(self.virtual, 3)
        self.selector.activated.connect(self._select)
        self.events.currentRowChanged.connect(self._select_step)
        self.repeat.valueChanged.connect(self._validate)
        self.reload()

    def reload(self, selected=None):
        self.current = selected
        self.selector.clear()
        self.selector.addItem("新宏草稿", None)
        for name in self.editor.plan["macros"]:
            self.selector.addItem(name, name)
        self.selector.setCurrentIndex(
            self.selector.findData(selected) if selected else 0
        )
        self.remove_macro.setEnabled(selected is not None)
        macro = self.editor.plan["macros"].get(selected, {"repeat": 1, "events": []})
        self.name.setText(selected or "")
        self.steps = deepcopy(macro["events"])
        self.repeat.setValue(macro["repeat"])
        self.action.setCurrentIndex(0)
        self._set_key(56)
        self.delay.setValue(50)
        self._render()

    def _draft(self):
        return {"repeat": self.repeat.value(), "events": self.steps}

    def _select(self, index):
        name = self.selector.itemData(index)
        if self.current == name:
            return
        previous = self.editor.plan["macros"].get(
            self.current, {"repeat": 1, "events": []}
        )
        dirty = self.name.text() != (self.current or "") or self._draft() != previous
        if dirty and not _confirm(self, "切换宏会丢弃当前未保存的宏草稿，继续吗？"):
            self.selector.setCurrentIndex(
                self.selector.findData(self.current) if self.current else 0
            )
            return
        self.reload(name)

    def _new(self):
        if self.current is None:
            if (self.name.text() or self.steps) and not _confirm(
                self, "清空当前宏草稿？"
            ):
                return
            self.reload()
        else:
            self._select(0)

    def _save(self):
        name = self.name.text().strip()
        try:
            updated = edit_macro(self.editor.plan, self.current, name, self._draft())
        except ValueError as exc:
            self.editor.notice(str(exc), True)
            return
        if self.editor.commit(updated, "已保存本地宏，可在键位页分配"):
            self.editor.keys.refresh_macros((self.current, name))
            self.reload(name)

    def _delete_macro(self):
        try:
            updated = edit_macro(self.editor.plan, self.current, self.current, None)
        except ValueError as exc:
            self.editor.notice(str(exc), True)
            return
        if _confirm(
            self, f"从本地方案中删除“{self.current}”及其草稿？"
        ) and self.editor.commit(updated, "已删除本地宏"):
            self.editor.keys.refresh_macros()
            self.reload()

    def _set_key(self, key):
        self.virtual.set_selected(key)
        self.key_label.setText(TARGETS[key])

    def _pick_key(self, key):
        if key not in TARGETS:
            return
        self._set_key(key)
        if self.events.currentRow() < 0:
            self._append()

    def _deselect(self):
        self.events.setCurrentRow(-1)
        self.action.setCurrentIndex(self.action.findData("tap"))

    def _select_step(self, row):
        selected = 0 <= row < len(self.steps)
        self.move_up.setEnabled(selected and row > 0)
        self.move_down.setEnabled(selected and row + 1 < len(self.steps))
        for button in (self.delete_step, self.deselect, self.replace_step):
            button.setEnabled(selected)
        self.selection_hint.setText(
            f"第 {row + 1} 步 · 选键后替换" if selected else "点击键帽直接追加"
        )
        if selected:
            step = self.steps[row]
            self.action.setCurrentIndex(self.action.findData(step["action"]))
            self._set_key(step["key"])
            self.delay.setValue(step["after_ms"])
        # Green marks keys held by the draft before the selected action.
        held = set()
        for step in self.steps[:row] if selected else self.steps:
            if step["action"] == "down":
                held.add(step["key"])
            else:
                held.discard(step["key"])
        self.virtual.set_highlights(held)

    def _batch_delay(self):
        dialog = _BatchDelay(self)
        if dialog.exec():
            for step in dialog.matches:
                step["after_ms"] = dialog.wait.value()
            self._render(self.events.currentRow())
        dialog.deleteLater()

    def _render(self, row=-1):
        self.empty.setVisible(not self.steps)
        self.batch.setEnabled(bool(self.steps))
        with QSignalBlocker(self.events):
            self.events.clear()
            for index, step in enumerate(self.steps, 1):
                action = "↓  按下" if step["action"] == "down" else "↑  松开"
                self.events.addItem(
                    f"{index:03}      {action}    {TARGETS[step['key']]}     ·     等待 {step['after_ms']} ms"
                )
            self.events.setCurrentRow(row)
        self._select_step(row)
        if row < 0:
            self.events.scrollToBottom()
        self._validate()

    def _validate(self):
        if not self.steps:
            text = f"点按持续 40 ms  ·  每个宏最多 {MAX_EVENTS} 步"
        else:
            try:
                validate_macro(self._draft())
                total = (
                    sum(step["after_ms"] for step in self.steps) * self.repeat.value()
                )
                text = f"按下和松开已配对  ·  {len(self.steps)} / {MAX_EVENTS} 步  ·  总延时 {total} ms"
            except ValueError as exc:
                text = str(exc)
        self.report.setText(text)
        self.report.setToolTip(text)

    def _append(self):
        self._insert(len(self.steps), 0)

    def _replace(self):
        if self.events.currentRow() >= 0:
            self._insert(self.events.currentRow(), 1)

    def _insert(self, row, remove):
        action = self.action.currentData()
        key = self.virtual.selected
        new = [{"key": key, "action": action, "after_ms": self.delay.value()}]
        if action == "tap":
            new[0]["action"] = "up"
            new.insert(0, {"key": key, "action": "down", "after_ms": 40})
        if len(self.steps) + len(new) - remove > MAX_EVENTS:
            self.editor.notice(f"每个本地宏最多 {MAX_EVENTS} 步", True)
            return
        self.steps[row : row + remove] = new
        self._render(row if remove else -1)

    def _delete_step(self):
        row = self.events.currentRow()
        if row >= 0:
            del self.steps[row]
            self._render(min(row, len(self.steps) - 1))

    def _move(self, offset):
        row = self.events.currentRow()
        dest = row + offset
        if row >= 0 and 0 <= dest < len(self.steps):
            self.steps.insert(dest, self.steps.pop(row))
            self._render(dest)


class _Settings(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        layout = _column(self)
        panel = _panel(layout)
        panel.addWidget(_label("休眠与响应", "sub"))
        self.options = {}
        sleep = {n: f"{n} 分钟" if n else "不休眠" for n in SLEEP_MINUTES}
        response = {n: f"第 {n} 档" for n in LEVELS}
        for field, label, choices in (
            ("sleep_minutes", "静置休眠", sleep),
            ("response_level", "按键响应", response),
        ):
            box = _combo(label, {None: "未设置", **choices})
            box.setMinimumWidth(130)
            self.options[field] = box
            panel.addLayout(_row(_label(label, ""), None, box))
        panel.addWidget(
            _label("响应档位越高，延时越长。出现连击时可考虑提高档位。", "small")
        )
        panel = _panel(layout)
        panel.addWidget(_label("锁键", "sub"))
        for field, label in LOCKS.items():
            box = _combo(label, {None: "未设置", True: "是", False: "否"})
            box.setMinimumWidth(130)
            self.options[field] = box
            panel.addLayout(_row(_label(label, ""), None, box))
        layout.addStretch()
        layout.addLayout(
            _row(
                _label("未设置的项目不会写入本地方案。"),
                None,
                _button("撤销编辑", self.reload),
                _button("保存设置", self._save, "main"),
            )
        )
        self.reload()

    def reload(self):
        for key, box in self.options.items():
            value = self.editor.plan["settings"].get(key)
            box.setCurrentIndex(0 if value is None else box.findData(value))

    def _save(self):
        updated = deepcopy(self.editor.plan)
        updated["settings"] = {
            field: box.currentData()
            for field, box in self.options.items()
            if box.currentIndex() != 0
        }
        self.editor.commit(updated, "已保存本地设备设置")


class _Original(QWidget):
    def __init__(self):
        super().__init__()
        layout = _column(self)
        self.profiles = []
        self.left = _combo("第一份原厂档案", {})
        self.right = _combo("第二份原厂档案", {})
        for box in (self.left, self.right):
            box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            box.currentIndexChanged.connect(self._render)
        self.diff = QCheckBox("只看差异")
        self.diff.toggled.connect(self._render)
        layout.addLayout(
            _row(
                self.left,
                _label("与"),
                self.right,
                self.diff,
                _button("重新读取", self.reload),
            )
        )
        self.status = _label("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["原厂软件字段", "档案 A", "档案 B"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setShowGrid(False)
        layout.addWidget(self.table, 1)
        note = _label(
            "只读原厂本地数据库，数值按原始记录显示。— 表示无记录。"
            "映射列依次为布局值、宏类型和三个宏参数。",
            "small",
        )
        note.setWordWrap(True)
        layout.addWidget(note)

    def reload(self):
        self.profiles = []
        self.left.clear()
        self.right.clear()
        self.table.setRowCount(0)
        try:
            self.profiles = read_original(_default_db_path())
        except (OSError, sqlite3.Error, ValueError):
            self.status.setText(
                "无法读取原厂配置库。请确认原厂软件已建立档案，稍后可重新读取。"
            )
            return
        if not self.profiles:
            self.status.setText("原厂配置库暂无档案。")
            return
        for profile in self.profiles:
            name = f"{profile['id']} · {profile['name']}" + (
                "（活动）" if profile["active"] else ""
            )
            self.left.addItem(name)
            self.right.addItem(name)
        active = next((i for i, p in enumerate(self.profiles) if p["active"]), 0)
        self.left.setCurrentIndex(active)
        self.right.setCurrentIndex((active + 1) % len(self.profiles))
        self._render()

    def _render(self):
        a, b = self.left.currentIndex(), self.right.currentIndex()
        if min(a, b) < 0 or not self.profiles:
            return
        rows = compare_original(self.profiles[a], self.profiles[b])
        different = [row for row in rows if row[1] != row[2]]
        self.status.setText(
            f"{len(different)} 项差异 · 金色表示记录不同，空档案不会推算成默认值。"
        )
        if self.diff.isChecked():
            rows = different
        self.table.setRowCount(len(rows))
        for r, values in enumerate(rows):
            for col, value in enumerate(values):
                item = QTableWidgetItem("—" if value is None else str(value))
                if values[1] != values[2]:
                    item.setForeground(QColor("#ffda63"))
                item.setToolTip(item.text())
                self.table.setItem(r, col, item)


class KeyEditor(QWidget):
    """Independent local profile workspace embedded in the main Studio stack."""

    _HELP = (
        "上方选原键，下方选目标键。单键层点回原键即可恢复。",
        "绿色表示按住的键。保存后可到「键位映射」分配宏。",
        "此页仅编辑本地方案中的设备设置。",
        "只读查看和比较原厂软件保存的档案。",
    )

    def __init__(self, folder: Path, parent=None):
        super().__init__(parent)
        self.path = Path(folder) / "key-editor.json"
        self.setStyleSheet(_STYLE)
        layout = _column(self)
        self.status = _label("", "editorStatus")
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.plan = empty_plan()
        self.load_failed = False
        try:
            self.plan = load_plan(self.path)
        except FileNotFoundError:
            self.notice(self._HELP[0])
        except (OSError, ValueError):
            self.load_failed = True
            self.notice("方案读取失败，已保护原文件。请检查 key-editor.json", True)
        else:
            self.notice("已载入本地方案")

        self.pages = QStackedWidget()
        self.keys = _Keys(self)
        self.macros = _Macros(self)
        self.settings = _Settings(self)
        self.original = _Original()
        self.tabs = QButtonGroup(self)
        tabs = _row()
        for index, (title, page) in enumerate(
            (
                ("键位映射", self.keys),
                ("宏编辑", self.macros),
                ("设备设置", self.settings),
                ("原厂档案", self.original),
            )
        ):
            tab = QPushButton(title)
            tab.setCheckable(True)
            tab.setObjectName("choice")
            tab.setCursor(Qt.PointingHandCursor)
            self.tabs.addButton(tab, index)
            tabs.addWidget(tab)
            self.pages.addWidget(page)
        self.tabs.button(0).setChecked(True)
        self.tabs.idClicked.connect(self.pages.setCurrentIndex)
        self.pages.currentChanged.connect(self._page_changed)
        tabs.addStretch()
        tabs.addWidget(_button("导入", self._import))
        tabs.addWidget(_button("导出备份", self._export))
        layout.addLayout(tabs)
        layout.addWidget(self.pages, 1)
        layout.addLayout(_row(_label("仅本地 · 不写入键盘", "editorNote"), self.status))

    def set_finish(self, name: str):
        self.keys.board.finish = FINISHES[name]
        self.keys.board.update()

    def _page_changed(self, index):
        if self.status.text() in self._HELP or self.status.text() == "已载入本地方案":
            self.notice(self._HELP[index])
        if self.pages.widget(index) is self.original and not self.original.profiles:
            self.original.reload()

    def notice(self, message, error=False):
        self.status.setText(message)
        self.status.setToolTip(message)
        self.status.setStyleSheet("color:#ff9e92;" if error else "")

    def commit(self, updated, message):
        if self.load_failed:
            self.notice(
                "原文件读取异常，未覆盖。请移走或修复 key-editor.json 后重启。", True
            )
            return False
        try:
            save_plan(self.path, updated)
        except (OSError, ValueError) as exc:
            self.notice(f"未保存 · {exc}", True)
            return False
        self.plan = updated
        self.notice(message)
        return True

    def _export(self):
        name, _ = QFileDialog.getSaveFileName(
            self, "导出已保存的本地方案", "FIRE-100-按键方案.json", "JSON (*.json)"
        )
        if not name:
            return
        try:
            path = Path(name)
            if path.resolve() == self.path.resolve():
                raise ValueError("请选择本地方案文件以外的路径")
            save_plan(path, self.plan)
        except (OSError, ValueError) as exc:
            self.notice(f"导出失败 · {exc}", True)
            return
        self.notice("已导出已保存的映射、宏和设备设置，不含草稿和原厂档案")

    def _import(self):
        if self.load_failed:
            self.notice("请移走或修复读取异常的 key-editor.json 后重启。", True)
            return
        name, _ = QFileDialog.getOpenFileName(self, "导入本地方案", "", "JSON (*.json)")
        if not name:
            return
        try:
            plan = load_plan(Path(name))
            count = sum(map(len, plan["layers"].values()))
            if not _confirm(
                self,
                f"导入 {count} 个映射、{len(plan['macros'])} 个宏和 "
                f"{len(plan['settings'])} 项设置？\n这会替换本地方案并清除未保存的草稿。"
                "\n当前已保存的方案将备份为 key-editor.previous.json。",
            ):
                return
            save_plan(self.path.with_name("key-editor.previous.json"), self.plan)
        except (OSError, ValueError) as exc:
            self.notice(f"导入失败 · {exc}", True)
            return
        if self.commit(plan, "本地方案已导入，旧方案已备份到 key-editor.previous.json"):
            self.keys.reload()
            self.macros.reload()
            self.settings.reload()
