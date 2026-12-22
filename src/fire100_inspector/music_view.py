"""FIRE Studio spectrum page. Sources are opened only on an explicit start."""

from __future__ import annotations

import cmath
import ctypes as ct
import math
import os
import struct
import time
import wave
from contextlib import ExitStack, suppress
from itertools import pairwise
from pathlib import Path
from uuid import UUID

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .music_audio_controls import OutputPicker, SoundTuning
from .music_controls import StylePanel
from .music_style import MusicStyle, render_spectrum

_N = 2048
_SILENCE = (0,) * 20
_EDGES = (
    40,
    60,
    85,
    115,
    150,
    200,
    270,
    355,
    475,
    630,
    840,
    1100,
    1470,
    1950,
    2600,
    3500,
    4650,
    6200,
    8300,
    11000,
    15000,
)
_WINDOW = tuple(0.5 - 0.5 * math.cos(math.tau * i / _N) for i in range(_N))
_REVERSE = tuple(int(f"{i:011b}"[::-1], 2) for i in range(_N))
_ROTATIONS = tuple(cmath.exp(-1j * math.tau * i / _N) for i in range(_N // 2))


def _levels(samples: list[float], rate: int, gain_db=0, bass_db=0) -> tuple[int, ...]:
    """Hann-windowed FFT, grouped into 20 bands with six nonzero levels."""
    if not samples or not any(samples):
        return _SILENCE
    samples = samples[-_N:]
    if len(samples) < _N:
        samples = [0.0] * (_N - len(samples)) + samples
    values = [samples[i] * _WINDOW[i] for i in _REVERSE]
    half = 1
    while half < _N:
        width = half * 2
        for offset, rotation in enumerate(_ROTATIONS[:: _N // width]):
            for i in range(offset, _N, width):
                a, b = values[i], rotation * values[i + half]
                values[i], values[i + half] = a + b, a - b
        half = width
    powers = [abs(x) ** 2 for x in values[: _N // 2]]
    edges = [math.ceil(hz * _N / rate) for hz in _EDGES]
    levels = []
    for hz, (lo, hi) in zip(_EDGES, pairwise(edges)):
        # Normalize Hann energy so a full-scale sine is near 0 dB.
        power = sum(powers[lo:hi]) * 16 / (3 * _N**2)
        db = 10 * math.log10(max(1e-12, power)) + gain_db
        if hz < 270:
            db += bass_db * min(1.0, (270 - hz) / 120)
        levels.append(min(6, max(0, int((db + 60) / 8))))
    return tuple(levels)


def _pcm(data: bytes, channels: int, width: int, floating: bool) -> list[float]:
    """Convert interleaved little-endian samples to normalized mono."""
    if width == 3:
        values = [
            int.from_bytes(data[i : i + 3], "little", signed=True) / 8388608
            for i in range(0, len(data), 3)
        ]
    elif floating:
        values = [
            max(-1.0, min(1.0, x)) if math.isfinite(x) else 0.0
            for (x,) in struct.iter_unpack("<f", data)
        ]
    else:
        fmt = {1: "<B", 2: "<h", 4: "<i"}[width]
        zero, scale = (128 if width == 1 else 0), 1 << (width * 8 - 1)
        values = [(x - zero) / scale for (x,) in struct.iter_unpack(fmt, data)]
    if channels == 1:
        return values
    return [
        sum(values[i : i + channels]) / channels
        for i in range(0, len(values), channels)
    ]


class _Source:
    gain_db = bass_db = 0

    def _format(self, rate, channels, width, floating=False):
        if not (
            8000 <= rate <= 192000 and 1 <= channels <= 8 and width in (1, 2, 3, 4)
        ):
            raise ValueError("不支持此采样率、声道数或采样位数。")
        self.rate = rate
        self.channels = channels
        self.width = width
        self.floating = floating
        self.stride = channels * width
        self.factor = math.ceil(rate / 48000)
        self.frames = self.factor * _N
        self.duration = None

    def levels(self, data):
        mono = _pcm(data, self.channels, self.width, self.floating)
        n = self.factor
        if n > 1:
            mono = [sum(mono[i : i + n]) / n for i in range(0, len(mono) - n + 1, n)]
        return _levels(mono, self.rate // n, self.gain_db, self.bass_db)


def _play_wav(path: str | None):
    if os.name != "nt":
        raise OSError("Windows only")
    import winsound

    flags = winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
    winsound.PlaySound(path, flags if path else 0)


class _Wave(_Source):
    def __init__(self, path: str):
        with ExitStack() as stack:
            self.reader = stack.enter_context(wave.open(path, "rb"))
            self._format(
                self.reader.getframerate(),
                self.reader.getnchannels(),
                self.reader.getsampwidth(),
            )
            if not self.reader.getnframes():
                raise ValueError("音频文件中没有可播放的采样。")
            self.duration = self.reader.getnframes() / self.rate
            _play_wav(path)
            stack.callback(_play_wav, None)
            self.resources = stack.pop_all()

    def read(self, elapsed):
        if elapsed >= self.duration:
            return None
        end = int(elapsed * self.rate)
        count = min(end, self.frames)
        self.reader.setpos(end - count)
        data = self.reader.readframes(count)
        if len(data) != count * self.stride:
            raise EOFError
        return self.levels(data)

    def close(self):
        self.resources.close()


class _TestBeat:
    """Sweep a pulsing band across the keys once without opening audio."""

    duration = 8

    def read(self, elapsed):
        if elapsed >= self.duration:
            return None
        center = 9.5 * (1 - math.cos(math.tau * elapsed / self.duration))
        peak = 5 + math.cos(math.tau * elapsed)
        return tuple(max(0, round(peak - 2 * abs(i - center))) for i in range(20))

    def close(self):
        pass


_PTR = ct.c_void_p
_UINT = ct.c_uint32
_TIME = ct.c_int64


def _guid(value):
    return ct.create_string_buffer(UUID(value).bytes_le, 16)


class _EndpointChanged(OSError):
    """The active WASAPI stream needs to be reopened."""


def _check(hr):
    if hr & 0xFFFFFFFF in (0x88890004, 0x88890026):
        raise _EndpointChanged("播放设备已断开或音频资源已失效。")
    if hr < 0:
        raise OSError(f"WASAPI HRESULT 0x{hr & 0xFFFFFFFF:08X}")


def _call(obj, index, *args):
    # COM vtable indices follow the Windows SDK mmdeviceapi.h / audioclient.h.
    table = ct.cast(obj, ct.POINTER(ct.POINTER(_PTR)))[0]
    kinds = [type(a) if isinstance(a, (_UINT, _TIME)) else _PTR for a in args]
    method = ct.WINFUNCTYPE(ct.c_long, _PTR, *kinds)(table[index])
    _check(method(obj, *args))


def _mix_format(raw):
    tag, channels, rate, _, stride, bits, extra = struct.unpack_from("<HHIIHHH", raw)
    if tag == 0xFFFE and extra >= 22:  # WAVEFORMATEXTENSIBLE
        sub = UUID(bytes_le=raw[24:40])
        if sub == UUID("00000003-0000-0010-8000-00aa00389b71"):
            tag = 3
        elif sub == UUID("00000001-0000-0010-8000-00aa00389b71"):
            tag = 1
    if not ((tag == 3 and bits == 32) or (tag == 1 and bits in (8, 16, 24, 32))):
        raise ValueError("当前播放设备的混音格式不受支持，请尝试本地 WAV。")
    if stride * 8 != channels * bits:
        raise ValueError("播放设备的音频帧格式异常。")
    return rate, channels, bits // 8, tag == 3


def _enumerator(stack):
    if os.name != "nt":
        raise OSError("Windows only")
    ole = ct.WinDLL("ole32")
    ole.CoInitializeEx.argtypes = [_PTR, _UINT]
    ole.CoCreateInstance.argtypes = [_PTR, _PTR, _UINT, _PTR, _PTR]
    ole.CoTaskMemFree.argtypes = [_PTR]
    ole.CoTaskMemFree.restype = ole.CoUninitialize.restype = None
    _check(ole.CoInitializeEx(None, 2))  # GUI thread, STA
    stack.callback(ole.CoUninitialize)
    enum = _PTR()
    _check(
        ole.CoCreateInstance(
            _guid("BCDE0395-E52F-467C-8E3D-C4579291692E"),
            None,
            1,
            _guid("A95664D2-9614-4F35-A746-DE8DB63617E6"),
            ct.byref(enum),
        )
    )
    stack.callback(_call, enum, 2)
    return ole, enum


def _default_output(stack, enum):
    device = _PTR()
    _call(enum, 4, _UINT(0), _UINT(1), ct.byref(device))  # eRender, eMultimedia
    stack.callback(_call, device, 2)
    return device


def _device_id(ole, device):
    value = _PTR()
    _call(device, 5, ct.byref(value))
    if not value:
        raise OSError("播放设备缺少标识。")
    try:
        return ct.wstring_at(value)
    finally:
        ole.CoTaskMemFree(value)


def _outputs(stack, ole, enum):
    # Only enumerate active playback devices. Never activate an arbitrary ID.
    collection, count = _PTR(), _UINT()
    _call(enum, 3, _UINT(0), _UINT(1), ct.byref(collection))
    stack.callback(_call, collection, 2)
    _call(collection, 3, ct.byref(count))
    for index in range(count.value):
        device = _PTR()
        _call(collection, 4, _UINT(index), ct.byref(device))
        stack.callback(_call, device, 2)
        yield _device_id(ole, device), device


class _PropVariant(ct.Structure):
    # PROPVARIANT's union occupies two pointer widths for a counted array.
    _fields_ = [
        ("vt", ct.c_uint16),
        ("reserved", ct.c_uint16 * 3),
        ("value", _PTR),
        ("extra", _PTR),
    ]


def _device_name(ole, device):
    # PKEY_Device_FriendlyName, VT_LPWSTR, read-only property store.
    key = ct.create_string_buffer(
        UUID("a45c254e-df1c-4efd-8020-67d146a850e0").bytes_le + struct.pack("<I", 14)
    )
    store, prop = _PTR(), _PropVariant()
    with ExitStack() as stack:
        _call(device, 4, _UINT(0), ct.byref(store))
        stack.callback(_call, store, 2)
        _call(store, 5, key, ct.byref(prop))
        stack.callback(ole.PropVariantClear, ct.byref(prop))
        return ct.wstring_at(prop.value) if prop.vt == 31 and prop.value else ""


def _playback_devices():
    with ExitStack() as stack:
        ole, enum = _enumerator(stack)
        entries = []
        for ident, device in _outputs(stack, ole, enum):
            name = ""
            with suppress(OSError):
                name = _device_name(ole, device)
            entries.append((ident, name or f"播放设备 {len(entries) + 1}"))
        return entries


class _Loopback(_Source):
    """Shared WASAPI loopback on a fixed or default render endpoint."""

    def __init__(self, endpoint=None):
        with ExitStack() as stack:
            self.ole, self.enum = ole, enum = _enumerator(stack)
            self.follow = endpoint is None
            self.next_check = 1.0
            if self.follow:
                device = _default_output(stack, enum)
            else:
                for ident, device in _outputs(stack, ole, enum):
                    if ident == endpoint:
                        break
                else:
                    raise OSError("所选播放设备不可用。")
            self.device = device
            client, stream, fmt = _PTR(), _PTR(), _PTR()
            _call(
                device,
                3,
                _guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2"),
                _UINT(1),
                None,
                ct.byref(client),
            )
            stack.callback(_call, client, 2)
            _call(client, 8, ct.byref(fmt))  # IAudioClient.GetMixFormat
            stack.callback(ole.CoTaskMemFree, fmt)
            raw = ct.string_at(fmt, 18)
            if raw[:2] == b"\xfe\xff" and int.from_bytes(raw[16:18], "little") >= 22:
                raw = ct.string_at(fmt, 40)
            self._format(*_mix_format(raw))
            # AUDCLNT_SHAREMODE_SHARED, AUDCLNT_STREAMFLAGS_LOOPBACK, 200 ms.
            _call(
                client,
                3,
                _UINT(0),
                _UINT(0x20000),
                _TIME(2_000_000),
                _TIME(0),
                fmt,
                None,
            )
            _call(
                client,
                14,
                _guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317"),
                ct.byref(stream),
            )
            stack.callback(_call, stream, 2)
            _call(client, 10)  # Start
            stack.callback(_call, client, 11)  # Stop
            self.stream = stream
            self.tail = b""
            self.resources = stack.pop_all()

    def read(self, elapsed):
        if self.follow and elapsed >= self.next_check:
            self.next_check = elapsed + 1.0
            with ExitStack() as stack:
                current = _default_output(stack, self.enum)
                if _device_id(self.ole, current) != _device_id(self.ole, self.device):
                    raise _EndpointChanged("默认播放设备已更换。")
        packets = []
        for _ in range(64):
            size, frames, flags, ptr = _UINT(), _UINT(), _UINT(), _PTR()
            _call(self.stream, 5, ct.byref(size))
            if not size.value:
                break
            _call(
                self.stream,
                3,
                ct.byref(ptr),
                ct.byref(frames),
                ct.byref(flags),
                None,
                None,
            )
            if not frames.value:
                break
            try:
                if frames.value > self.rate or (not ptr and not flags.value & 2):
                    raise OSError("Invalid WASAPI packet")
                count = frames.value * self.stride
                silence = b"\x80" if self.width == 1 else b"\0"
                packets.append(
                    silence * count if flags.value & 2 else ct.string_at(ptr, count)
                )
            finally:
                _call(self.stream, 4, frames)  # ReleaseBuffer, on the same thread
        if not packets:
            self.tail = b""
            return _SILENCE
        self.tail = (self.tail + b"".join(packets))[-self.frames * self.stride :]
        return self.levels(self.tail)

    def close(self):
        self.tail = b""
        self.resources.close()


class _Spectrum(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(104)
        self.setAccessibleName("20 频段音频频谱")
        self.levels = _SILENCE
        self.selection = MusicStyle()
        self.elapsed = 0.0

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        font = painter.font()
        font.setPixelSize(12)
        painter.setFont(font)
        width = (self.width() - 30) / 20
        height = (self.height() - 30) / 6
        painter.setPen(Qt.NoPen)
        wireless = self.selection.wireless_mode is not None
        grid = render_spectrum(
            self.levels, self.selection, self.elapsed, wireless=wireless
        )
        for row, values in enumerate(grid):
            y = row * height
            for col, rgb in enumerate(values):
                x = col * width + 15
                painter.setBrush(QColor.fromRgb(rgb) if rgb else QColor("#2c2e36"))
                painter.drawRoundedRect(
                    QRectF(x + 3, y + 2, width - 6, height - 4), 4, 4
                )
        painter.setPen(QColor("#abb0bd"))
        if self.selection.effect == "pulse":
            painter.drawText(
                QRectF(0, self.height() - 22, self.width(), 22),
                Qt.AlignCenter,
                "等高脉冲" if wireless else "全键随峰值明暗变化",
            )
        else:
            mirror = self.selection.effect == "mirror"
            for i in range(0, 21, 5 if mirror else 4):
                hz = _EDGES[abs(i - 10) * 2 if mirror else i]
                text = f"{hz / 1000:g}k" if hz >= 1000 else str(hz)
                painter.drawText(
                    QRectF(width * i, self.height() - 22, 30, 22), Qt.AlignCenter, text
                )
        painter.end()


def _label(text, kind="info"):
    label = QLabel(text, objectName=kind)
    label.setTextFormat(Qt.PlainText)
    return label


def _button(text, kind="minor"):
    button = QPushButton(text, objectName=kind)
    button.setCursor(Qt.PointingHandCursor)
    return button


def _clock(seconds):
    mins, secs = divmod(int(seconds), 60)
    return f"{mins:02d}:{secs:02d}"


class MusicPage(QWidget):
    levelsChanged = Signal(object)
    styleChanged = Signal(object)
    stopped = Signal()
    sourceError = Signal(str)

    def __init__(self, prefs=None):
        super().__init__()
        self.source = None
        self.path = ""
        self.playing = False
        self.envelope = _SILENCE
        self.timer = QTimer(self, interval=50)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        QApplication.instance().aboutToQuit.connect(self.stop)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        panel = QFrame(objectName="panel")
        graph = QVBoxLayout(panel)
        graph.setContentsMargins(16, 12, 16, 9)
        graph.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(_label("实时频谱", "sub"))
        self.axis_title = _label("", "small")
        head.addWidget(self.axis_title)
        head.addStretch()
        self.status = _label("未开始")
        head.addWidget(self.status)
        graph.addLayout(head)
        self.spectrum = _Spectrum()
        graph.addWidget(self.spectrum, 1)
        root.addWidget(panel, 1)

        self.style_panel = StylePanel(prefs)
        self.style_panel.changed.connect(self._style_changed)
        self._style_changed(self.style_panel.snapshot())
        root.addWidget(self.style_panel)

        panel = QFrame(objectName="panel")
        self.config = QVBoxLayout(panel)
        self.config.setContentsMargins(16, 12, 16, 12)
        self.config.setSpacing(7)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(_label("音频来源", "sub"))
        row.addSpacing(10)
        self.sources = QButtonGroup(self)
        for index, title in enumerate(("系统声音", "本地 WAV", "测试节拍")):
            button = _button(title, "choice")
            button.setCheckable(True)
            button.setStyleSheet("padding: 6px 13px")
            self.sources.addButton(button, index)
            row.addWidget(button)
        self.sources.button(0).setChecked(True)
        self.sources.idClicked.connect(self._update_controls)
        self.output = OutputPicker(lambda: _playback_devices())
        self.output.currentIndexChanged.connect(self._change_output)
        row.addWidget(self.output, 2)
        self.choose = _button("选择文件…")
        self.choose.clicked.connect(self._choose_file)
        row.addWidget(self.choose)
        self.filename = _label("", "small")
        self.filename.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.filename, 1)
        self.tuning = SoundTuning(self, prefs)
        self.adjust = _button("声音调节…")
        self.adjust.setStyleSheet("padding: 6px 10px")
        self.adjust.clicked.connect(self.tuning.open)
        row.addWidget(self.adjust)
        self.config.addLayout(row)
        self.note = _label("", "small")
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(30)
        self.config.addWidget(self.note)
        rule = QFrame(objectName="rule")
        rule.setFixedHeight(1)
        self.config.addWidget(rule)
        row = QHBoxLayout()
        self.controls = QHBoxLayout()
        row.addLayout(self.controls)
        self.restore_button = _button("停止后 · 选择灯效", "minor")
        self.restore_button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.restore_button.setStyleSheet("padding: 7px 4px; font-size:13px;")
        row.addWidget(self.restore_button, 1)
        self.toggle = _button("开始预览", "main")
        self.toggle.clicked.connect(self._toggle)
        row.addWidget(self.toggle)
        self.config.addLayout(row)
        root.addWidget(panel)
        self._update_controls()

    def style_snapshot(self):
        return self.style_panel.snapshot()

    def set_transport(self, kind):
        self.style_panel.set_transport(kind)

    def _style_changed(self, style):
        self.spectrum.selection = style
        self.spectrum.update()
        self.axis_title.setText(
            {
                "spectrum": "  20 频段  ·  Hz",
                "mirror": "  低频居中  ·  Hz",
                "pulse": "  音量峰值",
            }[style.effect]
        )
        self.styleChanged.emit(style)

    def _choose_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择本地音频", "", "PCM WAV (*.wav)"
        )
        if path:
            self.path = path
            self.filename.setText(Path(path).name)
            self.filename.setToolTip(Path(path).name)
            self._update_controls()

    def _update_controls(self):
        local = self.sources.checkedId() == 1
        self.output.setVisible(self.sources.checkedId() == 0)
        self.adjust.setEnabled(self.sources.checkedId() != 2)
        for button in self.sources.buttons():
            button.setEnabled(not self.playing)
        self.choose.setVisible(local)
        self.choose.setEnabled(not self.playing)
        self.filename.setText(Path(self.path).name if local else "")
        self.toggle.setEnabled(not local or bool(self.path))
        self.toggle.setText("停止" if self.playing else "开始预览")
        if self.sources.checkedId() == 2:
            self.note.setText(
                "生成 8 秒无声节拍，便于检查键盘灯光。选择「频谱」可看到亮带从左向右移动再返回。"
            )
            return
        self.note.setText(
            "播放并分析所选的 PCM WAV 文件。其他格式可用外部播放器播放，再切换至系统声音。"
            if local
            else "开始后分析所选播放设备的全部声音，包括音乐和通知音。不使用麦克风，不保存音频。"
        )

    def _source_error(self, message):
        self.stop()
        self.note.setText(message)
        self.sourceError.emit(message)

    def _open_output(self):
        endpoint = self.output.currentData()
        return _Loopback(endpoint) if endpoint is not None else _Loopback()

    def _change_output(self):
        if not self.playing or self.sources.checkedId() != 0:
            return
        try:
            new = self._open_output()
        except (OSError, RuntimeError, ValueError, struct.error):
            self._source_error(
                "音频流已中断，无法切换播放设备。请检查输出设备后重新开始。"
            )
            return
        with suppress(OSError, RuntimeError):
            self.source.close()
        self.source = new
        self.last_switch = time.monotonic()
        self.envelope = self.spectrum.levels = _SILENCE
        self.spectrum.update()
        self.status.setText("正在切换播放设备")
        self.levelsChanged.emit(_SILENCE)

    def _toggle(self):
        if self.playing:
            self.stop()
            return
        local = self.sources.checkedId() == 1
        if local and not self.path:
            return
        try:
            if self.sources.checkedId() == 2:
                self.source = _TestBeat()
            else:
                self.source = _Wave(self.path) if local else self._open_output()
        except (OSError, RuntimeError, ValueError, EOFError, wave.Error, struct.error):
            self._source_error(
                "无法播放此文件，请检查播放设备并选择有效的 PCM WAV。"
                if local
                else "无法打开系统声音，请检查所选播放设备，或改用本地 WAV。"
            )
            return
        self.playing = True
        self.started = time.monotonic()
        self.last_switch = None
        self._update_controls()
        self.status.setText("正在启动")
        self.timer.start()

    def _tick(self):
        if not self.playing:
            return
        now = time.monotonic()
        elapsed = now - self.started
        self.spectrum.elapsed = now
        try:
            if isinstance(self.source, _Source):
                self.source.gain_db = self.tuning.gain.value()
                self.source.bass_db = self.tuning.bass.value()
            levels = self.source.read(elapsed)
        except _EndpointChanged:
            # Do not reopen a failing stream on every timer tick indefinitely.
            if (
                self.sources.checkedId() == 0
                and self.output.currentData() is None
                and (self.last_switch is None or now - self.last_switch >= 0.75)
            ):
                self._change_output()
            else:
                self._source_error("所选播放设备已中断，请重新选择设备后再开始。")
            return
        except (OSError, RuntimeError, ValueError, EOFError, wave.Error, struct.error):
            self._source_error("音频流已中断，请检查文件或播放设备，然后重新开始。")
            return
        if levels is None:
            self.stop()
            self.status.setText(
                "测试结束" if self.sources.checkedId() == 2 else "播放结束"
            )
            return
        end = f" / {_clock(self.source.duration)}" if self.source.duration else ""
        peak = max(levels)
        activity = "正在分析" if peak else "等待声音"
        if self.sources.checkedId() == 2:
            activity = "测试节拍"
        self.status.setText(f"{activity}  ·  峰值 {peak}/6  ·  {_clock(elapsed)}{end}")
        ticks = 6 if self.sources.checkedId() == 2 else self.tuning.release.value()
        decay = 6 / max(1, ticks)
        self.envelope = tuple(
            max(current, old - decay) for current, old in zip(levels, self.envelope)
        )
        self.spectrum.levels = tuple(round(value) for value in self.envelope)
        self.spectrum.update()
        self.levelsChanged.emit(self.spectrum.levels)

    def stop(self):
        if not self.playing:
            return
        self.timer.stop()
        self.playing = False
        with suppress(OSError, RuntimeError):
            self.source.close()
        self.source = None
        self.envelope = self.spectrum.levels = _SILENCE
        self.spectrum.update()
        self.status.setText("已停止")
        self._update_controls()
        self.stopped.emit()

    def closeEvent(self, event):
        self.stop()
        super().closeEvent(event)
