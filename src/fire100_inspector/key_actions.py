"""Searchable local actions and labels for the FIRE-100 mapping board."""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .editor_data import FN_INDEX, KEY_NAMES, MEDIA, TARGETS
from .manual_data import FN_HINTS

# Preserve the physical legends for keys without a documented Fn function.
FN_CAPS = {
    1: "重置",
    19: "2.4G",
    20: "BT1",
    21: "BT2",
    22: "BT3",
    117: "滚锁",
    120: "暂停",
    37: "换色",
    92: "锁 Win",
    103: "开关屏",
    118: "左选",
    121: "右选",
    85: "确认 / 返回",
    67: "灯效",
    101: "亮+",
    100: "亮−",
    99: "速−",
    102: "速+",
}
_BT = "M5 6l14 12-7 5V1l7 5L5 18"
_SUN = "M12 1v3m0 16v3M1 12h3m16 0h3M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2M6 12a6 6 0 1 0 12 0a6 6 0 1 0-12 0"
FN_SYMBOLS = {
    1: "M3 4v6h6M3 10a9 9 0 1 1 1 8",
    19: "M2 8Q12-1 22 8M5 12q7-6 14 0M8 16q4-4 8 0M12 20h.1",
    20: _BT,
    21: _BT,
    22: _BT,
    117: "M5 3h14v18H5zM9 14l3 3 3-3M12 7v10",
    120: "M8 4v16M16 4v16",
    37: "M12 2Q4 11 4 14a8 8 0 0 0 16 0Q20 11 12 2zM8 14q0 3 3 4",
    92: "M5 10h14v11H5zM8 10V6a4 4 0 1 1 8 0v4m-4 5v2",
    103: "M2 4h20v13H2zM12 17v4M8 21h8",
    118: "M15 4l-8 8 8 8",
    121: "M9 4l8 8-8 8",
    85: "M3 12l6 6L21 5",
    67: "M8 16Q1 8 8 4a7 7 0 0 1 9 10l-2 2zM9 20h6",
    101: _SUN + "M9 12h6m-3-3v6",
    100: _SUN + "M9 12h6",
    99: "M11 5l-7 7 7 7M20 5l-7 7 7 7",
    102: "M4 5l7 7-7 7M13 5l7 7-7 7",
}

_SPEAKER = "M3 9h4l5-5v16l-5-5H3z"
_MEDIA_PATHS = {
    "play_pause": "M3 5l10 7-10 7z M16 5v14 M21 5v14",
    "stop": "M5 5h14v14H5z",
    "previous": "M5 5v14M19 5L8 12l11 7z",
    "next": "M19 5v14M5 5l11 7-11 7z",
    "volume_up": _SPEAKER + "M16 12h6 M19 9v6",
    "volume_down": _SPEAKER + "M16 12h6",
    "mute": _SPEAKER + "M16 9l6 6M16 15l6-6",
}
_OFFICE = {
    "复制": "Ctrl+C",
    "粘贴": "Ctrl+V",
    "剪切": "Ctrl+X",
    "撤销": "Ctrl+Z",
    "重做": "Ctrl+Y",
    "全选": "Ctrl+A",
    "保存": "Ctrl+S",
    "查找": "Ctrl+F",
    "打印": "Ctrl+P",
    "新建": "Ctrl+N",
    "打开": "Ctrl+O",
    "关闭标签": "Ctrl+W",
    "新标签": "Ctrl+T",
    "重开标签": "Ctrl+Shift+T",
}
_SYSTEM = {
    "显示桌面": "Win+D",
    "文件管理": "Win+E",
    "系统设置": "Win+I",
    "切换窗口": "Alt+Tab",
    "任务视图": "Win+Tab",
    "截屏": "Shift+Win+S",
    "任务管理": "Ctrl+Shift+Esc",
    "锁屏": "Win+L",
}
_TARGET_BY_NAME = {name: key for key, name in TARGETS.items()}
_CHORD_LABELS = {combo: name for name, combo in {**_OFFICE, **_SYSTEM}.items()}


def mapping_text(index, layer, binding):
    prefix = "Fn + " if layer == "fn" and index != FN_INDEX else ""
    if index == FN_INDEX:
        text = "固件保留键，请在上方切换 Fn 层"
    elif not binding:
        text = (
            "原功能 · " + FN_HINTS.get(index, "未标注") if layer == "fn" else "原键位"
        )
    elif binding["type"] == "disabled":
        text = "已禁用"
    elif binding["type"] == "media":
        text = MEDIA[binding["target"]]
    elif binding["type"] == "macro":
        text = "宏 · " + binding["target"]
    else:
        text = " + ".join([*binding.get("modifiers", []), TARGETS[binding["target"]]])
    return f"{prefix}{KEY_NAMES[index]}   →   {text}"


def mapping_caption(binding):
    kind = binding["type"]
    if kind == "disabled":
        return "禁用"
    target = binding["target"]
    if kind == "media":
        return "播放" if target == "play_pause" else MEDIA[target].replace(" ", "")
    if kind == "macro":
        return "宏·" + target
    name = TARGETS[target].replace("小键盘 ", "N").replace(" ", "")
    if kind == "chord":
        combo = "+".join([*binding["modifiers"], name])
        return _CHORD_LABELS.get(combo, combo)
    return name


def _actions(macros):
    for name, label in MEDIA.items():
        yield "多媒体", label, {"type": "media", "target": name}
    for group, choices in (("办公", _OFFICE), ("系统", _SYSTEM)):
        for title, combo in choices.items():
            *modifiers, key = combo.split("+")
            yield (
                group,
                f"{title}    {combo}",
                {
                    "type": "chord",
                    "target": _TARGET_BY_NAME[key],
                    "modifiers": modifiers,
                },
            )
    for name in macros:
        yield "宏", name, {"type": "macro", "target": name}


def _media_icon(action):
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<path fill="none" stroke="#ffda63" stroke-width="2" stroke-linejoin="round" '
        f'stroke-linecap="round" d="{_MEDIA_PATHS[action]}"/></svg>'
    )
    pm = QPixmap(36, 36)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


class _ActionList(QListWidget):
    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = self.viewport().width()
        if width < 100:
            return
        cell = QSize(width // max(1, width // 200), 38)
        if self.gridSize() != cell:
            self.setGridSize(cell)
            for i in range(self.count()):
                self.item(i).setSizeHint(cell)


class QuickActions(QWidget):
    """Keyboard-accessible catalogue. Selection alone never changes a binding."""

    picked = Signal(dict)
    groups = ("全部", "多媒体", "办公", "系统", "宏")

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.categories = QButtonGroup(self)
        for index, title in enumerate(self.groups):
            tab = QPushButton(title)
            tab.setObjectName("choice")
            tab.setCursor(Qt.PointingHandCursor)
            tab.setCheckable(True)
            self.categories.addButton(tab, index)
            row.addWidget(tab)
        self.categories.button(0).setChecked(True)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索操作、组合键或宏名")
        self.search.setAccessibleName("搜索快捷操作")
        self.search.setClearButtonEnabled(True)
        row.addWidget(self.search, 1)
        layout.addLayout(row)
        self.results = _ActionList()
        self.results.setObjectName("actionList")
        self.results.setAccessibleName("快捷操作，点击或按回车保存到本地")
        self.results.setFlow(QListView.LeftToRight)
        self.results.setWrapping(True)
        self.results.setResizeMode(QListView.Adjust)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.results.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.results.setGridSize(QSize(202, 38))
        self.results.setCursor(Qt.PointingHandCursor)
        layout.addWidget(self.results, 1)
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.empty, 1)
        self.categories.idClicked.connect(self._filter)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._choose_current)
        self.results.itemClicked.connect(self._pick)
        for key in (Qt.Key_Return, Qt.Key_Enter):
            shortcut = QShortcut(QKeySequence(key), self.results)
            shortcut.setContext(Qt.WidgetShortcut)
            shortcut.activated.connect(self._choose_current)
        self._macros = None

    def set_macros(self, macros):
        if self._macros == tuple(macros):
            return
        self._macros = tuple(macros)
        self.results.clear()
        for group, label, binding in _actions(macros):
            item = QListWidgetItem(label)
            item.setSizeHint(self.results.gridSize())
            item.setData(Qt.UserRole, binding)
            item.setData(Qt.UserRole + 1, group)
            item.setToolTip(f"{group} · {label}")
            if group == "多媒体":
                item.setIcon(_media_icon(binding["target"]))
            self.results.addItem(item)
        self._filter()

    def _filter(self):
        group = self.groups[self.categories.checkedId()]
        query = "".join(self.search.text().casefold().split())
        first = -1
        for index in range(self.results.count()):
            item = self.results.item(index)
            matches = group == "全部" or group == item.data(Qt.UserRole + 1)
            matches = matches and query in "".join(item.text().casefold().split())
            item.setHidden(not matches)
            if matches and first == -1:
                first = index
        self.results.setCurrentRow(first)
        if not query:
            self.results.clearSelection()
        self.results.scrollToTop()
        self.results.setVisible(first != -1)
        self.empty.setVisible(first == -1)
        self.empty.setText(
            "请先在「宏编辑」中保存宏"
            if group == "宏" and not self._macros
            else "没有匹配项，试试其他分类或关键词"
        )

    def _choose_current(self):
        if self.search.text().strip() or self.results.hasFocus():
            self._pick(self.results.currentItem())

    def _pick(self, item):
        if item and not item.isHidden() and self.isEnabled():
            self.picked.emit(item.data(Qt.UserRole))
