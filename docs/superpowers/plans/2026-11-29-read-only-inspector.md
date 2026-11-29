# FIRE-100 Read-Only Inspector Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Windows CLI that identifies FIRE-100's documented interfaces and reads the original application's saved configuration without changing the keyboard or database.

**Architecture:** `device.py` parses present Windows PnP entries into transport status. `profiles.py` opens the original SQLite database read-only and extracts saved profile data. `cli.py` combines both with explicit source labels and supports text and JSON output.

**Tech Stack:** Python 3.9+ standard library; `unittest`; Windows PowerShell `Get-PnpDevice` for read-only enumeration.

**Spec:** `docs/superpowers/specs/2026-11-29-read-only-inspector-design.md`

## Global Constraints

- First release sends no HID reports and performs no writes to the original software database.
- Match USB `0C45:800A MI_00` and 2.4G `05AC:024F MI_03`; ignore `258A:002F`.
- Label 2.4G as receiver present and database state as `software_database`; never call either proven live device configuration.
- No external Python dependencies; support Python 3.9+.

## Review Focus

- PowerShell returns zero, one, or many PnP objects; all three shapes produce valid transport results.
- A receiver can be present while the keyboard is offline; output wording preserves that distinction.
- A database can be missing or locked; the device result remains available and an actionable error is shown.
- The active profile can have no active light; output remains valid.
- The original app can write while reading; use SQLite read-only mode and fail clearly on inconsistent data.

---

### Task 1: Device recognition

**Files:** `src/fire100_inspector/device.py`, `tests/test_device.py`

**Interfaces:** Produce `detect_transports() -> list[dict]`; each dict contains `transport`, `present`, `meaning`, `instance_ids`. Parse PowerShell JSON robustly, matching exact VID/PID/MI tokens.

- [ ] Write `unittest` cases for present 2.4G, present USB, unrelated receiver, and zero/single/many JSON shapes.
- [ ] Run tests and verify expected failures.
- [ ] Implement minimal read-only enumeration and parser.
- [ ] Run the focused tests and confirm all pass.

### Task 2: Saved profile reader

**Files:** `src/fire100_inspector/profiles.py`, `tests/test_profiles.py`

**Interfaces:** Produce `read_saved_profiles(db_path: Path, language_path: Path | None = None) -> dict`; include `source`, `profiles`, `active_profile`, `config`, `active_light`, and `lights`.

- [ ] Write `unittest` cases with temporary SQLite databases for an active profile/light, no active light, and missing DB.
- [ ] Run tests and verify expected failures.
- [ ] Implement read-only SQLite queries and optional `.lan` label lookup.
- [ ] Run the focused tests and confirm all pass.

### Task 3: CLI and live verification

**Files:** `src/fire100_inspector/cli.py`, `src/fire100_inspector/__main__.py`, `src/fire100_inspector/__init__.py`, `tests/test_cli.py`, `README.md`, `.gitignore`

**Interfaces:** `python -m fire100_inspector [--json] [--db PATH] [--language PATH]` prints device and saved-profile results; exit 0 if at least one source succeeds, nonzero if neither does.

- [ ] Write `unittest` cases for text/JSON source labels and partial failure.
- [ ] Run tests and verify expected failures.
- [ ] Implement CLI and document run commands and limitations.
- [ ] Run the full test suite and a live read-only command on this machine; verify no original DB modification.
