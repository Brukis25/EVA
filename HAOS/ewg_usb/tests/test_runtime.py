import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from meter import Meter, KEYS, EXPIRE
from publisher import Publisher
from diagnostics import Diagnostics, Capture
from protocol import LineBuffer, packets
from bridge import option_int
from test_meter import FakeClient


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.m = Meter(self.tmp.name)
        self.d = Diagnostics()
        self.c = FakeClient()
        self.p = Publisher(self.c, self.m, self.d)
        self.p.connected.set()
        self.p.connection_new.set()
        self.p.housekeeping(0)
        self.c.sent.clear()

    def primary(self, mono, raw=100000, power=200):
        values, rejected = self.m.accept(7, {1: power, 2: 0, 3: raw, 4: 0}, mono)
        self.p.receive(values, mono)
        self.d.received(values, "2026-09-08T00:00:00+00:00")
        return rejected

    def tariff(self, mono, raw=60000):
        values, _ = self.m.accept(7, {11: 0, 12: raw, 13: 40000, 14: 0}, mono)
        self.p.receive(values, mono)
        return values

    def energy_messages(self):
        return [(t, v) for t, v, _, _ in self.c.sent if "/energy_" in t and "/available/" not in t]

    def test_coalescing_keeps_power_immediate_and_energy_durable(self):
        self.primary(1)
        self.assertEqual(self.c.sent[-1][0], self.m.base + "/power_import")
        self.assertEqual(self.energy_messages(), [])
        with patch.object(self.m, 'save', wraps=self.m.save) as save:
            self.tariff(9)
            self.p.housekeeping(15)
            self.assertEqual(self.energy_messages(), [])
            self.p.housekeeping(16)
            self.assertEqual(save.call_count, 1)
        self.assertEqual(len(self.energy_messages()), 4)
        saved = json.loads(self.m.path.read_text())
        self.assertEqual(saved['maxima'], {'3':100000, '4':0, '12':60000, '13':40000})

    def test_failed_commit_never_publishes_energy(self):
        self.primary(1)
        self.tariff(9)
        with patch.object(self.m, 'save', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.p.housekeeping(16)
        self.assertTrue(self.m.dirty)
        self.assertEqual(self.energy_messages(), [])

    def test_crash_before_flush_cannot_expose_uncommitted_energy(self):
        self.primary(1)
        self.p.housekeeping(16)
        baseline = Meter(self.tmp.name)
        self.primary(61, 100005)
        # Abrupt stop: don't call commit on the old object.
        restarted = Meter(self.tmp.name)
        self.assertEqual(restarted.state, baseline.state)
        self.assertEqual(len(self.energy_messages()), 2)
        values, rejected = restarted.accept(7, {1:200, 2:0, 3:99999, 4:0}, 0)
        self.assertNotIn('energy_import', values)
        self.assertIn('energy_import', rejected)

    def test_legacy_identity_migrates_without_renaming_existing_entities(self):
        legacy = {'instance':'a'*32, 'sensor':7, 'maxima':{'3':100000,'4':0,'12':60000,'13':40000}}
        self.m.path.write_text(json.dumps(legacy))
        migrated = Meter(self.tmp.name)
        configs = dict(migrated.discovery())
        self.assertEqual(migrated.state, legacy)
        for key in (*KEYS, 'last_seen'):
            topic = 'homeassistant/sensor/ewg7_' + 'a'*32 + '/' + key + '/config'
            self.assertEqual(configs[topic]['unique_id'], 'a'*32 + '_' + key)
            self.assertEqual(configs[topic]['state_topic'], migrated.base + '/' + key)
        self.assertEqual(sum(c.get('enabled_by_default', True) for c in configs.values()), 10)

    def test_missing_tariff_groups_expire_without_hiding_fresh_power(self):
        self.primary(1)
        self.tariff(9)
        self.p.housekeeping(16)
        for t in [61,121,181,201]:
            self.primary(t)
            self.p.housekeeping(t)
        self.assertTrue(self.p.available['power_import'])
        self.assertFalse(self.p.available['energy_vt'])
        self.assertEqual(self.d.status(self.m, 201), 'částečná')

    def test_usb_restart_invalidates_all_immediately_and_drops_old_batch(self):
        self.primary(1)
        self.tariff(9)
        self.p.housekeeping(16)
        self.primary(61)
        self.p.invalidate()
        self.assertFalse(any(self.p.available.values()))
        self.assertEqual(self.p.pending, {})
        self.assertEqual(self.m.samples, {})
        self.primary(65)
        self.p.housekeeping(65)
        self.assertTrue(self.p.available['power_import'])
        self.assertFalse(self.p.available['energy_import'])

    def test_mqtt_reconnect_does_not_replay_old_readings_as_fresh(self):
        self.primary(1)
        self.tariff(9)
        self.p.housekeeping(16)
        self.p.connected.clear()
        self.primary(61)
        before = len(self.c.sent)
        self.p.flush(76)
        self.assertEqual(len(self.c.sent), before)
        self.p.connected.set()
        self.p.connection_new.set()
        self.p.housekeeping(77)
        self.assertFalse(any(self.p.available.values()))
        self.assertFalse(self.m.fresh(77))
        self.assertEqual(self.p.pending, {})

    def test_ha_birth_reannounces_discovery_and_waits_for_fresh_packets(self):
        self.primary(1)
        self.p.housekeeping(16)
        self.p.ha_birth.set()
        self.p.discovery_needed.set()
        self.p.housekeeping(20)
        self.assertFalse(any(self.p.available.values()))
        self.assertTrue(any(t.endswith('/config') for t, *_ in self.c.sent))

    def test_constant_counters_keep_heartbeats_but_do_not_write_disk(self):
        self.primary(1)
        self.tariff(9)
        self.p.housekeeping(16)
        self.c.sent.clear()
        with patch.object(self.m, 'save', wraps=self.m.save) as save:
            for t in [61,121,181,241]:
                self.primary(t)
                self.tariff(t+8)
                self.p.housekeeping(t+15)
            self.assertEqual(save.call_count, 0)
        self.assertTrue(all(self.p.available[key] for key in KEYS))
        self.assertEqual(len(self.energy_messages()), 16)

    def test_one_write_per_minute_for_both_energy_groups(self):
        self.primary(1)
        self.tariff(9)
        self.p.housekeeping(16)
        with patch.object(self.m, 'save', wraps=self.m.save) as save:
            for i in range(1,11):
                t = 60*i + 1
                self.primary(t, 100000+i*4)
                self.tariff(t+8, 60000+i*4)
                self.p.housekeeping(t+15)
            self.assertEqual(save.call_count, 10)

    def test_diagnostics_heartbeat_is_bounded_and_measurements_have_no_attributes(self):
        self.primary(1)
        self.tariff(9)
        self.p.housekeeping(16)
        self.c.sent.clear()
        for t in range(17,76):
            self.p.housekeeping(t)
        self.assertFalse(any(t.endswith('/diagnostics') for t, *_ in self.c.sent))
        self.p.housekeeping(76)
        self.assertEqual(sum(t.endswith('/diagnostics') for t, *_ in self.c.sent), 1)
        configs = [c for _,c in self.m.discovery() if c.get('device_class') in ('energy','power')]
        self.assertTrue(all('json_attributes_topic' not in c and not c['force_update'] for c in configs))

    def test_discovery_queue_rejection_is_retried_without_tight_loop(self):
        class Failed:
            rc = 15
        self.p.discovery_needed.set()
        with patch.object(self.c, 'publish', return_value=Failed()):
            self.p.housekeeping(1)
        self.assertTrue(self.p.discovery_needed.is_set())
        self.c.sent.clear()
        self.p.housekeeping(2)
        self.assertFalse(any(t.endswith('/config') for t, *_ in self.c.sent))
        self.p.housekeeping(11)
        self.assertFalse(self.p.discovery_needed.is_set())
        self.assertEqual(sum(t.endswith('/config') for t, *_ in self.c.sent), 24)

    def test_options_accept_legacy_defaults_and_reject_invalid_types(self):
        self.assertEqual(option_int({}, 'status_log_minutes', 15, 0, 60), 15)
        for value in [True, -1, 61, '15']:
            with self.assertRaises(ValueError):
                option_int({'status_log_minutes':value}, 'status_log_minutes', 15, 0, 60)


class FramingCaptureTests(unittest.TestCase):
    def test_chunked_lines_and_oversize_tail_are_handled(self):
        f = LineBuffer(limit=8)
        self.assertEqual(f.feed(b'ab'), ([],0))
        self.assertEqual(f.feed(b'c\n'), ([b'abc'],0))
        self.assertEqual(f.feed(b'123456789'), ([],1))
        self.assertEqual(f.feed(b'fake\ngood\n'), ([b'good'],0))
        self.assertEqual(len(f.buffer), 0)
        self.assertEqual(len(list(packets('\"PB packet: 10075a0a0a080862100018642000\",'))), 1)
        with self.assertRaises(ValueError):
            list(packets('PB packet: 10075a0a0a080862100018642000ZZ'))

    def test_capture_excludes_identifiers_and_stops_at_deadline(self):
        with tempfile.TemporaryDirectory() as tmp:
            cap = Capture(1, 0, tmp)
            cap.packet({1:200, 22:b'T3', 23:0, 24:b'PRIVATE-ID', 25:b'PRIVATE-ID'}, 1, '2026-09-08T00:00:01Z')
            cap.tick(60)
            self.assertIsNone(cap.stream)
            text = (Path(tmp)/'ewg7_diagnostics.jsonl').read_text()
            self.assertNotIn('PRIVATE-ID', text)
            self.assertEqual(json.loads(text.splitlines()[1])['fields'], {'1':200,'22':'T3','23':0})
            self.assertEqual(cap.status, 'dokončeno')

    def test_disabled_capture_does_not_create_a_file_and_size_is_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            cap = Capture(0, 0, tmp)
            cap.packet({1:20}, 1, 'now')
            self.assertEqual(list(Path(tmp).iterdir()), [])
            cap = Capture(30, 0, tmp)
            cap.LIMIT = cap.size + 5
            cap.packet({1:20}, 1, 'now')
            self.assertIsNone(cap.stream)
            self.assertLessEqual((Path(tmp)/'ewg7_diagnostics.jsonl').stat().st_size, cap.LIMIT)
            self.assertEqual(cap.status, 'limit velikosti')
