"""Startup settings with a simulated registry only."""

import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector import login_startup as startup

CURRENT = r'"D:\键盘 驱动\FIRE Studio 0.7.4.exe" --background'
OLD = CURRENT.replace("0.7.4", "0.7.3")


class LoginStartupTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.reg = MagicMock(REG_SZ=1, KEY_QUERY_VALUE=1, KEY_SET_VALUE=2)
        stack.enter_context(patch.dict(sys.modules, {"winreg": self.reg}))
        self.command = stack.enter_context(
            patch.object(startup, "_command", return_value=CURRENT)
        )
        self.key = MagicMock()
        self.reg.OpenKey.return_value = self.reg.CreateKeyEx.return_value = self.key

    def assert_unchanged(self):
        self.reg.SetValueEx.assert_not_called()
        self.reg.DeleteValue.assert_not_called()

    def test_absent_entry_is_off_and_reading_does_not_create_anything(self):
        self.reg.OpenKey.side_effect = FileNotFoundError()
        self.assertFalse(startup.is_enabled())
        startup.set_enabled(False)
        self.reg.CreateKeyEx.assert_not_called()
        self.assert_unchanged()

    def test_register_current_user_only_and_disable_removes_only_our_value(self):
        self.reg.QueryValueEx.side_effect = FileNotFoundError()
        self.assertFalse(startup.is_enabled())
        startup.set_enabled(False)
        self.assert_unchanged()
        startup.set_enabled(True)
        self.reg.CreateKeyEx.assert_called_once_with(
            self.reg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            3,
        )
        self.reg.SetValueEx.assert_called_once_with(
            self.key, startup._NAME, 0, 1, CURRENT
        )
        self.reg.QueryValueEx.side_effect = None
        self.reg.QueryValueEx.return_value = (CURRENT, 1)
        self.assertTrue(startup.is_enabled())
        startup.set_enabled(True)
        self.reg.SetValueEx.assert_called_once()
        startup.set_enabled(False)
        self.reg.DeleteValue.assert_called_once_with(self.key, startup._NAME)
        self.reg.DeleteKey.assert_not_called()

    def test_upgrade_only_replaces_older_sibling_on_user_action(self):
        self.reg.QueryValueEx.return_value = (OLD, 1)
        self.assertFalse(startup.is_enabled())
        self.assert_unchanged()
        startup.set_enabled(True)
        self.reg.SetValueEx.assert_called_once_with(
            self.key, startup._NAME, 0, 1, CURRENT
        )

    def test_conflicts_are_preserved(self):
        for value in (
            (OLD.replace("D:", "E:"), 1),
            (OLD + " --extra", 1),
            (CURRENT, 2),
            ('"other.exe" --background', 1),
        ):
            with self.subTest(value=value):
                self.reg.QueryValueEx.return_value = value
                self.assertFalse(startup.is_enabled())
                for on in (True, False):
                    with self.assertRaises(OSError):
                        startup.set_enabled(on)
                self.assert_unchanged()

    def test_access_failure_and_non_windows(self):
        self.reg.QueryValueEx.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            startup.set_enabled(True)
        with self.assertRaises(PermissionError):
            startup.is_enabled()
        with patch.dict(sys.modules, {"winreg": None}):
            self.assertFalse(startup.is_enabled())
            with self.assertRaises(OSError):
                startup.set_enabled(True)
        self.assert_unchanged()


class StartupCommandTests(unittest.TestCase):
    @patch.object(Path, "is_file", return_value=True)
    def test_quoted_frozen_and_pythonw_commands(self, _):
        parent = Path(__file__).resolve().parent / "应用 路径"
        exe = parent / "FIRE Studio 0.7.4.exe"
        with (
            patch.object(sys, "executable", str(exe)),
            patch.object(sys, "frozen", True, create=True),
        ):
            self.assertEqual(startup._command(), f'"{exe}" --background')
        script = Path(startup.__file__).resolve().parents[2] / "studio.pyw"
        pythonw = parent / "pythonw.exe"
        with (
            patch.object(sys, "executable", str(parent / "python.exe")),
            patch.object(sys, "frozen", False, create=True),
        ):
            self.assertEqual(startup._command(), f'"{pythonw}" "{script}" --background')

    def test_missing_launcher_or_excessive_path(self):
        with (
            patch.object(Path, "is_file", return_value=False),
            self.assertRaises(OSError),
        ):
            startup._command()
        long_exe = Path(__file__).resolve().parent / ("a" * 261) / "test.exe"
        with (
            patch.object(Path, "is_file", return_value=True),
            patch.object(sys, "executable", str(long_exe)),
            self.assertRaises(OSError),
        ):
            startup._command()
