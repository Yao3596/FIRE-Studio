"""Controls for playback routing and live spectrum response."""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
)


class OutputPicker(QComboBox):
    """List active outputs only when explicitly opened. Keep a fixed choice pinned."""

    def __init__(self, devices):
        super().__init__()
        self.devices = devices
        self.setAccessibleName("分析的播放设备")
        self.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.setMinimumContentsLength(7)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMaximumWidth(380)
        self.setMinimumHeight(34)
        self.setStyleSheet("""
            QComboBox {background:#25262b; border:1px solid #42444e; border-radius:7px;
                       padding:4px 8px; font-size:13px;}
            QComboBox:hover, QComboBox:focus {border-color:#b9c7e9;}
            QComboBox QAbstractItemView {background:#222329; selection-background-color:#393327;
                        selection-color:#ffda63; border:1px solid #494b53; outline:0;}
        """)
        self.addItem("跟随系统默认")
        self.setToolTip("跟随 Windows 默认播放设备，或选择固定输出")
        self.currentTextChanged.connect(self.setToolTip)

    def refresh(self):
        selected, name = self.currentData(), self.currentText()
        try:
            devices = self.devices()
            message = "未找到播放设备"
        except OSError:
            devices = []
            message = "无法读取播放设备"
        with QSignalBlocker(self):
            self.clear()
            self.addItem("跟随系统默认")
            for ident, title in devices:
                self.addItem(title, ident)
            if selected is not None:
                index = self.findData(selected)
                if index == -1:
                    self.addItem(name.removesuffix(" · 已断开") + " · 已断开", selected)
                    index = self.count() - 1
                self.setCurrentIndex(index)
            if not devices:
                self.addItem(message)
                self.model().item(self.count() - 1).setEnabled(False)
        self.setToolTip(self.currentText())

    def showPopup(self):
        self.refresh()
        super().showPopup()


class SoundTuning(QDialog):
    """Apply changes immediately, without changing system volume or restarting audio."""

    def __init__(self, parent, prefs):
        super().__init__(parent)
        self.setWindowTitle("声音调节")
        self.setMinimumWidth(420)
        self.prefs = prefs
        self.setStyleSheet("""
            QSlider::groove:horizontal {height:5px; border-radius:2px; background:#393b42;}
            QSlider::sub-page:horizontal {border-radius:2px; background:#ffda63;}
            QSlider::handle:horizontal {background:#ffda63; width:15px; margin:-5px 0;
                                        border-radius:7px;}
            QSlider::handle:horizontal:focus {border:1px solid white;}
        """)
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 18, 20, 18)
        box.setSpacing(16)
        box.addWidget(
            QLabel("实时调整频谱和键盘响应，系统音量保持不变。", objectName="info")
        )
        self.grid = QGridLayout()
        self.grid.setSpacing(14)
        self.grid.setColumnStretch(1, 1)
        box.addLayout(self.grid)
        self.gain = self._slider(0, "灵敏度", "gain_db", -12, 24, 0)
        self.bass = self._slider(1, "低音增强", "bass_db", 0, 18, 0)
        self.release = self._slider(2, "回落时间", "release_ticks", 0, 12, 6)
        box.addWidget(
            QLabel(
                "回落时间越长，频谱下降越平滑。设为 0 可即时跟随。", objectName="small"
            )
        )
        row = QHBoxLayout()
        reset = QPushButton("恢复默认", objectName="minor")
        reset.clicked.connect(self.reset)
        row.addWidget(reset)
        row.addStretch()
        done = QPushButton("完成", objectName="main")
        done.clicked.connect(self.accept)
        done.setDefault(True)
        row.addWidget(done)
        box.addLayout(row)

    def _slider(self, row, title, key, low, high, default):
        slider = QSlider(Qt.Horizontal)
        slider.setRange(low, high)
        slider.setPageStep(2)
        slider.setAccessibleName(title)
        value = QLabel(objectName="sub")
        value.setMinimumWidth(70)
        value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.grid.addWidget(QLabel(title), row, 0)
        self.grid.addWidget(slider, row, 1)
        self.grid.addWidget(value, row, 2)

        def changed(number):
            unit = f"{number * 50} ms" if key == "release_ticks" else f"{number} dB"
            value.setText(unit)
            slider.setAccessibleDescription(unit)

        slider.valueChanged.connect(changed)
        setting = "music/" + key
        number = default
        if self.prefs is not None:
            try:
                saved = int(str(self.prefs.value(setting)))
                if low <= saved <= high:
                    number = saved
            except ValueError:
                pass
        slider.setValue(number)
        changed(number)
        if self.prefs is not None:
            slider.valueChanged.connect(lambda n: self.prefs.setValue(setting, n))
        return slider

    def reset(self):
        self.gain.setValue(0)
        self.bass.setValue(0)
        self.release.setValue(6)
