# FIRE-100 Lighting Encoder Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Generate reviewable FIRE-100 wired lighting reports without sending them to the device.

**Architecture:** `lighting.py` validates settings and constructs five fixed 65-byte reports. A root script reads the active software-saved light row and emits the proposed transaction as JSON.

**Tech Stack:** Python 3.9+ standard library, `unittest`.

**Spec:** `docs/superpowers/specs/2026-11-29-lighting-encoder-design.md`

## Global Constraints

- No HID API calls or original database writes in the encoder or planner.
- Report 0 is 65 bytes with prefix `00 04 18`; report 1 prefix `00 04 13` and byte 9=`01`; report 2 field positions and `AA 55` trailer follow the spec; reports 3/4 prefixes `00 04 02` and `00 04 F0`.
- Validate mode `0..19` from the installed database, colorful `0..1` as a conservative switch, brightness/speed `0..5` from installed layout, direction `0..255`, and color `0..0xFFFFFF`.
- Output is labeled `offline_unverified`, never device-applied or hardware-verified.
- Python 3.9+ and no external dependencies.

## Review Focus

- Off-by-one HID report ID: the source 64-byte payload is shifted by one in the 65-byte Windows Feature report.
- `color_value` little-endian low 24 bits and trailer byte order `AA 55`.
- Invalid brightness, speed, color, mode, direction or colorful values fail instead of wrapping.
- CLI must never import or call HID send functions.
- Running a plan leaves the source database unchanged and does not silently select an inactive light.

---

### Task 1: Report encoder

**Files:** `src/fire100_inspector/lighting.py`, `tests/test_lighting.py`

**Interfaces:** `build_lighting_reports(settings: Mapping[str, int]) -> list[dict]`; each result has `name: str`, `report: bytes` (65 bytes), `expect_ack: bool`.

- [x] Write tests asserting the exact five reports for current settings and a brightness-only difference for value 4; verify validation failures.
- [x] Run focused tests to observe expected failures.
- [x] Implement the minimal encoder.
- [x] Run focused tests and the full suite.

### Task 2: Offline planner CLI

**Files:** `plan_lighting.py`, `tests/test_plan_lighting.py`, `README.md`, `docs/protocol-evidence.md`

**Interfaces:** `python plan_lighting.py [--brightness N] [--db PATH]` prints JSON with status `offline_unverified`, source light settings and five hex-encoded reports; no device calls.

- [x] Write tests for current row, brightness override, missing active light, and invalid override.
- [x] Run focused tests to observe expected failures.
- [x] Implement planner and update docs.
- [x] Run full tests and a real local dry run; verify original database hash unchanged.
