"""Validated local FIRE-100 editing format. No HID or input event dispatch."""

from __future__ import annotations

import json
import os
import sqlite3
from collections import Counter
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import NamedTemporaryFile

from .keymap import KEYS

FN_INDEX = 96
NUM_PAD = {33, 34, 122, 50, 51, 52, 123, 68, 69, 70, 86, 87, 88, 106, 104, 105}
KEY_NAMES = {
    key.index: ("小键盘 " if key.index in NUM_PAD else "") + key.label for key in KEYS
}
KEY_NAMES.update({73: "左 Shift", 84: "右 Shift", 91: "左 Ctrl", 98: "右 Ctrl"})
TARGETS = {idx: name for idx, name in KEY_NAMES.items() if idx != FN_INDEX}
MODIFIERS = ("Ctrl", "Shift", "Alt", "Win")
MODIFIER_IDS = {73, 84, 91, 92, 93, 98}
MEDIA = {
    "play_pause": "播放 / 暂停",
    "stop": "停止",
    "previous": "上一首",
    "next": "下一首",
    "volume_up": "音量 +",
    "volume_down": "音量 −",
    "mute": "静音",
}
LOCKS = {
    "disable_win": "禁用 Win",
    "disable_altf4": "禁用 Alt + F4",
    "disable_alttab": "禁用 Alt + Tab",
}
SLEEP_MINUTES = (0, 1, 5, 30)
LEVELS = (1, 2, 3, 4, 5)
# Studio file limits, independent of any firmware capacity.
MAX_MACROS = 32
MAX_EVENTS = 256
MAX_DELAY = 60000
MAX_REPEAT = 255
MAX_BYTES = 2 * 1024 * 1024


def empty_plan() -> dict:
    return {
        "model": "AULA FIRE-100",
        "version": 1,
        "layers": {"base": {}, "fn": {}},
        "macros": {},
        "settings": {},
    }


def _fields(obj, *names):
    if not isinstance(obj, dict) or obj.keys() != set(names):
        raise ValueError("方案字段不符合格式，应包含 " + "、".join(names))


def _target(idx):
    if type(idx) is not int or idx not in TARGETS:
        raise ValueError("按键编号无效或为保留的 Fn 键")


def validate_macro(macro: dict) -> None:
    _fields(macro, "repeat", "events")
    if type(macro["repeat"]) is not int or not 1 <= macro["repeat"] <= MAX_REPEAT:
        raise ValueError(f"循环次数必须为 1–{MAX_REPEAT}")
    events = macro["events"]
    if not isinstance(events, list) or not 1 <= len(events) <= MAX_EVENTS:
        raise ValueError(f"每个宏请添加 1–{MAX_EVENTS} 个按下或松开动作")
    held = set()
    for step, event in enumerate(events, 1):
        _fields(event, "action", "key", "after_ms")
        idx, delay = event["key"], event["after_ms"]
        _target(idx)
        if type(delay) is not int or not 0 <= delay <= MAX_DELAY:
            raise ValueError(f"第 {step} 步的延时必须是 0–{MAX_DELAY} 毫秒的整数")
        if event["action"] == "down":
            if idx in held:
                raise ValueError(f"第 {step} 步重复按下了 {TARGETS[idx]}")
            held.add(idx)
        elif event["action"] == "up":
            if idx not in held:
                raise ValueError(f"第 {step} 步的 {TARGETS[idx]} 尚未按下")
            held.remove(idx)
        else:
            raise ValueError(f"第 {step} 步动作无效")
    if held:
        raise ValueError("尚未松开 " + "、".join(TARGETS[i] for i in sorted(held)))


def _validate_binding(binding: dict, macros: dict) -> None:
    if not isinstance(binding, dict) or "type" not in binding:
        raise ValueError("按键映射格式错误")
    kind = binding.get("type")
    if kind == "disabled":
        _fields(binding, "type")
        return
    if kind == "chord":
        _fields(binding, "type", "target", "modifiers")
        _target(binding["target"])
        if binding["target"] in MODIFIER_IDS:
            raise ValueError("组合键的主键不能是修饰键")
        mods = binding["modifiers"]
        if (
            not isinstance(mods, list)
            or not 1 <= len(mods) <= len(MODIFIERS)
            or any(mod not in MODIFIERS for mod in mods)
            or len(set(mods)) != len(mods)
        ):
            raise ValueError("请选择至少一个修饰键，且不要重复")
        return
    _fields(binding, "type", "target")
    target = binding["target"]
    if kind == "key":
        _target(target)
    elif kind == "media":
        if not isinstance(target, str) or target not in MEDIA:
            raise ValueError("多媒体功能无效")
    elif kind == "macro":
        if not isinstance(target, str) or target not in macros:
            raise ValueError("请先在宏编辑中保存宏，再分配按键")
    else:
        raise ValueError("不支持的映射类型")


def validate_plan(plan: dict) -> None:
    _fields(plan, *empty_plan())
    if (
        plan["model"] != "AULA FIRE-100"
        or type(plan["version"]) is not int
        or plan["version"] != 1
    ):
        raise ValueError("仅支持 FIRE-100 的第 1 版按键方案")
    macros = plan["macros"]
    if not isinstance(macros, dict) or len(macros) > MAX_MACROS:
        raise ValueError(f"本地方案最多保存 {MAX_MACROS} 个宏")
    for name, macro in macros.items():
        if (
            not isinstance(name, str)
            or not 1 <= len(name) <= 32
            or not name.isprintable()
            or name.strip() != name
        ):
            raise ValueError("宏名称应为 1–32 个可显示字符，首尾不可有空格")
        validate_macro(macro)
    _fields(plan["layers"], "base", "fn")
    valid_sources = {str(i) for i in TARGETS}
    for entries in plan["layers"].values():
        if not isinstance(entries, dict) or entries.keys() - valid_sources:
            raise ValueError("映射来源不是可编辑的 FIRE-100 键位")
        for binding in entries.values():
            _validate_binding(binding, macros)
    settings = plan["settings"]
    choices = {"sleep_minutes": SLEEP_MINUTES, "response_level": LEVELS}
    if (
        not isinstance(settings, dict)
        or settings.keys() - choices.keys() - LOCKS.keys()
    ):
        raise ValueError("设备设置包含未知项")
    for key, value in settings.items():
        if key in choices:
            if type(value) is not int or value not in choices[key]:
                raise ValueError("休眠时间或响应档位超出范围")
        elif type(value) is not bool:
            raise ValueError("锁键设置须为布尔值")


def edit_macro(plan: dict, old_name: str | None, name: str, macro: dict | None) -> dict:
    """Rename references on both layers. Never leave dangling assignments."""
    updated = deepcopy(plan)
    macros = updated["macros"]
    if name != old_name and name in macros:
        raise ValueError("此宏名称已存在")
    if old_name is not None:
        if old_name not in macros:
            raise ValueError("找不到要修改的宏")
        for entries in updated["layers"].values():
            for idx, binding in entries.items():
                if binding == {"type": "macro", "target": old_name}:
                    if macro is None:
                        raise ValueError(f"请先解除 {KEY_NAMES[int(idx)]} 对此宏的引用")
                    binding["target"] = name
        del macros[old_name]
    if macro is not None:
        macros[name] = deepcopy(macro)
    validate_plan(updated)
    return updated


def _unique_fields(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError("JSON 中存在重复字段")
        obj[key] = value
    return obj


def load_plan(path: Path) -> dict:
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("方案超过 2 MiB")
    try:
        plan = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique_fields)
    except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
        raise ValueError("无法解析方案，请使用 UTF-8 JSON 文件") from exc
    validate_plan(plan)
    return plan


def save_plan(path: Path, plan: dict) -> None:
    validate_plan(plan)
    if path.suffix.lower() != ".json":
        raise ValueError("方案只可保存为 .json 文件")
    data = (json.dumps(plan, ensure_ascii=False, indent=2) + "\n").encode()
    if len(data) > MAX_BYTES:
        raise ValueError("方案超过 2 MiB")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            temp = Path(tmp.name)
            tmp.write(data)
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


# Keep stored values as-is. For instance, sleep_time=1 is not evidence that
# the on-wire value 1 means one minute.
OEM_FIELDS = {
    "sleep_time": "休眠时间",
    "key_respondtime": "响应档位",
    "sleep_light": "休眠灯光",
    "fn_layer": "Fn 层",
    "fn_switch": "Fn 开关",
    "gamemode": "游戏模式",
    **LOCKS,
}


def read_original(path: Path) -> list[dict]:
    """One read-only snapshot of saved OEM profiles, excluding app paths and text."""
    profiles = []
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.3)
    ) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        macros = db.execute("SELECT COUNT(*) FROM t_macro_data").fetchone()[0]
        for ident, name, active in db.execute(
            "SELECT profile, name, status FROM t_profile_data ORDER BY profile"
        ):
            values = dict(
                db.execute(
                    "SELECT key, value FROM t_config_data WHERE profile=? ORDER BY config_id",
                    (ident,),
                )
            )
            fields = {label: values.get(k) for k, label in OEM_FIELDS.items()}
            lights = db.execute(
                "SELECT mode, brightness, speed FROM t_light_data "
                "WHERE profile=? AND status=1 ORDER BY light_id",
                (ident,),
            ).fetchall()
            if len(lights) == 1:
                fields.update(zip(("灯效模式", "灯光亮度", "灯光速度"), lights[0]))
            elif len(lights) > 1:
                fields["灯效模式"] = "多条活动记录"
            rows = db.execute(
                "SELECT fn_layer, key_code, layout_value, macro_type, macro_value, "
                "macro_value2, macro_value3 FROM t_key_macro_data "
                "WHERE profile=? ORDER BY key_id",
                (ident,),
            ).fetchall()
            fields["键位映射条数"] = len(rows)
            fields["全库宏数量"] = macros
            counts = Counter()
            for layer, code, *params in rows:
                label = f"层 {layer} · 键码 {code}"
                counts[label] += 1
                if counts[label] > 1:
                    label += f" · 记录 {counts[label]}"
                fields[label] = " / ".join("—" if v is None else str(v) for v in params)
            profiles.append(
                {"id": ident, "name": name, "active": active == 1, "fields": fields}
            )
    return profiles


def compare_original(first: dict, second: dict) -> list[tuple]:
    left, right = first["fields"], second["fields"]
    return [(k, left.get(k), right.get(k)) for k in dict.fromkeys([*left, *right])]
