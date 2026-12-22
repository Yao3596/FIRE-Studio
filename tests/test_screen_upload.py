"""Offline FIRE-100 LCD encoding and transport tests. All HID replies are synthetic."""

import ctypes
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector import screen_transport as transport
from fire100_inspector import screen_upload as upload
from fire100_inspector.usb_battery import query_usb_battery

USB = r"\\?\hid#vid_0c45&pid_800a&mi_03#8&control#{guid}"
SCREEN = r"\\?\hid#vid_0c45&pid_800a&mi_02#8&screen#{guid}"
RECEIVER = r"\\?\hid#vid_05ac&pid_024f&mi_03#8&receiver#{guid}"
DESCRIPTOR = (0x0C45, 0x800A, 0xFF68, 0x0061, 65, 4097, 0)
PIXELS = 240 * 135
RED = b"\xff\x00\x00" * PIXELS
BLUE = b"\x00\x00\xff" * PIXELS


def report(prefix):
    return bytes.fromhex(prefix).ljust(65, b"\x00")


def acks(blocks=16):
    begin = bytearray(report("00 04 72 01 01"))
    begin[9:11] = blocks.to_bytes(2, "little")
    return [report("00 04 18 00 01"), bytes(begin), report("00 04 02 00 01")]


ACKS = acks()
DATA_ACK = report("00 01 5A 02")


class EncodingTests(unittest.TestCase):
    def test_rgb565_little_endian_top_down_with_ff_padding(self):
        frame = bytearray(RED)
        frame[:12] = bytes.fromhex("FF 00 00 00 FF 00 00 00 FF 12 34 AB")
        frame[720:723] = b"\x00" * 3
        data = upload.encode_media([bytes(frame)], [100])
        self.assertEqual(len(data), 16 * 4096)
        self.assertEqual(data[:256], b"\x01\x32" + b"\xff" * 254)
        self.assertEqual(data[256:264], bytes.fromhex("00 F8 E0 07 1F 00 B5 11"))
        self.assertEqual(data[256 + 480 : 256 + 484], b"\x00\x00\x00\xf8")
        self.assertEqual(data[256 + PIXELS * 2 :], b"\xff" * 480)

    def test_frame_order_delay_quantization_and_split_long_hold(self):
        data = upload.encode_media([RED, BLUE, RED], [1, 1021, 43])
        self.assertEqual(data[:6], bytes((4, 1, 255, 255, 21, 255)))
        self.assertEqual(
            data[256 : 256 + PIXELS * 8],
            b"\x00\xf8" * PIXELS + b"\x1f\x00" * (PIXELS * 2) + b"\x00\xf8" * PIXELS,
        )
        self.assertEqual(upload.encode_media([RED], [900])[:2], b"\x01\xff")

    def test_full_slot_and_exact_block_boundary(self):
        for count, blocks in ((56, 886), (141, 2231)):
            with self.subTest(count=count):
                data = upload.encode_media([BLUE] * count, [100] * count)
                self.assertEqual(data[0], count)
                self.assertEqual(len(data), blocks * 4096)
                self.assertEqual(data[1 : 1 + count], bytes([50]) * count)

    def test_qimage_matches_rendered_bytes(self):
        try:
            from PySide6.QtGui import QImage
        except ImportError:
            self.skipTest("Qt is optional in CLI-only environments")
        image = QImage(240, 135, QImage.Format_RGB32)
        image.fill(0xFF0000FF)
        self.assertEqual(
            upload.encode_media([image], [20]), upload.encode_media([BLUE], [20])
        )
        with self.assertRaises(ValueError):
            upload.encode_media([QImage(135, 240, QImage.Format_RGB32)], [20])

    def test_invalid_frames_and_delays_fail_before_device_discovery(self):
        with patch.object(upload.desktop, "_connection") as scan:
            for frames, times in (
                ([], []),
                ([RED], []),
                ([RED] * 142, [10] * 142),
                ([RED], [True]),
                ([RED], [0]),
                ([RED], [-2]),
                ([RED], [0.5]),
                ([RED[:-1]], [30]),
                ([RED, BLUE], [510 * 141, 20]),
            ):
                with self.assertRaises(ValueError):
                    upload.upload_media(USB, frames, times)
            scan.assert_not_called()


class UploadTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.api = stack.enter_context(
            patch.object(upload.hid, "_WindowsApi")
        ).return_value
        self.api.enumerate_hid_paths.return_value = [USB, SCREEN, RECEIVER]
        self.api.describe.return_value = (0x0C45, 0x800A, 0xFF13, 1, 65)
        self.api.open_control.return_value = 42
        self.api.get_feature.side_effect = ACKS
        self.oem = stack.enter_context(
            patch.object(upload.desktop, "_oem_running", return_value=False)
        )
        self.desc = stack.enter_context(
            patch.object(upload, "report_descriptor", return_value=DESCRIPTOR)
        )
        self.container = stack.enter_context(
            patch.object(upload, "container_id", return_value=b"same")
        )
        self.port = stack.enter_context(patch.object(upload, "ReportPort"))
        self.data = self.port.return_value.__enter__.return_value
        self.data.read.return_value = DATA_ACK
        self.sleep = stack.enter_context(patch.object(upload.time, "sleep"))

    def test_usb_charge_has_only_one_control_query_and_never_uploads(self):
        self.api.get_feature.side_effect = [
            report("00 20 01 00 FF"),
            report("00 20 01 00 48"),
        ]
        self.assertIsNone(query_usb_battery(USB))
        self.assertEqual(query_usb_battery(USB), 72)
        self.assertEqual(
            self.api.set_feature.call_args_list, [call(42, report("00 20 01"))] * 2
        )
        self.port.assert_not_called()

    def test_usb_charge_rejects_echo_wrong_type_bad_level_and_foreign_interfaces(self):
        with self.assertRaises(ValueError):
            query_usb_battery(RECEIVER)
        self.oem.return_value = True
        with self.assertRaises(RuntimeError):
            query_usb_battery(USB)
        self.oem.return_value = False
        self.container.side_effect = [b"a", b"b"]
        with self.assertRaises(RuntimeError):
            query_usb_battery(USB)
        self.api.set_feature.assert_not_called()
        self.container.side_effect = None
        values = ["00 20 01", "00 20 01 00 65", "00 20 02 00 09", "00 20 01 00 09 03"]
        self.api.get_feature.side_effect = [report(v) for v in values]
        for _ in values:
            with self.assertRaises(RuntimeError):
                query_usb_battery(USB)
        self.assertEqual(self.api.set_feature.call_count, len(values))
        self.port.assert_not_called()

    def test_optional_lcd_log_reports_progress_and_timeout_without_pixels(self):
        from fire100_inspector.lcd_log import LcdLog

        with tempfile.TemporaryDirectory() as temp:
            log = LcdLog(Path(temp) / "lcd-usb.log")
            log.enabled = True
            with log.trace(clock=False) as trace:
                result = upload.upload_media(USB, [RED], [100], trace=trace)
            self.assertEqual(result, {"frames": 1, "packets": 16})
            self.assertEqual(self.data.read.call_count, 16)
            self.assertEqual(self.data.write.call_count, 16)
            self.assertIn("图像回应 16/16", log.read_text())
            self.assertNotIn(USB, log.read_text())
            self.api.get_feature.side_effect = acks()
            self.data.read.side_effect = [DATA_ACK, TimeoutError("private")]
            with self.assertRaises(RuntimeError), log.trace(clock=False) as trace:
                upload.upload_media(USB, [RED], [100], trace=trace)
            last = log.read_text().split("\n\n")[0]
            self.assertIn("读第 2 包回应", last)
            self.assertIn("超时", last)
            self.assertNotIn("private", last)
            self.assertNotIn("提交", last)

    def test_upload_two_frames_checks_all_exchanges_before_apply(self):
        self.api.get_feature.side_effect = acks(32)
        progress = Mock()
        trace = Mock()
        trace.attach_mock(self.api.set_feature, "tx")
        trace.attach_mock(self.api.get_feature, "rx")
        trace.attach_mock(self.data.write, "write")
        trace.attach_mock(self.data.read, "read")
        result = upload.upload_media(USB, [RED, BLUE], [100, 20], progress)
        self.assertEqual(result, {"frames": 2, "packets": 32})
        self.port.assert_called_once_with(SCREEN, DESCRIPTOR)
        self.assertEqual(
            self.api.set_feature.call_args_list,
            [
                call(42, report("00 04 18")),
                call(42, report("00 04 72 01 00 00 00 00 00 20 00")),
                call(42, report("00 04 02")),
            ],
        )
        self.assertEqual(
            [c[0] for c in trace.mock_calls],
            ["tx", "rx"] * 2 + ["write", "read"] * 32 + ["tx", "rx"],
        )
        self.assertEqual(self.sleep.call_args_list, [call(0.035)] * 6)
        self.assertEqual(progress.call_args_list, [call(i, 32) for i in range(1, 33)])
        writes = self.data.write.call_args_list
        self.assertTrue(
            all(len(c.args[0]) == 4097 and c.args[0][0] == 0 for c in writes)
        )
        self.assertTrue(all(c.kwargs == {"timeout_ms": 1000} for c in writes))
        self.assertEqual(self.data.read.call_args_list, [call(timeout_ms=300)] * 32)
        self.assertEqual(
            b"".join(c.args[0][1:] for c in writes),
            upload.encode_media([RED, BLUE], [100, 20]),
        )
        self.api.close.assert_called_once_with(42)
        self.assertFalse(upload.desktop._WRITE_LOCK.locked())

    def test_upload_declares_high_packet_count_byte(self):
        self.api.get_feature.side_effect = acks(2231)
        # Simulate a 141-frame payload, fail the first block to avoid 2231 mock calls.
        payload = bytes([141]) + bytes(2231 * 4096 - 1)
        self.data.write.side_effect = OSError("disconnected")
        with (
            patch.object(upload, "encode_media", return_value=payload),
            self.assertRaises(RuntimeError),
        ):
            upload.upload_media(USB, [RED], [100])
        self.assertEqual(
            self.api.set_feature.call_args.args[1],
            report("00 04 72 01 00 00 00 00 00 B7 08"),
        )
        self.assertEqual(self.api.set_feature.call_count, 2)
        self.data.read.assert_not_called()

    def test_invalid_or_ambiguous_targets_never_open_for_writing(self):
        for paths, running in (
            ([USB, SCREEN], True),
            ([USB, SCREEN], OSError()),
            ([USB], False),
            ([USB, SCREEN, SCREEN], False),
            ([USB, USB, SCREEN], False),
            ([SCREEN, RECEIVER], False),
            ([USB.replace("control", "other"), SCREEN], False),
        ):
            self.api.enumerate_hid_paths.return_value = paths
            self.oem.side_effect = [running]
            with (
                self.subTest(paths=paths, running=running),
                self.assertRaises(RuntimeError),
            ):
                upload.upload_media(USB, [RED], [100])
        self.oem.side_effect = None
        self.api.enumerate_hid_paths.return_value = [USB, SCREEN]
        self.desc.return_value = DESCRIPTOR[:5] + (65, 0)
        with self.assertRaises(RuntimeError):
            upload.upload_media(USB, [RED], [100])
        self.desc.return_value = DESCRIPTOR
        self.container.side_effect = [b"other", b"device", OSError("denied")]
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                upload.upload_media(USB, [RED], [100])
        with self.assertRaises(ValueError):
            upload.upload_media(RECEIVER, [RED], [100])
        with upload.desktop._WRITE_LOCK, self.assertRaises(RuntimeError):
            upload.upload_media(USB, [RED], [100])
        self.port.assert_not_called()
        self.api.open_control.assert_not_called()

    def test_mismatched_slot_or_block_count_prevents_data_transfer(self):
        for offset in (3, 9, 10):
            responses = acks()
            changed = bytearray(responses[1])
            changed[offset] ^= 1
            responses[1] = bytes(changed)
            self.api.get_feature.side_effect = responses
            with (
                self.subTest(offset=offset),
                self.assertRaisesRegex(RuntimeError, "04 72"),
            ):
                upload.upload_media(USB, [RED], [100])
            self.data.write.assert_not_called()

    def test_short_response_and_timeout_stop_before_apply_without_retry(self):
        for bad in (
            b"",
            bytes(64),
            bytes(65),
            report("00 01 5a ff"),
            TimeoutError(),
            OSError(),
        ):
            self.api.reset_mock()
            self.data.reset_mock()
            self.api.get_feature.side_effect = ACKS
            self.data.read.side_effect = [DATA_ACK, bad]
            with self.assertRaisesRegex(RuntimeError, "1/16"):
                upload.upload_media(USB, [RED], [100])
            self.assertEqual(self.api.set_feature.call_count, 2)
            self.assertEqual(self.data.write.call_count, 2)
            self.assertEqual(self.data.read.call_count, 2)
            self.api.close.assert_called_once_with(42)
            self.assertFalse(upload.desktop._WRITE_LOCK.locked())

    def test_missing_or_mismatched_control_ack_prevents_success(self):
        for index, bad in enumerate([bytes(64), ACKS[0], report("00 04 02 00 00")]):
            self.api.reset_mock()
            self.data.reset_mock()
            self.api.get_feature.side_effect = ACKS[:index] + [bad]
            with self.subTest(index=index), self.assertRaises(RuntimeError):
                upload.upload_media(USB, [RED], [100])
            self.assertEqual(self.api.set_feature.call_count, index + 1)
            self.assertEqual(self.data.write.call_count, 16 if index == 2 else 0)
            self.assertFalse(upload.desktop._WRITE_LOCK.locked())


class ReportPortTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.api = stack.enter_context(
            patch.object(transport.hid, "_WindowsApi")
        ).return_value
        self.api._error.side_effect = lambda name: OSError(name)
        self.desc = stack.enter_context(
            patch.object(transport, "_describe", return_value=DESCRIPTOR)
        )
        stack.enter_context(
            patch.object(ctypes, "get_last_error", return_value=997, create=True)
        )
        self.kernel = self.api._kernel
        self.kernel.CreateFileW.return_value = 42
        self.kernel.CreateEventW.return_value = 43

    def test_mismatch_on_open_closes_without_io(self):
        self.desc.return_value = DESCRIPTOR[:5] + (65, 0)
        with self.assertRaises(OSError), transport.ReportPort(SCREEN, DESCRIPTOR):
            self.fail("Invalid collection opened")
        self.api.close.assert_called_once_with(42)
        self.kernel.WriteFile.assert_not_called()

    def test_device_container_requires_valid_guid_from_interface_instance(self):
        guid = bytes(range(16))

        def get_id(path, key, kind, buffer, size, flags):
            self.assertEqual(path, SCREEN)
            self.assertEqual(key[-4:], b"\x00\x01\x00\x00")
            kind._obj.value = 0x12
            buffer.value = "device-instance"
            return 0

        def get_guid(node, key, kind, buffer, size, flags):
            self.assertEqual(key[-4:], b"\x02\x00\x00\x00")
            kind._obj.value = 0x0D
            buffer.raw = guid
            return 0

        with patch.object(ctypes, "WinDLL", create=True) as library:
            cm = library.return_value
            cm.CM_Get_Device_Interface_PropertyW.side_effect = get_id
            cm.CM_Locate_DevNodeW.return_value = 0
            cm.CM_Get_DevNode_PropertyW.side_effect = get_guid
            self.assertEqual(transport.container_id(SCREEN), guid)
            guid = bytes(16)
            with self.assertRaises(OSError):
                transport.container_id(SCREEN)
            cm.CM_Locate_DevNodeW.return_value = 1
            with self.assertRaises(OSError):
                transport.container_id(SCREEN)

    def test_timeout_cancels_and_drains_operation_before_closing(self):
        self.kernel.ReadFile.return_value = False
        self.kernel.WaitForSingleObject.return_value = 258
        with (
            self.assertRaises(TimeoutError),
            transport.ReportPort(SCREEN, DESCRIPTOR) as port,
        ):
            port.read(timeout_ms=300)
        self.kernel.WaitForSingleObject.assert_called_once_with(43, 300)
        self.kernel.CancelIoEx.assert_called_once()
        self.assertTrue(self.kernel.GetOverlappedResult.call_args.args[-1])
        self.assertEqual(self.api.close.call_args_list, [call(43), call(42)])

    def test_short_write_is_rejected(self):
        self.kernel.WriteFile.return_value = True
        self.kernel.GetOverlappedResult.return_value = True  # count remains 0
        with transport.ReportPort(SCREEN, DESCRIPTOR) as port:
            with self.assertRaises(ValueError):
                port.write(bytes(4096))
            with self.assertRaises(OSError):
                port.write(bytes(4097))
        self.kernel.WriteFile.assert_called_once()
        self.kernel.CancelIoEx.assert_not_called()

    def test_completed_read_checks_byte_count_and_returns_report_id(self):
        packet = b"\x00" + b"\xab" * 64

        def read(handle, buffer, size, unused, operation):
            buffer.raw = packet
            return False

        def result(handle, operation, count, block):
            count._obj.value = len(packet)
            return True

        self.kernel.ReadFile.side_effect = read
        self.kernel.WaitForSingleObject.return_value = 0
        self.kernel.GetOverlappedResult.side_effect = result
        with transport.ReportPort(SCREEN, DESCRIPTOR) as port:
            self.assertEqual(port.read(), packet)
        self.kernel.CancelIoEx.assert_not_called()


if __name__ == "__main__":
    unittest.main()
