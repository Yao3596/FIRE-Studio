"""Local editing tests. All saved data, including OEM-style tables, is synthetic."""

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fire100_inspector.editor_data import (
    MAX_BYTES,
    MAX_DELAY,
    MAX_EVENTS,
    MAX_MACROS,
    MAX_REPEAT,
    TARGETS,
    compare_original,
    edit_macro,
    empty_plan,
    load_plan,
    read_original,
    save_plan,
    validate_macro,
    validate_plan,
)

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from fire100_inspector import key_editor
    from fire100_inspector.keyboard_view import FINISHES
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None


def event(key, action, delay=10):
    return {"key": key, "action": action, "after_ms": delay}


def sample():
    return {
        "events": [
            event(91, "down"),
            event(56, "down"),
            event(56, "up"),
            event(91, "up"),
        ],
        "repeat": 2,
    }


class EditorDataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "plan.json"

    def test_round_trip_all_types_and_both_layers(self):
        plan = edit_macro(empty_plan(), None, "选择", sample())
        plan["layers"]["base"] = {
            "56": {"type": "key", "target": 57},
            "85": {"type": "disabled"},
            "106": {"type": "macro", "target": "选择"},
        }
        plan["layers"]["fn"] = {
            "56": {"type": "media", "target": "mute"},
            "98": {"type": "chord", "target": 38, "modifiers": ["Ctrl", "Alt"]},
        }
        plan["settings"] = {
            "sleep_minutes": 0,
            "response_level": 5,
            "disable_win": False,
        }
        save_plan(self.path, plan)
        self.assertEqual(load_plan(self.path), plan)
        self.assertEqual(len(TARGETS), 99)
        self.assertEqual(len(set(TARGETS.values())), 99)

    def test_source_and_target_validation(self):
        cases = [
            ("96", {"type": "disabled"}),
            ("056", {"type": "key", "target": 18}),
            ("56", {"type": "key", "target": 96}),
            ("56", {"type": "key", "target": True}),
            ("56", {"type": "chord", "target": 91, "modifiers": ["Ctrl"]}),
            ("56", {"type": "chord", "target": 56, "modifiers": []}),
            ("56", {"type": "chord", "target": 56, "modifiers": ["Alt", "Alt"]}),
            ("56", {"type": "chord", "target": 56, "modifiers": ["Fn"]}),
            ("56", {"type": "media", "target": "other"}),
            ("56", {"type": "macro", "target": "不存在的宏"}),
            ("56", {"type": "disabled", "target": 56}),
            ("56", {"type": "unknown", "target": 56}),
            ("56", None),
        ]
        for key, binding in cases:
            with self.subTest(key=key, binding=binding), self.assertRaises(ValueError):
                plan = empty_plan()
                plan["layers"]["fn"][key] = binding
                validate_plan(plan)

    def test_event_and_interval_validation(self):
        valid = [event(1, "down", 0), event(1, "up", MAX_DELAY)]
        validate_macro({"repeat": MAX_REPEAT, "events": valid * (MAX_EVENTS // 2)})
        for events in (
            [],
            [event(1, "up")],
            [event(1, "down")],
            [event(1, "down"), *valid],
            [event(1, "invalid")],
            [event(1, "down", -1), valid[-1]],
            [event(1, "down", MAX_DELAY + 1), valid[-1]],
            [event(1, "down", True), valid[-1]],
            [event(96, "down"), event(96, "up")],
            valid * (MAX_EVENTS // 2 + 1),
        ):
            with self.subTest(events=len(events)), self.assertRaises(ValueError):
                validate_macro({"repeat": 1, "events": events})
        for repeat in (False, 0, 256, 1.2):
            with self.subTest(repeat=repeat), self.assertRaises(ValueError):
                validate_macro({"repeat": repeat, "events": valid})

    def test_renaming_updates_references_and_deleting_checks_all_layers(self):
        plan = edit_macro(empty_plan(), None, "旧名称", sample())
        for layer in plan["layers"].values():
            layer["56"] = {"type": "macro", "target": "旧名称"}
        updated = edit_macro(plan, "旧名称", "新名称", sample())
        self.assertIn("旧名称", plan["macros"])
        for layer in updated["layers"].values():
            self.assertEqual(layer["56"]["target"], "新名称")
        with self.assertRaises(ValueError):
            edit_macro(updated, "新名称", "新名称", None)
        with self.assertRaises(ValueError):
            edit_macro(updated, None, "新名称", sample())
        for name in ("", "\n", "a" * 33, " name "):
            with self.assertRaises(ValueError):
                edit_macro(updated, None, name, sample())
        updated["layers"] = empty_plan()["layers"]
        self.assertEqual(edit_macro(updated, "新名称", "新名称", None), empty_plan())

    def test_reject_bad_imports_with_no_overwrite(self):
        save_plan(self.path, empty_plan())
        for changes in (
            {"version": True},
            {"version": 2},
            {"model": "F99"},
            {"unknown": 0},
            {"layers": []},
            {"settings": {"disable_win": 1}},
            {"settings": {"sleep_minutes": 2}},
            {"settings": {"response_level": True}},
            {"macros": {str(i): sample() for i in range(MAX_MACROS + 1)}},
        ):
            with self.subTest(change=list(changes)), self.assertRaises(ValueError):
                save_plan(self.path, {**empty_plan(), **changes})
        with (
            patch(
                "fire100_inspector.editor_data.os.replace", side_effect=OSError("busy")
            ),
            self.assertRaises(OSError),
        ):
            save_plan(self.path, edit_macro(empty_plan(), None, "macro", sample()))
        self.assertEqual(load_plan(self.path), empty_plan())
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        invalid_file = self.path.with_suffix(".db")
        with self.assertRaises(ValueError):
            save_plan(invalid_file, empty_plan())
        self.assertFalse(invalid_file.exists())

    def test_invalid_json_and_duplicates(self):
        duplicate = ('{"version":1,' + json.dumps(empty_plan())[1:]).encode()
        for raw in (b" ", b"\xff\xff", duplicate, b" " * (MAX_BYTES + 1), b"[" * 5000):
            self.path.write_bytes(raw)
            with self.assertRaises(ValueError):
                load_plan(self.path)

    def test_read_only_original_and_missing_values(self):
        path = self.path.with_suffix(".db")
        with self.assertRaises(sqlite3.Error):
            read_original(path)
        self.assertFalse(path.exists())
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE t_profile_data(profile, name, status);
                CREATE TABLE t_macro_data(macro_id);
                CREATE TABLE t_config_data(config_id,profile,key,value);
                CREATE TABLE t_light_data(light_id,profile,mode,brightness,speed,status);
                CREATE TABLE t_key_macro_data(key_id,profile,fn_layer,key_code,layout_value,
                    macro_type,macro_value,macro_value2,macro_value3,macro_desc);
                INSERT INTO t_profile_data VALUES (1,'第一',1),(2,'空',0);
                INSERT INTO t_macro_data VALUES (7);
                INSERT INTO t_config_data VALUES (1,1,'sleep_time','1'),(2,1,'disable_win','0');
                INSERT INTO t_light_data VALUES(3,1,15,5,2,1);
                INSERT INTO t_key_macro_data VALUES (4,1,1,54,7,2,8,0,0,'private');
            """)
        before = path.read_bytes()
        first, second = read_original(path)
        self.assertTrue(first["active"])
        self.assertNotIn("private", repr(first))
        rows = compare_original(first, second)
        self.assertIn(("休眠时间", "1", None), rows)
        self.assertIn(("禁用 Win", "0", None), rows)
        self.assertIn(("灯效模式", 15, None), rows)
        self.assertIn(("全库宏数量", 1, 1), rows)
        self.assertIn(("层 1 · 键码 54", "7 / 2 / 8 / 0 / 0", None), rows)
        self.assertEqual(before, path.read_bytes())


@unittest.skipUnless(QApplication, "Requires optional desktop dependencies")
class KeyEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.widget = key_editor.KeyEditor(self.folder)
        self.addCleanup(self.widget.close)

    def test_keyboard_selection_layers_restore_and_finish(self):
        keys = self.widget.keys
        self.widget.set_finish("五星红")
        self.assertEqual(keys.board.finish, FINISHES["五星红"])
        keys.board.activity.emit(98, "Ctrl")
        self.assertEqual(keys.source.currentData(), 98)
        keys.target.setCurrentIndex(keys.target.findData(106))
        keys._apply()
        keys.layer.setCurrentIndex(1)
        keys.kind.setCurrentIndex(keys.kind.findData("media"))
        keys.media.setCurrentIndex(keys.media.findData("mute"))
        keys._apply()
        self.assertEqual(
            load_plan(self.widget.path)["layers"],
            {
                "base": {"98": {"type": "key", "target": 106}},
                "fn": {"98": {"type": "media", "target": "mute"}},
            },
        )
        keys._reset_one()
        self.assertFalse(self.widget.plan["layers"]["fn"])
        keys.layer.setCurrentIndex(0)
        self.assertIn(98, keys.board.seen)
        with patch.object(key_editor, "_confirm", return_value=True):
            keys._reset_layer()
        self.assertEqual(self.widget.plan, empty_plan())
        keys.board.activity.emit(96, "Fn")
        self.assertFalse(keys.assign.isEnabled())

    def _show_macros(self):
        self.widget.setAttribute(Qt.WA_DontShowOnScreen)
        self.widget.resize(732, 524)
        self.widget.tabs.button(1).click()
        self.widget.show()
        self.app.processEvents()
        return self.widget.macros

    def _tap_macro_key(self, key):
        virtual = self.widget.macros.virtual
        QTest.mouseClick(
            virtual, Qt.LeftButton, pos=virtual.key_rect(key).center().toPoint()
        )

    def test_macro_quick_add_held_keys_and_local_save(self):
        macros = self._show_macros()
        self.assertTrue(macros.empty.isVisible())
        macros.name.setText("保存示例")
        macros.delay.setValue(90)
        macros.action.setCurrentIndex(macros.action.findData("down"))
        self._tap_macro_key(91)
        self.assertFalse(macros.empty.isVisible())
        self.assertIn("尚未松开", macros.report.text())
        macros.action.setCurrentIndex(macros.action.findData("tap"))
        self._tap_macro_key(57)
        self.assertEqual(macros.virtual.highlights, {91})
        self.assertEqual(macros.virtual.selected, 57)
        macros.action.setCurrentIndex(macros.action.findData("up"))
        self._tap_macro_key(91)
        self.assertFalse(macros.virtual.highlights)
        self.assertEqual(
            macros.steps,
            [
                event(91, "down", 90),
                event(57, "down", 40),
                event(57, "up", 90),
                event(91, "up", 90),
            ],
        )
        self.assertFalse(self.widget.path.exists())
        macros.repeat.setValue(2)
        self.assertIn("620 ms", macros.report.text())
        macros._save()
        self.assertEqual(
            load_plan(self.widget.path)["macros"]["保存示例"], macros._draft()
        )

    def test_macro_pick_for_replace_does_not_implicitly_rewrite(self):
        macros = self._show_macros()
        self._tap_macro_key(85)
        original = deepcopy(macros.steps)
        self.assertEqual(macros.events.currentRow(), -1)
        self.assertFalse(macros.replace_step.isEnabled())
        macros.events.setCurrentRow(0)
        self.assertTrue(macros.replace_step.isEnabled())
        self.assertFalse(macros.move_up.isEnabled())
        self.assertTrue(macros.move_down.isEnabled())
        self._tap_macro_key(106)
        self.assertEqual(macros.virtual.selected, 106)
        self.assertIn("小键盘", macros.key_label.text())
        self.assertEqual(macros.steps, original)
        macros.replace_step.click()
        self.assertEqual(macros.steps, [event(106, "down", 40), original[1]])
        macros.events.setCurrentRow(1)
        self.assertEqual(macros.virtual.selected, 85)
        self._tap_macro_key(106)
        macros.delay.setValue(260)
        macros.replace_step.click()
        self.assertEqual(macros.steps, [event(106, "down", 40), event(106, "up", 260)])
        macros.deselect.click()
        self.assertEqual(macros.action.currentData(), "tap")
        self._tap_macro_key(33)
        self.assertEqual(
            macros.steps[-2:], [event(33, "down", 40), event(33, "up", 260)]
        )
        macros.events.setCurrentRow(3)
        macros.move_up.click()
        self.assertEqual(macros.events.currentRow(), 2)
        macros.delete_step.click()
        self.assertEqual(len(macros.steps), 3)
        self.assertIn("尚未松开", macros.report.text())
        self.assertFalse(self.widget.path.exists())

    def test_macro_virtual_board_at_supported_sizes_and_event_limit(self):
        macros = self._show_macros()
        for size in [(732, 524), (1062, 744), (1970, 1300), (732, 524)]:
            self.widget.resize(*size)
            self.app.processEvents()
            self.assertEqual(self.widget.size().toTuple(), size)
            self.assertLess(macros.events.geometry().bottom(), macros.virtual.y())
            for key in TARGETS:
                self.assertTrue(
                    macros.virtual.rect().contains(
                        macros.virtual.key_rect(key).toAlignedRect()
                    )
                )
            self._tap_macro_key(96)
            self._tap_macro_key(0)
            self.assertEqual(macros.steps, [])
        macros.steps = [event(56, "down"), event(56, "up")] * (MAX_EVENTS // 2)
        macros._render()
        self._tap_macro_key(57)
        self.assertEqual(len(macros.steps), MAX_EVENTS)
        self.assertIn(str(MAX_EVENTS), self.widget.status.text())
        self.assertFalse(self.widget.path.exists())

    def test_macro_draft_survives_navigation_and_assignment_rename(self):
        macros = self.widget.macros
        self.widget.pages.setCurrentWidget(macros)
        macros.name.setText("宏 A")
        macros._append()
        macros.repeat.setValue(2)
        self.widget.pages.setCurrentIndex(0)
        self.widget.pages.setCurrentWidget(macros)
        self.assertEqual(len(macros.steps), 2)
        self.assertEqual(macros.name.text(), "宏 A")
        macros._save()
        keys = self.widget.keys
        keys.kind.setCurrentIndex(keys.kind.findData("macro"))
        keys._apply()
        macros.name.setText("宏 B")
        macros._save()
        self.assertEqual(self.widget.plan["layers"]["base"]["56"]["target"], "宏 B")
        self.assertEqual(keys.macro.currentText(), "宏 B")
        macros._delete_macro()
        self.assertIn("宏 B", self.widget.plan["macros"])
        before = deepcopy(self.widget.plan)
        macros.events.setCurrentRow(1)
        macros._move(-1)
        macros._save()
        self.assertEqual(before, self.widget.plan)
        macros._move(1)
        macros.delay.setValue(200)
        macros._replace()
        macros._save()
        self.assertEqual(
            self.widget.plan["macros"]["宏 B"]["events"][1]["after_ms"], 200
        )

    def test_settings_can_distinguish_false_zero_and_unset(self):
        settings = self.widget.settings
        for field, value in (
            ("sleep_minutes", 0),
            ("disable_win", False),
            ("response_level", 2),
        ):
            box = settings.options[field]
            box.setCurrentIndex(box.findData(value))
        settings._save()
        settings.reload()
        self.assertEqual(
            load_plan(self.widget.path)["settings"],
            {
                "sleep_minutes": 0,
                "disable_win": False,
                "response_level": 2,
            },
        )
        self.assertGreater(settings.options["disable_win"].currentIndex(), 0)
        self.assertEqual(settings.options["disable_altf4"].currentIndex(), 0)

    def test_import_makes_backup_and_rejects_invalid_plan(self):
        other = self.folder / "other.json"
        save_plan(other, edit_macro(empty_plan(), None, "宏", sample()))
        with (
            patch.object(
                key_editor.QFileDialog, "getOpenFileName", return_value=(str(other), "")
            ),
            patch.object(key_editor, "_confirm", return_value=True),
        ):
            self.widget._import()
            self.assertEqual(
                load_plan(self.folder / "key-editor.previous.json"), empty_plan()
            )
            self.assertEqual(self.widget.plan, load_plan(other))
            other.write_text("[]")
            self.widget._import()
            self.assertIn("宏", self.widget.plan["macros"])
            self.assertIn("宏", load_plan(self.widget.path)["macros"])

    def test_missing_database_and_broken_plan_do_not_mutate_files(self):
        path = self.folder / "missing.db"
        with patch.object(key_editor, "_default_db_path", return_value=path):
            self.widget.pages.setCurrentWidget(self.widget.original)
        self.assertIn("无法读取", self.widget.original.status.text())
        self.assertFalse(path.exists())
        self.widget.path.write_text("broken")
        broken = key_editor.KeyEditor(self.folder)
        self.addCleanup(broken.close)
        self.assertFalse(broken.commit(empty_plan(), "test"))
        self.assertEqual(broken.path.read_text(), "broken")
