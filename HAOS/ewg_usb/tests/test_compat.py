"""Guards for seamless upgrades: entities, topics and stored state must not change."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ADDON = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADDON / "src"))
from meter import Meter, VERSION

INSTANCE = "0123456789abcdef0123456789abcdef"
BASE = "ewg7/" + INSTANCE

# Written out by hand on purpose. Changing any value here breaks the link
# between Home Assistant entities, their history and the add-on.
MEASUREMENTS = {
    "power_import": "Okamžitý odběr",
    "energy_import": "Celkový odběr",
    "energy_export": "Celková dodávka",
    "energy_vt": "Odběr VT",
    "energy_nt": "Odběr NT",
    "tariff": "Aktuální tarif",
    "last_seen": "Poslední měření",
}
DIAGNOSTICS = {
    "usb_status": "USB spojení",
    "data_status": "Stav měření",
    "app_version": "Verze doplňku",
    "packets": "Platné pakety od spuštění",
    "measurements": "Měřicí zprávy od spuštění",
    "invalid": "Chybné rámce od spuštění",
    "counter_drops": "Odmítnuté poklesy čítačů",
    "usb_reconnects": "Opětovná připojení USB",
    "mqtt_reconnects": "Opětovná připojení MQTT",
    "ewg_restarts": "Zachycené starty EWG7",
    "capture_status": "Diagnostický záznam",
    "seen_power_import": "Poslední příjem: Okamžitý odběr",
    "seen_energy_import": "Poslední příjem: Celkový odběr",
    "seen_energy_export": "Poslední příjem: Celková dodávka",
    "seen_energy_vt": "Poslední příjem: Odběr VT",
    "seen_energy_nt": "Poslední příjem: Odběr NT",
    "seen_tariff": "Poslední příjem: tarif",
}


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # State file exactly as written by 0.2.0 - 0.3.1.
        self.state = {"instance": INSTANCE, "sensor": 123456789,
                      "maxima": {"3": 3454268, "4": 6407, "12": 1567416, "13": 1886852}}
        Path(self.tmp.name, "meter_state.json").write_text(
            json.dumps(self.state, separators=(",", ":")), encoding="utf-8")

    def test_stored_state_is_kept(self):
        meter = Meter(self.tmp.name)
        self.assertEqual(meter.state, self.state)
        self.assertEqual(meter.base, BASE)

    def test_all_24_entities_keep_ids_topics_and_names(self):
        configs = dict(Meter(self.tmp.name).discovery())
        expected = {}
        for key, name in MEASUREMENTS.items():
            expected[key] = (name, BASE + "/" + key)
        for key, name in DIAGNOSTICS.items():
            expected[key] = (name, BASE + "/diagnostics")
        self.assertEqual(len(expected), 24)
        topics = {"homeassistant/sensor/ewg7_" + INSTANCE + "/" + key + "/config": key
                  for key in expected}
        self.assertEqual(set(configs), set(topics))
        for topic, key in topics.items():
            config = configs[topic]
            with self.subTest(key=key):
                self.assertEqual(config["unique_id"], INSTANCE + "_" + key)
                self.assertEqual((config["name"], config["state_topic"]), expected[key])
                self.assertEqual(config["device"]["identifiers"], ["ewg7_" + INSTANCE])
                self.assertEqual(config["device"]["name"], "Elektroměr EWG7")

    def test_version_is_the_same_everywhere(self):
        self.assertIn(f'version: "{VERSION}"', (ADDON / "config.yaml").read_text(encoding="utf-8"))
        self.assertIn('slug: ewg_usb\n', (ADDON / "config.yaml").read_text(encoding="utf-8"))
        self.assertIn(f'io.hass.version="{VERSION}"', (ADDON / "Dockerfile").read_text(encoding="utf-8"))
        self.assertTrue((ADDON / "CHANGELOG.md").read_text(encoding="utf-8").startswith(f"# {VERSION}\n"))


if __name__ == "__main__":
    unittest.main()
