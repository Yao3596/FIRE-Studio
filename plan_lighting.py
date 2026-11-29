"""Offline FIRE-100 lighting report planner; never opens a HID device."""

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Optional, Sequence, TextIO

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from fire100_inspector.lighting import build_lighting_reports
from fire100_inspector.profiles import read_saved_profiles


_FIELDS = ("mode", "color_value", "colorful", "brightness", "speed", "direction")


def _default_db_path() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / "AULA FIRE-100 Driver Files" / "db" / "AULA FIRE-100_datav1.db"


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    stdout: Optional[TextIO] = None,
    stderr: Optional[TextIO] = None,
) -> int:
    parser = argparse.ArgumentParser(description="离线生成 FIRE-100 有线灯效报文；不写入键盘")
    parser.add_argument("--brightness", type=int, help="仅在报文计划中覆盖亮度（0-5）")
    parser.add_argument("--db", type=Path, default=_default_db_path(), help="原厂 SQLite 配置库路径")
    args = parser.parse_args(argv)
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr

    try:
        saved = read_saved_profiles(args.db)
        light = saved.get("active_light")
        if light is None:
            raise ValueError("原厂配置库没有启用灯效")
        original = {key: light[key] for key in _FIELDS}
        build_lighting_reports(original)
        proposed = original.copy()
        if args.brightness is not None:
            proposed["brightness"] = args.brightness
        reports = build_lighting_reports(proposed)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        print("无法生成灯效报文计划：{}".format(exc), file=err)
        return 1

    plan = {
        "status": "offline_unverified",
        "hardware_write": False,
        "source": "software_database",
        "active_profile": saved.get("active_profile", {}).get("profile"),
        "original": original,
        "proposed": proposed,
        "reports": [
            {
                "name": item["name"],
                "expect_ack": item["expect_ack"],
                "hex": item["report"].hex(" ").upper(),
            }
            for item in reports
        ],
    }
    print(json.dumps(plan, ensure_ascii=True, indent=2), file=out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
