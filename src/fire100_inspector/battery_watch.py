"""Battery observations supplied by Studio. No device I/O, polling or timers."""

import json
from time import time

from PySide6.QtCore import QDateTime, QObject, QSettings, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

_SOURCES = ("2.4G", "BT1", "BT2", "BT3")
_THRESHOLDS = (0, 10, 15, 20, 25, 30)
_LIMIT = 120
_HISTORY = "battery/history-v1"
_ALERT = "battery/threshold"


def _valid(source, level):
    # The receiver uses 0 for unavailable. Windows may report a real 0%.
    return (
        source in _SOURCES
        and type(level) is int
        and (1 if source == "2.4G" else 0) <= level <= 100
    )


def _history(raw):
    if not isinstance(raw, str) or len(raw) > 16384:
        return []
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        return []
    if not isinstance(data, list):
        return []
    return [
        tuple(row)
        for row in data[-_LIMIT:]
        if isinstance(row, list)
        and len(row) == 3
        and type(row[0]) is int
        and 0 < row[0] < 253402300800
        and _valid(row[1], row[2])
    ]


class BatteryWatch(QObject):
    changed = Signal()

    def __init__(self, prefs: QSettings):
        super().__init__()
        self.prefs = prefs
        self.records = _history(prefs.value(_HISTORY))
        self._last = self.records[-1] if self.records else None
        self.current = None
        saved = str(prefs.value(_ALERT, 0))
        self.threshold = next((n for n in _THRESHOLDS if str(n) == saved), 0)
        self._notified = set()

    def set_threshold(self, value):
        if (
            type(value) is not int
            or value not in _THRESHOLDS
            or self.threshold == value
        ):
            return
        self.threshold = value
        self.prefs.setValue(_ALERT, value)
        self._notified.clear()
        self.changed.emit()

    def clear(self):
        self.records.clear()
        self.prefs.remove(_HISTORY)
        # Don't recreate a deleted row or repeat an alert on the very next scan.
        self.changed.emit()

    def observe(self, source: str, level: int | None) -> str:
        if not _valid(source, level):
            if self.current is not None:
                self.current = None
                self.changed.emit()
            return ""

        now = int(time())
        reading = (source, level)
        changed = self.current != reading
        self.current = reading
        if (
            self._last is None
            or self._last[1:] != reading
            or not 0 <= now - self._last[0] < 3600
        ):
            self._last = (now, source, level)
            self.records.append(self._last)
            self.records = self.records[-_LIMIT:]
            self.prefs.setValue(_HISTORY, json.dumps(self.records))
            changed = True
        if changed:
            self.changed.emit()

        if self.threshold and level <= self.threshold and source not in self._notified:
            self._notified.add(source)
            return f"FIRE-100 · {source} 电量仅剩 {level}%，请及时充电。"
        if level >= self.threshold + 5:
            self._notified.discard(source)
        return ""

    def dialog(self, parent=None):
        return _BatteryDialog(self, parent)


_STYLE = """
QDialog {background:#101114;}
QLabel,QPushButton,QTableWidget,QHeaderView {font:14px "Microsoft YaHei UI";color:#edf0f7;}
QLabel#heading {font:bold 21px "Microsoft YaHei UI";}
QLabel#caption {font-size:13px;color:#afb5c3;}
QLabel#current {font:bold 16px "Microsoft YaHei UI";}
QPushButton {background:#26272d;border:1px solid transparent;border-radius:7px;padding:7px 12px;}
QPushButton:hover {background:#36373d;}
QPushButton:disabled {color:#898e99;}
QPushButton:checked {color:#ffda63;background:#393327;border-color:#e3bd51;}
QPushButton#close {background:#ffda63;color:#16171a;font-weight:bold;}
QPushButton:focus {border-color:#b9c7e9;}
QTableWidget {background:#1a1b20;border:1px solid #303137;border-radius:9px;padding:5px;}
QTableWidget::item {padding-left:8px;}
QHeaderView::section {background:#1a1b20;color:#afb5c3;border:0;border-bottom:1px solid #303137;padding:7px 3px;}
QProgressBar {background:#303137;border:0;border-radius:3px;margin:14px 10px 14px 0;}
QProgressBar::chunk {background:#7be4c7;border-radius:3px;}
QProgressBar#low::chunk {background:#ffbf74;}
QScrollBar:vertical {width:7px;background:transparent;}
QScrollBar::handle:vertical {background:#454750;border-radius:3px;min-height:25px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
"""


def _button(title):
    button = QPushButton(title)
    button.setAutoDefault(False)
    button.setCursor(Qt.PointingHandCursor)
    return button


class _BatteryDialog(QDialog):
    def __init__(self, watch, parent):
        super().__init__(parent)
        self.watch = watch
        self.setWindowTitle("FIRE Studio  /  电量记录")
        self.setStyleSheet(_STYLE)
        self.setMinimumSize(560, 380)
        self.resize(680, 480)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(QLabel("电量记录", objectName="heading"), 1)
        self.current = QLabel(objectName="current")
        top.addWidget(self.current)
        root.addLayout(top)
        limits = QHBoxLayout()
        limits.addWidget(QLabel("低电量提醒"), 1)
        self.choices = QButtonGroup(self)
        for level in _THRESHOLDS:
            button = _button(f"{level}%" if level else "关闭")
            button.setCheckable(True)
            self.choices.addButton(button, level)
            limits.addWidget(button)
        self.choices.idClicked.connect(watch.set_threshold)
        root.addLayout(limits)
        note = QLabel(
            "选择阈值后，下一次读到该电量或更低时提醒。蓝牙电量来自 Windows 缓存。",
            objectName="caption",
        )
        note.setWordWrap(True)
        root.addWidget(note)

        self.table = QTableWidget(0, 4)
        self.table.setAccessibleName("近期电量，按采集顺序倒序排列")
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(35)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.Fixed)
        header.setStretchLastSection(True)
        self.table.setHorizontalHeaderLabels(["记录时间", "连接", "电量", ""])
        for index, width in enumerate((188, 76, 68)):
            self.table.setColumnWidth(index, width)
        root.addWidget(self.table, 1)
        self.empty = QLabel(
            "暂无记录，连接蓝牙或 2.4G 后可查看电量。", objectName="caption"
        )
        self.empty.setAlignment(Qt.AlignCenter)
        root.addWidget(self.empty, 1)

        footer = QHBoxLayout()
        self.count = QLabel(objectName="caption")
        footer.addWidget(self.count, 1)
        self.clear_button = _button("清空记录")
        self.clear_button.clicked.connect(self._clear)
        footer.addWidget(self.clear_button)
        done = _button("完成")
        done.setObjectName("close")
        done.clicked.connect(self.accept)
        footer.addWidget(done)
        root.addLayout(footer)
        watch.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        watch = self.watch
        self.choices.button(watch.threshold).setChecked(True)
        if watch.current:
            source, level = watch.current
            self.current.setText(f"{source}   {level}%")
            color = (
                "#ffbf74" if watch.threshold and level <= watch.threshold else "#7be4c7"
            )
        else:
            self.current.setText("当前电量未知")
            color = "#afb5c3"
        self.current.setStyleSheet("color:" + color)
        size = len(watch.records)
        self.count.setText(f"本机记录  {size} / {_LIMIT}    ·    最新在前")
        self.empty.setVisible(not size)
        self.table.setVisible(bool(size))
        self.clear_button.setEnabled(bool(size))
        self.table.setRowCount(0)
        self.table.setRowCount(size)
        for row, (stamp, source, level) in enumerate(reversed(watch.records)):
            date = QDateTime.fromSecsSinceEpoch(stamp).toString("yyyy-MM-dd HH:mm:ss")
            for col, text in enumerate((date, source, f"{level}%")):
                self.table.setItem(row, col, QTableWidgetItem(text))
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setValue(level)
            if watch.threshold and level <= watch.threshold:
                bar.setObjectName("low")
            self.table.setCellWidget(row, 3, bar)

    def _clear(self):
        choice = QMessageBox.question(
            self,
            "清空电量记录",
            "确认删除本机的全部电量记录？提醒设置会保留。",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if choice == QMessageBox.Yes:
            self.watch.clear()
