"""Bluetooth metadata tests using synthetic PnP nodes. No real system or radio access."""

import ctypes as ct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fire100_inspector import bluetooth_status as bt

_SERVICE = "{00001812-0000-1000-8000-00805f9b34fb}"
_HID = rf"BTHLEDevice\{_SERVICE}_Dev_VID&0105ac_PID&024f_REV&0138"
_EMPTY = {
    "available": True,
    "paired": [],
    "connected": [],
    "unknown": [],
    "battery": None,
}


class BluetoothTests(unittest.TestCase):
    def setUp(self):
        self.parents = []
        self.cache = {}
        self.reads = []
        for name, function in (
            ("_parents", lambda: self.parents),
            ("_locate", lambda instance: instance),
            ("_read", self.property),
        ):
            p = patch.object(bt, name, function)
            p.start()
            self.addCleanup(p.stop)

    def property(self, node, key, expected):
        self.reads.append((node, key))
        value = self.cache[node].get(id(key))
        if isinstance(value, OSError):
            raise value
        return value

    def add_device(self, slot, flags, battery=None, hardware=_HID, name=None):
        instance = f"private-parent-{len(self.parents)}"
        child = f"{instance}-{_SERVICE}"
        self.parents.append(instance)
        self.cache[instance] = {
            id(bt._FRIENDLY): name or f"AULA-FIRE-100-{slot}",
            id(bt._FLAGS): flags,
            id(bt._CHILDREN): [child] if hardware else [],
            id(bt._BATTERY): battery,
        }
        self.cache[child] = {id(bt._IDS): [hardware]}
        return instance

    def test_bt1_sample_with_other_services_and_full_battery(self):
        # Sanitized parent flags and cached charge seen on the BT1 sample.
        parent = self.add_device(1, 0x01DB9027, 100)
        self.cache[parent][id(bt._CHILDREN)].insert(
            0, "other-service-{0000fee0-0000-1000-8000-00805f9b34fb}"
        )
        self.assertEqual(
            bt.scan_bluetooth(),
            {**_EMPTY, "paired": [1], "connected": [1], "battery": 100},
        )

    def test_paired_is_not_connected(self):
        self.add_device(1, 0x005B8007, 95)
        self.assertEqual(bt.scan_bluetooth(), {**_EMPTY, "paired": [1]})
        self.assertNotIn(bt._BATTERY, [key for _, key in self.reads])

    def test_connected_and_paired_are_sorted_and_redacted(self):
        self.add_device(3, 0x015B8007, 65, hardware=_HID.lower())
        self.add_device(2, 0x005B8007)
        self.assertEqual(
            bt.scan_bluetooth(),
            {
                **_EMPTY,
                "paired": [2, 3],
                "connected": [3],
                "battery": 65,
            },
        )

    def test_no_previous_level_after_disconnect(self):
        node = self.add_device(1, 0x015B8007, 100)
        self.assertEqual(bt.scan_bluetooth()["battery"], 100)
        self.cache[node][id(bt._FLAGS)] = 0x005B8007
        self.assertEqual(bt.scan_bluetooth(), {**_EMPTY, "paired": [1]})
        self.parents.clear()
        self.assertEqual(bt.scan_bluetooth(), _EMPTY)

    def test_invalid_or_unavailable_battery_retains_connected_slot(self):
        node = self.add_device(1, 0x015B8007)
        for battery in (None, 0, 101, 255, OSError("private-id")):
            self.cache[node][id(bt._BATTERY)] = battery
            self.assertEqual(
                bt.scan_bluetooth(),
                {
                    **_EMPTY,
                    "paired": [1],
                    "connected": [1],
                    "battery": 0 if battery == 0 else None,
                },
            )

    def test_ambiguous_battery_not_used(self):
        self.add_device(1, 0x015B8007, 5)
        self.add_device(1, 0x015B8007, 6)
        self.assertIsNone(bt.scan_bluetooth()["battery"])
        self.add_device(2, 0x015B8007, 7)
        self.assertEqual(
            bt.scan_bluetooth(),
            {
                **_EMPTY,
                "paired": [1, 2],
                "connected": [1, 2],
            },
        )

    def test_ignore_other_models_ids_usb_receiver_and_unpaired(self):
        self.add_device(2, 0x015B8007, hardware=_HID.replace("024f", "024e"))
        self.add_device(1, 0x015B8007, hardware=r"USB\VID_05AC&PID_024F&MI_03")
        self.add_device(1, 0x015B8007, hardware=_HID + "00")
        self.add_device(3, 0x00008000)
        for name in ("AULA-FIRE-100-4", "AULA-FIRE-100-10", "AULA-F99-1", "FIRE-100-1"):
            parent = self.add_device(1, 0x015B8007, name=name)
            self.assertEqual(bt.scan_bluetooth(), _EMPTY)
            self.assertNotIn((parent, bt._CHILDREN), self.reads)

    def test_missing_flags_or_hid_cannot_claim_connection(self):
        self.add_device(1, None)
        self.add_device(3, 0x015B8007, hardware=None)
        self.assertEqual(bt.scan_bluetooth(), {**_EMPTY, "unknown": [1, 3]})

    def test_missing_api_is_distinct_from_no_devices(self):
        self.assertEqual(bt.scan_bluetooth(), _EMPTY)
        with patch.object(bt, "_parents", side_effect=OSError("private-id")):
            self.assertEqual(bt.scan_bluetooth(), {**_EMPTY, "available": False})

    def test_missing_node_property_does_not_hide_other_slot(self):
        self.add_device(1, 0x015B8007, 93)
        self.add_device(2, OSError("private-id"))
        self.assertEqual(
            bt.scan_bluetooth(),
            {
                **_EMPTY,
                "paired": [1],
                "connected": [1],
                "unknown": [2],
            },
        )


class PnpTests(unittest.TestCase):
    def test_typed_properties(self):
        self.assertEqual(ct.sizeof(bt._Key), 20)
        self.assertEqual(bt._decode(bt._UINT32, bytes.fromhex("07805b01")), 0x015B8007)
        self.assertEqual(bt._decode(bt._BYTE, b"\x40"), 64)
        self.assertEqual(
            bt._decode(bt._STRINGS, "One\0Two\0\0".encode("utf-16-le")), ["One", "Two"]
        )
        self.assertIsNone(bt._decode(bt._UINT32, b"\x01"))
        self.assertIsNone(bt._decode(bt._BYTE, b"\x01\x00"))
        self.assertIsNone(bt._decode(bt._STRING, b"\x01\x00"))
        self.assertIsNone(bt._decode(bt._STRING, b"\x00\xd8\x00\x00"))

    def test_resize_property_and_reject_wrong_type(self):
        payload = ("A" * 1200 + "\0").encode("utf-16-le")

        def read(node, key, kind, buf, size, flags):
            kind._obj.value = bt._STRING
            size._obj.value = len(payload)
            if len(buf) < len(payload):
                return 0x1A
            buf.raw = payload
            return 0

        with patch.object(bt, "_cfg") as cfg:
            api = cfg.return_value
            api.CM_Get_DevNode_PropertyW.side_effect = read
            self.assertEqual(bt._read(1, bt._FRIENDLY, bt._STRING), "A" * 1200)
            self.assertEqual(api.CM_Get_DevNode_PropertyW.call_count, 2)
            self.assertIsNone(bt._read(1, bt._FLAGS, bt._UINT32))


if __name__ == "__main__":
    unittest.main()
