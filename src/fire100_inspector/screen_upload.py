"""FIRE-100 single-slot LCD upload, from the wired DeviceDriver.exe 0x422AC0 path.

The uploader only accepts rendered 240×135 frames. File decoding, scaling and
user confirmation are handled separately. See docs/screen-upload.md.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence

from . import desktop_backend as desktop
from . import hid_backend as hid
from .lighting_trial import _STEP_DELAY_SECONDS
from .screen_transport import ReportPort, container_id, report_descriptor

SIZE = (240, 135)
MAX_FRAMES = 141
_HEADER = 256
_BLOCK = 4096
_PIXELS = SIZE[0] * SIZE[1]
_SCREEN_PREFIX = r"\\?\hid#vid_0c45&pid_800a&mi_02#"
_SCREEN = (0x0C45, 0x800A, 0xFF68, 0x0061, 65, 4097, 0)


def _rgb_bytes(frame) -> bytes:
    if isinstance(frame, bytes):
        pixels = frame
    else:
        # Lazy import keeps offline byte-format tests independent of Qt.
        from PySide6.QtGui import QImage

        if not isinstance(frame, QImage) or (frame.width(), frame.height()) != SIZE:
            raise ValueError("小屏只接受 240 × 135 像素的图像。")
        image = frame.convertToFormat(QImage.Format_RGB888)
        # 240 × 3 is already 32-bit aligned. Externally backed images can
        # still have a larger stride, so copy those into a packed QImage.
        if image.bytesPerLine() != SIZE[0] * 3:
            image = image.copy()
        pixels = bytes(image.constBits())
    if len(pixels) != _PIXELS * 3:
        raise ValueError("小屏 RGB 图像长度不正确。")
    return pixels


def _rgb565(frame) -> bytes:
    """Top-down RGB565 in little-endian words (mui.dll 0x1003BB94)."""
    rgb = _rgb_bytes(frame)
    pixels = bytearray(_PIXELS * 2)
    for index, (r, g, b) in enumerate(zip(rgb[0::3], rgb[1::3], rgb[2::3])):
        pixels[2 * index] = (g & 0x1C) << 3 | (b >> 3)
        pixels[2 * index + 1] = (r & 0xF8) | (g >> 5)
    return bytes(pixels)


def encode_media(frames: Sequence, durations: Sequence[int]) -> bytes:
    """Encode QImages or packed RGB888 bytes, with millisecond frame durations."""
    if not 1 <= len(frames) <= MAX_FRAMES or len(frames) != len(durations):
        raise ValueError("小屏需要 1–141 帧，并为每帧提供显示时长。")
    delays = bytearray()
    copies = []
    for duration in durations:
        if type(duration) is not int or duration <= 0:
            raise ValueError("每帧时长必须为正整数毫秒。")
        ticks = max(1, duration // 2)
        if len(frames) == 1:
            ticks = min(ticks, 255)  # A still image loops to itself.
        # The OEM truncates to one byte. Split long holds over identical
        # frames instead of letting their duration wrap around.
        count = (ticks + 254) // 255
        if len(delays) + count > MAX_FRAMES:
            raise ValueError("长帧拆分后超过 141 帧，请缩短动画或每帧时长。")
        interval, extra = divmod(ticks, count)
        delays.extend(interval + (i < extra) for i in range(count))
        copies.append(count)

    payload = bytearray(b"\xff" * _HEADER)
    payload[0] = len(delays)
    payload[1 : 1 + len(delays)] = delays
    for frame, count in zip(frames, copies):
        payload.extend(_rgb565(frame) * count)
    payload.extend(b"\xff" * (-len(payload) % _BLOCK))
    return bytes(payload)


def _screen_path(path: str) -> str:
    current = desktop._connection()
    if not current["ready"]:
        raise RuntimeError(current["error"])
    if current["path"].casefold() != path.casefold():
        raise RuntimeError("USB 设备已变化，请刷新并重新选择键盘。")
    try:
        matches = [
            candidate
            for candidate in hid._WindowsApi().enumerate_hid_paths()
            if candidate.lower().startswith(_SCREEN_PREFIX)
            and report_descriptor(candidate) == _SCREEN
        ]
        if len(matches) != 1:
            raise RuntimeError("未找到唯一的 FIRE-100 小屏接口，请检查 USB 有线连接。")
        if container_id(matches[0]) != container_id(path):
            raise RuntimeError("小屏与控制接口属于不同设备，已取消操作。")
        return matches[0]
    except OSError as exc:
        raise RuntimeError("无法确认小屏与 USB 键盘的对应关系，已取消操作。") from exc


def _control(port, command: int, packets: int = 0, *, trace=None) -> None:
    if trace:
        trace.command(command)
    report = bytearray(65)
    report[1:3] = bytes((4, command))
    if command == 0x72:
        report[3] = 1  # LCDViewList selection + 1, sole slot on this layout.
        report[9:11] = packets.to_bytes(2, "little")
    time.sleep(_STEP_DELAY_SECONDS)
    port.set_feature(bytes(report))
    time.sleep(_STEP_DELAY_SECONDS)
    reply = port.get_feature()
    valid = len(reply) == 65 and reply[:3] == report[:3] and reply[4] == 1
    matched = command != 0x72 or (
        valid and reply[3] == 1 and reply[9:11] == report[9:11]
    )
    if trace:
        trace.response(reply, valid=valid and matched)
    if not valid:
        raise OSError(f"小屏控制命令 04 {command:02X} 未获确认")
    if not matched:
        raise OSError("小屏槽位或分包数量回显不匹配")


def upload_media(
    path: str,
    frames: Sequence,
    durations: Sequence[int],
    progress: Callable[[int, int], None] | None = None,
    *,
    trace=None,
) -> dict:
    """Replace the sole LCD image slot on explicit request, without retry."""
    if not isinstance(path, str) or not hid._is_control_path(path):
        raise ValueError("请先刷新并选择 USB 有线键盘。")
    if progress is not None and not callable(progress):
        raise ValueError("无效的上传进度回调。")
    if trace:
        trace.stage = "编码图片"
    payload = encode_media(frames, durations)
    total = len(payload) // _BLOCK
    if trace:
        trace.stage = "检查 USB 接口"
    if not desktop._WRITE_LOCK.acquire(blocking=False):
        raise RuntimeError("键盘正在通信，请等待本次操作完成。")
    try:
        screen = _screen_path(path)
        done = 0
        stage = "打开接口"
        try:
            with hid.WiredControl(path) as control, ReportPort(screen, _SCREEN) as data:
                stage = "准备 04 18"
                _control(control, 0x18, trace=trace)
                stage = "初始化 04 72"
                _control(control, 0x72, total, trace=trace)
                if trace:
                    trace.begin_image(payload[0], total)
                for start in range(0, len(payload), _BLOCK):
                    stage = f"写第 {done + 1} 包"
                    if trace:
                        trace.stage = stage
                    data.write(
                        b"\x00" + payload[start : start + _BLOCK], timeout_ms=1000
                    )
                    # All 507 replies for the silver FIRE sample had this header.
                    # There is no confirmed per-block index or checksum.
                    stage = f"读第 {done + 1} 包回应"
                    if trace:
                        trace.stage = stage
                    reply = data.read(timeout_ms=300)
                    if len(reply) != _SCREEN[4] or reply[:4] != b"\x00\x01\x5a\x02":
                        raise OSError("小屏数据回应异常")
                    done += 1
                    if trace:
                        trace.progress(done, total)
                    if progress is not None:
                        progress(done, total)
                stage = "提交 04 02"
                _control(control, 0x02, trace=trace)
        except (OSError, RuntimeError) as exc:
            reason = (
                "小屏通信超时"
                if isinstance(exc, TimeoutError)
                else "小屏上传未获完整确认"
            )
            code = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
            detail = f"，系统错误 {code}" if code else ""
            raise RuntimeError(
                f"{reason}（{stage}，已完成 {done}/{total} 包{detail}）。请检查 USB 连接和屏幕显示。"
            ) from exc
        return {"frames": payload[0], "packets": total}
    finally:
        desktop._WRITE_LOCK.release()
