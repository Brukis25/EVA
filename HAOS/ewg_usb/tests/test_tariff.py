import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from meter import Meter, EXPIRE
from diagnostics import Capture, Diagnostics
from publisher import Publisher
from bridge import shutdown
from test_meter import FakeClient


class TariffTests(unittest.TestCase):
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
        self.m.accept(7, {1:0, 2:0, 3:100, 4:0}, 1)
        self.m.commit()

    def receive(self, text, mono, sensor=7):
        values, rejected = self.m.accept(sensor, {22:text, 23:0}, mono)
        self.d.received(values, '2026-09-08T12:00:00+00:00')
        self.p.receive(values, mono)
        self.p.housekeeping(mono)
        return values, rejected

    def test_vt_nt_switch_is_immediate_and_does_not_write_disk(self):
        with patch.object(self.m, 'save', wraps=self.m.save) as save:
            for t,raw,value in [(5,b'T2','VT'),(65,b'T3','NT'),(125,b'T2','VT')]:
                values,rejected = self.receive(raw,t)
                self.assertEqual(values, {'tariff':value})
                self.assertEqual(rejected, [])
                self.assertTrue(self.p.available['tariff'])
                self.assertIn((self.m.base+'/tariff', value, 0, False), self.c.sent)
            save.assert_not_called()
        self.assertIsNone(self.p.batch_due)
        self.assertEqual(self.d.counts['measurements'], 0)
        self.assertIsNone(self.d.last_seen)

    def test_unknown_code_never_preserves_previous_known_tariff(self):
        self.receive(b'T2',5)
        for i,raw in enumerate([b'T1',b'T4',b'',b'T2 extra',b'\xff',2]):
            values,_ = self.receive(raw,10+i)
            self.assertEqual(values, {'tariff':'neznámý'})
            self.assertTrue(self.p.available['tariff'])

    def test_foreign_tariff_cannot_change_or_refresh_bound_device(self):
        self.receive(b'T2',5)
        values,rejected = self.receive(b'T3',100,sensor=8)
        self.assertEqual(values,{})
        self.assertEqual(rejected,['other_sensor'])
        self.assertEqual(self.m.samples['tariff'],5)
        self.p.housekeeping(185)
        self.assertFalse(self.p.available['tariff'])

    def test_unbound_meter_ignores_tariff_until_primary_identifies_sensor(self):
        with tempfile.TemporaryDirectory() as directory:
            m=Meter(directory)
            self.assertEqual(m.accept(7,{22:b'T2',23:0},1), ({},[]))
            self.assertIsNone(m.state['sensor'])
            self.assertNotIn('tariff',m.samples)

    def test_tariff_expiry_is_independent_of_fresh_power(self):
        self.receive(b'T2',5)
        values,_=self.m.accept(7,{1:0,2:0,3:100,4:0},180)
        self.p.receive(values,180)
        self.p.housekeeping(185)
        self.assertTrue(self.p.available['power_import'])
        self.assertFalse(self.p.available['tariff'])

    def test_tariff_only_does_not_keep_measurements_fresh(self):
        self.receive(b'T2',180)
        self.assertFalse(self.m.fresh(181,'power_import'))
        self.assertFalse(self.m.fresh(181))
        self.assertTrue(self.m.fresh(181,'tariff'))

    def test_same_tariff_heartbeats_without_repeated_log_lines(self):
        with self.assertLogs('ewg7',level='INFO') as logs:
            for t in [5,65,125,185,245]:
                self.receive(b'T2',t)
        self.assertEqual(sum('Aktuální tarif' in line for line in logs.output),1)
        self.assertTrue(self.p.available['tariff'])
        self.assertEqual(sum(t==self.m.base+'/tariff' for t,*_ in self.c.sent),5)

    def test_usb_and_mqtt_restart_clear_tariff_until_next_packet(self):
        self.receive(b'T2',5)
        self.p.invalidate()
        self.assertFalse(self.p.available['tariff'])
        self.receive(b'T3',10)
        self.p.connection_new.set()
        self.p.housekeeping(11)
        self.assertFalse(self.p.available['tariff'])
        restarted=Meter(self.tmp.name)
        self.assertFalse(restarted.fresh(12,'tariff'))
        self.assertNotIn('tariff', restarted.state)

    def test_discovery_has_no_numeric_or_energy_attributes_on_tariff(self):
        cfg = dict(self.m.discovery())[self.m._config_topic('tariff')]
        self.assertEqual(cfg['device_class'],'enum')
        self.assertEqual(cfg['options'],['VT','NT','neznámý'])
        self.assertEqual(cfg['expire_after'],180)
        self.assertNotIn('unit_of_measurement',cfg)
        self.assertNotIn('state_class',cfg)
        self.assertNotIn('entity_category',cfg)

    def test_bridge_online_is_retried_if_mqtt_queue_rejects_it(self):
        class Failed: rc=15
        self.p.connection_new.set()
        with patch.object(self.c,'publish',return_value=Failed()):
            self.p.housekeeping(2)
        self.assertFalse(self.p.bridge_announced)
        self.c.sent.clear()
        self.p.housekeeping(4)
        self.assertTrue(self.p.bridge_announced)
        self.assertIn((self.m.base+'/availability','online',1,True),self.c.sent)


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.m=MagicMock(base='ewg7/test')
        self.port=MagicMock()
        self.capture=MagicMock()
        self.c=MagicMock()
        self.p=MagicMock()
        self.p.connected.is_set.return_value=True
        self.c.publish.return_value.rc=0
        self.c.publish.return_value.is_published.return_value=True

    def test_all_resources_close_even_if_disk_commit_and_usb_close_fail(self):
        self.m.commit.side_effect=OSError('disk full')
        self.port.close.side_effect=OSError('device removed')
        with self.assertLogs('ewg7',level='WARNING'), self.assertRaises(OSError):
            shutdown(self.m,self.port,self.capture,self.c,self.p)
        self.capture.close.assert_called_once()
        self.c.disconnect.assert_called_once()
        self.c.loop_stop.assert_called_once()

    def test_unacknowledged_offline_does_not_cancel_last_will(self):
        self.c.publish.return_value.is_published.return_value=False
        shutdown(self.m,self.port,self.capture,self.c,self.p)
        self.c.disconnect.assert_not_called()
        self.c.loop_stop.assert_called_once()

    def test_failed_offline_publish_does_not_skip_loop_cleanup(self):
        self.c.publish.side_effect=OSError('disconnected')
        shutdown(self.m,self.port,self.capture,self.c,self.p)
        self.c.disconnect.assert_not_called()
        self.c.loop_stop.assert_called_once()

    def test_capture_header_failure_closes_open_file(self):
        stream=MagicMock()
        stream.write.side_effect=OSError('disk full')
        with patch('diagnostics.os.open',return_value=12), patch('diagnostics.os.fdopen',return_value=stream):
            with self.assertRaises(OSError):
                Capture(1,0)
        stream.close.assert_called_once()
