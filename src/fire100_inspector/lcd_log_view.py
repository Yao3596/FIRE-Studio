"""On-demand viewer for the local LCD operation log. No device access."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

_STYLE = """
QDialog { background:#101114; }
QLabel, QPushButton { font:14px "Microsoft YaHei UI"; color:#edf0f7; background:transparent; }
QLabel#heading { font:bold 21px "Microsoft YaHei UI"; }
QLabel#caption { font-size:13px; color:#afb5c3; }
QLabel#warning { color:#ffc17c; }
QPlainTextEdit {
    background:#1a1b20; color:#edf0f7; font:14px "Microsoft YaHei UI";
    padding:12px; border:1px solid #303137; border-radius:10px;
    selection-background-color:#ffda63; selection-color:#16171a;
}
QPushButton { background:#26272d; border:1px solid transparent; border-radius:7px; padding:7px 12px; }
QPushButton:hover { background:#36373d; }
QPushButton:checked { background:#383125; color:#ffda63; border-color:#ffda63; }
QPushButton#copy:enabled { background:#ffda63; color:#16171a; font-weight:bold; }
QPushButton#copy:enabled:hover { background:#ffe589; }
QPushButton:disabled { color:#898e99; }
QPushButton:focus, QPlainTextEdit:focus { border-color:#b9c7e9; }
"""


def _button(title, description):
    button = QPushButton(title)
    button.setAccessibleName(description)
    button.setToolTip(description)
    button.setAutoDefault(False)
    button.setCursor(Qt.PointingHandCursor)
    return button


class LcdLogDialog(QDialog):
    def __init__(self, log, parent=None):
        super().__init__(parent)
        self.log = log
        self.setWindowTitle("FIRE Studio  /  小屏通信日志")
        self.setStyleSheet(_STYLE)
        self.setMinimumSize(510, 340)
        self.resize(750, 490)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.addWidget(QLabel("小屏通信日志", objectName="heading"), 1)
        self.toggle = _button("", "开启或停止记录，仅在本次运行中生效")
        self.toggle.setCheckable(True)
        self.toggle.clicked.connect(self._toggle)
        header.addWidget(self.toggle)
        self.refresh_button = _button("刷新", "重新读取本地日志")
        self.refresh_button.clicked.connect(self.refresh)
        header.addWidget(self.refresh_button)
        layout.addLayout(header)

        note = QLabel(
            "记录 USB 校时和图片传输的耗时、回应及预览字体类型。此窗口不发送键盘指令。\n"
            "日志不含按键、文件路径和图片内容。设备回应无法验证屏幕实际显示的字形。",
            objectName="caption",
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.warning = QLabel(
            "本地日志读写异常，记录可能不完整。", objectName="warning"
        )
        self.warning.setWordWrap(True)
        layout.addWidget(self.warning)
        self.viewer = QPlainTextEdit()
        self.viewer.setReadOnly(True)
        self.viewer.setAccessibleName("小屏 USB 通信记录，最新在前")
        self.viewer.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.viewer, 1)

        footer = QHBoxLayout()
        self.status = QLabel(objectName="caption")
        self.status.setWordWrap(True)
        footer.addWidget(self.status, 1)
        self.clear_button = _button("清空", "清空本机小屏日志")
        self.clear_button.clicked.connect(self._clear)
        footer.addWidget(self.clear_button)
        self.copy_button = _button("复制日志", "刷新并复制全部小屏日志")
        self.copy_button.setObjectName("copy")
        self.copy_button.clicked.connect(self._copy)
        footer.addWidget(self.copy_button)
        self.close_button = _button("关闭", "关闭小屏日志窗口")
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)
        self.refresh()

    def refresh(self):
        self.toggle.setChecked(self.log.enabled)
        self.toggle.setText("停止记录" if self.log.enabled else "开启记录")
        self.viewer.setPlaceholderText(
            "记录已开启。完成 USB 校时或图片传输后，请点击刷新。"
            if self.log.enabled
            else "暂无记录。点击开启记录后，再进行 USB 校时或图片传输。"
        )
        text = self.log.read_text()
        self.viewer.setPlainText(text)
        self.copy_button.setEnabled(bool(text))
        self.clear_button.setEnabled(bool(text))
        self.warning.setVisible(self.log.failed)
        self.status.setText(
            "本次运行记录中 · 最新在前" if self.log.enabled else "记录已关闭"
        )
        return text

    def _toggle(self, enabled):
        self.log.enabled = enabled
        self.refresh()

    def _copy(self):
        text = self.refresh()
        if text:
            QApplication.clipboard().setText(text)
            self.status.setText("已复制本地日志")

    def _clear(self):
        answer = QMessageBox.question(
            self,
            "清空小屏日志",
            "确定删除本机的全部小屏通信日志？记录开关保持不变。",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            ok = self.log.clear()
            self.refresh()
            self.status.setText("已清空本地日志" if ok else "清空失败，请重试")
