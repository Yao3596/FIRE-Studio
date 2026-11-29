"""Controlled wired brightness trial; hardware calls require --trial."""

import argparse
import csv
import io
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Optional, Sequence, TextIO

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from fire100_inspector.cli import _default_db_path
from fire100_inspector.hid_backend import WiredControl, find_wired_control_path
from fire100_inspector.lighting import build_lighting_reports
from fire100_inspector.lighting_trial import run_trial
from fire100_inspector.profiles import read_saved_profiles


_FIELDS = ("mode", "color_value", "colorful", "brightness", "speed", "direction")


def is_oem_running() -> bool:
    """Fail closed if the Windows process list cannot be read."""
    try:
        result = subprocess.run(
            ["tasklist.exe", "/FI", "IMAGENAME eq DeviceDriver.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("无法检查原厂程序是否运行：{}".format(exc)) from exc
    if result.returncode:
        raise RuntimeError("无法检查原厂程序是否运行：{}".format(result.stderr.strip()))
    output = result.stdout.strip()
    if output.casefold() == "info: no tasks are running which match the specified criteria.":
        return False
    try:
        rows = list(csv.reader(io.StringIO(output), strict=True))
    except csv.Error as exc:
        raise RuntimeError("无法确认原厂程序是否运行：tasklist 输出格式错误") from exc
    if rows and all(
        len(row) >= 2 and row[0].casefold() == "devicedriver.exe" and row[1].isdigit()
        for row in rows
    ):
        return True
    raise RuntimeError("无法确认原厂程序是否运行：tasklist 返回了意外内容")


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    stdout: Optional[TextIO] = None,
    stderr: Optional[TextIO] = None,
) -> int:
    parser = argparse.ArgumentParser(description="FIRE-100 有线亮度往返测试")
    parser.add_argument("--trial", action="store_true", help="发送目标亮度并在 3 秒后恢复原值")
    parser.add_argument("--brightness", type=int, required=True, help="目标亮度（0-5）")
    parser.add_argument("--db", type=Path, default=_default_db_path(), help="原厂 SQLite 配置库路径")
    args = parser.parse_args(argv)
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr

    if not args.trial:
        print("此命令默认不访问硬件。先运行 plan_lighting.py 检查报文；实测需添加 --trial。", file=out)
        return 1
    try:
        if is_oem_running():
            raise RuntimeError("DeviceDriver.exe 仍在运行；请先正常退出原厂程序，再进行亮度测试")
        saved = read_saved_profiles(args.db)
        light = saved.get("active_light")
        if light is None:
            raise ValueError("原厂配置库没有启用灯效")
        original = {key: light[key] for key in _FIELDS}
        build_lighting_reports(original)
        if args.brightness == original["brightness"]:
            raise ValueError("目标 brightness 必须与当前保存值不同")
        build_lighting_reports(dict(original, brightness=args.brightness))
        path = find_wired_control_path()
        with WiredControl(path) as transport:
            result = run_trial(original, args.brightness, transport)
    except (OSError, RuntimeError, ValueError, sqlite3.Error, KeyError, TypeError) as exc:
        print("亮度测试未完成：{}".format(exc), file=err)
        return 1

    if not result["restore_sequence_ok"]:
        print("恢复失败：报文发送或 ACK 检查出错：{}。请用原厂软件重新应用原配置。".format("; ".join(result["restore_errors"])), file=err)
        return 2
    if result["target_errors"]:
        print("目标亮度报文发送或 ACK 检查有误：{}。恢复报文未报错，请目视确认实际亮度。".format("; ".join(result["target_errors"])), file=err)
        return 1
    if result["interrupted"]:
        print("测试已中断，恢复报文未报错；请目视确认实际亮度。", file=err)
        return 130
    print("亮度往返测试已完成，恢复报文发送及 ACK 检查未报错。请目视确认实际亮度，以及灯光是否曾短暂变化。", file=out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
