"""Offline FIRE-100 receiver tests. Responses are synthetic, not captures."""

import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector import wireless as radio

PATH = r"\\?\hid#vid_05ac&pid_024f&mi_03#8&receiver#{guid}"
OTHER = PATH.replace("receiver", "other")
USB = r"\\?\hid#vid_0c45&pid_800a&mi_03#8&control#{guid}"
DESC = (0x05AC, 0x024F, 0xFF60, 0x0061, 33, 33, 0)
PROBE = bytes.fromhex("00 02") + bytes(30) + b"\x02"
BATTERY = bytes.fromhex("00 20 01") + bytes(29) + b"\x21"


def reply(prefix):
    return bytes.fromhex(prefix).ljust(33, b"\0")


ONLINE = reply("00 02 00 00")
CHARGE = reply("00 20 01 00 43")
ACK = reply("00 05 10 00")
DOWN = reply("00 05 A6 FE 02")
UP = reply("00 05 A6 FF 01")


class WirelessTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        api = stack.enter_context(patch.object(radio.hid, "_WindowsApi")).return_value
        self.paths = api.enumerate_hid_paths
        self.paths.return_value = [PATH]
        self.bluetooth = stack.enter_context(
            patch.object(radio.desktop, "scan_bluetooth", return_value={})
        )
        self.oem = stack.enter_context(
            patch.object(radio.desktop, "_oem_running", return_value=False)
        )
        self.desc = stack.enter_context(
            patch.object(radio, "report_descriptor", return_value=DESC)
        )
        self.open = stack.enter_context(patch.object(radio, "ReportPort"))
        self.port = self.open.return_value.__enter__.return_value
        stack.enter_context(patch.object(radio.time, "sleep"))

    def sent(self):
        return [call.args[0] for call in self.port.write.call_args_list]

    def test_probe_then_battery_and_only_one_handle(self):
        self.port.read.side_effect = [UP, ONLINE, CHARGE]
        result = radio.query_status(PATH.upper())
        self.assertEqual(result, {"online": True, "battery": 67})
        self.open.assert_called_once_with(PATH, DESC)
        self.open.return_value.__exit__.assert_called_once()
        self.assertEqual(self.sent(), [PROBE, BATTERY])
        for op in (self.port.read, self.port.write):
            for call in op.call_args_list:
                self.assertTrue(0 < call.kwargs["timeout_ms"] <= 500)

    def test_battery_raw_report_id_offset_and_range(self):
        for value in (1, 100, 0, 101, 255):
            with self.subTest(value=value):
                self.port.read.return_value = reply(f"00 20 01 00 {value:02x} 44")
                if 1 <= value <= 100:
                    self.assertEqual(radio.query_battery(PATH), value)
                else:
                    with self.assertRaises(RuntimeError):
                        radio.query_battery(PATH)
        self.assertEqual(self.sent(), [BATTERY] * 5)

    def test_reconnect_requires_a_new_response_and_clears_the_old_charge(self):
        self.port.read.side_effect = [ONLINE, CHARGE, DOWN, ONLINE, TimeoutError()]
        self.assertEqual(radio.query_status(PATH), {"online": True, "battery": 67})
        self.assertEqual(radio.query_status(PATH), {"online": False, "battery": None})
        self.assertEqual(radio.query_status(PATH), {"online": True, "battery": None})
        self.assertEqual(self.sent(), [PROBE, BATTERY, PROBE, PROBE, BATTERY])

    def test_write_timeout_does_not_trigger_a_retry_or_a_read(self):
        self.port.write.side_effect = TimeoutError()
        with self.assertRaises(RuntimeError):
            radio.apply_lighting(PATH, 1, 5)
        self.assertEqual(self.sent(), [PROBE])
        self.port.read.assert_not_called()
        self.open.return_value.__exit__.assert_called_once()
        self.assertFalse(radio.desktop._WRITE_LOCK.locked())

    def test_status_does_not_confuse_timeout_disconnect_and_unknown_battery(self):
        for responses, online in (
            ([TimeoutError(), TimeoutError(), TimeoutError()], False),
            ([UP] * 20 + [TimeoutError(), TimeoutError()], False),
            ([ONLINE, DOWN], False),
            ([ONLINE, TimeoutError()], True),
            ([ONLINE, reply("00 20 01 00 00")], True),
        ):
            with self.subTest(responses=responses[:2]):
                self.port.reset_mock()
                self.port.read.side_effect = responses
                self.assertEqual(
                    radio.query_status(PATH), {"online": online, "battery": None}
                )
                self.assertEqual(
                    self.sent(),
                    [PROBE, BATTERY] + ([PROBE] if len(responses) > 2 else []),
                )

    def test_independent_charge_fallback_requires_nonzero_and_valid_checksum(self):
        valid = reply("00 20 01 00 64")[:-1] + bytes([0x85])
        self.port.read.side_effect = [TimeoutError(), valid, TimeoutError(), valid, ACK]
        self.assertEqual(radio.query_status(PATH), {"online": True, "battery": 100})
        radio.apply_lighting(PATH, 2, 5)
        self.assertEqual(self.sent()[:4], [PROBE, BATTERY, PROBE, BATTERY])
        self.assertEqual(len(self.sent()), 5)
        for invalid in [CHARGE, BATTERY, DOWN, ONLINE]:
            self.port.reset_mock()
            self.port.read.side_effect = [TimeoutError(), invalid]
            with self.assertRaises(RuntimeError):
                radio.apply_lighting(PATH, 2, 5)
            self.assertEqual(self.sent(), [PROBE, BATTERY])

    def test_late_wake_retries_discovery_only_and_rechecks_before_writing(self):
        self.port.read.side_effect = [
            TimeoutError(),
            TimeoutError(),
            ONLINE,
            CHARGE,
            TimeoutError(),
            TimeoutError(),
            ONLINE,
            ACK,
        ]
        self.assertEqual(radio.query_status(PATH), {"online": True, "battery": 67})
        radio.apply_lighting(PATH, 2, 5)
        self.assertEqual(
            self.sent()[:-1], [PROBE, BATTERY, PROBE, BATTERY, PROBE, BATTERY, PROBE]
        )
        self.assertEqual(self.sent()[-1][1:3], b"\x05\x10")

    def test_lighting_single_packet_fields_checksum_and_off(self):
        for args, body, checksum in (
            ((2, 5, 0x123456, 4), "02 12 34 56 00 00 00 00 00 05 04", 0xBB),
            ((1, 5, None, 1), "01 FF 00 00 00 00 00 00 01 05 03", 0x1D),
            ((0, 2, 0xFFFFFF, 4), "00 00 00 00 00 00 00 00 00 00 00", 0x14),
        ):
            with self.subTest(args=args):
                self.port.reset_mock()
                self.port.read.side_effect = [ONLINE, ACK]
                settings = radio.apply_lighting(PATH, *args)
                packet = (
                    bytes.fromhex(f"00 05 10 00 {body} 00 00 00 AA 55")
                    + bytes(12)
                    + bytes([checksum])
                )
                self.assertEqual(self.sent(), [PROBE, packet])
                self.assertEqual(settings["mode"], args[0])

    def test_all_active_modes_respect_color_and_speed_capabilities(self):
        for mode in range(1, 20):
            with self.subTest(mode=mode):
                self.port.reset_mock()
                self.port.read.side_effect = [ONLINE, ACK]
                radio.apply_lighting(PATH, mode, 2, 0xABCDEF, 4)
                packet = self.sent()[1]
                self.assertEqual(len(packet), 33)
                self.assertEqual(packet[4], mode)
                multicolor = mode in (6, 8)
                self.assertEqual(
                    packet[5:8].hex(), "ff0000" if multicolor else "abcdef"
                )
                self.assertEqual(packet[12], int(multicolor))
                self.assertEqual(packet[13], 2)
                self.assertEqual(packet[14], 3 if mode == 1 else 4)
                self.assertEqual(packet[-1], sum(packet[:-1]) % 256)

    def test_refuses_ambiguous_or_changed_device_or_usb(self):
        for paths in ([], [OTHER], [PATH, OTHER], [PATH, USB]):
            with self.subTest(paths=paths), self.assertRaises(RuntimeError):
                self.paths.return_value = paths
                radio.apply_lighting(PATH, 2, 5)
        self.paths.return_value = [PATH]
        for index in range(len(DESC)):
            with self.subTest(index=index), self.assertRaises(RuntimeError):
                self.desc.return_value = (
                    DESC[:index] + (DESC[index] ^ 1,) + DESC[index + 1 :]
                )
                radio.query_status(PATH)
        self.open.assert_not_called()

    def test_busy_or_oem_unknown_or_running(self):
        with radio.desktop._WRITE_LOCK, self.assertRaises(RuntimeError):
            radio.query_status(PATH)
        self.oem.side_effect = [OSError(), True]
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                radio.query_battery(PATH)
        self.open.assert_not_called()
        self.assertFalse(radio.desktop._WRITE_LOCK.locked())

    def test_no_unchecked_path_or_invalid_settings(self):
        for args in ((USB, 1, 5), (PATH, 0x80, 5), (PATH, 1, 0), (PATH, 2, 3, -1)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                radio.apply_lighting(*args)
        self.paths.assert_not_called()
        self.open.assert_not_called()

    def test_switch_to_bluetooth_between_probe_and_write(self):
        self.port.read.return_value = ONLINE
        self.bluetooth.side_effect = [{}, {"connected": [1]}]
        with self.assertRaisesRegex(RuntimeError, "蓝牙"):
            radio.apply_lighting(PATH, 1, 5)
        self.assertEqual(self.sent(), [PROBE])

    def test_rechecks_before_lighting(self):
        self.port.read.return_value = ONLINE
        self.paths.side_effect = [[PATH], [PATH, USB], [PATH]]
        self.oem.side_effect = [False, False, False, True]
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                radio.apply_lighting(PATH, 1, 5)
        self.assertEqual(self.sent(), [PROBE, PROBE])

    def test_bad_link_reply_prevents_write_and_bad_ack_never_retries(self):
        for responses in (
            [TimeoutError(), TimeoutError(), TimeoutError()],
            [DOWN],
            [ACK],
            [ONLINE[:-1]],
            [reply("01 02")],
            [ONLINE, DOWN],
            [ONLINE, CHARGE],
            [ONLINE, reply("00 05 10 01")],
            [ONLINE, TimeoutError()],
            [ONLINE, OSError()],
        ):
            with self.subTest(responses=responses):
                self.port.reset_mock()
                self.port.read.side_effect = responses
                with self.assertRaises(RuntimeError):
                    radio.apply_lighting(PATH, 2, 5)
                self.assertEqual(self.sent()[0], PROBE)
                self.assertEqual(len(self.sent()), len(responses))
                self.assertFalse(radio.desktop._WRITE_LOCK.locked())
