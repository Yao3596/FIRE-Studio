"""Read-only desktop discovery and deliberate single-shot USB lighting writes."""

from __future__ import annotations

import ctypes
import os
import sqlite3
import threading
import time
from ctypes import wintypes

from . import hid_backend as hid
from .bluetooth_status import scan_bluetooth
from .cli import _default_db_path, _default_language_path
from .lighting import build_lighting_reports
from .lighting_options import normalize_lighting
from .lighting_trial import _STEP_DELAY_SECONDS
from .profiles import read_saved_profiles

_RECEIVER_PREFIX = r"\\?\hid#vid_05ac&pid_024f&mi_03#"
_WRITE_LOCK = threading.Lock()


class _ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _oem_running() -> bool:
    """Check executable names without starting a console or parsing localized text."""
    if os.name != "nt":
        raise OSError("Windows only")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    for function in (kernel.Process32FirstW, kernel.Process32NextW):
        function.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
        function.restype = wintypes.BOOL

    snapshot = kernel.CreateToolhelp32Snapshot(0x02, 0)  # TH32CS_SNAPPROCESS
    if snapshot in (None, ctypes.c_void_p(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        if not kernel.Process32FirstW(snapshot, ctypes.byref(entry)):
            raise ctypes.WinError(ctypes.get_last_error())
        while True:
            if entry.szExeFile.casefold() == "devicedriver.exe":
                return True
            if not kernel.Process32NextW(snapshot, ctypes.byref(entry)):
                error = ctypes.get_last_error()
                if error != 18:  # ERROR_NO_MORE_FILES
                    raise ctypes.WinError(error)
                return False
    finally:
        kernel.CloseHandle(snapshot)


def _connection() -> dict:
    path = ""
    receivers = []
    has_wired_path = False
    oem = False
    error = ""
    try:
        api = hid._WindowsApi()
        paths = api.enumerate_hid_paths()
        receivers = [p for p in paths if p.lower().startswith(_RECEIVER_PREFIX)]
        has_wired_path = any(hid._is_control_path(p) for p in paths)
        matches = [
            p
            for p in paths
            if hid._is_control_path(p)
            and hid._is_control_collection(p, api.describe(p))
        ]
        if not matches:
            error = "请用 USB 数据线连接键盘，并切换到有线模式。"
        elif len(matches) != 1:
            error = "检测到多个匹配的键盘，请只连接一把 FIRE-100。"
        else:
            path = matches[0]
    except (OSError, RuntimeError):
        error = "无法检查 USB 控制接口，请重新连接键盘后刷新。"
    try:
        oem = _oem_running()
        if oem:
            error = "请从系统托盘退出原厂驱动后刷新。"
    except OSError:
        error = "无法确认原厂驱动是否已退出，请稍后刷新。"
    return {
        "usb": bool(path),
        "receiver": bool(receivers),
        "receiver_path": receivers[0] if len(receivers) == 1 else "",
        "wired_present": has_wired_path,
        "oem": oem,
        "path": path,
        "ready": bool(path) and not error,
        "error": error,
    }


def scan() -> dict:
    """Discover present interfaces; the optional saved profile is not a device read."""
    state = _connection()
    state.update(saved=None, saved_error="", bluetooth=scan_bluetooth())
    try:
        state["saved"] = read_saved_profiles(
            _default_db_path(), _default_language_path()
        )
    except FileNotFoundError:
        state["saved_error"] = "未找到原厂配置文件。"
    except (OSError, sqlite3.Error, ValueError):
        state["saved_error"] = "无法读取原厂配置文件。"
    return state


class _ReplyError(RuntimeError):
    """A completed HID read did not confirm this lighting transaction."""


def _send_lighting(port, reports: list[dict]) -> None:
    """Stop at the first failed exchange; never retry a partial transaction."""
    checksum = sum(reports[2]["report"])
    for step in reports:
        packet = step["report"]
        time.sleep(_STEP_DELAY_SECONDS)
        port.set_feature(packet)
        if not step["expect_ack"]:
            continue
        time.sleep(_STEP_DELAY_SECONDS)
        reply = port.get_feature()
        if len(reply) != 65 or reply[:3] != packet[:3] or reply[4] != 1:
            raise _ReplyError("键盘回应异常，已停止发送。请检查当前灯效。")
        if step["name"] == "apply" and int.from_bytes(reply[5:7], "little") != checksum:
            raise _ReplyError("灯效校验值不匹配，无法确认应用结果。请检查当前灯效。")


def apply_lighting(
    path: str,
    mode: int,
    brightness: int,
    color: int | None = None,
    speed: int = 3,
) -> dict:
    """Send one user-selected preset to the scanned USB path and return its effective settings."""
    settings = normalize_lighting(mode, brightness, color, speed)
    if not isinstance(path, str) or not hid._is_control_path(path):
        raise ValueError("请先刷新并选择 USB 有线键盘。")
    rgb = settings["color"]
    # The OEM color_value is a COLORREF; the report encoder writes it little-endian.
    color_value = (
        255 if rgb is None else int.from_bytes(rgb.to_bytes(3, "big"), "little")
    )
    reports = build_lighting_reports(
        {
            "mode": mode,
            "brightness": settings["brightness"],
            "speed": settings["speed"],
            "colorful": int(rgb is None),
            "color_value": color_value,
            "direction": 0,
        }
    )
    if not _WRITE_LOCK.acquire(blocking=False):
        raise RuntimeError("正在应用灯效，请等待本次操作完成。")
    try:
        current = _connection()
        if not current["ready"]:
            raise RuntimeError(current["error"])
        if current["path"].casefold() != path.casefold():
            raise RuntimeError("USB 设备已变化，请刷新并重新选择键盘。")
        try:
            with hid.WiredControl(current["path"]) as port:
                _send_lighting(port, reports)
        except _ReplyError:
            raise
        except (OSError, RuntimeError) as exc:
            raise RuntimeError(
                "USB 通信失败，无法确认应用结果。请检查键盘连接和灯效。"
            ) from exc
        return settings
    finally:
        _WRITE_LOCK.release()
