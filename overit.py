"""Místní kontrola doplňku a přehrání referenčních záznamů bez USB a sítě."""
import argparse
from collections import Counter
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
RELEASE = ROOT / "HAOS" / "ewg_usb_haos_0.3.1"
ADDON = RELEASE / "ewg_usb"
sys.path[:0] = [str(ADDON / "src"), str(ROOT / "Odchyt")]
from meter import Meter, VERSION
from protocol import packets
from ewg_probe import Processor, replay


LOGS = {
    # Platné pakety, odmítnuté řádky, přijaté tarify po svázání senzoru.
    "ewg-usb-boot.log": (29, 1, {"NT": 3}),
    "log(1).txt": (97, 0, {"VT": 12}),
    "log_2.txt": (143, 0, {"VT": 17}),
    "log_3.txt": (25, 0, {"VT": 3}),
    "log_4.txt": (51, 0, {"VT": 6}),
    "log_5.txt": (40, 0, {"NT": 5}),
}
CAPTURES = {
    "Odchyt/ewg_probe_20260907T134734_257305Z.jsonl":
        (81, "3454.268", "6.407", "1567.416", "1886.852"),
    "ewg_probe_20260907T141744_161235Z.jsonl":
        (16, "3454.322", "6.407", "1567.469", "1886.852"),
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def check_package():
    files = {f.relative_to(RELEASE).as_posix(): f for f in ADDON.rglob("*")
             if f.is_file() and "__pycache__" not in f.parts}
    with zipfile.ZipFile(RELEASE.parent / (RELEASE.name + ".zip")) as archive:
        check(archive.testzip() is None, "Chyba kontrolního součtu v ZIP.")
        check(sorted(archive.namelist()) == sorted(files), "Jiný seznam souborů v ZIP.")
        for name, f in files.items():
            check(f.read_bytes() == archive.read(name), f"Odlišný soubor v ZIP {name}.")
    check(f'version: "{VERSION}"' in (ADDON / "config.yaml").read_text(encoding="utf-8"),
          "Nesouhlasí verze v config.yaml.")
    check(f'io.hass.version="{VERSION}"' in (ADDON / "Dockerfile").read_text(encoding="utf-8"),
          "Nesouhlasí verze v Dockerfile.")
    print(f"ZIP {VERSION} odpovídá zdrojům, {len(files)} souborů.", flush=True)


def check_log(path, expected):
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if path.suffix == ".log":
        lines = text.splitlines()
    else:
        lines = [row["log"] for row in json.loads(text)["logger"]]
    valid = invalid = 0
    tariffs = Counter()
    with tempfile.TemporaryDirectory() as directory:
        meter = Meter(directory)
        for i, line in enumerate(lines):
            if "PB packet:" not in line:
                continue
            try:
                group = list(packets(line))
                if not group:
                    raise ValueError("empty")
            except (ValueError, KeyError, TypeError):
                invalid += 1
                continue
            for sensor, fields in group:
                valid += 1
                values, rejected = meter.accept(sensor, fields, i)
                check(not rejected, f"{path.name} obsahuje odmítnutou hodnotu.")
                if "tariff" in values:
                    tariffs[values["tariff"]] += 1
    check((valid, invalid, tariffs) == expected, f"Odlišný výsledek pro {path.name}.")
    processor = Processor(io.StringIO())
    replay(path, processor)
    check((processor.counts["valid_packets"], processor.counts["invalid_packets"]) == (valid, invalid),
          f"Pomocný skript zpracoval {path.name} jinak než doplněk.")
    print(f"{path.name} – přijato {valid}, odmítnuto {invalid}.")


def check_capture(path, expected):
    counters = ("energy_import", "energy_export", "energy_vt", "energy_nt")
    values, sensors = {}, {}
    count = 0
    with tempfile.TemporaryDirectory() as directory:
        meter = Meter(directory)
        with path.open(encoding="utf-8-sig") as source:
            for i, raw in enumerate(source):
                row = json.loads(raw)
                if row["type"] != "packet":
                    continue
                count += 1
                fields = {int(k): v for k, v in row["numeric_fields"].items()}
                alias = sensors.setdefault(row["sensor"], len(sensors) + 1)
                sample, rejected = meter.accept(alias, fields, i)
                check(not rejected, f"{path.name} obsahuje odmítnutou hodnotu.")
                values.update(sample)
        meter.commit()
        stored = Meter(directory).state["maxima"]
        check(stored == meter.state["maxima"], "Uložené čítače nesouhlasí.")
    check("tariff" not in values, "Záznam bez pole 22 nesmí vytvořit tarif.")
    check((count, *(values.get(k) for k in counters)) == expected,
          f"Odlišný počet paketů nebo čítače pro {path.name}.")
    print(f"{path.name} – přijato {count}, všechny čtyři čítače souhlasí.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", nargs="?", type=Path, default=Path(r"C:\Projekty\EVA"),
                        help="Původní složka EVA obsahující šest logů a dva soubory JSONL.")
    args = parser.parse_args()
    for folder in (ADDON / "tests", ROOT / "Odchyt"):
        subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", str(folder)],
                       cwd=ROOT, check=True)
    check_package()
    for name, expected in LOGS.items():
        check_log(args.original / name, expected)
    for name, expected in CAPTURES.items():
        check_capture(args.original / name, expected)
    print("Všechny místní kontroly prošly.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
        sys.exit(f"Kontrola se nezdařila. {exc}")
