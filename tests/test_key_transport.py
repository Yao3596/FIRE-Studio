"""Independent vectors from the 1.0.0.0 FIRE-100 driver and synthetic profiles."""

import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector.editor_data import TARGETS, empty_plan
from fire100_inspector.key_transport import KeyLayer, build_key_layer, plan_single_key


class OfflineLayerTests(unittest.TestCase):
    def test_empty_oem_table_and_control_sequence(self):
        for layer, opcode in (("base", 0x11), ("fn", 0x27)):
            with self.subTest(layer=layer):
                result = build_key_layer(empty_plan(), layer)
                frames = result.reports
                self.assertEqual(len(frames), 13)
                self.assertEqual(result.ack_indices, (0, 1, 11, 12))
                self.assertTrue(all(len(f) == 65 and f[0] == 0 for f in frames))
                self.assertEqual(frames[0], bytes.fromhex("00 04 18") + bytes(62))
                self.assertEqual(
                    frames[1], bytes((0, 4, opcode)) + bytes(6) + b"\x09" + bytes(55)
                )
                self.assertEqual(frames[2:10], (bytes(65),) * 8)
                self.assertEqual(frames[10], bytes(63) + b"\xaa\x55")
                self.assertEqual(frames[11], b"\x00\x04\x02" + bytes(62))
                self.assertEqual(frames[12], b"\x00\x04\xf0" + bytes(62))
                self.assertEqual(b"".join(f[1:] for f in frames[2:11]), result.payload)

    def test_known_indices_and_modifier_translation(self):
        plan = empty_plan()
        plan["layers"]["base"] = {
            "1": {"type": "disabled"},
            "56": {"type": "key", "target": 57},
            "85": {"type": "key", "target": 106},
            "98": {"type": "key", "target": 91},
            "103": {"type": "key", "target": 98},
            "106": {"type": "key", "target": 85},
            "123": {"type": "chord", "modifiers": ["Alt", "Ctrl", "Win"], "target": 9},
        }
        raw = bytearray(576)
        raw[4:8] = b"\x05\x03\x00\x00"
        raw[224:228] = b"\x02\x00\x16\x00"
        raw[340:344] = b"\x02\x00\x58\x00"
        raw[392:396] = b"\x02\x01\x00\x00"
        raw[412:416] = b"\x02\x10\x00\x00"
        raw[424:428] = b"\x02\x00\x28\x00"
        raw[492:496] = b"\x02\x0d\x41\x00"  # OEM F8 code, not Windows scan 0x42
        raw[574:576] = b"\xaa\x55"
        result = build_key_layer(plan, "base")
        self.assertEqual(result.payload, bytes(raw))
        self.assertEqual(result.reports[5][33:37], b"\x02\x00\x16\x00")
        self.assertEqual(build_key_layer(plan, "fn").payload, bytes(574) + b"\xaa\x55")

    def test_fn_media_codes(self):
        plan = empty_plan()
        functions = (
            "play_pause",
            "stop",
            "previous",
            "next",
            "volume_up",
            "volume_down",
            "mute",
        )
        for index, name in enumerate(functions, 1):
            plan["layers"]["fn"][str(index)] = {"type": "media", "target": name}
        payload = build_key_layer(plan, "fn").payload
        self.assertEqual(
            payload[4:32],
            bytes.fromhex(
                "03 cd 00 00 03 b7 00 00 03 b6 00 00 03 b5 00 00 "
                "03 e9 00 00 03 ea 00 00 03 e2 00 00"
            ),
        )

    def test_all_99_indices_have_distinct_encodings_and_gaps_are_zero(self):
        plan = empty_plan()
        plan["layers"]["fn"] = {str(i): {"type": "key", "target": i} for i in TARGETS}
        payload = build_key_layer(plan, "fn").payload
        slots = [payload[n : n + 4] for n in range(0, 572, 4)]
        self.assertEqual(
            {i for i, record in enumerate(slots) if any(record)}, set(TARGETS)
        )
        self.assertEqual(len(set(slots)), 100)
        self.assertEqual(slots[96], bytes(4))
        self.assertEqual(slots[33], b"\x02\x00\x54\x00")
        self.assertEqual(slots[83], b"\x02\x00\x38\x00")

    def test_unknown_layer_broken_data_and_local_macro_rejected(self):
        for arg in (None, "Fn", 0):
            with self.assertRaises(ValueError):
                build_key_layer(empty_plan(), arg)
        for payload in (bytes(576), bytes(574), b"\xaa\x55"):
            with self.assertRaises(ValueError):
                KeyLayer("base", payload)
        plan = empty_plan()
        plan["macros"]["宏"] = {
            "repeat": 1,
            "events": [
                {"action": action, "key": 1, "after_ms": 10}
                for action in ("down", "up")
            ],
        }
        plan["layers"]["base"]["56"] = {"type": "macro", "target": "宏"}
        with self.assertRaisesRegex(ValueError, "宏槽位"):
            build_key_layer(plan, "base")


class SavedProfileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "synthetic.db"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE t_profile_data(profile);
                INSERT INTO t_profile_data VALUES(1),(2);
                CREATE TABLE t_key_macro_data(key_id INTEGER PRIMARY KEY,profile,fn_layer,
                    key_code,macro_type,macro_value,macro_value2,macro_value3);
                INSERT INTO t_key_macro_data VALUES
                    (1,1,0,4,2,22,1,0),
                    (2,1,0,41,6,7,0,0),
                    (3,1,0,5,1,1,0,0),
                    (4,1,1,4,2,228,0,0),
                    (5,2,1,4,3,12,1,0);
            """)

    def test_single_slot_patch_preserves_unrelated_saved_overrides(self):
        plan = empty_plan()
        plan["layers"]["base"] = {
            "56": {"type": "key", "target": 85},
            "1": {"type": "disabled"},
        }
        source = self.path.read_bytes()
        change = plan_single_key(self.path, 1, plan, "base", 56)
        self.assertEqual(change.changed_indices, (56,))
        self.assertEqual(change.before.payload[224:228], b"\x02\x01\x16\x00")
        self.assertEqual(change.after.payload[224:228], b"\x02\x00\x28\x00")
        self.assertEqual(change.after.payload[4:8], b"\x03\xe2\x00\x00")
        self.assertEqual(change.after.payload[312:316], b"\x05\x03\x00\x00")
        self.assertEqual(self.path.read_bytes(), source)

    def test_fn_default_and_noop(self):
        change = plan_single_key(self.path, 1, empty_plan(), "fn", 56)
        self.assertEqual(change.changed_indices, (56,))
        self.assertEqual(change.before.payload[224:228], b"\x02\x10\x00\x00")
        self.assertEqual(change.after.payload, bytes(574) + b"\xaa\x55")
        noop = plan_single_key(self.path, 1, empty_plan(), "fn", 57)
        self.assertEqual(noop.changed_indices, ())

    def test_do_not_guess_unknown_saved_rows_or_missing_profiles(self):
        for profile, index in (
            (0, 56),
            (True, 56),
            (3, 56),
            (1, 96),
            (1, 999),
            (1, False),
            (2, 57),
        ):
            with (
                self.subTest(profile=profile, index=index),
                self.assertRaises(ValueError),
            ):
                plan_single_key(self.path, profile, empty_plan(), "fn", index)
        for code, kind, value, mask in (
            (4, 2, 5, 0),
            (175, 2, 5, 0),
            (3, 2, 5, 0),
            (5, 6, 9, 0),
            (5, 2, 4, 20),
            (5, 2, 228, 1),
        ):
            with closing(sqlite3.connect(self.path)) as db:
                db.execute(
                    "INSERT OR REPLACE INTO t_key_macro_data VALUES(6,1,1,?,?,?,?,0)",
                    (code, kind, value, mask),
                )
                db.commit()
            with (
                self.subTest(code=code, value=value, mask=mask),
                self.assertRaises(ValueError),
            ):
                plan_single_key(self.path, 1, empty_plan(), "fn", 56)
        missing = self.path.with_name("missing.db")
        with self.assertRaises(sqlite3.Error):
            plan_single_key(missing, 1, empty_plan(), "base", 1)
        self.assertFalse(missing.exists())
