"""FIRE Studio's on-demand, read-only Windows connection check."""

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import diagnostics

_STYLE = """
QDialog { background:#101114; }
QLabel, QPushButton { font:14px "Microsoft YaHei UI"; color:#edf0f7; background:transparent; }
QLabel#heading { font:bold 21px "Microsoft YaHei UI"; }
QLabel#caption { font-size:13px; color:#afb5c3; }
QLabel#ok { color:#7be4c7; }
QLabel#warn { color:#ffc17c; }
QLabel#neutral { color:#bdc3d0; }
QFrame#rule { background:#303137; }
QScrollArea { background:#1a1b20; border:1px solid #303137; border-radius:12px; }
QWidget#checks { background:transparent; }
QPushButton { background:#26272d; border:1px solid transparent; border-radius:7px; padding:8px 16px; }
QPushButton:hover { background:#36373d; }
QPushButton#copy { background:#ffda63; color:#16171a; font-weight:bold; }
QPushButton#copy:hover { background:#ffe589; }
QPushButton:focus { border-color:#b9c7e9; }
"""


def _label(text="", role=""):
    label = QLabel(text, objectName=role)
    label.setTextFormat(Qt.PlainText)
    return label


class DiagnosticsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("FIRE Studio  /  连接诊断")
        self.setStyleSheet(_STYLE)
        self.setMinimumSize(600, 380)
        self.resize(800, 538)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)
        header = QHBoxLayout()
        header.addWidget(_label("连接诊断", "heading"))
        header.addWidget(_label("  只读检查 · 不发送键盘指令", "caption"), 1)
        self.refresh_button = QPushButton("刷新")
        header.addWidget(self.refresh_button)
        layout.addLayout(header)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.scroll, 1)

        bottom = QHBoxLayout()
        self.note = _label("", "caption")
        self.note.setWordWrap(True)
        bottom.addWidget(self.note, 1)
        self.copy_button = QPushButton("复制报告", objectName="copy")
        self.copy_button.setToolTip(
            "复制当前检查结果及建议，不含用户名、设备地址或路径"
        )
        close = QPushButton("关闭")
        for button in (self.refresh_button, self.copy_button, close):
            button.setAutoDefault(False)
            button.setCursor(Qt.PointingHandCursor)
        bottom.addWidget(self.copy_button)
        bottom.addWidget(close)
        layout.addLayout(bottom)
        close.clicked.connect(self.accept)
        self.copy_button.clicked.connect(self._copy)
        self.refresh_button.clicked.connect(self.refresh)
        self.refresh()

    def refresh(self):
        parent = self.parentWidget()
        receiver = ""
        if getattr(parent, "rx_online", False):
            receiver = parent.state.get("receiver_path", "")
        checks = diagnostics.collect(receiver, getattr(parent, "rx_battery", None))
        self.report = diagnostics.report(checks)
        table = QWidget(objectName="checks")
        grid = QGridLayout(table)
        grid.setContentsMargins(16, 12, 16, 12)
        grid.setColumnStretch(2, 1)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        for col, title in enumerate(("检查项", "当前状态", "说明与建议")):
            grid.addWidget(_label(title, "caption"), 0, col)
        for index, check in enumerate(checks, 1):
            row = 2 * index
            rule = QFrame(objectName="rule")
            rule.setFixedHeight(1)
            grid.addWidget(rule, row - 1, 0, 1, 3)
            grid.addWidget(_label(check.name), row, 0)
            grid.addWidget(_label(check.status, check.tone), row, 1)
            help_text = _label(check.suggestion, "caption")
            help_text.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            help_text.setWordWrap(True)
            grid.addWidget(help_text, row, 2)
            grid.setRowStretch(row, 1)
        self.scroll.setWidget(table)
        warnings = sum(item.tone == "warn" for item in checks)
        summary = f"{warnings} 项需要核对" if warnings else "切换连接后请刷新"
        self.note.setText(f"更新于 {datetime.now():%H:%M:%S}    {summary}")

    def _copy(self):
        QApplication.clipboard().setText(self.report)
        self.note.setText("已复制报告，不含用户名、设备地址或路径。")
