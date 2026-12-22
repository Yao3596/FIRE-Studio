"""Isolated tests of preset file recovery. No real settings, keyboard or dialogs."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
try:
    from PySide6.QtWidgets import QApplication

    from fire100_inspector import studio
except ModuleNotFoundError as exc:
    if exc.name not in ("PySide6", "PIL"):
        raise
    QApplication = None


@unittest.skipUnless(QApplication, "Requires optional desktop dependencies")
class PresetRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(
            patch.object(studio.QStandardPaths, "writableLocation", return_value=root)
        )
        self.path = Path(root) / "presets.json"
        self.backup = self.path.with_name("presets.previous.json")

    def open_studio(self):
        w = studio.Studio(auto_scan=False)
        self.addCleanup(self.app.processEvents)
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.close)
        return w

    def test_missing_file_allows_first_save(self):
        w = self.open_studio()
        self.assertTrue(w.save.isEnabled())
        with patch.object(studio.QDialog, "exec", return_value=1):
            w.save.click()
        self.assertEqual(studio.parse_presets(self.path), studio.DEFAULTS)

    def test_corrupt_file_preserves_original_and_backup_across_all_actions(self):
        self.path.write_bytes(b'[["unfinished"')
        self.backup.write_bytes(b'[["one",1,3],["two",2,5]]')
        w = self.open_studio()
        self.assertIn("备份", w.preset_warning.text())
        self.assertEqual([row[0] for row in w.presets], ["one", "two"])
        w.prefs.setValue("lighting/lastPreset", "previous")
        w.preset_buttons[1].click()
        self.assertEqual(w.lights.settings()["mode"], 2)
        self.assertEqual(w.prefs.value("lighting/lastPreset"), "previous")
        self.assertFalse(w.save.isEnabled())
        self.assertFalse(w.plus.isEnabled())
        self.assertFalse(any(b.isEnabled() for b in w.delete_buttons))
        with (
            patch.object(studio.QDialog, "exec", return_value=1),
            patch.object(studio, "confirmed", return_value=True),
            patch.object(
                studio.QFileDialog,
                "getOpenFileName",
                return_value=(str(self.backup), ""),
            ),
            patch.object(studio.QFileDialog, "getSaveFileName") as save,
            patch.object(studio, "write_presets", wraps=studio.write_presets) as write,
        ):
            w.store(0)
            w.store(None, saved_from=1)
            w.store(1, saved_from=1)
            w.remove_preset(0)
            w.import_presets()
            for protected in (self.path, self.backup):
                save.return_value = (str(protected), "")
                w.export_presets()
            write.assert_not_called()
            output = self.path.with_name("recovered.json")
            save.return_value = (str(output), "")
            w.export_presets()
        self.assertEqual(studio.parse_presets(output), w.presets)
        self.assertEqual(self.path.read_bytes(), b'[["unfinished"')
        self.assertEqual(self.backup.read_bytes(), b'[["one",1,3],["two",2,5]]')

    def test_unknown_format_and_unreadable_backup_only_preview_defaults(self):
        self.path.write_bytes(b'{"version":88}')
        self.backup.write_bytes(b"bad")
        w = self.open_studio()
        self.assertEqual(studio.load_presets(self.path), studio.DEFAULTS)
        self.assertEqual(w.presets, studio.DEFAULTS)
        self.assertIn("默认", w.preset_warning.text())
        self.assertFalse(w.save.isEnabled())
        self.assertTrue(w.preset_buttons[0].isEnabled())

    def test_existing_but_unreadable_file_never_treated_as_missing(self):
        self.path.mkdir()
        w = self.open_studio()
        self.assertFalse(w.save.isEnabled())
        self.assertFalse(w.plus.isEnabled())
        self.assertTrue(self.path.is_dir())
