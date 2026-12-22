"""Exercise 0.7 mapping controls offscreen against a temporary user folder."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fire100_inspector.editor_data import FN_INDEX, load_plan, validate_plan

try:
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from fire100_inspector.key_actions import FN_CAPS
    from fire100_inspector.key_editor import KeyEditor
    from fire100_inspector.manual_data import FN_HINTS
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None


@unittest.skipUnless(QApplication, "Requires optional desktop dependencies")
class KeyActionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.editor = KeyEditor(Path(temp.name))
        self.addCleanup(self.editor.close)
        self.editor.setAttribute(Qt.WA_DontShowOnScreen)
        self.editor.resize(732, 500)
        self.editor.show()
        self.keys = self.editor.keys
        self.panel = self.keys.actions
        self.app.processEvents()

    def test_click_action_override_and_restore(self):
        self.assertEqual(set(FN_CAPS), set(FN_HINTS))
        self.keys.layer.setCurrentIndex(1)
        self.assertEqual(self.keys.board.captions, FN_CAPS)
        self.assertEqual(set(self.keys.board.symbols), set(FN_HINTS))
        self.keys.board.activity.emit(37, "Tab")
        self.keys.quick.click()
        self.panel.categories.button(1).click()
        self.panel.search.setText("静音")
        self.assertFalse(self.editor.path.exists())
        self.app.processEvents()
        results = self.panel.results
        QTest.mouseClick(
            results.viewport(),
            Qt.LeftButton,
            pos=results.visualItemRect(results.currentItem()).center(),
        )
        self.assertEqual(self.keys.board.captions[37], "静音")
        self.assertNotIn(37, self.keys.board.symbols)
        self.assertEqual(
            load_plan(self.editor.path)["layers"]["fn"]["37"],
            {"type": "media", "target": "mute"},
        )
        self.keys.reset.click()
        self.assertEqual(self.keys.board.captions[37], "换色")
        self.assertIn(37, self.keys.board.symbols)
        self.keys.layer.setCurrentIndex(0)
        self.assertFalse(self.keys.board.captions)

    def test_search_chord_and_block_reserved_key(self):
        self.keys.quick.click()
        self.panel.search.setText("unknown")
        QTest.keyClick(self.panel.search, Qt.Key_Return)
        self.assertFalse(self.editor.path.exists())
        self.panel.search.setText("ctrl + c")
        QTest.keyClick(self.panel.search, Qt.Key_Return)
        self.assertEqual(
            load_plan(self.editor.path)["layers"]["base"]["56"],
            {"type": "chord", "modifiers": ["Ctrl"], "target": 76},
        )
        self.assertEqual(self.keys.board.captions[56], "复制")
        self.assertIn("Ctrl + C", self.keys.summary.toolTip())
        self.keys.board.activity.emit(FN_INDEX, "Fn")
        self.assertFalse(self.keys.quick.isEnabled())
        self.assertFalse(self.panel.isVisible())
        self.panel.picked.emit({"type": "disabled"})
        self.assertNotIn(str(FN_INDEX), self.editor.plan["layers"]["base"])

    def test_all_builtin_actions_are_supported_and_layout_switches_keep_size(self):
        for size in ((732, 500), (1062, 744), (1970, 1260)):
            self.editor.resize(*size)
            self.keys.quick.click()
            self.app.processEvents()
            self.assertEqual(self.editor.size().toTuple(), size)
            self.assertTrue(self.panel.isVisible())
            self.assertFalse(self.keys.virtual.isVisible())
            self.assertLessEqual(
                self.panel.results.gridSize().width(),
                self.panel.results.viewport().width(),
            )
            self.keys.quick.click()
            self.app.processEvents()
            self.assertEqual(self.editor.size().toTuple(), size)
        results = self.panel.results
        self.assertEqual(results.count(), 29)
        for i in range(results.count()):
            self.editor.plan["layers"]["base"]["56"] = results.item(i).data(Qt.UserRole)
            validate_plan(self.editor.plan)

    def test_macro_search_and_rename_updates_keycap(self):
        macros = self.editor.macros
        macros.name.setText("示例")
        macros._append()
        macros._save()
        self.keys.quick.click()
        self.panel.categories.button(4).click()
        self.panel.search.setText("示例")
        QTest.keyClick(self.panel.search, Qt.Key_Return)
        self.assertEqual(self.keys.board.captions[56], "宏·示例")
        macros.name.setText("新名字")
        macros._save()
        self.assertEqual(self.keys.board.captions[56], "宏·新名字")
        self.assertTrue(self.panel.empty.isVisible())

    def test_batch_delay_scopes_cancel_and_local_persistence(self):
        macros = self.editor.macros
        self.assertFalse(macros.batch.isEnabled())
        macros.name.setText("批量延时")
        macros._append()
        macros._append()
        macros.events.setCurrentRow(1)
        for scope, value, confirm, expected in (
            ("up", 0, True, [40, 0, 40, 0]),
            ("down", 10, True, [10, 0, 10, 0]),
            ("all", 50, False, [10, 0, 10, 0]),
            ("all", 100, True, [100] * 4),
        ):

            def choose(scope=scope, value=value, confirm=confirm):
                dialog = self.app.activeModalWidget()
                dialog.scope.setCurrentIndex(dialog.scope.findData(scope))
                dialog.wait.setValue(value)
                dialog.apply.click() if confirm else dialog.reject()

            QTimer.singleShot(0, choose)
            macros.batch.click()
            self.assertEqual([step["after_ms"] for step in macros.steps], expected)
            self.assertEqual(macros.events.currentRow(), 1)
            self.assertFalse(self.editor.path.exists())
        macros._save()
        self.assertEqual(
            load_plan(self.editor.path)["macros"]["批量延时"], macros._draft()
        )
