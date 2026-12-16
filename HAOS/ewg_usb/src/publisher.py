"""Durable, coalesced energy updates; no retained measurement states."""
import json
import logging
import threading

from meter import LIVE_KEYS, EXPIRE

LOG = logging.getLogger("ewg7")
BATCH_SECONDS = 15
RETRY_SECONDS = 2


class Publisher:
    def __init__(self, client, meter, diagnostics):
        self.client, self.meter, self.diag = client, meter, diagnostics
        self.connected = threading.Event()
        self.discovery_needed = threading.Event()
        self.connection_new = threading.Event()
        self.ha_birth = threading.Event()
        self.connections = 0
        self.pending = {}
        self.retries = {}
        self.batch_due = None
        self.delivered = {}
        self.available = {}
        self.last_diag = None
        self.last_status = None
        self.last_seen_sent = None
        self.last_discovery = None
        self.bridge_announced = False
        self.last_tariff = None
        client.on_connect = self.on_connect
        client.on_disconnect = self.on_disconnect
        client.on_message = self.on_message

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            LOG.warning("MQTT spojení odmítnuto; ověřte službu Mosquitto.")
            return
        self.connections += 1
        client.subscribe("homeassistant/status", qos=1)
        self.connection_new.set()
        self.discovery_needed.set()
        self.connected.set()
        LOG.info("MQTT připojeno.")

    def on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties):
        self.connected.clear()
        LOG.warning("MQTT odpojeno; spojení se automaticky obnovuje.")

    def on_message(self, client, userdata, message):
        if message.topic == "homeassistant/status" and message.payload == b"online":
            self.ha_birth.set()
            self.discovery_needed.set()

    def invalidate(self):
        self.meter.invalidate()
        self.delivered.clear()
        self.pending.clear()
        self.retries.clear()
        self.batch_due = None
        self.last_tariff = None
        self.sync_availability(0)

    def receive(self, values, mono):
        for key, value in values.items():
            # A newer sample supersedes even a failed, already durable value.
            self.retries.pop(key, None)
            if key in ("power_import", "tariff"):
                if key == "tariff" and value != self.last_tariff:
                    LOG.info("Aktuální tarif: %s.", value)
                    self.last_tariff = value
                self._publish_value(key, value, mono, mono)
            else:
                self.pending[key] = (value, mono)
                if self.batch_due is None:
                    self.batch_due = mono + BATCH_SECONDS

    def flush(self, mono, force=False):
        if self.batch_due is None or (not force and mono < self.batch_due):
            return
        # Never weaken the restart guard: a failed disk commit publishes no energy.
        self.meter.commit()
        for key, (value, sampled) in self.pending.items():
            if 0 <= mono - sampled < EXPIRE:
                self._publish_value(key, value, sampled, mono)
        self.pending.clear()
        self.batch_due = None

    def _publish_value(self, key, value, sampled, mono):
        if not self.connected.is_set():
            return
        result = self.client.publish(self.meter.base + "/" + key, value, qos=0, retain=False)
        if result.rc == 0:
            self.delivered[key] = sampled
            self.retries.pop(key, None)
        else:
            # Do not advertise a stale tariff or power value as current. Keep
            # at most one sample per key, with the original expiry deadline.
            self.delivered.pop(key, None)
            self.retries[key] = (value, sampled, mono + RETRY_SECONDS)

    def _retry_values(self, mono):
        for key, (value, sampled, due) in list(self.retries.items()):
            if not 0 <= mono - sampled < EXPIRE:
                del self.retries[key]
            elif mono >= due:
                self._publish_value(key, value, sampled, mono)

    def sync_availability(self, mono):
        if not self.connected.is_set():
            return False
        complete = True
        for key in LIVE_KEYS:
            sample = self.delivered.get(key)
            online = sample is not None and 0 <= mono - sample < EXPIRE
            if self.available.get(key) != online:
                info = self.client.publish(self.meter.base + "/available/" + key,
                                           "online" if online else "offline", qos=1, retain=True)
                if info.rc == 0:
                    self.available[key] = online
                else:
                    complete = False
        return complete

    def before_input(self, mono):
        # A connection or HA birth can arrive during the blocking USB read.
        # Reset the previous session before accepting this block of readings.
        if self.connection_new.is_set() or self.ha_birth.is_set():
            self.housekeeping(mono)

    def housekeeping(self, mono):
        if self.connection_new.is_set() and self.connected.is_set():
            self.connection_new.clear()
            self.available.clear()
            self.last_diag = None
            self.last_seen_sent = None
            self.last_discovery = None
            self.bridge_announced = False
            self.invalidate()
        if self.ha_birth.is_set():
            self.ha_birth.clear()
            self.last_diag = None
            self.last_seen_sent = None
            self.invalidate()
        self.flush(mono)
        if not self.connected.is_set():
            return
        self._retry_values(mono)
        # On reconnect the broker can still have retained "online" flags from
        # the previous session. Update all six before announcing the bridge.
        availability_ready = self.sync_availability(mono)
        if availability_ready and not self.bridge_announced:
            info = self.client.publish(self.meter.base + "/availability", "online", qos=1, retain=True)
            self.bridge_announced = info.rc == 0
        if self.discovery_needed.is_set() and (self.last_discovery is None or mono - self.last_discovery >= 10):
            self.discovery_needed.clear()
            complete = True
            for topic, config in self.meter.discovery():
                info = self.client.publish(topic, json.dumps(config, ensure_ascii=False, separators=(",", ":")), qos=1, retain=True)
                complete = complete and info.rc == 0
            self.last_discovery = mono
            if complete:
                LOG.info("MQTT discovery odesláno; původní senzory a diagnostika.")
            else:
                self.discovery_needed.set()
        self.diag.counts["mqtt_reconnects"] = max(0, self.connections - 1)
        status = (self.diag.usb, self.diag.status(self.meter, mono), self.diag.capture_status)
        if self.last_diag is None or mono - self.last_diag >= 60 or status != self.last_status:
            if (self.last_status is None or status[1] != self.last_status[1]) and status[1] == "čerstvá":
                LOG.info("Všech pět měření je čerstvých.")
            payload = self.diag.payload(self.meter, mono)
            # One shared message, no changing JSON attributes on the five measurements.
            result = self.client.publish(self.meter.base + "/diagnostics",
                                         json.dumps(payload, ensure_ascii=False, separators=(",", ":")), qos=0, retain=False)
            if result.rc == 0:
                self.last_diag, self.last_status = mono, status
            if self.diag.last_seen and self.diag.last_seen != self.last_seen_sent:
                info = self.client.publish(self.meter.base + "/last_seen", self.diag.last_seen, qos=0, retain=False)
                if info.rc == 0:
                    self.last_seen_sent = self.diag.last_seen
