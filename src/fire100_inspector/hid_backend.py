"""Native Windows HID access for the FIRE-100 wired control collection.

Importing this module and locating a path never send HID reports. A caller
must explicitly enter ``WiredControl`` and call a report method to do so.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os


_PATH_PREFIX = r"\\?\hid#vid_0c45&pid_800a&mi_03#"
_CONTROL_DESCRIPTION = (0x0C45, 0x800A, 0xFF13, 0x0001, 65)
_REPORT_BYTES = 65
_INVALID_HANDLE = ctypes.c_void_p(-1).value
_HIDP_STATUS_SUCCESS = 0x00110000


class _Guid(ctypes.Structure):
    _fields_ = [
        ("data1", wintypes.DWORD),
        ("data2", wintypes.WORD),
        ("data3", wintypes.WORD),
        ("data4", ctypes.c_ubyte * 8),
    ]


class _DeviceInterfaceData(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("interface_guid", _Guid),
        ("flags", wintypes.DWORD),
        ("reserved", ctypes.c_void_p),
    ]


class _HidAttributes(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("vendor_id", wintypes.WORD),
        ("product_id", wintypes.WORD),
        ("version_number", wintypes.WORD),
    ]


class _HidCaps(ctypes.Structure):
    _fields_ = [
        ("usage", wintypes.WORD),
        ("usage_page", wintypes.WORD),
        ("input_report_bytes", wintypes.WORD),
        ("output_report_bytes", wintypes.WORD),
        ("feature_report_bytes", wintypes.WORD),
        ("reserved", wintypes.WORD * 17),
        ("counts", wintypes.WORD * 10),
    ]


def _is_control_path(path: str) -> bool:
    return path.lower().startswith(_PATH_PREFIX)


def _is_control_collection(path: str, description: tuple[int, int, int, int, int]) -> bool:
    return _is_control_path(path) and description == _CONTROL_DESCRIPTION


def find_wired_control_path(_api=None) -> str:
    """Find the one present wired MI_03 control collection using HID metadata."""
    api = _api if _api is not None else _WindowsApi()
    try:
        paths = api.enumerate_hid_paths()
    except OSError as error:
        raise RuntimeError(f"Windows HID enumeration failed: {error}") from error

    matches = []
    for path in paths:
        if not _is_control_path(path):
            continue
        try:
            description = api.describe(path)
        except OSError as error:
            raise RuntimeError(f"Windows HID metadata failed for {path}: {error}") from error
        if _is_control_collection(path, description):
            matches.append(path)

    if not matches:
        raise RuntimeError("Wired FIRE-100 control collection not found")
    if len(matches) != 1:
        raise RuntimeError("Found multiple wired FIRE-100 control collections")
    return matches[0]


class WiredControl:
    """Explicit 65-byte Feature transport for the wired control collection."""

    def __init__(self, path: str, _api=None):
        self.path = path
        self._api = _api if _api is not None else _WindowsApi()
        self._handle = None

    def __enter__(self) -> WiredControl:
        if self._handle is not None:
            raise RuntimeError("Wired control handle is already open")
        try:
            description = self._api.describe(self.path)
        except OSError as error:
            raise RuntimeError(f"Windows HID metadata failed for {self.path}: {error}") from error
        if not _is_control_collection(self.path, description):
            raise RuntimeError("Path is not the wired FIRE-100 control collection")
        self._handle = self._api.open_control(self.path)
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        handle = self._handle
        self._handle = None
        if handle is not None:
            self._api.close(handle)
        return False

    def _require_handle(self):
        if self._handle is None:
            raise RuntimeError("Wired control handle is not open")
        return self._handle

    def set_feature(self, report: bytes) -> None:
        """Send one explicitly supplied Feature report; report ID must be 00."""
        handle = self._require_handle()
        if not isinstance(report, bytes):
            raise TypeError("Feature report must be bytes")
        if len(report) != _REPORT_BYTES or report[0] != 0:
            raise ValueError("Feature report must be 65 bytes with report ID 00")
        self._api.set_feature(handle, report)

    def get_feature(self) -> bytes:
        """Request report ID 00 and return exactly one 65-byte response."""
        report = self._api.get_feature(self._require_handle())
        if not isinstance(report, bytes) or len(report) != _REPORT_BYTES or report[0] != 0:
            raise OSError("Windows HID returned an invalid Feature report")
        return report


class _WindowsApi:
    """Small, replaceable boundary around SetupAPI, hid.dll, and kernel32."""

    def __init__(self):
        if os.name != "nt":
            raise RuntimeError("Wired FIRE-100 HID access requires Windows")
        self._setup = ctypes.WinDLL("setupapi", use_last_error=True)
        self._hid = ctypes.WinDLL("hid", use_last_error=True)
        self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self._bind_functions()

    def _bind_functions(self):
        self._hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(_Guid)]
        self._hid.HidD_GetHidGuid.restype = None
        self._setup.SetupDiGetClassDevsW.argtypes = [
            ctypes.POINTER(_Guid), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD,
        ]
        self._setup.SetupDiGetClassDevsW.restype = ctypes.c_void_p
        self._setup.SetupDiEnumDeviceInterfaces.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(_Guid),
            wintypes.DWORD, ctypes.POINTER(_DeviceInterfaceData),
        ]
        self._setup.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL
        self._setup.SetupDiGetDeviceInterfaceDetailW.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(_DeviceInterfaceData), ctypes.c_void_p,
            wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
        ]
        self._setup.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL
        self._setup.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
        self._setup.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL

        self._kernel.CreateFileW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        ]
        self._kernel.CreateFileW.restype = wintypes.HANDLE
        self._kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self._kernel.CloseHandle.restype = wintypes.BOOL

        self._hid.HidD_GetAttributes.argtypes = [wintypes.HANDLE, ctypes.POINTER(_HidAttributes)]
        self._hid.HidD_GetAttributes.restype = ctypes.c_ubyte
        self._hid.HidD_GetPreparsedData.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
        self._hid.HidD_GetPreparsedData.restype = ctypes.c_ubyte
        self._hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
        self._hid.HidD_FreePreparsedData.restype = ctypes.c_ubyte
        self._hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(_HidCaps)]
        self._hid.HidP_GetCaps.restype = wintypes.LONG
        self._hid.HidD_SetFeature.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.ULONG]
        self._hid.HidD_SetFeature.restype = ctypes.c_ubyte
        self._hid.HidD_GetFeature.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.ULONG]
        self._hid.HidD_GetFeature.restype = ctypes.c_ubyte

    @staticmethod
    def _error(function: str) -> OSError:
        return OSError(ctypes.get_last_error(), f"{function} failed")

    def enumerate_hid_paths(self) -> list[str]:
        guid = _Guid()
        self._hid.HidD_GetHidGuid(ctypes.byref(guid))
        # DIGCF_PRESENT | DIGCF_DEVICEINTERFACE excludes stale PnP paths.
        device_set = self._setup.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, 0x12)
        if device_set in (None, _INVALID_HANDLE):
            raise self._error("SetupDiGetClassDevsW")
        paths = []
        try:
            index = 0
            while True:
                item = _DeviceInterfaceData()
                item.size = ctypes.sizeof(item)
                if not self._setup.SetupDiEnumDeviceInterfaces(
                    device_set, None, ctypes.byref(guid), index, ctypes.byref(item)
                ):
                    if ctypes.get_last_error() == 259:  # ERROR_NO_MORE_ITEMS
                        break
                    raise self._error("SetupDiEnumDeviceInterfaces")

                required = wintypes.DWORD()
                self._setup.SetupDiGetDeviceInterfaceDetailW(
                    device_set, ctypes.byref(item), None, 0, ctypes.byref(required), None
                )
                if ctypes.get_last_error() != 122 or required.value < 8:
                    raise self._error("SetupDiGetDeviceInterfaceDetailW(size)")
                detail = ctypes.create_string_buffer(required.value)
                # Unicode detail.cbSize is 8 on x64 and 6 on x86. DevicePath
                # starts at byte offset 4 on both architectures.
                ctypes.cast(detail, ctypes.POINTER(wintypes.DWORD))[0] = (
                    8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
                )
                if not self._setup.SetupDiGetDeviceInterfaceDetailW(
                    device_set, ctypes.byref(item), detail, required,
                    ctypes.byref(required), None,
                ):
                    raise self._error("SetupDiGetDeviceInterfaceDetailW(path)")
                paths.append(ctypes.wstring_at(ctypes.addressof(detail) + 4))
                index += 1
        finally:
            self._setup.SetupDiDestroyDeviceInfoList(device_set)
        return paths

    def _open(self, path: str, desired_access: int):
        # FILE_SHARE_READ | FILE_SHARE_WRITE, OPEN_EXISTING. Metadata uses
        # access=0; the explicit control context requests read/write access.
        handle = self._kernel.CreateFileW(path, desired_access, 3, None, 3, 0, None)
        if handle in (None, _INVALID_HANDLE):
            raise self._error("CreateFileW")
        return handle

    def describe(self, path: str) -> tuple[int, int, int, int, int]:
        handle = self._open(path, 0)
        try:
            return self._describe_handle(handle)
        finally:
            self.close(handle)

    def _describe_handle(self, handle) -> tuple[int, int, int, int, int]:
        attributes = _HidAttributes()
        attributes.size = ctypes.sizeof(attributes)
        if not self._hid.HidD_GetAttributes(handle, ctypes.byref(attributes)):
            raise self._error("HidD_GetAttributes")
        preparsed = ctypes.c_void_p()
        if not self._hid.HidD_GetPreparsedData(handle, ctypes.byref(preparsed)):
            raise self._error("HidD_GetPreparsedData")
        try:
            caps = _HidCaps()
            status = self._hid.HidP_GetCaps(preparsed, ctypes.byref(caps))
            if status != _HIDP_STATUS_SUCCESS:
                raise OSError(status, "HidP_GetCaps failed")
            return (
                attributes.vendor_id,
                attributes.product_id,
                caps.usage_page,
                caps.usage,
                caps.feature_report_bytes,
            )
        finally:
            self._hid.HidD_FreePreparsedData(preparsed)

    def open_control(self, path: str):
        handle = self._open(path, 0xC0000000)  # GENERIC_READ | GENERIC_WRITE
        try:
            if not _is_control_collection(path, self._describe_handle(handle)):
                raise OSError("USB control collection changed before opening")
            return handle
        except BaseException:
            self.close(handle)
            raise

    def close(self, handle) -> None:
        if not self._kernel.CloseHandle(handle):
            raise self._error("CloseHandle")

    def set_feature(self, handle, report: bytes) -> None:
        buffer = (ctypes.c_ubyte * _REPORT_BYTES).from_buffer_copy(report)
        if not self._hid.HidD_SetFeature(handle, buffer, _REPORT_BYTES):
            raise self._error("HidD_SetFeature")

    def get_feature(self, handle) -> bytes:
        buffer = (ctypes.c_ubyte * _REPORT_BYTES)()
        buffer[0] = 0  # Request report ID 00.
        if not self._hid.HidD_GetFeature(handle, buffer, _REPORT_BYTES):
            raise self._error("HidD_GetFeature")
        return bytes(buffer)
