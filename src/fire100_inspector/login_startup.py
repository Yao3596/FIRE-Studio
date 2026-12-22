"""Opt-in FIRE Studio startup for the current Windows user only."""

import re
import sys
from pathlib import Path

_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
_NAME = "FIRE Studio (AULA FIRE-100)"


def _command() -> str:
    # The bundled application's __file__ lives in a temporary extraction folder.
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):
        paths = (exe,)
    else:
        script = Path(__file__).resolve().parents[2] / "studio.pyw"
        paths = (exe.with_name("pythonw.exe"), script)
    if any(not path.is_absolute() or not path.is_file() for path in paths):
        raise OSError("找不到 FIRE Studio 启动文件，请检查程序位置。")
    command = " ".join(f'"{path}"' for path in paths) + " --background"
    if len(command.encode("utf-16-le")) > 260 * 2:
        raise OSError("自启动命令过长，请将 FIRE Studio 移到较短的路径。")
    return command


def _ours(previous: str, current: str) -> bool:
    if previous == current:
        return True
    # An explicit opt-in may replace an older release in the same folder.
    # Other folders, launchers and extra arguments do not belong to this install.
    release = r'"([^"]+\\)FIRE Studio [0-9]+\.[0-9]+\.[0-9]+\.exe" --background'
    old = re.fullmatch(release, previous)
    new = re.fullmatch(release, current)
    return bool(old and new and old[1] == new[1])


def is_enabled() -> bool:
    """Report an exact Run entry for this build. Never repair it on launch."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN) as key:
            command, kind = winreg.QueryValueEx(key, _NAME)
    except (ImportError, FileNotFoundError):
        return False
    return kind == winreg.REG_SZ and command == _command()


def set_enabled(enabled: bool) -> None:
    """Install or remove our value on an explicit user action."""
    try:
        import winreg
    except ImportError as exc:
        raise OSError("登录时启动仅支持 Windows。") from exc

    command = _command()
    access = winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE
    if enabled:
        key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _RUN, 0, access)
    else:
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN, 0, access)
        except FileNotFoundError:
            return
    with key:
        try:
            previous, kind = winreg.QueryValueEx(key, _NAME)
        except FileNotFoundError:
            if not enabled:
                return
        else:
            if kind != winreg.REG_SZ or not _ours(previous, command):
                raise OSError("存在其他同名启动项，已保留原设置。")
            if not enabled:
                winreg.DeleteValue(key, _NAME)
                return
            if command == previous:
                return
        winreg.SetValueEx(key, _NAME, 0, winreg.REG_SZ, command)
