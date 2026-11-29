"""Read saved FIRE-100 profiles from the original application's SQLite database."""

import sqlite3
from codecs import BOM_UTF16_BE, BOM_UTF16_LE
from contextlib import closing
from pathlib import Path
from typing import Optional


def _read_labels(language_path: Path) -> dict:
    try:
        data = language_path.read_bytes()
        encoding = "utf-16" if data.startswith((BOM_UTF16_LE, BOM_UTF16_BE)) else "utf-8-sig"
        language_text = data.decode(encoding)
    except (OSError, UnicodeError):
        return {}

    labels = {}
    for line in language_text.splitlines():
        key, separator, label = line.partition("=")
        key = key.strip()
        if separator and key.isascii() and key.isdecimal() and label.strip():
            labels[key] = label.strip()
    return labels


def _active_row(rows: list[dict], description: str) -> Optional[dict]:
    active = [row for row in rows if row["status"] == 1]
    if len(active) > 1:
        raise ValueError(f"Saved configuration contains multiple active {description}")
    return active[0] if active else None


def read_saved_profiles(db_path: Path, language_path: Optional[Path] = None) -> dict:
    """Return the application's profiles and the active profile's saved settings."""
    db_path = db_path.resolve()
    db_path.stat()
    config = {}
    lights = []

    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        profiles = [
            dict(row)
            for row in connection.execute(
                "SELECT profile, name, status, app, type FROM t_profile_data ORDER BY profile"
            )
        ]
        active_profile = _active_row(profiles, "profiles")
        if active_profile is not None:
            profile_id = active_profile["profile"]
            config = dict(
                connection.execute(
                    "SELECT key, value FROM t_config_data WHERE profile = ? ORDER BY config_id",
                    (profile_id,),
                )
            )
            lights = [
                dict(row)
                for row in connection.execute(
                    """
                    SELECT light_id, profile, name, mode, brightness, speed, direction,
                           colorful, colorindex, color_value, config_func, reserved, status
                    FROM t_light_data
                    WHERE profile = ?
                    ORDER BY light_id
                    """,
                    (profile_id,),
                )
            ]

    active_light = _active_row(lights, "lights")
    if lights and language_path is not None:
        labels = _read_labels(language_path)
        for light in lights:
            label = labels.get(str(light["name"]))
            if label is not None:
                light["label"] = label

    return {
        "source": "software_database",
        "profiles": profiles,
        "active_profile": active_profile,
        "config": config,
        "active_light": active_light,
        "lights": lights,
    }
