"""Run a short lighting change and always attempt to restore the original."""

import time
from typing import Callable, Mapping

from .lighting import build_lighting_reports


_STEP_DELAY_SECONDS = 0.035


def _send_sequence(reports: list[dict], transport, sleep: Callable[[float], None]) -> list[str]:
    errors = []
    for item in reports:
        sleep(_STEP_DELAY_SECONDS)
        try:
            transport.set_feature(item["report"])
        except OSError as exc:
            errors.append("{} write: {}".format(item["name"], exc))
            continue
        if item["expect_ack"]:
            sleep(_STEP_DELAY_SECONDS)
            try:
                response = transport.get_feature()
            except OSError as exc:
                errors.append("{} ACK: {}".format(item["name"], exc))
                continue
            if len(response) != 65 or response[4] != 1:
                errors.append("{} ACK: expected 65 bytes with byte 4 = 1".format(item["name"]))
    return errors


def _run_report_trial(
    original_reports: list[dict],
    target_reports: list[dict],
    transport,
    hold_seconds: float,
    sleep: Callable[[float], None],
) -> dict:
    """Send validated reports, then attempt the full original sequence."""
    if not isinstance(hold_seconds, (int, float)) or not 0 <= hold_seconds <= 10:
        raise ValueError("hold_seconds must be from 0 to 10")

    target_errors = []
    restore_errors = []
    interrupted = False
    try:
        target_errors = _send_sequence(target_reports, transport, sleep)
        sleep(hold_seconds)
    except KeyboardInterrupt:
        interrupted = True
    finally:
        try:
            restore_errors = _send_sequence(original_reports, transport, sleep)
        except KeyboardInterrupt:
            interrupted = True
            restore_errors.append("Restoration interrupted before all reports were sent")

    return {
        "target_errors": target_errors,
        "restore_errors": restore_errors,
        "interrupted": interrupted,
        "restore_sequence_ok": not restore_errors,
    }


def run_trial(
    original: Mapping[str, int],
    target_brightness: int,
    transport,
    hold_seconds: float = 3.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Send target brightness, then attempt to restore saved lighting."""
    original_reports = build_lighting_reports(original)
    if target_brightness == original["brightness"]:
        raise ValueError("Target brightness must differ from the saved brightness")
    target = dict(original, brightness=target_brightness)
    target_reports = build_lighting_reports(target)
    return _run_report_trial(original_reports, target_reports, transport, hold_seconds, sleep)


def run_mode_trial(
    original: Mapping[str, int],
    target_mode: int,
    transport,
    hold_seconds: float = 5.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Send target lighting mode, then attempt to restore saved mode."""
    original_reports = build_lighting_reports(original)
    if target_mode == original["mode"]:
        raise ValueError("Target mode must differ from the saved mode")
    target = dict(original, mode=target_mode)
    target_reports = build_lighting_reports(target)
    return _run_report_trial(original_reports, target_reports, transport, hold_seconds, sleep)
