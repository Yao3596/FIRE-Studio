"""FIRE-100 USB RGB and receiver spectrum streams. No audio capture."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import contextmanager

from . import desktop_backend as desktop
from . import hid_backend as hid
from . import wireless
from .keymap import KEYS
from .lighting import build_lighting_reports
from .lighting_options import normalize_lighting
from .music_style import (
    DEFAULT_STYLE,
    MusicStyle,
    effect_levels,
    render_heights,
    wireless_mode,
)
from .palette import palette_blocks
from .palette import rgb_blocks as _color_blocks

# rgb-keyboard.xml row_col -> light_index. Zero marks a gap, not a key.
# fmt: off
_MATRIX = (
    (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 0, 0, 112, 113, 117, 120, 0),
    (19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 103, 119, 32, 33, 34, 122, 0),
    (37, 38, 0, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 67, 118, 50, 51, 52, 123),
    (55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 0, 85, 121, 68, 69, 70, 0, 0),
    (73, 0, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 101, 0, 86, 87, 88, 106, 0),
    (91, 92, 93, 0, 0, 0, 94, 0, 0, 0, 98, 96, 99, 100, 102, 0, 104, 105, 0, 0),
)
# fmt: on
_BEGIN = bytes.fromhex("00 04 20 00 00 00 00 00 00 08").ljust(65, b"\x00")
_APPLY = bytes.fromhex("00 04 02").ljust(65, b"\x00")
# The test keyboard intermittently rejected back-to-back USB commits at 20 Hz.
_USB_PERIOD = 0.125
_RADIO_PERIOD = 0.05
_HEIGHTS = tuple(
    tuple(6 - row for row, keys in enumerate(_MATRIX) if keys[col]) for col in range(20)
)
_POSITIONS = {
    index: (row, col)
    for row, keys in enumerate(_MATRIX)
    for col, index in enumerate(keys)
    if index
}


def _visible_levels(levels: Sequence[int]) -> tuple[int, ...]:
    # Space, numpad + and other wide/tall keys leave holes in the matrix.
    # A nonzero band below the first real key must still light that key.
    return tuple(
        next((h for h in heights if h <= level), heights[-1]) if level else 0
        for level, heights in zip(levels, _HEIGHTS)
    )


def spectrum_colors(
    levels: Sequence[int],
    style: MusicStyle = DEFAULT_STYLE,
    elapsed: float = 0.0,
    *,
    wireless: bool = False,
) -> dict[int, int]:
    """Map twenty band heights (0..6) to the 100 original key indices."""
    return _colors(
        effect_levels(levels, style.effect), style, elapsed, wireless=wireless
    )


def _colors(
    heights: tuple[int, ...],
    style: MusicStyle,
    elapsed: float,
    *,
    wireless: bool = False,
) -> dict[int, int]:
    # Pulse scales every key by the true peak. Moving bands to the lowest
    # populated row before computing its peak would amplify quiet sounds.
    if style.effect != "pulse" or wireless:
        heights = _visible_levels(heights)
    grid = render_heights(heights, style, elapsed, wireless=wireless)
    result = {}
    for key in KEYS:
        row, col = _POSITIONS[key.index]
        result[key.index] = grid[row][col]
    return result


class _FrameRejected(RuntimeError):
    """A complete RGB burst ended in two matching 04 02 FF replies."""


def _command(port, packet: bytes) -> None:
    # Fast Feature sender 0x44EFA0. Only an explicit FF response to the
    # matching command permits one retry. Never retry a block or an I/O error.
    time.sleep(0.005)
    for attempt in range(2):
        port.set_feature(packet)
        time.sleep(0.005)
        reply = port.get_feature()
        # A verbatim echo is not an acknowledgement. Allow one delayed read,
        # without writing the command a second time or accepting a stale header.
        if reply == packet:
            time.sleep(0.012)
            reply = port.get_feature()
        if len(reply) != 65:
            raise OSError(f"回应长度异常（{len(reply)}/65）")
        if reply[:3] != packet[:3]:
            raise OSError(f"回应不匹配（{reply[:3].hex(' ').upper()}）")
        if reply[4] == 1:
            return
        if reply[4] != 0xFF or attempt:
            break
    if packet == _APPLY and reply[4] == 0xFF:
        raise _FrameRejected("USB 应用 04 02 返回 FF")
    raise OSError(f"未获确认（状态 {reply[4]:02X}）")


def _check_device(path: str) -> None:
    current = desktop._connection()
    if not current["ready"]:
        raise RuntimeError(current["error"])
    if current["path"].casefold() != path.casefold():
        raise RuntimeError("USB 设备已变化，请重新连接原键盘。")


def _snapshot(restore: Mapping) -> dict:
    if not isinstance(restore, Mapping) or set(restore) != {
        "mode",
        "brightness",
        "color",
        "speed",
    }:
        raise ValueError("请先在当前键盘上应用普通灯效，供停止时恢复。")
    snapshot = dict(restore)
    if normalize_lighting(**snapshot) != snapshot:
        raise ValueError("恢复方案与当前灯效模式不匹配，请先重新应用普通灯效。")
    return snapshot


def _restore_reports(restore: Mapping) -> list[dict]:
    snapshot = _snapshot(restore)
    rgb = snapshot["color"]
    return build_lighting_reports(
        {
            "mode": snapshot["mode"],
            "brightness": snapshot["brightness"],
            "speed": snapshot["speed"],
            "colorful": int(rgb is None),
            "color_value": 255
            if rgb is None
            else int.from_bytes(rgb.to_bytes(3, "big"), "little"),
            "direction": 0,
        }
    )


def _usb_frame(
    port,
    heights: tuple[int, ...],
    style: MusicStyle = DEFAULT_STYLE,
    elapsed: float = 0.0,
) -> None:
    blocks = _color_blocks(_colors(heights, style, elapsed))
    _send_blocks(port, blocks, "频谱")


def _send_blocks(port, blocks: tuple[bytes, ...], kind: str) -> None:
    stage = "开始 04 20"
    try:
        _command(port, _BEGIN)
        burst_start = time.monotonic()
        for i, block in enumerate(blocks, 1):
            stage = f"颜色数据 {i}/8"
            port.set_feature(block)
            time.sleep(0.002)
            if time.monotonic() - burst_start > 0.100:
                raise TimeoutError("数据段超过 100 毫秒")
        stage = "应用 04 02"
        _command(port, _APPLY)
    except OSError as exc:
        raise RuntimeError(f"USB {kind}通信中断，{stage}。{exc}") from exc


def _wireless_report(
    heights: tuple[int, ...], style: MusicStyle = DEFAULT_STYLE
) -> bytes:
    # DeviceDriver.exe 0x432B00. Foreground combo, background off, slider 100.
    # The OEM copies 21 heights. The FIRE-100 only populates the first 20.
    packet = bytearray(33)
    packet[1:4] = bytes.fromhex("0B 1C 00")
    packet[4] = wireless_mode(style)
    packet[6] = 100
    packet[7:27] = bytes(heights)
    packet[32] = sum(packet) & 0xFF
    return bytes(packet)


def _stream(frames, progress, *, check, send, restore, period, style_provider) -> dict:
    sent = rejected = streak = 0
    next_check = time.monotonic() + 1
    safe_to_restore = True
    try:
        for levels in frames:
            start = time.monotonic()
            if start >= next_check:
                safe_to_restore = False
                check()
                safe_to_restore = True
                next_check = start + 1
            # Take a single immutable snapshot before starting the burst. The
            # worker must never read Qt controls or mix styles within a frame.
            style = DEFAULT_STYLE if style_provider is None else style_provider()
            if not isinstance(style, MusicStyle):
                raise TypeError("请提供有效的音乐律动样式。")
            heights = effect_levels(levels, style.effect)
            if any(heights):  # 0x433454 skips all-black frames.
                safe_to_restore = False
                try:
                    if send(heights, style, start) is False:
                        # Cancelled while probing, before any frame was sent.
                        break
                except _FrameRejected as exc:
                    # All eight blocks were sent. The OEM advances to the next
                    # frame here. Do not count or replay the rejected frame.
                    safe_to_restore = True
                    rejected += 1
                    streak += 1
                    if streak >= 3:
                        raise RuntimeError(
                            "USB 频谱连续 3 帧未获确认（04 02 返回 FF），已停止。"
                        ) from exc
                else:
                    safe_to_restore = True
                    streak = 0
                    sent += 1
                    if progress is not None:
                        progress(sent)
            remaining = period - (time.monotonic() - start)
            if remaining > 0:
                time.sleep(remaining)
    finally:
        # Never squeeze a normal lighting write into an incomplete RGB burst.
        # For a stopped/failed producer, restore once on the same open handle.
        if (sent or rejected) and safe_to_restore:
            try:
                check()
                restore()
            except (RuntimeError, OSError) as exc:
                raise RuntimeError(
                    "频谱已停止，未确认恢复。请检查连接并重新选择普通灯效。"
                ) from exc
    result = {"frames": sent, "restored": bool(sent or rejected)}
    if rejected:
        result["rejected"] = rejected
    return result


@contextmanager
def _usb_session(path: str, kind: str):
    if not isinstance(path, str) or not hid._is_control_path(path):
        raise ValueError("请先刷新并选择 USB 有线键盘。")
    if not desktop._WRITE_LOCK.acquire(blocking=False):
        raise RuntimeError("键盘正在通信，请等待本次操作完成。")
    try:
        _check_device(path)
        try:
            with hid.WiredControl(path) as port:
                yield port
        except OSError as exc:
            raise RuntimeError(
                f"USB {kind}通信中断，请检查连接并重新选择普通灯效。"
            ) from exc
    finally:
        desktop._WRITE_LOCK.release()


def display_palette(path: str, colors: tuple[int, ...]) -> dict:
    """Send one temporary gradient. No restore, flash write or automatic loop."""
    blocks = palette_blocks(colors)
    with _usb_session(path, "配色") as port:
        _send_blocks(port, blocks, "配色")
    return {"frames": 1, "restored": False}


def stream_music(
    path: str,
    frames: Iterable[Sequence[int]],
    restore: Mapping | tuple[int, ...],
    progress: Callable[[int], None] | None = None,
    style_provider: Callable[[], MusicStyle] | None = None,
) -> dict:
    """Run on a worker; stop by ending the iterator.

    The caller supplies a confirmed preset or an explicit user choice.
    A tuple restores the confirmed temporary USB gradient on the same handle.
    The keyboard has no verified live configuration readback.
    """
    if isinstance(restore, tuple):
        blocks = palette_blocks(restore)

        def restore_lights():
            _send_blocks(port, blocks, "配色")
    else:
        reports = _restore_reports(restore)

        def restore_lights():
            desktop._send_lighting(port, reports)

    with _usb_session(path, "频谱") as port:
        return _stream(
            frames,
            progress,
            period=_USB_PERIOD,
            style_provider=style_provider,
            check=lambda: _check_device(path),
            send=lambda heights, style, elapsed: _usb_frame(
                port, heights, style, elapsed
            ),
            restore=restore_lights,
        )


def stream_wireless(
    path: str,
    frames: Iterable[Sequence[int]],
    restore: Mapping,
    progress: Callable[[int], None] | None = None,
    style_provider: Callable[[], MusicStyle] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> dict:
    """Send receiver heights. Only a matching reply counts towards progress."""
    preset = wireless._lighting_report(_snapshot(restore))
    with wireless._session(path, lighting=True) as port:

        def check():
            wireless._check_receiver(path, lighting=True)

        def probe():
            wireless._confirm_link(port)
            check()

        def restore_preset():
            probe()
            wireless._exchange(port, preset)

        first = True

        def send(heights, style, elapsed):
            nonlocal first
            packet = _wireless_report(_visible_levels(heights), style)
            if first:
                if cancelled is not None and cancelled():
                    return False
                probe()
                if cancelled is not None and cancelled():
                    return False
                first = False
            try:
                wireless._exchange(port, packet)
            except (RuntimeError, OSError) as exc:
                raise RuntimeError(f"2.4G 频谱通信中断（0B 1C）。{exc}") from exc

        return _stream(
            frames,
            progress,
            period=_RADIO_PERIOD,
            style_provider=style_provider,
            check=check,
            send=send,
            restore=restore_preset,
        )
