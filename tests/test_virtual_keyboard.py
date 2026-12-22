"""Exercise the two keyboard layouts with local Qt events and temporary profiles."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fire100_inspector.editor_data import FN_INDEX, TARGETS, load_plan
from fire100_inspector.keymap import KEYS

try:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from fire100_inspector.key_editor import KeyEditor
    from fire100_inspector.keyboard_view import BY_ID, outline
    from fire100_inspector.virtual_keyboard import VirtualKeyboard
except ModuleNotFoundError as exc:
    if exc.name != "PySide6":
        raise
    QApplication = None


@unittest.skipUnless(QApplication, "PySide6 unavailable")
class VirtualKeyboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.editor = KeyEditor(Path(folder.name))
        self.addCleanup(self.editor.close)
        self.editor.setAttribute(Qt.WA_DontShowOnScreen)
        self.editor.resize(732, 500)
        self.editor.show()
        self.app.processEvents()
        self.keys = self.editor.keys
        self.picker = self.keys.virtual

    def tap(self, idx, widget=None):
        widget = widget or self.picker
        QTest.mouseClick(
            widget, Qt.LeftButton, pos=widget.key_rect(idx).center().toPoint()
        )

    def select_source(self, idx):
        board = self.keys.board
        scale, x, y = board._view()
        point = outline(BY_ID[idx]).center()
        QTest.mouseClick(
            board,
            Qt.LeftButton,
            pos=QPoint(round(x + point.x() * scale), round(y + point.y() * scale)),
        )
        self.assertEqual(self.keys.source.currentData(), idx)

    def test_pick_key_saves_immediately_and_same_key_resets(self):
        self.select_source(98)
        self.assertFalse(self.editor.path.exists())
        for target in (85, 106, 83, 33, 117, 50, 91):
            self.tap(target)
            self.assertEqual(
                load_plan(self.editor.path)["layers"]["base"]["98"],
                {"type": "key", "target": target},
            )
            self.assertEqual(self.picker.selected, target)
            self.assertEqual(self.keys.board.seen, {98})
        self.tap(98)
        self.assertFalse(load_plan(self.editor.path)["layers"]["base"])

    def test_fn_layer_chord_waits_for_modifier_and_main_key(self):
        self.tap(57)
        self.keys.layer.setCurrentIndex(1)
        self.keys.kind.setCurrentIndex(self.keys.kind.findData("chord"))
        self.app.processEvents()
        for idx in (106, 91, 73):
            self.tap(idx)
            self.assertFalse(load_plan(self.editor.path)["layers"]["fn"])
        self.assertEqual(self.picker.highlights, {91, 98, 73, 84})
        self.tap(106)
        self.assertEqual(
            load_plan(self.editor.path)["layers"],
            {
                "base": {"56": {"type": "key", "target": 57}},
                "fn": {
                    "56": {
                        "type": "chord",
                        "modifiers": ["Ctrl", "Shift"],
                        "target": 106,
                    }
                },
            },
        )
        self.keys.reset.click()
        self.assertFalse(load_plan(self.editor.path)["layers"]["fn"])

    def test_reserved_keys_and_cancelled_click_cannot_save(self):
        self.tap(FN_INDEX)
        self.tap(0)
        QTest.mousePress(
            self.picker, Qt.LeftButton, pos=self.picker.key_rect(37).center().toPoint()
        )
        QTest.mouseRelease(
            self.picker, Qt.LeftButton, pos=self.picker.key_rect(38).center().toPoint()
        )
        self.select_source(FN_INDEX)
        self.assertFalse(self.picker.isEnabled())
        self.assertFalse(self.editor.path.exists())

    def test_guide_and_target_keys_are_distinct(self):
        guide = VirtualKeyboard(guide=True)
        self.addCleanup(guide.close)
        guide.setAttribute(Qt.WA_DontShowOnScreen)
        guide.resize(732, 176)
        guide.show()
        selections = []
        guide.keyClicked.connect(selections.append)
        guide.set_selected(FN_INDEX)
        guide.set_highlights([0, FN_INDEX, 67])
        self.assertEqual(selections, [])
        for idx in [0, FN_INDEX, 67]:
            self.tap(idx, guide)
        self.assertEqual(selections, [0, FN_INDEX, 67])
        self.assertFalse(self.editor.path.exists())

    def test_all_targets_reachable_in_small_and_large_windows(self):
        self.picker.keyClicked.disconnect(self.keys._pick_target)
        selections = []
        self.picker.keyClicked.connect(selections.append)
        for width, height in [(732, 500), (1062, 744), (1178, 1150)]:
            self.editor.resize(width, height)
            self.app.processEvents()
            self.assertTrue(self.keys.rect().contains(self.picker.geometry()))
            self.assertLess(self.keys.board.geometry().bottom(), self.picker.y())
            selections.clear()
            for key in KEYS:
                rect = self.picker.key_rect(key.index)
                self.assertTrue(self.picker.rect().contains(rect.toAlignedRect()))
                self.tap(key.index)
            self.assertEqual(selections, list(TARGETS))

    def test_keyboard_navigation_only_changes_profile_on_enter(self):
        QTest.keyClick(self.picker, Qt.Key_Right)
        self.assertFalse(self.editor.path.exists())
        QTest.keyClick(self.picker, Qt.Key_Return)
        self.assertEqual(
            load_plan(self.editor.path)["layers"]["base"]["56"]["target"], 57
        )
