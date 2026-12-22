"""Headless checks for manual, local-only key comparisons."""

import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

try:
    from PySide6.QtWidgets import QApplication

    from fire100_inspector import key_editor
    from fire100_inspector.keyboard_view import BY_ID
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None


@unittest.skipUnless(QApplication, "Requires optional desktop dependencies")
class KeyCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "source.db"
        mock = patch.object(key_editor, "_default_db_path", return_value=self.path)
        mock.start()
        self.addCleanup(mock.stop)
        self.editor = key_editor.KeyEditor(Path(temp.name))
        self.addCleanup(self.editor.close)
        self.keys = self.editor.keys

    def _db(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE t_profile_data(profile,name,status);
                INSERT INTO t_profile_data VALUES(1,'第一',0),(2,'第二',1);
                CREATE TABLE t_config_data(config_id,profile,key,value);
                CREATE TABLE t_light_data(light_id,profile,mode,brightness,speed,status);
                CREATE TABLE t_macro_data(macro_id);
                CREATE TABLE t_key_macro_data(key_id,profile,fn_layer,key_code,
                    layout_value,macro_type,macro_value,macro_value2,macro_value3);
                INSERT INTO t_key_macro_data VALUES(1,2,0,4,0,2,22,0,0),(2,2,1,4,0,3,1,0,0);
            """)

    def _dialog(self):
        dialog = key_editor._MappingCheck(
            self.keys,
            self.editor.plan,
            self.keys.layer.currentData(),
            self.keys.source.currentData(),
            self.keys.summary.text(),
        )
        self.addCleanup(dialog.close)
        return dialog

    def test_selection_is_not_a_saved_or_pressed_key(self):
        board = self.keys.board
        self.assertEqual(board.selected, 56)
        self.assertFalse(board.seen)
        self.assertIsNone(board.lit)
        board._flash(BY_ID[57], False)
        self.assertEqual(self.keys.source.currentData(), 57)
        self.assertEqual(board.selected, 57)
        self.assertFalse(board.seen)
        self.assertIsNone(board.lit)
        self.keys.kind.setCurrentIndex(self.keys.kind.findData("disabled"))
        self.keys._apply()
        self.assertEqual(board.seen, {57})
        board._flash(BY_ID[96], False)
        self.assertFalse(self.keys.check.isEnabled())
        self.assertEqual(board.seen, {57})

    def test_active_profile_then_alternate_comparison_with_no_writes(self):
        self._db()
        source = self.path.read_bytes()
        self.keys.target.setCurrentIndex(self.keys.target.findData(57))
        self.keys._apply()
        saved = self.editor.path.read_bytes()
        self.keys.target.setCurrentIndex(self.keys.target.findData(85))
        view = self._dialog()
        self.assertEqual(view.profile.currentData(), 2)
        self.assertEqual(view.saved.text(), "02 00 16 00")
        self.assertEqual(view.local.text(), "02 00 16 00")
        self.assertIn("一致", view.result.text())
        view.profile.setCurrentIndex(0)
        self.assertIn("无覆盖", view.saved.text())
        self.assertIn("不同", view.result.text())
        self.assertEqual(self.keys.target.currentData(), 85)
        self.assertEqual(source, self.path.read_bytes())
        self.assertEqual(saved, self.editor.path.read_bytes())

    def test_untranslatable_fn_profile_and_no_database(self):
        with patch.object(key_editor._MappingCheck, "exec", return_value=0) as opened:
            self.keys.check.click()
            opened.assert_called_once()
        local_only = self._dialog()
        self.assertFalse(local_only.profile.isEnabled())
        self.assertIn("仅显示本地记录", local_only.result.text())
        self.assertFalse(self.path.exists())
        self._db()
        self.keys.layer.setCurrentIndex(1)
        view = self._dialog()
        self.assertIn("未确认", view.result.text())
        self.assertEqual(view.saved.text(), "—")
        self.assertFalse(self.editor.path.exists())
