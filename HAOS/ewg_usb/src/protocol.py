"""Strict decoder for the observed EWG7 protobuf log envelope."""
import re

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



ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
PACKET = re.compile(r'PB packet:\s*([^\s",]+)')
GROUPS = {(1,2,3,4), (5,6,7), (8,9,10), (11,12,13,14),
          (15,16,17,18,19,20,21), (22,23), (24,), (25,)}


def packets(line):
    for match in PACKET.finditer(ANSI.sub("", line)):
        outer = decode(bytes.fromhex(match.group(1)))
        if not isinstance(outer.get(2), int):
            raise ValueError("missing sensor")
        inner = decode(decode(outer[11])[1])
        if tuple(sorted(inner)) not in GROUPS:
            raise ValueError("unknown or incomplete group")
        # Also validate the companions that Meter does not publish. A group
        # with e.g. a byte string in field 2 must not bind a new sensor.
        if any(type(v) is not int for k, v in inner.items() if k <= 21 or k == 23):
            raise ValueError("expected numeric measurement field")
        yield outer[2], inner


class LineBuffer:
    """Bounded framing; discard an entire oversized line, including its tail."""
    def __init__(self, limit=8192):
        self.limit = limit
        self.buffer = bytearray()
        self.discarding = False

    def feed(self, data):
        lines, invalid = [], 0
        parts = data.split(b"\n")
        for index, part in enumerate(parts):
            complete = index < len(parts) - 1
            if not self.discarding:
                if len(self.buffer) + len(part) > self.limit:
                    self.buffer.clear()
                    self.discarding = True
                    invalid += 1
                else:
                    self.buffer.extend(part)
            if complete:
                if not self.discarding:
                    lines.append(bytes(self.buffer))
                self.buffer.clear()
                self.discarding = False
        return lines, invalid
