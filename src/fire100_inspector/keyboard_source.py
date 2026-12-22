"""Match the tester's foreground Windows keyboard messages to one device."""

import ctypes as ct
from ctypes import wintypes as w
from functools import lru_cache

from . import bluetooth_status as bt
from . import desktop_backend, hid_backend
from .keymap import resolve_index
from .screen_transport import container_id

# The public label is separate from the in-memory control path.
Source = tuple[str, str]


def candidate(state: dict) -> Source | None:
    status = state.get("bluetooth", {})
    active = status.get("connected", [])
    if not status.get("available", False) or status.get("unknown"):
        return None
    if state.get("usb") or state.get("wired_present"):
        path = state.get("path", "")
        if not active and state.get("usb") and hid_backend._is_control_path(path):
            return "USB", path
        return None
    if active:
        if len(active) == 1 and active[0] in (1, 2, 3):
            return f"BT{active[0]}", ""
        return None
    path = state.get("receiver_path", "")
    if path.lower().startswith(desktop_backend._RECEIVER_PREFIX):
        return "接收器", path
    return None


def _bt_keyboards(label: str) -> set[str]:
    """Verify the live parent and its 1812 service, not just a product name."""
    matches = []
    for instance in bt._parents():
        parent = bt._locate(instance)
        name = bt._NAME.fullmatch(bt._read(parent, bt._FRIENDLY, bt._STRING) or "")
        if not name:
            continue
        flags = bt._read(parent, bt._FLAGS, bt._UINT32)
        if flags is None:
            return set()
        if flags & bt._CONNECTED:
            matches.append((f"BT{name[1]}", parent))
    if len(matches) != 1 or matches[0][0] != label:
        return set()
    valid = set()
    for service in bt._read(matches[0][1], bt._CHILDREN, bt._STRINGS) or []:
        if bt._SERVICE not in service.lower():
            continue
        node = bt._locate(service)
        ids = bt._read(node, bt._IDS, bt._STRINGS) or []
        if not any(bt._HARDWARE_ID.fullmatch(i) for i in ids):
            continue
        for child in bt._read(node, bt._CHILDREN, bt._STRINGS) or []:
            ids = bt._read(bt._locate(child), bt._IDS, bt._STRINGS) or []
            if any(i.upper() == "HID_DEVICE_SYSTEM_KEYBOARD" for i in ids):
                valid.add("\\\\?\\" + child.casefold().replace("\\", "#"))
    return valid


def _stem(path: str) -> str:
    # A raw keyboard and its HID interface can have different class GUIDs.
    return path.casefold().rsplit("#{", 1)[0]


def keyboards(source: Source) -> set[str]:
    label, path = source
    if label.startswith("BT"):
        return _bt_keyboards(label)
    # Wired and receiver use distinct composite devices. Never accept a
    # different container solely because its VID / PID matches.
    device = container_id(path)
    prefix = path.casefold().split("&mi_", 1)[0] + "&mi_"
    result = set()
    for other in hid_backend._WindowsApi().enumerate_hid_paths():
        if other.casefold() == path.casefold() or not other.casefold().startswith(
            prefix
        ):
            continue
        if container_id(other) == device:
            result.add(_stem(other))
    return result


class _Device(ct.Structure):
    _fields_ = [
        ("page", w.USHORT),
        ("usage", w.USHORT),
        ("flags", w.DWORD),
        ("wnd", w.HWND),
    ]


class _Header(ct.Structure):
    _fields_ = [
        ("kind", w.DWORD),
        ("size", w.DWORD),
        ("device", w.HANDLE),
        ("param", w.WPARAM),
    ]


class _Keyboard(ct.Structure):
    _fields_ = [
        ("scan", w.USHORT),
        ("flags", w.USHORT),
        ("reserved", w.USHORT),
        ("vkey", w.USHORT),
        ("msg", w.UINT),
        ("extra", w.ULONG),
    ]


class _Input(ct.Structure):
    _fields_ = [("head", _Header), ("key", _Keyboard)]


@lru_cache(maxsize=1)
def _api():
    user = ct.WinDLL("user32", use_last_error=True)
    user.RegisterRawInputDevices.argtypes = (ct.POINTER(_Device), w.UINT, w.UINT)
    args = (w.HANDLE, w.UINT, ct.c_void_p, ct.POINTER(w.UINT))
    user.GetRawInputData.argtypes = (*args, w.UINT)
    user.GetRawInputDeviceInfoW.argtypes = args
    return user


def register(hwnd: int | None) -> bool:
    # Page 1, usage 6. No INPUTSINK / NOLEGACY. REMOVE needs a null target.
    device = _Device(1, 6, 0 if hwnd else 1, hwnd)
    return bool(_api().RegisterRawInputDevices(ct.byref(device), 1, ct.sizeof(device)))


def key_from_message(ptr, allowed: set[str]) -> tuple[int, bool] | None:
    """Return only a matched physical index and up/down state. No text."""
    msg = w.MSG.from_address(int(ptr))
    if msg.message != 0xFF or msg.wParam != 0:  # WM_INPUT, RIM_INPUT only
        return None
    data = _Input()
    size = w.UINT(ct.sizeof(data))
    user = _api()
    count = user.GetRawInputData(
        msg.lParam, 0x10000003, ct.byref(data), ct.byref(size), ct.sizeof(_Header)
    )
    if count != ct.sizeof(data) or data.head.kind != 1 or not data.head.device:
        return None
    buf = ct.create_unicode_buffer(1024)
    length = w.UINT(len(buf))
    if (
        user.GetRawInputDeviceInfoW(data.head.device, 0x20000007, buf, ct.byref(length))
        <= 0
    ):
        return None
    if _stem(buf.value) not in allowed:
        return None
    key = data.key
    if key.vkey == 255 or key.scan == 255:
        return None
    index = resolve_index(key.scan | (0x100 if key.flags & 2 else 0), key.vkey)
    if index is not None:
        return index, bool(key.flags & 1)
    return None
