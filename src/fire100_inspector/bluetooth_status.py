"""Read FIRE-100 BLE status from the Windows PnP cache. No device I/O."""

from __future__ import annotations

import ctypes as ct
import re
import sys
from functools import lru_cache
from uuid import UUID

# cfgmgr32.h, devpropdef.h and bthdef.h (Windows SDK).
_ENUM_PRESENT = 0x0001 | 0x0100  # CM_GETIDLIST_FILTER_ENUMERATOR | ..._PRESENT
_BUFFER_SMALL = 0x1A
_MISSING = (0x0D, 0x25)  # CR_NO_SUCH_DEVNODE, CR_NO_SUCH_VALUE
_BYTE, _UINT32, _STRING, _STRINGS = 3, 7, 0x12, 0x2012
_PAIRED, _CONNECTED = 0x00010000, 0x01000000  # BDIF_LE_*
_NAME = re.compile(r"AULA-FIRE-100-([123])", re.IGNORECASE | re.ASCII)
_SERVICE = "{00001812-0000-1000-8000-00805f9b34fb}"
_HARDWARE_ID = re.compile(
    re.escape("BTHLEDevice\\" + _SERVICE + "_Dev_VID&0105ac_PID&024f")
    + r"(?:_REV&[0-9a-f]{4})?",
    re.IGNORECASE | re.ASCII,
)


class _Key(ct.Structure):
    _fields_ = [("fmtid", ct.c_ubyte * 16), ("pid", ct.c_uint32)]

    def __init__(self, guid, pid):
        super().__init__((ct.c_ubyte * 16).from_buffer_copy(UUID(guid).bytes_le), pid)


_DEVICE = "a45c254e-df1c-4efd-8020-67d146a850e0"
_FRIENDLY = _Key(_DEVICE, 14)
_IDS = _Key(_DEVICE, 3)
_CHILDREN = _Key("4340a6c5-93fa-4706-972c-7b648008a5a7", 9)
_FLAGS = _Key("2bd67d8b-8beb-48d5-87e0-6cda3428040a", 3)
# Windows BLE cache on the paired parent node. Never poll the 180F service.
_BATTERY = _Key("104ea319-6ee2-4701-bd47-8ddbf425bbe5", 2)


def _decode(kind: int, data: bytes):
    if kind == _BYTE and len(data) == 1:
        return data[0]
    if kind == _UINT32 and len(data) == 4:
        return int.from_bytes(data, "little")
    if kind not in (_STRING, _STRINGS) or not data.endswith(b"\0\0"):
        return None
    try:
        text = data.decode("utf-16-le").rstrip("\0")
    except UnicodeError:
        return None
    if kind == _STRINGS:
        return text.split("\0") if text else []
    return text


@lru_cache(maxsize=1)
def _cfg():
    """Only cache API bindings. Device identities never leave one scan."""
    if sys.platform != "win32":
        raise OSError("Windows PnP unavailable")
    api = ct.WinDLL("cfgmgr32.dll")
    uint, wide = ct.c_uint32, ct.c_wchar_p
    ptr = ct.POINTER(uint)
    api.CM_Get_Device_ID_List_SizeW.argtypes = (ptr, wide, uint)
    api.CM_Get_Device_ID_ListW.argtypes = (wide, wide, uint, uint)
    api.CM_Locate_DevNodeW.argtypes = (ptr, wide, uint)
    api.CM_Get_DevNode_PropertyW.argtypes = (
        uint,
        ct.POINTER(_Key),
        ptr,
        ct.c_void_p,
        ptr,
        uint,
    )
    return api


def _parents():
    api = _cfg()
    for _ in range(2):
        count = ct.c_uint32()
        if api.CM_Get_Device_ID_List_SizeW(ct.byref(count), "BTHLE", _ENUM_PRESENT):
            break
        if not count.value:
            return []
        buf = ct.create_unicode_buffer(count.value)
        status = api.CM_Get_Device_ID_ListW("BTHLE", buf, count, _ENUM_PRESENT)
        if not status:
            return [i for i in buf[:].split("\0") if i.upper().startswith("BTHLE\\")]
        if status != _BUFFER_SMALL:
            break
    raise OSError("BLE enumeration unavailable")


def _locate(instance):
    node = ct.c_uint32()
    code = _cfg().CM_Locate_DevNodeW(ct.byref(node), instance, 0)
    if code in _MISSING:
        return None
    if code:
        raise OSError("PnP node unavailable")
    return node.value


def _read(node, key, expected):
    if node is None:
        return None
    kind, size = ct.c_uint32(), ct.c_uint32(1024)
    for _ in range(2):
        buf = ct.create_string_buffer(size.value)
        code = _cfg().CM_Get_DevNode_PropertyW(
            node, ct.byref(key), ct.byref(kind), buf, ct.byref(size), 0
        )
        if not code:
            if kind.value == expected:
                return _decode(expected, buf.raw[: size.value])
            return None
        if code in _MISSING:
            return None
        if code != _BUFFER_SMALL or not 0 < size.value <= 65536:
            break
    raise OSError("PnP property unavailable")


def _matches_hid(node) -> bool | None:
    """Require an 1812 child of this BLE parent, not a nearby USB receiver."""
    found = False
    for child in _read(node, _CHILDREN, _STRINGS) or []:
        if _SERVICE not in child.lower():
            continue
        ids = _read(_locate(child), _IDS, _STRINGS)
        if ids:
            found = True
            if any(_HARDWARE_ID.fullmatch(value) for value in ids):
                return True
    return False if found else None


def scan_bluetooth() -> dict:
    """Report slot numbers only. Unknown or unavailable never means connected."""
    paired, connected, unknown = set(), set(), set()
    active = []
    available = True
    try:
        for instance in _parents():
            node = _locate(instance)
            match = _NAME.fullmatch(_read(node, _FRIENDLY, _STRING) or "")
            if not match:
                continue
            slot = int(match[1])
            try:
                flags = _read(node, _FLAGS, _UINT32)
                if flags is not None and not flags & (_PAIRED | _CONNECTED):
                    continue
                identity = _matches_hid(node)
            except OSError:
                unknown.add(slot)
                continue
            if identity is False:
                continue
            if identity is None or flags is None:
                unknown.add(slot)
                continue
            if flags & _PAIRED:
                paired.add(slot)
            if flags & _CONNECTED:
                connected.add(slot)
                active.append(node)
    except (OSError, AttributeError):
        # A partial enumeration cannot reliably distinguish several keyboards.
        available = False
        unknown.update(paired | connected)
        paired.clear()
        connected.clear()
    battery = None
    if available and len(active) == 1 and not unknown:
        try:
            value = _read(active[0], _BATTERY, _BYTE)
            if value is not None and 0 <= value <= 100:
                battery = value
        except OSError:
            pass
    return {
        "available": available,
        "paired": sorted(paired),
        "connected": sorted(connected),
        "unknown": sorted(unknown),
        "battery": battery,
    }
