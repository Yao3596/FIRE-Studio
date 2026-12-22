"""One FIRE-100 USB clock sync. Never sends LCD image data.

DeviceDriver.exe 1.0.0.0, VA 0x423a80 builds the four requests. The shared
sender at 0x44edb0 prefixes report ID 0. On the tested device the clock
payload echoes directly, while the three 04 commands set ACK byte 4.
"""

import time
from datetime import datetime

from . import desktop_backend as desktop
from . import hid_backend as hid
from .lighting_trial import _STEP_DELAY_SECONDS


def _clock_data(now: datetime) -> bytes:
    # The OEM selects LCDViewList index 0 (0x4214d5), then sends index + 1.
    # The FIRE-100 layout has a single slot. SYSTEMTIME uses Sunday = 0.
    report = bytearray(65)
    report[2:12] = bytes(
        (
            1,
            0x5A,
            now.year - 2000,
            now.month,
            now.day,
            now.hour,
            now.minute,
            now.second,
            0,
            now.isoweekday() % 7,
        )
    )
    report[63:65] = b"\xaa\x55"
    return bytes(report)


def _exchange(port: hid.WiredControl, packet: bytes, trace=None) -> None:
    if trace:
        trace.command(packet[2] if packet[1] == 4 else None)
    time.sleep(_STEP_DELAY_SECONDS)
    port.set_feature(packet.ljust(65, b"\x00"))
    time.sleep(_STEP_DELAY_SECONDS)
    reply = port.get_feature()
    # Data byte 4 is the year offset, not an ACK flag. An exact echo
    # confirms transport only, not the value displayed by the clock.
    if packet[1] != 4:
        if trace:
            trace.response(reply, valid=reply == packet, echo=True)
        if reply != packet:
            raise OSError("Unexpected FIRE-100 clock data echo")
        return
    valid = len(reply) == 65 and reply[:3] == packet[:3] and reply[4] == 1
    if trace:
        trace.response(reply, valid=valid)
    if not valid:
        raise OSError("Unexpected FIRE-100 clock response")


def _local_time() -> datetime:
    now = datetime.now()
    if not 2000 <= now.year <= 2255:
        raise ValueError("电脑年份超出小屏时间字段范围，请先检查系统时间。")
    return now


def sync_automatically(path: str, *, trace=None) -> dict:
    """For unattended writes also require a unique matching LCD on this device."""
    from .screen_upload import _screen_path

    _screen_path(path)
    return sync_time(path, trace=trace)


def sync_time(path: str, *, trace=None) -> dict:
    """Return the local timestamp sent after all four exchanges succeed."""
    if not isinstance(path, str) or not hid._is_control_path(path):
        raise ValueError("请先刷新并选择 USB 有线键盘。")
    if not desktop._WRITE_LOCK.acquire(blocking=False):
        raise RuntimeError("键盘正在通信，请等待本次操作完成。")
    try:
        current = desktop._connection()
        if not current["ready"]:
            raise RuntimeError(current["error"])
        if current["path"].casefold() != path.casefold():
            raise RuntimeError("USB 设备已变化，请刷新并重新选择键盘。")
        _local_time()  # Reject unencodable system dates before starting a session.
        try:
            with hid.WiredControl(current["path"]) as port:
                _exchange(port, b"\x00\x04\x18", trace)
                _exchange(port, b"\x00\x04\x28" + bytes(6) + b"\x01", trace)
                now = _local_time()  # OEM samples GetLocalTime after initialization.
                _exchange(port, _clock_data(now), trace)
                _exchange(port, b"\x00\x04\x02", trace)
        except (OSError, RuntimeError) as exc:
            raise RuntimeError("USB 校时未获完整确认，请检查连接和小屏时间。") from exc
        return {"time": now.strftime("%Y-%m-%d %H:%M:%S")}
    finally:
        desktop._WRITE_LOCK.release()
