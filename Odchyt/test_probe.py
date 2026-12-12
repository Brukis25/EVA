import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ewg_probe as probe


PACKET = "PB packet: 10075a0a0a080862100018642000"


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.out = io.StringIO()
        self.processor = probe.Processor(self.out)

    def records(self):
        return [json.loads(row) for row in self.out.getvalue().splitlines()]

    def test_bad_suffix_and_empty_payload_are_not_valid(self):
        for bad in (PACKET + "ZZ", "PB packet: ", "PB packet: FF " + PACKET):
            self.processor.line(bad)
        self.assertEqual(self.processor.counts["invalid_packets"], 3)
        self.assertEqual(self.processor.counts["valid_packets"], 0)
        self.assertEqual(self.processor.aliases, {})

    def test_fragmentation_and_oversized_tail(self):
        lines = probe.InputLines(self.processor)
        lines.feed(b"X" * (lines.LIMIT + 1))
        lines.feed(PACKET.encode() + b"\n" + PACKET[:5].encode())
        lines.feed(PACKET[5:].encode() + b"\r\n")
        self.assertEqual(self.processor.counts["oversized_lines"], 1)
        self.assertEqual(self.processor.counts["valid_packets"], 1)
        self.assertEqual(self.records()[0]["sensor"], "sensor_1")

    def test_bad_rows_and_timestamp_do_not_disclose_log_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "logger.txt"
            rows = [None, {"log": []}, {"log": PACKET, "timestamp": 0},
                    {"log": PACKET, "timestamp": {"untrusted": "PRIVATE"}}]
            path.write_text(json.dumps({"logger": rows}), encoding="utf-8-sig")
            probe.replay(path, self.processor)
        self.assertEqual(self.processor.counts["invalid_rows"], 2)
        first, second = self.records()
        self.assertEqual(first["time"], 0)
        self.assertEqual(second["clock"], "pc_replay_utc")
        self.assertNotIn("PRIVATE", self.out.getvalue())
        self.assertNotIn(PACKET, self.out.getvalue())

    def test_malformed_export_is_not_an_empty_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.txt"
            for bad in ('{"logger": [', '{"logger": null}', '{"other": 1}'):
                path.write_text(bad)
                with self.assertRaises(RuntimeError):
                    probe.replay(path, self.processor)

    def test_live_capture_rejected_outside_linux(self):
        with patch.object(probe.sys, "platform", "win32"), patch.object(probe.os, "open") as op:
            with self.assertRaisesRegex(RuntimeError, "Linux"):
                probe.validate_port("COM1")
            op.assert_not_called()

    def test_offline_cli_keeps_existing_files_and_never_opens_usb(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(probe, "capture") as capture:
            path = Path(tmp) / "input.txt"
            out = Path(tmp) / "output.jsonl"
            path.write_text("2026-09-06T12:34:56Z " + PACKET + "\n")
            with patch.object(probe.sys, "argv", ["probe", "--replay", str(path), "--out", str(out)]), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(probe.main(), 0)
                before = out.read_bytes()
                self.assertEqual(probe.main(), 1)
            self.assertEqual(out.read_bytes(), before)
            self.assertEqual(json.loads(before.splitlines()[1])["time"], "2026-09-06T12:34:56Z")
            capture.assert_not_called()
