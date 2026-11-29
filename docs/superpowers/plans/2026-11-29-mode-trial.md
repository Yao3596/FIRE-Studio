# FIRE-100 Mode Trial Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Test one visible wired lighting mode switch from saved mode 2 to mode 1 and restore mode 2.

**Architecture:** Reuse the validated five-report encoder, HID backend, and transaction runner. Add a narrowly guarded mode CLI that checks both saved rows before opening the control collection.

**Tech Stack:** Python 3.9+ standard library, Windows SetupAPI/HID, unittest.

**Spec:** `docs/superpowers/specs/2026-11-29-mode-trial-design.md`

## Global Constraints

- The only hardware write route is an explicit `--trial` flag.
- Accept only wired `0C45:800A MI_03`, usage `FF13/0001`, Feature length 65.
- Refuse if `DeviceDriver.exe` is running or its process state cannot be confirmed.
- Do not modify the OEM database; attempt the full original sequence even after target errors.
- A successful ACK is not proof of a visible effect or restoration.

## Review Focus

- Active mode changed by OEM since the snapshot: refuse rather than guessing a restore value.
- Missing/different saved target row: refuse rather than combining incompatible fields.
- User interrupts during the 5-second interval: still attempt restore.
- Process guard or HID path fails: send zero reports.
- Restore write or ACK fails: show recovery using the OEM app.

---

### Task 1: Mode transaction

**Files:** `src/fire100_inspector/lighting_trial.py`, `tests/test_lighting_trial.py`

**Interfaces:** `run_mode_trial(original, target_mode, transport, hold_seconds=5.0, sleep=time.sleep) -> dict`; reuse the existing sequence result with `restore_sequence_ok`.

- [ ] Add a failing fake-transport test asserting ten reports, mode bytes 2→1→2, 5-second hold, and restoration on target error/interruption.
- [ ] Run the focused tests to confirm failure.
- [ ] Implement the mode wrapper and shared sequence runner without changing existing brightness behavior.
- [ ] Run focused and full tests.

### Task 2: Guarded CLI and one-time observation

**Files:** `trial_mode.py`, `tests/test_trial_mode.py`, `README.md`, `docs/protocol-evidence.md`

**Interfaces:** `python trial_mode.py --trial --mode 1 [--db PATH]`.

- [ ] Add failing tests for no `--trial`, OEM process running, invalid target row, successful mocked run, and restoration failure.
- [ ] Run the focused tests to confirm failure.
- [ ] Implement the guarded CLI, reusing `is_oem_running`, `find_wired_control_path`, and `WiredControl`.
- [ ] Run full tests and read-only live checks; review protocol and transport safety.
- [ ] Coordinate one mode 2→1→2 hardware trial and record the user's observation.
- [ ] Update documentation with the observed outcome, run final verification, and commit.
