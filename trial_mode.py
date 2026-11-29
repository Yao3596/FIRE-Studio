"""Controlled wired lighting-mode trial; hardware calls require --trial."""

import argparse
import sqlite3
import sys
from pathlib import Path
from typing import Optional, Sequence, TextIO

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from fire100_inspector.cli import _default_db_path
from fire100_inspector.hid_backend import WiredControl, find_wired_control_path
from fire100_inspector.lighting import build_lighting_reports
from fire100_inspector.lighting_trial import run_mode_trial
from fire100_inspector.profiles import read_saved_profiles
from trial_brightness import is_oem_running


_FIELDS = ("mode", "color_value", "colorful", "brightness", "speed", "direction")


def _saved_mode_pair(saved: dict, target_mode: int) -> dict:
    """Accept only the known 2→1 pair with identical non-mode report fields."""
    if target_mode != 1:
        raise ValueError("此测试只支持切到 mode 1（静态恒亮）")
    active = saved.get("active_light")
    if active is None:
        raise ValueError("原厂配置库没有启用灯效")
    original = {key: active[key] for key in _FIELDS}
    if original["mode"] != 2:
        raise ValueError("当前保存灯效不是 mode 2（单点亮）；测试已取消")
    candidates = [
        row for row in saved["lights"]
        if row["profile"] == active["profile"] and row["mode"] == target_mode
    ]
    if len(candidates) != 1:
        raise ValueError("找不到唯一的 mode 1（静态恒亮）保存配置")
    target_row = candidates[0]
    if any(target_row[key] != original[key] for key in _FIELDS if key != "mode"):
        raise ValueError("静态恒亮与当前灯效的其他设置不同；测试已取消")
    build_lighting_reports(original)
    build_lighting_reports(dict(original, mode=target_mode))
    return original


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    stdout: Optional[TextIO] = None,
    stderr: Optional[TextIO] = None,
) -> int:
    parser = argparse.ArgumentParser(description="FIRE-100 有线灯效切换往返测试")
    parser.add_argument("--trial", action="store_true", help="发送静态恒亮并在 5 秒后恢复单点亮")
    parser.add_argument("--mode", type=int, required=True, help="目标灯效 mode（此测试只支持 1）")
    parser.add_argument("--db", type=Path, default=_default_db_path(), help="原厂 SQLite 配置库路径")
    args = parser.parse_args(argv)
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr

    if not args.trial:
        print("此命令默认不访问硬件；实测需添加 --trial。", file=out)
        return 1
    try:
        if is_oem_running():
            raise RuntimeError("DeviceDriver.exe 仍在运行；请先正常退出原厂程序")
        original = _saved_mode_pair(read_saved_profiles(args.db), args.mode)
        path = find_wired_control_path()
        with WiredControl(path) as transport:
            result = run_mode_trial(original, args.mode, transport)
    except (OSError, RuntimeError, ValueError, sqlite3.Error, KeyError, TypeError) as exc:
        print("灯效切换测试未完成：{}".format(exc), file=err)
        return 1

    if not result["restore_sequence_ok"]:
        print("恢复失败：报文发送或 ACK 检查出错：{}。请用原厂软件重新应用原灯效。".format("; ".join(result["restore_errors"])), file=err)
        return 2
    if result["target_errors"]:
        print("目标灯效报文发送或 ACK 检查有误：{}。恢复报文未报错，请目视确认原灯效。".format("; ".join(result["target_errors"])), file=err)
        return 1
    if result["interrupted"]:
        print("测试已中断，恢复报文未报错；请目视确认原灯效。", file=err)
        return 130
    print("灯效切换往返测试已完成，恢复报文发送及 ACK 检查未报错。请目视确认两次灯效变化。", file=out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
