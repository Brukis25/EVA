"""Small in-memory diagnostics; optional bounded, sanitized capture."""
import datetime as dt
import json
import os
from pathlib import Path
import re

from meter import KEYS, LIVE_KEYS, VERSION


def utc_now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class Diagnostics:
    def __init__(self):
        self.counts = dict(packets=0, measurements=0, invalid=0, counter_drops=0,
                           usb_reconnects=0, mqtt_reconnects=0, ewg_restarts=0)
        self.usb = False
        self.seen = {}
        self.last_seen = None
        self.capture_status = "vypnuto"

    def received(self, values, timestamp):
        if any(key in KEYS for key in values):
            self.counts["measurements"] += 1
            self.last_seen = timestamp
        self.seen.update({key: timestamp for key in values if key in LIVE_KEYS})

    def status(self, meter, mono):
        fresh = sum(meter.fresh(mono, key) for key in KEYS)
        return ("čerstvá" if fresh == len(KEYS) else "částečná" if fresh
                else "zastaralá" if self.last_seen else "čekám")

    def payload(self, meter, mono):
        return {**self.counts, "usb_status": "připojeno" if self.usb else "odpojeno",
                "data_status": self.status(meter, mono), "app_version": VERSION,
                "capture_status": self.capture_status,
                **{"seen_" + key: self.seen.get(key) for key in LIVE_KEYS}}


class Capture:
    """One overwritten file, max 1 MiB / 30 minutes. No IDs or raw text."""
    LIMIT = 1024 * 1024

    def __init__(self, minutes, mono, directory="/share"):
        self.stream = None
        self.size = 0
        self.deadline = mono + minutes * 60
        self.last_flush = mono
        self.status = "vypnuto"
        if minutes:
            path = Path(directory) / "ewg7_diagnostics.jsonl"
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
            if os.name == "nt":
                # Offline tests on Windows. Do not follow an existing link.
                if path.is_symlink():
                    raise OSError("refusing linked capture file")
            else:
                flags |= os.O_NOFOLLOW
            fd = os.open(path, flags, 0o600)
            try:
                self.stream = os.fdopen(fd, "w", buffering=8192, encoding="utf-8", newline="\n")
            except Exception:
                os.close(fd)
                raise
            self.status = "probíhá"
            try:
                self._write({"type": "capture", "version": VERSION, "time_utc": utc_now(),
                             "duration_minutes": minutes, "units": "raw fields: power W, energy Wh"})
            except OSError:
                try:
                    self.close("chyba zápisu")
                except OSError:
                    pass
                raise

    def _write(self, record):
        line = json.dumps(record, separators=(",", ":"), ensure_ascii=True) + "\n"
        if self.size + len(line) > self.LIMIT:
            self.close("limit velikosti")
            return
        self.stream.write(line)
        self.size += len(line)

    def packet(self, fields, mono, timestamp):
        self.tick(mono)
        if self.stream is None:
            return
        safe = {str(k): v for k, v in fields.items()
                if 1 <= k <= 23 and k != 22 and type(v) is int}
        tariff = fields.get(22)
        if isinstance(tariff, bytes) and re.fullmatch(rb"T[1-9]", tariff):
            safe["22"] = tariff.decode("ascii")
        if safe:
            self._write({"type": "packet", "time_utc": timestamp, "fields": safe})

    def tick(self, mono):
        if self.stream is not None:
            if mono >= self.deadline:
                self.close("dokončeno")
            elif mono - self.last_flush >= 60:
                self.stream.flush()
                self.last_flush = mono

    def close(self, status="dokončeno"):
        if self.stream is not None:
            stream, self.stream = self.stream, None
            try:
                stream.close()
            except OSError:
                self.status = "chyba zápisu"
                raise
            self.status = status
