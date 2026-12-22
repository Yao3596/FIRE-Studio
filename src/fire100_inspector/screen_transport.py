"""Windows HID input/output reports with cancellable overlapped I/O."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from uuid import UUID

from . import hid_backend as hid

# VID, PID, usage page, usage, input/output/feature lengths including report IDs.
Descriptor = tuple[int, int, int, int, int, int, int]
_ULONG_PTR = ctypes.c_size_t
_PDWORD = ctypes.POINTER(wintypes.DWORD)


class _Overlapped(ctypes.Structure):
    _fields_ = [
        ("Internal", _ULONG_PTR),
        ("InternalHigh", _ULONG_PTR),
        ("Offset", wintypes.DWORD),
        ("OffsetHigh", wintypes.DWORD),
        ("hEvent", wintypes.HANDLE),
    ]


def _describe(api, handle) -> Descriptor:
    attrs = hid._HidAttributes()
    attrs.size = ctypes.sizeof(attrs)
    data = ctypes.c_void_p()
    if not api._hid.HidD_GetAttributes(handle, ctypes.byref(attrs)):
        raise api._error("HidD_GetAttributes")
    if not api._hid.HidD_GetPreparsedData(handle, ctypes.byref(data)):
        raise api._error("HidD_GetPreparsedData")
    try:
        caps = hid._HidCaps()
        status = api._hid.HidP_GetCaps(data, ctypes.byref(caps))
        if status != hid._HIDP_STATUS_SUCCESS:
            raise OSError(status, "HidP_GetCaps failed")
        return (
            attrs.vendor_id,
            attrs.product_id,
            caps.usage_page,
            caps.usage,
            caps.input_report_bytes,
            caps.output_report_bytes,
            caps.feature_report_bytes,
        )
    finally:
        api._hid.HidD_FreePreparsedData(data)


def report_descriptor(path: str) -> Descriptor:
    """Inspect a collection with zero desired access; no reports exchanged."""
    api = hid._WindowsApi()
    handle = api._open(path, 0)
    try:
        return _describe(api, handle)
    finally:
        api.close(handle)


def container_id(path: str) -> bytes:
    """Resolve the physical Windows device container of a HID interface."""
    cm = ctypes.WinDLL("cfgmgr32", use_last_error=True)
    prop_args = [ctypes.c_void_p, _PDWORD, ctypes.c_void_p, _PDWORD, wintypes.DWORD]
    cm.CM_Get_Device_Interface_PropertyW.argtypes = [wintypes.LPCWSTR, *prop_args]
    cm.CM_Locate_DevNodeW.argtypes = [_PDWORD, wintypes.LPWSTR, wintypes.DWORD]
    cm.CM_Get_DevNode_PropertyW.argtypes = [wintypes.DWORD, *prop_args]

    # DEVPROPKEY = GUID and DWORD, from devpkey.h. Resolve DEVPKEY_Device_InstanceId
    # on the interface, then DEVPKEY_Device_ContainerId on the corresponding node.
    instance_key = UUID("78c34fc8-104a-4aca-9ea4-524d52996e57").bytes_le + (
        256
    ).to_bytes(4, "little")
    container_key = UUID("8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c").bytes_le + (
        2
    ).to_bytes(4, "little")
    instance = ctypes.create_unicode_buffer(256)
    size = wintypes.DWORD(ctypes.sizeof(instance))
    kind = wintypes.DWORD()
    node = wintypes.DWORD()
    result = cm.CM_Get_Device_Interface_PropertyW(
        path, instance_key, ctypes.byref(kind), instance, ctypes.byref(size), 0
    )
    if result or kind.value != 0x12 or not instance.value:  # DEVPROP_TYPE_STRING
        raise OSError("无法获取 HID 接口实例。")
    if cm.CM_Locate_DevNodeW(ctypes.byref(node), instance, 0):
        raise OSError("无法定位 HID 设备节点。")
    guid = ctypes.create_string_buffer(16)
    size.value = ctypes.sizeof(guid)
    result = cm.CM_Get_DevNode_PropertyW(
        node, container_key, ctypes.byref(kind), guid, ctypes.byref(size), 0
    )
    if result or kind.value != 0x0D or size.value != 16 or not any(guid.raw):
        raise OSError("无法确认 USB 接口所属设备。")
    return guid.raw


class ReportPort:
    """One report at a time, checking the actual opened handle before any I/O."""

    def __init__(self, path: str, descriptor: Descriptor):
        self.path = path
        self.descriptor = descriptor
        self._api = hid._WindowsApi()
        self._handle = None
        kernel = self._api._kernel
        pointer = ctypes.POINTER(_Overlapped)
        h = wintypes.HANDLE
        kernel.CreateEventW.argtypes = [
            ctypes.c_void_p,
            wintypes.BOOL,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        kernel.CreateEventW.restype = h
        for method in (kernel.WriteFile, kernel.ReadFile):
            method.argtypes = [h, ctypes.c_void_p, wintypes.DWORD, _PDWORD, pointer]
            method.restype = wintypes.BOOL
        kernel.WaitForSingleObject.argtypes = [h, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CancelIoEx.argtypes = [h, pointer]
        kernel.CancelIoEx.restype = wintypes.BOOL
        kernel.GetOverlappedResult.argtypes = [h, pointer, _PDWORD, wintypes.BOOL]
        kernel.GetOverlappedResult.restype = wintypes.BOOL

    def __enter__(self):
        if self._handle is not None:
            raise RuntimeError("HID interface already open")
        # GENERIC_READ | GENERIC_WRITE, share both, OPEN_EXISTING, FILE_FLAG_OVERLAPPED.
        handle = self._api._kernel.CreateFileW(
            self.path, 0xC0000000, 3, None, 3, 0x40000000, None
        )
        if handle in (None, hid._INVALID_HANDLE):
            raise self._api._error("CreateFileW")
        try:
            if _describe(self._api, handle) != self.descriptor:
                raise OSError("HID 接口描述符已变化。")
        except BaseException:
            self._api.close(handle)
            raise
        self._handle = handle
        return self

    def __exit__(self, *args):
        handle, self._handle = self._handle, None
        if handle is not None:
            self._api.close(handle)

    def _transfer(self, method, buffer, timeout_ms: int) -> None:
        handle = self._handle
        if handle is None:
            raise RuntimeError("HID interface not open")
        if type(timeout_ms) is not int or not 0 < timeout_ms < 0xFFFFFFFF:
            raise ValueError("Expected a finite positive timeout")
        kernel = self._api._kernel
        count = wintypes.DWORD()
        operation = _Overlapped()
        operation.hEvent = kernel.CreateEventW(None, True, False, None)
        if not operation.hEvent:
            raise self._api._error("CreateEventW")
        pointer = ctypes.byref(operation)
        pending = False
        try:
            size = ctypes.sizeof(buffer)
            if not method(handle, buffer, size, None, pointer):
                if ctypes.get_last_error() != 997:  # ERROR_IO_PENDING
                    raise self._api._error("HID report")
                pending = True
                result = kernel.WaitForSingleObject(operation.hEvent, timeout_ms)
                if result == 258:  # WAIT_TIMEOUT
                    raise TimeoutError("HID report timed out")
                if result != 0:
                    raise self._api._error("WaitForSingleObject")
            pending = False
            if not kernel.GetOverlappedResult(
                handle, pointer, ctypes.byref(count), False
            ):
                raise self._api._error("GetOverlappedResult")
            if count.value != size:
                raise OSError("Incomplete HID report")
        finally:
            if pending:
                # Keep the buffer and OVERLAPPED alive until cancellation completes.
                kernel.CancelIoEx(handle, pointer)
                kernel.GetOverlappedResult(handle, pointer, ctypes.byref(count), True)
            self._api.close(operation.hEvent)

    def write(self, packet: bytes, timeout_ms: int = 1000) -> None:
        if (
            not isinstance(packet, bytes)
            or not packet
            or len(packet) != self.descriptor[5]
        ):
            raise ValueError("Invalid HID output report length")
        buffer = ctypes.create_string_buffer(packet, len(packet))
        self._transfer(self._api._kernel.WriteFile, buffer, timeout_ms)

    def read(self, timeout_ms: int = 300) -> bytes:
        buffer = ctypes.create_string_buffer(self.descriptor[4])
        self._transfer(self._api._kernel.ReadFile, buffer, timeout_ms)
        return buffer.raw
