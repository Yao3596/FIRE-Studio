import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector.profiles import read_saved_profiles


class SavedProfilesTests(unittest.TestCase):
    def setUp(self):
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.directory = Path(temporary_directory.name)
        self.database = self.directory / "keyboard #100.db"
        with closing(sqlite3.connect(self.database)) as connection:
            connection.executescript(
                """
                CREATE TABLE t_profile_data(
                    profile INTEGER PRIMARY KEY, name TEXT, status INTEGER,
                    app TEXT, type INTEGER
                );
                CREATE TABLE t_config_data(
                    config_id INTEGER PRIMARY KEY, profile INTEGER, key TEXT, value TEXT
                );
                CREATE TABLE t_light_data(
                    light_id INTEGER PRIMARY KEY, profile INTEGER, name TEXT,
                    mode INTEGER, brightness INTEGER, speed INTEGER, direction INTEGER,
                    colorful INTEGER, colorindex INTEGER, color_value INTEGER,
                    config_func INTEGER, reserved INTEGER, status INTEGER
                );
                INSERT INTO t_profile_data VALUES
                    (1, 'Work', 0, '', 0), (2, 'Play', 1, '', 0);
                INSERT INTO t_config_data VALUES
                    (1, 1, 'fn_layer', '0'), (2, 2, 'fn_layer', '1');
                INSERT INTO t_light_data VALUES
                    (1, 1, '522', 2, 3, 3, 0, 1, 0, 255, 51, 0, 1),
                    (2, 2, '522', 2, 5, 3, 0, 1, 0, 255, 51, 0, 1),
                    (3, 2, '523', 3, 4, 3, 0, 1, 0, 255, 51, 0, 0);
                """
            )

    def test_reads_active_profile_config_and_light_from_the_same_profile(self):
        language = self.directory / "2052.lan"
        language.write_text("[KB.DIALOG]\n522=单点亮\n", encoding="utf-16")
        database_before = self.database.read_bytes()

        result = read_saved_profiles(self.database, language)

        self.assertEqual(result["source"], "software_database")
        self.assertEqual([row["name"] for row in result["profiles"]], ["Work", "Play"])
        self.assertEqual(
            result["active_profile"],
            {"profile": 2, "name": "Play", "status": 1, "app": "", "type": 0},
        )
        self.assertEqual(result["config"], {"fn_layer": "1"})
        self.assertEqual([row["light_id"] for row in result["lights"]], [2, 3])
        self.assertEqual(result["active_light"], result["lights"][0])
        self.assertEqual(result["active_light"]["name"], "522")
        self.assertEqual(result["active_light"]["label"], "单点亮")
        self.assertEqual(result["active_light"]["brightness"], 5)
        self.assertEqual(self.database.read_bytes(), database_before)

    def test_disabled_lights_remain_visible_without_an_active_light(self):
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute("UPDATE t_light_data SET status = 0 WHERE profile = 2")

        result = read_saved_profiles(self.database)

        self.assertIsNone(result["active_light"])
        self.assertEqual([row["name"] for row in result["lights"]], ["522", "523"])

    def test_no_active_profile_leaves_config_and_lights_empty(self):
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute("UPDATE t_profile_data SET status = 0")

        result = read_saved_profiles(self.database)

        self.assertEqual(len(result["profiles"]), 2)
        self.assertIsNone(result["active_profile"])
        self.assertEqual(result["config"], {})
        self.assertIsNone(result["active_light"])
        self.assertEqual(result["lights"], [])

    def test_missing_database_is_reported_without_creating_it(self):
        missing_database = self.directory / "missing.db"

        with self.assertRaises(FileNotFoundError):
            read_saved_profiles(missing_database)

        self.assertFalse(missing_database.exists())

    def test_missing_optional_language_keeps_the_raw_light_code(self):
        result = read_saved_profiles(self.database, self.directory / "missing.lan")

        self.assertEqual(result["active_light"]["name"], "522")
        self.assertNotIn("label", result["active_light"])

    def test_unreadable_or_malformed_optional_language_preserves_saved_data(self):
        unreadable = self.directory / "directory.lan"
        unreadable.mkdir()
        malformed_utf8 = self.directory / "malformed-utf8.lan"
        malformed_utf8.write_bytes(b"522=\xff")
        malformed_utf16 = self.directory / "malformed-utf16.lan"
        malformed_utf16.write_bytes(b"\xff\xfe\x35")
        expected = read_saved_profiles(self.database)

        for language in (unreadable, malformed_utf8, malformed_utf16):
            with self.subTest(language=language.name):
                result = read_saved_profiles(self.database, language)

                self.assertEqual(result, expected)
                self.assertEqual(result["active_light"]["name"], "522")
                self.assertNotIn("label", result["active_light"])

    def test_multiple_active_lights_in_one_profile_are_reported(self):
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute("UPDATE t_light_data SET status = 1 WHERE profile = 2")

        with self.assertRaisesRegex(ValueError, "multiple active lights"):
            read_saved_profiles(self.database)

    def test_multiple_active_profiles_are_reported(self):
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute("UPDATE t_profile_data SET status = 1")

        with self.assertRaisesRegex(ValueError, "multiple active profiles"):
            read_saved_profiles(self.database)
