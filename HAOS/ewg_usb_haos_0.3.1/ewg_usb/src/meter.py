"""Verified meter mapping; durable guards precede publication of energy."""
import json
import os
from pathlib import Path
import uuid

VERSION = "0.3.1"
EXPIRE = 180
METRICS = {
    1: ("power_import", "Okamžitý odběr", "power", "W", "measurement"),
    3: ("energy_import", "Celkový odběr", "energy", "kWh", "total_increasing"),
    4: ("energy_export", "Celková dodávka", "energy", "kWh", "total_increasing"),
    12: ("energy_vt", "Odběr VT", "energy", "kWh", "total_increasing"),
    13: ("energy_nt", "Odběr NT", "energy", "kWh", "total_increasing"),
}
KEYS = tuple(metric[0] for metric in METRICS.values())
LIVE_KEYS = KEYS + ("tariff",)
TARIFFS = {b"T2": "VT", b"T3": "NT"}


def valid_sensor(sensor):
    return type(sensor) is int and 0 <= sensor < 2**64


def load_state(path):
    state = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(state, dict) or
            not isinstance(state.get("instance"), str) or
            len(state["instance"]) != 32 or
            any(c not in "0123456789abcdef" for c in state["instance"]) or
            not isinstance(state.get("maxima"), dict) or
            "sensor" not in state):
        raise ValueError("invalid persisted identity")
    # A new installation may have no sensor. Never rebind old counters to it.
    if state["sensor"] is None:
        if state["maxima"]:
            raise ValueError("counters without sensor")
    elif not valid_sensor(state["sensor"]):
        raise ValueError("invalid persisted sensor")
    for k, v in state["maxima"].items():
        if k not in {"3", "4", "12", "13"} or type(v) is not int or not 0 <= v <= 10**12:
            raise ValueError("invalid persisted counter")
    return state


class Meter:
    def __init__(self, directory):
        self.path = Path(directory) / "meter_state.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.state = load_state(self.path)
        except FileNotFoundError:
            self.state = {"instance": uuid.uuid4().hex, "sensor": None, "maxima": {}}
            self.save()
        self.base = "ewg7/" + self.state["instance"]
        self.last_measurement = None
        self.samples = {}
        self.dirty = False

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as stream:
            json.dump(self.state, stream, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, self.path)
        if os.name == "nt":
            # Windows offline replay has no directory file descriptor. HAOS
            # always syncs the directory before allowing energy publication.
            return
        fd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def commit(self):
        """Must succeed before publishing any energy returned by accept()."""
        if self.dirty:
            self.save()
            self.dirty = False

    def accept(self, sensor, fields, monotonic):
        """Stage readings in RAM; returned energy is not yet safe to publish."""
        if not valid_sensor(sensor):
            return {}, []
        if 22 in fields:
            # A tariff cannot bind a new device or keep power/energy fresh.
            if self.state["sensor"] is None:
                return {}, []
            if sensor != self.state["sensor"]:
                return {}, ["other_sensor"]
            raw = fields[22]
            tariff = TARIFFS.get(raw, "neznámý") if isinstance(raw, bytes) else "neznámý"
            self.samples["tariff"] = monotonic
            return {"tariff": tariff}, []
        relevant = {k: v for k, v in fields.items() if k in METRICS}
        if not relevant:
            return {}, []
        if any(type(v) is not int or v < 0 or v > (1_000_000 if k == 1 else 10**12)
               for k, v in relevant.items()):
            return {}, ["invalid_range"]
        if self.state["sensor"] is None:
            if not {1, 2, 3, 4}.issubset(fields):
                return {}, []
            self.state["sensor"] = sensor
            # Bind identity durably even if power precedes the energy batch.
            self.dirty = True
            self.commit()
        if sensor != self.state["sensor"]:
            return {}, ["other_sensor"]
        values, rejected = {}, []
        for field, raw in relevant.items():
            key = METRICS[field][0]
            if field != 1:
                old = self.state["maxima"].get(str(field))
                if old is not None and raw < old:
                    rejected.append(key)
                    continue
                if old != raw:
                    self.state["maxima"][str(field)] = raw
                    self.dirty = True
                values[key] = f"{raw // 1000}.{raw % 1000:03d}"
            else:
                values[key] = str(raw)
            self.samples[key] = monotonic
        if values:
            self.last_measurement = monotonic
        return values, rejected

    def invalidate(self):
        self.samples.clear()
        self.last_measurement = None

    def fresh(self, monotonic, key=None):
        sample = self.last_measurement if key is None else self.samples.get(key)
        return sample is not None and 0 <= monotonic - sample < EXPIRE

    def discovery(self):
        device = {"identifiers": ["ewg7_" + self.state["instance"]],
                  "name": "Elektroměr EWG7", "manufacturer": "HARDWARIO / Sagemcom",
                  "model": "EOS7-HAN + EWG7 / XT211", "sw_version": "Doplněk " + VERSION}
        for field, (key, name, device_class, unit, state_class) in METRICS.items():
            yield self._config_topic(key), {
                # Preserve names, unique IDs, topics and units from 0.1.x.
                "name": name, "unique_id": self.state["instance"] + "_" + key,
                "state_topic": self.base + "/" + key,
                "availability": [{"topic": self.base + "/availability"},
                                 {"topic": self.base + "/available/" + key}],
                "availability_mode": "all",
                "device_class": device_class, "unit_of_measurement": unit,
                "state_class": state_class, "expire_after": EXPIRE,
                "force_update": False,
                "suggested_display_precision": 0 if field == 1 else 3,
                "device": device,
            }
        yield self._config_topic("tariff"), {
            "name": "Aktuální tarif", "unique_id": self.state["instance"] + "_tariff",
            "state_topic": self.base + "/tariff", "device_class": "enum",
            "options": ["VT", "NT", "neznámý"], "icon": "mdi:calendar-clock",
            "availability": [{"topic": self.base + "/availability"},
                             {"topic": self.base + "/available/tariff"}],
            "availability_mode": "all", "expire_after": EXPIRE,
            "force_update": False, "device": device,
        }
        yield self._config_topic("last_seen"), {
            "name": "Poslední měření", "unique_id": self.state["instance"] + "_last_seen",
            "state_topic": self.base + "/last_seen", "device_class": "timestamp",
            "entity_category": "diagnostic", "device": device,
        }
        specs = [
            ("usb_status", "USB spojení", True, {"device_class": "enum", "options": ["připojeno", "odpojeno"]}),
            ("data_status", "Stav měření", True, {"device_class": "enum", "options": ["čekám", "čerstvá", "částečná", "zastaralá"]}),
            ("app_version", "Verze doplňku", True, {"icon": "mdi:package-variant"}),
            ("packets", "Platné pakety od spuštění", False, {}),
            ("measurements", "Měřicí zprávy od spuštění", False, {}),
            ("invalid", "Chybné rámce od spuštění", False, {}),
            ("counter_drops", "Odmítnuté poklesy čítačů", False, {}),
            ("usb_reconnects", "Opětovná připojení USB", False, {}),
            ("mqtt_reconnects", "Opětovná připojení MQTT", False, {}),
            ("ewg_restarts", "Zachycené starty EWG7", False, {}),
            ("capture_status", "Diagnostický záznam", False, {}),
        ]
        for key, metric in [(v[0], v[1]) for v in METRICS.values()]:
            specs.append(("seen_" + key, "Poslední příjem: " + metric, False, {"device_class": "timestamp"}))
        specs.append(("seen_tariff", "Poslední příjem: tarif", False, {"device_class": "timestamp"}))
        for key, name, enabled, extra in specs:
            yield self._config_topic(key), {
                "name": name, "unique_id": self.state["instance"] + "_" + key,
                "state_topic": self.base + "/diagnostics",
                "value_template": "{{ value_json." + key + " | default(none) }}",
                "availability_topic": self.base + "/availability",
                "expire_after": EXPIRE,
                "entity_category": "diagnostic", "enabled_by_default": enabled,
                "device": device, **extra,
            }

    def _config_topic(self, key):
        return "homeassistant/sensor/ewg7_" + self.state["instance"] + "/" + key + "/config"
