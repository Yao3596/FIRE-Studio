# FIRE-100 Brightness Trial Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trial a reversible brightness change on the wired FIRE-100 and restore the saved original value.

**Architecture:** A Windows HID backend locates the exact control collection and performs 65-byte SetFeature/GetFeature calls. A transaction runner executes the offline encoder's five reports with timing and ACK checks. A separate CLI refuses to run while the OEM process is active, invokes the trial, and reports restoration status.

**Tech Stack:** Python 3.9+ standard library `ctypes`, `unittest`, Windows SetupAPI/hid.dll/kernel32.

**Spec:** `docs/superpowers/specs/2026-11-29-brightness-trial-design.md`

## Global Constraints

- No firmware or screen writes. Accept only wired `0C45:800A`, usage `FF13/0001`, 65-byte Feature collection.
- `--trial` is the only route to hardware writes; dry-run uses existing `plan_lighting.py`.
- Refuse writes while `DeviceDriver.exe` is running. No original database writes.
- Complete target and restoration sequences even if a step reports failure; never report success if restoration fails.
- Use layout delay 35 ms before each write and before each required ACK read. No retry.

## Review Focus

- Windows pointer/structure widths and SetupAPI detail.cbSize on 64-bit Python.
- Exact device selection when both receiver and wired keyboard are present.
- `HidD_GetFeature` response buffer starts with report ID 00; ACK byte offset 4.
- Exceptions or KeyboardInterrupt during target/hold still trigger restoration.
- Failure before opening a device sends zero reports; failure after partial target attempts restoration.

---

### Task 1: Wired HID backend

**Files:** `src/fire100_inspector/hid_backend.py`, `tests/test_hid_backend.py`

**Interfaces:** `find_wired_control_path() -> str` does metadata-only matching; `WiredControl(path)` context manager exposes `set_feature(report: bytes) -> None` and `get_feature() -> bytes`.

- [ ] Write tests for exact descriptor matching, wrong MI/usage/length, and API errors using injected Windows API boundaries.
- [ ] Run tests to observe expected failures.
- [ ] Implement SetupAPI enumeration and HID calls; do not invoke writes in test setup or import.
- [ ] Run focused tests and a metadata-only live path lookup.

### Task 2: Transaction and restoration

**Files:** `src/fire100_inspector/lighting_trial.py`, `tests/test_lighting_trial.py`

**Interfaces:** `run_trial(original: Mapping[str,int], target_brightness: int, transport, hold_seconds: float = 3.0, sleep: Callable = time.sleep) -> TrialResult`.

- [ ] Write tests for five-report order, ACK checks, 35 ms spacing, and restoration on target failure and KeyboardInterrupt.
- [ ] Run tests to observe expected failures.
- [ ] Implement transaction runner using `build_lighting_reports` with no retries.
- [ ] Run focused and full suites.

### Task 3: Guarded trial CLI and hardware validation

**Files:** `trial_brightness.py`, `tests/test_trial_brightness.py`, `README.md`

**Interfaces:** `python trial_brightness.py --trial --brightness N [--db PATH]` validates database and OEM-process preconditions, runs a 3-second trial, and reports target/restore outcomes.

- [ ] Write tests proving no HID call without `--trial`, refusal while OEM process runs, and accurate restoration/error text.
- [ ] Run tests to observe expected failures.
- [ ] Implement CLI and document recovery using original app.
- [ ] Run full tests and metadata-only checks; conduct one controlled 5→4→5 hardware trial after OEM app is closed and user is ready to observe.
