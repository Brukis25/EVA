#!/usr/bin/env python3
"""EWG7 diagnostic reader for Python 3 (standard library only).

Capture (Linux): python3 ewg_probe.py --port /dev/ttyACM0 --seconds 600
Replay (Linux or Windows): python ewg_probe.py --replay LOGFILE

No serial payload writes, network connections, flashing or debugger calls.
Capture temporarily changes Linux terminal settings and restores them on exit.
Opening/closing a serial device may still cause OS/driver control-line changes.
Only known numeric measurement fields are exported, without units or names:
their semantics remain unverified. IDs are replaced by session-local aliases.
Raw logs, hexadecimal payloads, credentials and string fields are NOT saved.
The output uses exclusive creation and never overwrites an existing file.
"""
import argparse
import collections
import datetime as dt
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import time

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
PACKET = re.compile(r'PB packet:\s*([^\s",]*)')
STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z")
ALLOWED_FIELDS = set(range(1, 22)) | {23}
EVENTS = {
    "Not connected. Skip provisioning.": "provisioning_skipped",
    "Enabling webserver and WiFi AP.": "webui_ap_enabled",
    "Disabling WiFi AP and webserver": "webui_ap_disabled",
    "ESP-ROM:": "rom_boot",
    "Onstart service init: done.": "application_started",
}


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def varint(data, pos):
    value = 0
    for shift in range(0, 70, 7):
        if pos >= len(data):
            raise ValueError("truncated varint")
        byte = data[pos]
        pos += 1
        if shift == 63 and byte > 1:
            raise ValueError("varint overflow")
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
    raise ValueError("varint overflow")


def decode(data):
    if not isinstance(data, bytes):
        raise ValueError("expected bytes")
    pos, fields = 0, {}
    while pos < len(data):
        tag, pos = varint(data, pos)
        number, wire = tag >> 3, tag & 7
        if not 0 < number < (1 << 29) or number in fields:
            raise ValueError("invalid or repeated field")
        if wire == 0:
            value, pos = varint(data, pos)
        elif wire in (1, 2, 5):
            if wire == 2:
                length, pos = varint(data, pos)
            else:
                length = 8 if wire == 1 else 4
            end = pos + length
            if end > len(data):
                raise ValueError("truncated field")
            value, pos = data[pos:end], end
        else:
            raise ValueError("unsupported wire type")
        fields[number] = value
    return fields


class Processor:
    def __init__(self, stream):
        self.stream = stream
        self.counts = collections.Counter()
        self.aliases = {}

    def emit(self, **record):
        self.stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.stream.flush()

    def line(self, line, timestamp=None, clock="pc_receive_utc"):
        line = ANSI.sub("", line)
        # Device timestamps can start at zero. Never copy arbitrary strings
        # or objects from the input log into the anonymized output.
        if type(timestamp) is int or (isinstance(timestamp, str) and STAMP.fullmatch(timestamp)):
            stamp = timestamp
        else:
            stamp = now()
            clock = "pc_receive_utc" if clock == "pc_receive_utc" else "pc_replay_utc"
        for text, event in EVENTS.items():
            if text in line:
                self.counts[event] += 1
                self.emit(type="event", time=stamp, clock=clock, event=event)
        decoded = []
        try:
            for match in PACKET.finditer(line):
                outer = decode(bytes.fromhex(match.group(1)))
                inner = decode(decode(outer[11])[1])
                sensor = outer[2]
                if not isinstance(sensor, int) or not inner:
                    raise ValueError("invalid sensor or empty packet")
                if any(type(v) is not int for k, v in inner.items() if k in ALLOWED_FIELDS):
                    raise ValueError("invalid measurement type")
                decoded.append((sensor, inner))
        except (ValueError, KeyError, TypeError):
            self.counts["invalid_packets"] += 1
            self.emit(type="event", time=stamp, clock=clock,
                      event="invalid_or_incomplete_packet")
            return
        for sensor, inner in decoded:
            alias = self.aliases.setdefault(sensor, "sensor_" + str(len(self.aliases) + 1))
            numbers = {str(k): v for k, v in inner.items() if k in ALLOWED_FIELDS}
            self.counts["valid_packets"] += 1
            self.emit(type="packet", time=stamp, clock=clock, sensor=alias,
                      fields_present=sorted(inner), numeric_fields=numbers)


def validate_port(port):
    if not sys.platform.startswith("linux"):
        raise RuntimeError("Cteni USB vyzaduje Linux. Pro ulozeny log pouzijte --replay.")
    device = Path(port).resolve(strict=True)
    tty_dir = Path("/sys/class/tty") / device.name / "device"
    if not tty_dir.exists():
        raise RuntimeError("Port nema rozpoznatelne USB zarizeni.")
    parents = tty_dir.resolve()
    identity = None
    for path in (parents, *parents.parents):
        if (path / "idVendor").exists() and (path / "idProduct").exists():
            identity = ((path / "idVendor").read_text().strip().lower(),
                        (path / "idProduct").read_text().strip().lower())
            break
    if identity != ("303a", "1001"):
        raise RuntimeError("Port neni ocekavany Espressif USB Serial/JTAG 303a:1001. Nepokracuji.")
    try:
        busy = subprocess.run(["fuser", str(device)], capture_output=True, timeout=5)
    except FileNotFoundError:
        raise RuntimeError("Chybi fuser. Doinstalujte balicek psmisc a opakujte kontrolu.") from None
    if busy.returncode == 0:
        raise RuntimeError("Port pouziva jiny proces. Nic jsem neukoncil; nejdrive overte fuser -v.")
    if busy.returncode != 1 or busy.stderr.strip():
        raise RuntimeError("Obsazenost portu se nepodarilo spolehlive overit.")
    return device


class InputLines:
    """Skip oversized lines through their newline, including subsequent chunks."""
    LIMIT = 65536

    def __init__(self, processor):
        self.processor = processor
        self.buffer = bytearray()
        self.dropping = False

    def feed(self, data):
        parts = data.split(b"\n")
        for index, part in enumerate(parts):
            if not self.dropping:
                if len(self.buffer) + len(part) > self.LIMIT:
                    self.processor.counts["oversized_lines"] += 1
                    self.buffer.clear()
                    self.dropping = True
                else:
                    self.buffer.extend(part)
            if index < len(parts) - 1:
                if not self.dropping:
                    self.processor.line(self.buffer.decode("utf-8", errors="replace"))
                self.dropping = False
                self.buffer.clear()


def capture(port, seconds, processor):
    import fcntl
    import termios

    fd = os.open(port, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
    original = None
    exclusive = False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.ioctl(fd, termios.TIOCEXCL)
        exclusive = True
        original = termios.tcgetattr(fd)
        attrs = list(original)
        attrs[6] = list(original[6])
        attrs[0] = 0  # Disable input translation and software flow control.
        attrs[1] = 0
        attrs[2] = ((attrs[2] & ~(termios.CSIZE | termios.PARENB | termios.CSTOPB |
                                termios.HUPCL | getattr(termios, "CRTSCTS", 0))) |
                    termios.CS8 | termios.CREAD | termios.CLOCAL)
        attrs[3] = 0  # Disable echo and canonical mode; no console commands.
        attrs[4] = attrs[5] = termios.B115200
        attrs[6][termios.VMIN] = 1
        attrs[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        start = time.monotonic()
        next_status = start + 60
        lines = InputLines(processor)
        print("Cteni zahajeno. Mistni cas:", dt.datetime.now().astimezone().isoformat(timespec="seconds"))
        while time.monotonic() - start < seconds:
            if select.select([fd], [], [], min(1, max(0, seconds - (time.monotonic() - start))))[0]:
                try:
                    data = os.read(fd, 4096)
                except BlockingIOError:
                    continue
                if not data:
                    raise RuntimeError("USB bylo odpojeno nebo port ukoncil cteni.")
                processor.counts["received_bytes"] += len(data)
                lines.feed(data)
            if time.monotonic() >= next_status:
                print("Uplynulo", int(time.monotonic() - start), "s; platne pakety:",
                      processor.counts["valid_packets"], flush=True)
                next_status += 60
        # An unterminated final line is deliberately not treated as a complete packet.
        if lines.buffer:
            processor.counts["trailing_partial_lines"] += 1
    finally:
        if original is not None:
            try:
                termios.tcsetattr(fd, termios.TCSANOW, original)
            except (OSError, termios.error):
                print("Nastaveni terminalu nelze obnovit (napr. po odpojeni USB).", file=sys.stderr)
        if exclusive:
            try:
                fcntl.ioctl(fd, termios.TIOCNXCL)
            except OSError:
                pass
        os.close(fd)


def replay(path, processor):
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    if text.lstrip().startswith("{"):
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            raise RuntimeError("Neplatny JSON. Pouzijte puvodni export logger nebo USB log.") from None
        if not isinstance(obj.get("logger"), list):
            raise RuntimeError("V exportu chybi seznam logger.")
        for row in obj["logger"]:
            if not isinstance(row, dict) or not isinstance(row.get("log"), str):
                processor.counts["invalid_rows"] += 1
                continue
            processor.line(row["log"], row.get("timestamp"), "device_log_unverified")
    else:
        for line in text.splitlines():
            clean = ANSI.sub("", line)
            stamp = STAMP.search(clean)
            processor.line(clean, stamp.group() if stamp else None, "device_log_unverified")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--port")
    mode.add_argument("--replay")
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--out")
    args = parser.parse_args()
    if not 1 <= args.seconds <= 3600:
        parser.error("--seconds musi byt v rozsahu 1 az 3600")
    processor = None
    try:
        port = validate_port(args.port) if args.port else None
        path = Path(args.out or ("ewg_probe_" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ") + ".jsonl"))
        with path.open("x", encoding="utf-8") as stream:
            processor = Processor(stream)
            processor.emit(type="start", time=now(), format_version=1,
                           mode="capture" if port else "replay", semantics="unverified_numeric_fields")
            reason = "completed"
            try:
                capture(port, args.seconds, processor) if port else replay(args.replay, processor)
            except KeyboardInterrupt:
                reason = "interrupted"
                print("Cteni zastaveno uzivatelem.")
            except Exception:
                reason = "error"
                raise
            finally:
                processor.emit(type="summary", time=now(), reason=reason, counts=dict(processor.counts))
                print("Vystup:", path.resolve())
                print("Souhrn:", json.dumps(dict(processor.counts), ensure_ascii=False))
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print("Chyba:", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
