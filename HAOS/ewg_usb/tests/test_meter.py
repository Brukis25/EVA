import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from meter import Meter, EXPIRE
from protocol import decode, packets
from publisher import Publisher
from diagnostics import Diagnostics


class FakeResult:
    rc = 0


class FakeClient:
    def __init__(self):
        self.sent = []
    def publish(self, topic, payload, qos=0, retain=False):
        self.sent.append((topic, payload, qos, retain))
        return FakeResult()
    def subscribe(self, *args, **kwargs):
        return (0, 1)


class MeterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.m = Meter(self.tmp.name)

    def primary(self, energy=3454321):
        return {1:98, 2:0, 3:energy, 4:6407}

    def test_units_and_tariffs(self):
        values, rejected = self.m.accept(7, self.primary(), 0)
        self.assertEqual(values, {"power_import":"98", "energy_import":"3454.321", "energy_export":"6.407"})
        values, _ = self.m.accept(7, {11:0, 12:1567468, 13:1886852, 14:0}, 10)
        self.assertEqual(values, {"energy_vt":"1567.468", "energy_nt":"1886.852"})

    def test_partial_groups_do_not_publish_zeros(self):
        self.assertEqual(self.m.accept(7, {12:10,13:20}, 0), ({}, []))
        self.m.accept(7, self.primary(), 1)
        self.assertEqual(self.m.accept(7, {12:10,13:20}, 2)[0], {"energy_vt":"0.010","energy_nt":"0.020"})

    def test_counter_guard_and_identity_survive_restart(self):
        self.m.accept(7, self.primary(), 1)
        self.m.commit()
        other = Meter(self.tmp.name)
        self.assertEqual(other.state["instance"], self.m.state["instance"])
        self.assertFalse(other.fresh(1))
        values, rejected = other.accept(7, self.primary(0), 2)
        self.assertNotIn("energy_import", values)
        self.assertIn("energy_import", rejected)
        self.assertEqual(other.accept(8, self.primary(), 3)[0], {})

    def test_corrupt_persistence_is_not_silently_reset(self):
        self.m.path.write_text('{broken')
        with self.assertRaises(ValueError):
            Meter(self.tmp.name)

    def test_invalid_range_and_expiry(self):
        self.assertEqual(self.m.accept(7, self.primary(-1), 0)[0], {})
        self.m.accept(7, self.primary(), 10)
        self.assertTrue(self.m.fresh(10+EXPIRE-1))
        self.assertFalse(self.m.fresh(10+EXPIRE))
        self.m.accept(7, {15:1}, 10+EXPIRE)
        self.assertFalse(self.m.fresh(10+EXPIRE))

    def test_discovery_and_no_retained_measurements(self):
        client = FakeClient()
        pub = Publisher(client, self.m, Diagnostics())
        pub.connected.set()
        pub.connection_new.set()
        pub.discovery_needed.set()
        pub.housekeeping(0)
        discovery = [json.loads(p) for t,p,q,r in client.sent if t.endswith('/config')]
        self.assertEqual(len(discovery), 24)
        energy = [d for d in discovery if d.get('device_class')=='energy']
        self.assertEqual(len(energy), 4)
        self.assertTrue(all(d['state_class']=='total_increasing' and d['expire_after']==180 for d in energy))
        values,_=self.m.accept(7,self.primary(),10)
        pub.receive(values, 10)
        pub.housekeeping(25)
        self.assertTrue(all(not r and q==0 for t,p,q,r in client.sent
                            if t in (self.m.base + '/power_import', self.m.base + '/energy_import')))
        pub.housekeeping(191)
        self.assertFalse(any(pub.available.values()))
        pub.connected.clear()
        count=len(client.sent)
        pub.receive(values, 10)
        self.assertEqual(len(client.sent), count)

    def test_strict_wire_parser(self):
        self.assertEqual(decode(bytes.fromhex('0862')), {1:98})
        for broken in ['08', '0a03ff', '08010802', '00', '0f', '08ffffffffffffffffff02']:
            with self.assertRaises(ValueError):
                decode(bytes.fromhex(broken))
        # Sensor=7; field 11 contains field 1 containing a complete primary group.
        line='PB packet: 10075a0a0a080862100018642000'
        self.assertEqual(list(packets(line)), [(7,{1:98,2:0,3:100,4:0})])
        with self.assertRaises(ValueError):
            list(packets('PB packet: 10075a040a020862'))


if __name__ == '__main__':
    unittest.main()
