"""Regression coverage for inconsistent state, failed writes and MQTT retries."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from diagnostics import Capture, Diagnostics
from meter import EXPIRE, LIVE_KEYS, Meter
from publisher import Publisher
from protocol import packets
from test_main import line
from test_meter import FakeClient


class StateTests(unittest.TestCase):
    def test_bad_companion_field_cannot_pass_as_complete_group(self):
        for fields in ({1: 20, 2: b"bad", 3: 50, 4: 0},
                       {11: 0, 12: 40, 13: 10, 14: b"bad"},
                       {22: b"T2", 23: b"bad"}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                list(packets(line(fields).decode()))

    def test_inconsistent_state_never_rebinds_or_rewrites_counters(self):
        state = {"instance": "f" * 32, "maxima": {"3": 123}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "meter_state.json"
            for bad in [state, {**state, "maxima": {}},
                        *({**state, "sensor": item} for item in (None, True, -1, 2**64, "7"))]:
                with self.subTest(state=bad):
                    path.write_text(json.dumps(bad))
                    before = path.read_bytes()
                    with self.assertRaises(ValueError):
                        Meter(directory)
                    self.assertEqual(path.read_bytes(), before)

    def test_new_and_bound_states_can_reopen_before_first_batch(self):
        with tempfile.TemporaryDirectory() as directory:
            meter = Meter(directory)
            self.assertEqual(meter.state, Meter(directory).state)
            for bad in (False, -1, 2**64):
                meter.accept(bad, {1: 10, 2: 0, 3: 50, 4: 0}, 0)
                self.assertIsNone(meter.state["sensor"])
            meter.accept(7, {1: 10, 2: 0, 3: 50, 4: 0}, 0)
            reopened = Meter(directory)
            self.assertEqual(reopened.state["sensor"], 7)
            self.assertEqual(reopened.state["maxima"], {})

    def test_capture_close_error_is_not_reported_as_success(self):
        capture = Capture(0, 0)
        capture.stream = Mock()
        capture.stream.close.side_effect = OSError("disk full")
        with self.assertRaises(OSError):
            capture.tick(60)
        capture.close()
        self.assertIsNone(capture.stream)
        self.assertEqual(capture.status, "chyba zápisu")

    def test_capture_limit_is_measured_in_bytes_including_line_endings(self):
        with tempfile.TemporaryDirectory() as directory:
            capture = Capture(1, 0, directory)
            capture.packet({22: b"T2", 23: 0}, 1, "now")
            capture.close()
            path = Path(directory) / "ewg7_diagnostics.jsonl"
            self.assertEqual(path.stat().st_size, capture.size)


class PublishTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.meter = Meter(directory.name)
        self.client = FakeClient()
        self.pub = Publisher(self.client, self.meter, Diagnostics())
        self.pub.connected.set()
        self.pub.connection_new.set()
        self.pub.housekeeping(0)
        self.client.sent.clear()

    def reject(self, key):
        send = self.client.publish
        def selective(topic, *args, **kwargs):
            if topic == self.meter.base + "/" + key:
                return SimpleNamespace(rc=15)
            return send(topic, *args, **kwargs)
        return patch.object(self.client, "publish", side_effect=selective)

    def sent(self, key):
        return [v for topic, v, *_ in self.client.sent if topic == self.meter.base + "/" + key]

    def test_rejected_tariff_is_unavailable_until_retry_without_extending_expiry(self):
        self.pub.receive({"tariff": "VT"}, 1)
        self.pub.housekeeping(1)
        with self.reject("tariff"):
            self.pub.receive({"tariff": "NT"}, 61)
            self.pub.housekeeping(61)
        self.assertFalse(self.pub.available["tariff"])
        self.pub.housekeeping(62)
        self.assertEqual(self.sent("tariff"), ["VT"])
        self.pub.housekeeping(63)
        self.assertEqual(self.sent("tariff"), ["VT", "NT"])
        self.assertTrue(self.pub.available["tariff"])
        self.pub.housekeeping(61 + EXPIRE)
        self.assertFalse(self.pub.available["tariff"])

    def test_newer_value_replaces_retry_and_expired_values_are_discarded(self):
        with self.reject("power_import"):
            for t in range(1, 50):
                self.pub.receive({"power_import": str(t)}, t)
        self.assertEqual(len(self.pub.retries), 1)
        self.pub.receive({"power_import": "50"}, 50)
        self.pub.housekeeping(55)
        self.assertEqual(self.sent("power_import"), ["50"])
        with self.reject("power_import"):
            self.pub.receive({"power_import": "60"}, 60)
        self.pub.housekeeping(60 + EXPIRE)
        self.assertEqual(self.sent("power_import"), ["50"])
        self.assertFalse(self.pub.retries)

    def test_retry_cannot_cross_usb_mqtt_or_home_assistant_restart(self):
        for event in ("usb", "connection_new", "ha_birth"):
            with self.subTest(event=event), self.reject("tariff"):
                self.pub.receive({"tariff": "VT"}, 1)
                if event == "usb":
                    self.pub.invalidate()
                else:
                    getattr(self.pub, event).set()
                self.pub.housekeeping(2)
            self.pub.housekeeping(4)
            self.assertFalse(self.sent("tariff"))
            self.assertFalse(self.pub.retries)

    def test_energy_retry_is_durable_and_newer_batch_wins(self):
        def add(mono, raw):
            values, _ = self.meter.accept(7, {1: 10, 2: 0, 3: raw, 4: 0}, mono)
            self.pub.receive(values, mono)
        add(1, 123)
        with self.reject("energy_import"):
            self.pub.housekeeping(16)
        self.assertEqual(Meter(self.meter.path.parent).state["maxima"]["3"], 123)
        self.pub.housekeeping(18)
        self.assertEqual(self.sent("energy_import"), ["0.123"])
        add(20, 124)
        with self.reject("energy_import"):
            self.pub.housekeeping(35)
        add(36, 125)
        self.pub.housekeeping(39)
        self.assertEqual(self.sent("energy_import"), ["0.123"])
        self.pub.housekeeping(51)
        self.assertEqual(self.sent("energy_import"), ["0.123", "0.125"])

    def test_bridge_online_waits_for_all_availability_flags(self):
        self.pub.connection_new.set()
        with self.reject("available/tariff"):
            self.pub.housekeeping(1)
        self.assertFalse(self.sent("availability"))
        self.pub.housekeeping(2)
        self.assertEqual(self.pub.available, dict.fromkeys(LIVE_KEYS, False))
        self.assertEqual(self.sent("availability"), ["online"])
        self.assertEqual(self.sent("available/tariff"), ["offline"])
