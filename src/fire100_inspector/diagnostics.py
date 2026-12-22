"""Read Windows metadata only. Never open a keyboard or emit raw device IDs."""

from __future__ import annotations

from dataclasses import dataclass

from . import bluetooth_status, desktop_backend, hid_backend


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    suggestion: str
    tone: str = "neutral"


def _shift_unlock() -> bool | None:
    """Read the current user's KLF_SHIFTLOCK preference without changing it."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Keyboard Layout") as key:
            value, kind = winreg.QueryValueEx(key, "Attributes")
        if kind == winreg.REG_DWORD:
            return bool(value & 0x00010000)
    except FileNotFoundError:
        return False  # Default behaviour when the user has no override.
    except (ImportError, OSError):
        pass
    return None


def _caps_check() -> Check:
    shift = _shift_unlock()
    if shift is None:
        return Check(
            "大写锁定", "设置未知", "可在 Windows 高级键盘设置中检查关闭方式。", "warn"
        )
    if shift:
        return Check(
            "大写锁定",
            "按 Shift 关闭",
            "如需改回 Caps Lock，请打开 Windows 高级键盘设置 → 语言栏选项 → 高级键设置。",
            "warn",
        )
    return Check(
        "大写锁定",
        "按 Caps Lock 关闭",
        "连续按两次 Caps Lock，检查大写灯是否先亮后灭。",
        "ok",
    )


def _driver_check() -> Check:
    try:
        active = desktop_backend._oem_running()
    except OSError:
        return Check("原厂驱动", "状态未知", "未能读取进程列表，请稍后刷新。", "warn")
    if active:
        return Check(
            "原厂驱动",
            "可能冲突",
            "检测到 DeviceDriver.exe。请从系统托盘正常退出原厂驱动后刷新。",
            "warn",
        )
    return Check("原厂驱动", "未发现冲突", "未发现 DeviceDriver.exe。", "ok")


def _bluetooth_rows(bt: dict):
    connected = bt.get("connected", [])
    unknown = bt.get("unknown", [])
    battery = bt.get("battery")
    show_battery = (
        len(connected) == 1
        and not unknown
        and type(battery) is int
        and 0 <= battery <= 100
    )
    for slot in (1, 2, 3):
        label = f"BT{slot}"
        paired = slot in bt.get("paired", [])
        if not bt.get("available"):
            yield Check(
                label, "蓝牙记录不可用", "请检查 Windows 蓝牙状态后刷新。", "warn"
            )
        elif slot in unknown:
            yield Check(
                label,
                "身份或状态待核对",
                "系统记录不完整。请核对蓝牙设备名称和连接状态。",
                "warn",
            )
        elif slot in connected:
            charge = f"系统缓存电量 {battery}%" if show_battery else "电量未知"
            yield Check(
                label,
                "已配对 · 已连接" if paired else "已连接 · 配对未知",
                f"{charge}。请在「键位检测」测试输入。灯效仅供预览。",
                "ok",
            )
        elif paired:
            yield Check(
                label,
                "已配对 · 未连接",
                f"切至蓝牙档，按 Fn + {slot} 选择此槽位后刷新。",
            )
        else:
            yield Check(
                label,
                "未检出记录",
                f"测试此槽位时，按 Fn + {slot}，在 Windows 中核对蓝牙设备。",
            )


def _interfaces(bt: dict, last_receiver: str, last_battery: int | None):
    # Use only the present interface list. describe() would open a HID handle.
    try:
        paths = hid_backend._WindowsApi().enumerate_hid_paths()
    except (OSError, RuntimeError):
        for name in ("USB 有线", "2.4G 接收器"):
            yield Check(name, "枚举失败", "请检查 Windows 设备状态后刷新。", "warn")
        return
    usb_count = sum(hid_backend._is_control_path(p) for p in paths)
    receivers = [
        p for p in paths if p.lower().startswith(desktop_backend._RECEIVER_PREFIX)
    ]
    if usb_count > 1:
        yield Check("USB 有线", "多个匹配接口", "请只保留一把待测键盘后刷新。", "warn")
    elif usb_count:
        yield Check(
            "USB 有线", "检测到接口", "有线优先。测试无线前，请拔下键盘端数据线。", "ok"
        )
    else:
        yield Check(
            "USB 有线", "未检测到接口", "校时或上传图片前，请接入数据线并切至有线档。"
        )

    label = "2.4G 接收器"
    if not receivers:
        yield Check(label, "未检测到", "测试 2.4G 时请插入本键盘的接收器。")
    elif len(receivers) > 1:
        yield Check(label, "多个匹配接口", "请只保留一个配套接收器后刷新。", "warn")
    elif usb_count or bt.get("connected"):
        yield Check(
            label, "已插入 · 待机", "测试接收器时请只保留 2.4G 连接，再检查键位输入。"
        )
    elif last_receiver and last_receiver.casefold() == receivers[0].casefold():
        charge = (
            f"上次电量 {last_battery}%"
            if type(last_battery) is int and 1 <= last_battery <= 100
            else "电量未知"
        )
        yield Check(
            label, "上次通信有回应", f"{charge}。本次诊断未重新向键盘查询。", "ok"
        )
    else:
        yield Check(
            label,
            "已插入 · 连接待查",
            "按键唤醒后，可在「设备信息」单独查询连接与电量。",
        )


def collect(
    last_receiver: str = "", last_battery: int | None = None
) -> tuple[Check, ...]:
    """Use a previous receiver reply only for the same unambiguous interface."""
    bt = bluetooth_status.scan_bluetooth()
    return (
        *_interfaces(bt, last_receiver, last_battery),
        *_bluetooth_rows(bt),
        _driver_check(),
        _caps_check(),
    )


def report(checks: tuple[Check, ...]) -> str:
    """Use only the checks' fixed text and validated numeric values."""
    return "\n".join(
        ["FIRE Studio · FIRE-100 只读诊断"]
        + [f"{item.name}  |  {item.status}  |  {item.suggestion}" for item in checks]
    )
