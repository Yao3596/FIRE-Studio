"""Read-only Windows PnP detection for the FIRE-100 transports."""

import json
import re
import subprocess


_TRANSPORTS = {
    ("0C45", "800A", "00"): ("usb", "keyboard_interface_present"),
    ("05AC", "024F", "03"): ("2.4g", "receiver_present_only"),
}
_INSTANCE_ID = re.compile(
    r"^(?:HID|USB)\\VID_([0-9A-F]{4})&PID_([0-9A-F]{4})&MI_([0-9A-F]{2})"
    r"(?:&[^\\]+)?\\.",
)
_PNP_COMMAND = (
    "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
    "Get-PnpDevice -PresentOnly -ErrorAction Stop | "
    "Select-Object -Property InstanceId | ConvertTo-Json -Compress"
)


def _present_instance_ids() -> list[str]:
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _PNP_COMMAND],
            capture_output=True,
            check=True,
            encoding="utf-8-sig",
            timeout=30,
        )
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or "").strip() or str(error)
        raise RuntimeError(f"Windows PnP enumeration failed: {detail}") from error
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as error:
        raise RuntimeError(f"Windows PnP enumeration failed: {error}") from error

    try:
        entries = json.loads(result.stdout.strip() or "null")
    except json.JSONDecodeError as error:
        raise RuntimeError(f"Windows PnP returned invalid JSON: {error.msg}") from error

    if entries is None:
        return []
    if isinstance(entries, dict):
        entries = [entries]
    if not isinstance(entries, list) or any(
        not isinstance(entry, dict) or not isinstance(entry.get("InstanceId"), str)
        for entry in entries
    ):
        raise RuntimeError("Windows PnP returned JSON without valid InstanceId fields.")
    return [entry["InstanceId"] for entry in entries]


def detect_transports() -> list[dict]:
    """Report the presence of the documented wired and receiver interfaces."""
    matches = {identity: [] for identity in _TRANSPORTS}
    for instance_id in _present_instance_ids():
        match = _INSTANCE_ID.match(instance_id.upper())
        if match and match.groups() in matches:
            matches[match.groups()].append(instance_id)

    return [
        {
            "transport": transport,
            "present": bool(matches[identity]),
            "meaning": meaning,
            "instance_ids": matches[identity],
        }
        for identity, (transport, meaning) in _TRANSPORTS.items()
    ]
