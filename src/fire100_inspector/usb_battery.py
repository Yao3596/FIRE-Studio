"""One-shot diagnostic for the wired FIRE-100. See docs/battery-watch.md."""

import time

from . import desktop_backend as desktop
from . import hid_backend as hid
from .screen_upload import _screen_path


def query_usb_battery(path: str) -> int | None:
    """Explicit 20 01 status request on a matched USB control + LCD pair.

    The tested FIRE-100 returned FF. A numeric reply remains provisional.
    No configuration envelope, commit, retries or receiver fallback.
    """
    if not isinstance(path, str) or not hid._is_control_path(path):
        raise ValueError("请先连接 FIRE-100 的 USB 数据线。")
    if not desktop._WRITE_LOCK.acquire(blocking=False):
        raise RuntimeError("键盘正在通信，请稍后查询电量。")
    try:
        _screen_path(path)
        with hid.WiredControl(path) as port:
            port.set_feature(bytes.fromhex("00 20 01").ljust(65, b"\x00"))
            time.sleep(0.05)
            reply = port.get_feature()
    except OSError as exc:
        raise RuntimeError("USB 电量查询失败，请检查连接。") from exc
    finally:
        desktop._WRITE_LOCK.release()
    if len(reply) != 65 or reply[:4] != b"\x00\x20\x01\x00" or any(reply[5:]):
        raise RuntimeError("USB 电量回包不匹配，请查看键盘小屏。")
    if reply[4] == 0xFF:
        return None
    if not 1 <= reply[4] <= 100:
        raise RuntimeError("USB 未返回有效电量，请查看键盘小屏。")
    return reply[4]
