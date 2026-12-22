"""FIRE-100 receiver transactions. Import and discovery send no HID reports."""

from __future__ import annotations

import time
from contextlib import contextmanager

from . import desktop_backend as desktop
from . import hid_backend as hid
from .lighting_options import normalize_lighting
from .screen_transport import ReportPort, report_descriptor

_RECEIVER = (0x05AC, 0x024F, 0xFF60, 0x0061, 33, 33, 0)
# Raw Windows reports include the zero report ID. The final byte is the
# low byte of the sum of the preceding 32, including that report ID.
_PROBE = b"\x00\x02" + bytes(30) + b"\x02"
_BATTERY = b"\x00\x20\x01" + bytes(29) + b"\x21"
_LINK_UP = b"\x00\x05\xa6\xff\x01"
_LINK_DOWN = b"\x00\x05\xa6\xfe\x02"


class _NoReply(RuntimeError):
    """The request completed but no matching reply arrived in time."""


class _Disconnected(RuntimeError):
    """A receiver link-down event interrupted the exchange."""


def _check_receiver(path: str, lighting: bool) -> str:
    if desktop._oem_running():
        raise RuntimeError("请从系统托盘退出原厂驱动后再使用 2.4G。")
    paths = hid._WindowsApi().enumerate_hid_paths()
    if lighting and any(hid._is_control_path(p) for p in paths):
        raise RuntimeError("已检测到 USB 有线接口，已停止无线灯效操作。请刷新设备。")
    if lighting and desktop.scan_bluetooth().get("connected"):
        raise RuntimeError("已检测到 FIRE-100 蓝牙连接，已停止无线灯效操作。")
    matches = [p for p in paths if p.lower().startswith(desktop._RECEIVER_PREFIX)]
    if len(matches) != 1 or matches[0].casefold() != path.casefold():
        raise RuntimeError("无法确认唯一的 2.4G 接收器，请检查连接并刷新。")
    if report_descriptor(matches[0]) != _RECEIVER:
        raise RuntimeError("2.4G 接收器接口不匹配，已停止通信。")
    return matches[0]


@contextmanager
def _session(path: str, *, lighting: bool = False):
    if not isinstance(path, str) or not path.lower().startswith(
        desktop._RECEIVER_PREFIX
    ):
        raise ValueError("请先刷新并选择 2.4G 接收器。")
    if not desktop._WRITE_LOCK.acquire(blocking=False):
        raise RuntimeError("键盘正在通信，请稍后重试。")
    try:
        current = _check_receiver(path, lighting)
        # ReportPort checks the descriptor again on the actual open handle.
        with ReportPort(current, _RECEIVER) as port:
            yield port
    except OSError as exc:
        raise RuntimeError(
            "无法完成 2.4G 通信，请检查接收器、原厂驱动和键盘连接。"
        ) from exc
    finally:
        desktop._WRITE_LOCK.release()


def _exchange(port: ReportPort, packet: bytes) -> bytes:
    """One write, with bounded reads in case a link event precedes its ACK."""
    port.write(packet, timeout_ms=500)
    time.sleep(0.005)
    deadline = time.monotonic() + 0.300
    for _ in range(20):
        remaining_ms = int((deadline - time.monotonic()) * 1000)
        if remaining_ms <= 0:
            break
        try:
            reply = port.read(timeout_ms=remaining_ms)
        except TimeoutError:
            break
        if len(reply) != 33 or reply[0] != 0:
            raise RuntimeError("2.4G 报告格式异常，已停止通信。")
        if reply.startswith(_LINK_DOWN):
            raise _Disconnected("接收器报告键盘已断开，请重新连接后刷新。")
        if reply.startswith(_LINK_UP):
            continue
        if reply[:4] != packet[:4]:
            raise RuntimeError("2.4G 回应与当前命令不匹配，无法确认操作结果。")
        return reply
    raise _NoReply("2.4G 回应超时，无法确认操作结果。请唤醒键盘后刷新。")


def _battery(port: ReportPort) -> int | None:
    # DeviceDriver removes byte 0 before reading payload[3]. Keep the raw
    # offset here. Do not interpret a missing reading as a discharged battery.
    percent = _exchange(port, _BATTERY)[4]
    return percent if 1 <= percent <= 100 else None


def _confirm_link(port: ReportPort) -> int | None:
    """Retry discovery only if both independent read-only checks timed out."""
    try:
        _exchange(port, _PROBE)
    except _NoReply:
        try:
            reply = _exchange(port, _BATTERY)
        except _NoReply:
            # A receiver can enumerate before the keyboard wakes. Never replay
            # a lighting or spectrum report, nor retry a mismatched reply.
            time.sleep(0.55)
            try:
                _exchange(port, _PROBE)
            except _NoReply:
                raise _NoReply(
                    "2.4G 连接查询超时，请轻按 Shift 唤醒键盘后重试。"
                ) from None
            return None
        # Only accept a fresh, complete battery reply like the observed 20 01.
        if not 1 <= reply[4] <= 100 or sum(reply[:32]) & 255 != reply[32]:
            raise _NoReply("2.4G 电量回应无效，无法确认键盘连接。") from None
        return reply[4]
    return None


def query_status(path: str) -> dict:
    """Check the link and, on a response, ask for charge. Results are a snapshot."""
    with _session(path) as port:
        try:
            battery = _confirm_link(port)
            if battery is not None:
                return {"online": True, "battery": battery}
            try:
                battery = _battery(port)
            except _NoReply:
                battery = None
        except (_NoReply, _Disconnected):
            return {"online": False, "battery": None}
        return {"online": True, "battery": battery}


def query_battery(path: str) -> int:
    """Explicitly request just the charge percentage, without caching it."""
    with _session(path) as port:
        percent = _battery(port)
        if percent is None:
            raise RuntimeError("接收器未返回有效电量。")
        return percent


def _lighting_report(settings: dict) -> bytes:
    # DeviceDriver.exe 0x42B170. Mode 0 leaves all effect fields zero.
    data = bytearray(33)
    data[1:3] = b"\x05\x10"
    data[4] = settings["mode"]
    if data[4]:
        rgb = settings["color"]
        data[5:8] = (0xFF0000 if rgb is None else rgb).to_bytes(3, "big")
        data[12] = int(rgb is None)
        data[13] = settings["brightness"]
        data[14] = settings["speed"]
        # Direction at byte 15 stays at the factory default.
    data[18:20] = b"\xaa\x55"
    data[32] = sum(data) & 0xFF
    return bytes(data)


def apply_lighting(
    path: str,
    mode: int,
    brightness: int,
    color: int | None = None,
    speed: int = 3,
) -> dict:
    """Send one preset after a fresh link check. An ACK is not a readback."""
    settings = normalize_lighting(mode, brightness, color, speed)
    packet = _lighting_report(settings)
    with _session(path, lighting=True) as port:
        try:
            _confirm_link(port)
        except _NoReply as exc:
            raise RuntimeError(
                "2.4G 无回应，未发送灯效。请按键唤醒后重新选择。"
            ) from exc
        _check_receiver(path, lighting=True)
        try:
            _exchange(port, packet)
        except _NoReply as exc:
            raise RuntimeError("已发送灯效，接收器未确认。请核对键盘灯光。") from exc
    return settings
