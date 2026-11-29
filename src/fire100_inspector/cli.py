"""Command line entry point for the read-only inspector."""

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Optional, Sequence, TextIO

from .device import detect_transports
from .profiles import read_saved_profiles


def _default_db_path() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / "AULA FIRE-100 Driver Files" / "db" / "AULA FIRE-100_datav1.db"


def _default_language_path() -> Optional[Path]:
    program_files = os.environ.get("ProgramFiles(x86)")
    base = Path(program_files) if program_files else Path("C:/Program Files (x86)")
    path = base / "AULA FIRE-100" / "language" / "2052.lan"
    return path if path.is_file() else None


def _print_text(device: Optional[dict], saved: Optional[dict], out: TextIO) -> None:
    print("设备接口（Windows PnP）：", file=out)
    if device is None:
        print("- 无法扫描", file=out)
    else:
        for entry in device["transports"]:
            label = "USB 有线" if entry["transport"] == "usb" else "2.4G 接收器"
            state = "已检测到" if entry["present"] else "未检测到"
            print("- {}：{}".format(label, state), file=out)
        print("  2.4G 仅表示接收器存在，无法证明键盘正在通信。", file=out)

    print("\n原厂软件保存的配置（非键盘实时回读）：", file=out)
    if saved is None:
        print("- 无法读取", file=out)
        return
    active = saved.get("active_profile")
    profiles = saved.get("profiles", [])
    print("- 档案列表：", file=out)
    for profile in profiles:
        current = "（当前）" if active and profile.get("profile") == active.get("profile") else ""
        print("  {}: {}{}".format(profile.get("profile", "?"), profile.get("name", ""), current), file=out)
    if active:
        print("- 当前档案：{}（编号 {}）".format(active.get("name", ""), active.get("profile", "?")), file=out)
    else:
        print("- 当前档案：未标记", file=out)
    light = saved.get("active_light")
    if light:
        label = light.get("label") or light.get("name") or light.get("mode")
        print("- 当前灯效：{}（模式 {}，亮度 {}，速度 {}）".format(
            label, light.get("mode", "?"), light.get("brightness", "?"), light.get("speed", "?")
        ), file=out)
    else:
        print("- 当前灯效：未标记", file=out)
    config = saved.get("config", {})
    if config:
        print("- 配置项：", file=out)
        for key, value in sorted(config.items()):
            print("  {} = {}".format(key, value), file=out)


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    stdout: Optional[TextIO] = None,
    stderr: Optional[TextIO] = None,
) -> int:
    """Read Windows PnP and the app's saved SQLite state, then render a report."""
    parser = argparse.ArgumentParser(description="AULA FIRE-100 只读检查工具")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--db", type=Path, default=_default_db_path(), help="原厂 SQLite 配置库路径")
    parser.add_argument("--language", type=Path, default=None, help="原厂语言文件路径")
    args = parser.parse_args(argv)
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    language = args.language if args.language is not None else _default_language_path()

    device = None
    saved = None
    errors = []
    try:
        device = {"source": "windows_pnp", "transports": detect_transports()}
    except (OSError, RuntimeError, ValueError) as exc:
        errors.append({"source": "windows_pnp", "message": str(exc)})
    try:
        saved = read_saved_profiles(args.db, language)
    except (OSError, sqlite3.Error, ValueError) as exc:
        errors.append({"source": "software_database", "message": str(exc)})

    if args.json:
        print(json.dumps(
            {"device": device, "saved_configuration": saved, "errors": errors},
            ensure_ascii=True,
            indent=2,
        ), file=out)
    else:
        _print_text(device, saved, out)
        for item in errors:
            label = "设备扫描失败" if item["source"] == "windows_pnp" else "配置库读取失败"
            print("{}：{}".format(label, item["message"]), file=err)
    return 0 if device is not None or saved is not None else 1
