"""Offline reconstruction of FIRE-100 USB key layers. No HID calls or playback.

The OEM program replaces a complete layer even for a single-key edit. A saved
SQLite profile can be stale, so neither payload is a verified device backup.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from .editor_data import TARGETS, validate_plan

# Exact key_index -> code pairs from the FIRE-100 rgb-keyboard.xml. The holes
# between index groups are intentional. Fn (96, code AF) is reserved in Studio.
_CODES = {
    first + offset: value
    for first, block in (
        (1, "29 3a 3b 3c 3d 3e 3f 40 41 42 43 44 45"),
        (19, "35 1e 1f 20 21 22 23 24 25 26 27 2d 2e 53 54 55"),
        (37, "2b 14 1a 08 15 17 1c 18 0c 12 13 2f 30 5f 60 61"),
        (55, "39 04 16 07 09 0a 0b 0d 0e 0f 33 34 31 5c 5d 5e"),
        (73, "e1 1d 1b 06 19 05 11 10 36 37 38 e5 28 59 5a 5b"),
        (91, "e0 e3 e2 2c"),
        (98, "e4 50 51 52 4f 2a 62 63 58"),
        (112, "46 47"),
        (117, "4a 4b 4c 4d 4e 56 57"),
    )
    for offset, value in enumerate(bytes.fromhex(block))
}
_INDICES = {code: idx for idx, code in _CODES.items()}
_MODS = {"Ctrl": 1, "Shift": 2, "Alt": 4, "Win": 8}
_MEDIA = {
    "play_pause": 0xCD,
    "stop": 0xB7,
    "previous": 0xB6,
    "next": 0xB5,
    "volume_up": 0xE9,
    "volume_down": 0xEA,
    "mute": 0xE2,
}
_LAYER_ID = {"base": 0, "fn": 1}
_PAYLOAD_SIZE = 9 * 64
_END = b"\xaa\x55"


def _check_layer(layer: str) -> None:
    if layer not in ("base", "fn"):
        raise ValueError("必须明确指定单键层 base 或 Fn 层 fn")


@dataclass(frozen=True)
class KeyLayer:
    """One entire layer image with 4 control and 9 data reports for comparison."""

    layer: str
    payload: bytes
    ack_indices = (0, 1, 11, 12)

    def __post_init__(self):
        _check_layer(self.layer)
        if (
            not isinstance(self.payload, bytes)
            or len(self.payload) != _PAYLOAD_SIZE
            or not self.payload.endswith(_END)
        ):
            raise ValueError("按键层长度或结束标记不符合 FIRE-100 原厂格式")

    @property
    def reports(self) -> tuple[bytes, ...]:
        init = 0x11 if self.layer == "base" else 0x27
        return (
            b"\x00\x04\x18" + bytes(62),
            bytes((0, 4, init)) + bytes(6) + b"\x09" + bytes(55),
            *(b"\x00" + self.payload[n : n + 64] for n in range(0, _PAYLOAD_SIZE, 64)),
            b"\x00\x04\x02" + bytes(62),
            b"\x00\x04\xf0" + bytes(62),
        )


@dataclass(frozen=True)
class KeyChange:
    """Offline comparison based exclusively on the specified saved profile."""

    profile: int
    index: int
    before: KeyLayer
    after: KeyLayer

    @property
    def changed_indices(self) -> tuple[int, ...]:
        return tuple(
            offset // 4
            for offset in range(0, _PAYLOAD_SIZE, 4)
            if self.before.payload[offset : offset + 4]
            != self.after.payload[offset : offset + 4]
        )


def _key_record(code: int, modifiers: int) -> bytes:
    # DeviceDriver.exe 0x451B80 converts single modifiers to a bit mask.
    if 0xE0 <= code <= 0xE7:
        if modifiers:
            raise ValueError("不支持把修饰键用作组合键的主键")
        modifiers = 1 << (code - 0xE0)
        code = 0
    return bytes((2, modifiers, code, 0))


def _record(binding: dict | None) -> bytes:
    if binding is None:
        return bytes(4)
    kind = binding["type"]
    if kind == "disabled":
        return b"\x05\x03\x00\x00"
    if kind == "media":
        return bytes((3, _MEDIA[binding["target"]], 0, 0))
    if kind in ("key", "chord"):
        mask = sum(_MODS[mod] for mod in binding.get("modifiers", ()))
        return _key_record(_CODES[binding["target"]], mask)
    raise ValueError("不能将本地宏名称推断为原厂板载宏槽位")


def _pack(layer: str, records: dict[int, bytes]) -> KeyLayer:
    data = bytearray(_PAYLOAD_SIZE)
    for idx, record in records.items():
        data[4 * idx : 4 * idx + 4] = record
    data[-2:] = _END
    return KeyLayer(layer, bytes(data))


def build_key_layer(plan: dict, layer: str) -> KeyLayer:
    """Rebuild one full Studio layer. Omitted indices have zero records."""
    _check_layer(layer)
    validate_plan(plan)
    return _pack(layer, {int(k): _record(v) for k, v in plan["layers"][layer].items()})


def _saved_record(kind: int, value: int, mask: int, extra: int) -> bytes:
    if any(type(n) is not int for n in (kind, value, mask, extra)):
        raise ValueError("原厂键位参数缺失或类型异常")
    if (kind, value, mask, extra) == (1, 1, 0, 0):
        return _record({"type": "disabled"})
    if kind == 2 and value in _INDICES and 0 <= mask <= 15 and extra == 0:
        return _key_record(value, mask)
    if kind == 6 and 1 <= value <= len(_MEDIA) and mask == extra == 0:
        return _record({"type": "media", "target": tuple(_MEDIA)[value - 1]})
    raise ValueError("原厂档案含未确认的键位参数或宏，无法构建完整对照层")


def _saved_layer(path: Path, profile: int, layer: str) -> KeyLayer:
    records = {}
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.3)
    ) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        count = db.execute(
            "SELECT COUNT(*) FROM t_profile_data WHERE profile=?",
            (profile,),
        ).fetchone()[0]
        if count != 1:
            raise ValueError("找不到唯一的原厂档案")
        rows = db.execute(
            "SELECT key_code, macro_type, macro_value, macro_value2, macro_value3 "
            "FROM t_key_macro_data WHERE profile=? AND fn_layer=? ORDER BY key_id",
            (profile, _LAYER_ID[layer]),
        )
        for code, *values in rows:
            if type(code) is not int or code not in _INDICES:
                raise ValueError("原厂档案包含未知或保留的源键码")
            idx = _INDICES[code]
            if idx in records:
                raise ValueError("原厂档案存在重复键位，无法确定应保留的记录")
            records[idx] = _saved_record(*values)
    return _pack(layer, records)


def plan_single_key(
    db_path: Path, profile: int, plan: dict, layer: str, index: int
) -> KeyChange:
    """Patch only the chosen slot in a copy of an OEM saved layer.

    A missing binding in Studio means removing that override. This models the
    OEM default action and cannot prove the actual keyboard's previous state.
    """
    _check_layer(layer)
    if type(profile) is not int or not 1 <= profile < 2**63:
        raise ValueError("原厂档案编号无效")
    if type(index) is not int or index not in TARGETS:
        raise ValueError("按键不存在或为保留的 Fn 键")
    validate_plan(plan)
    record = _record(plan["layers"][layer].get(str(index)))
    before = _saved_layer(db_path, profile, layer)
    data = bytearray(before.payload)
    data[4 * index : 4 * index + 4] = record
    return KeyChange(profile, index, before, KeyLayer(layer, bytes(data)))
