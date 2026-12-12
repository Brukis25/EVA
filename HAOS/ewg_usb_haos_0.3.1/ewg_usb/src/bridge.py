"""Read EWG7 console -> local HA MQTT service. Never send serial commands."""
import json
import logging
import os
from pathlib import Path
import signal
import threading
import time
import urllib.request

from meter import Meter, VERSION
from publisher import Publisher
from diagnostics import Capture, Diagnostics, utc_now
from protocol import packets, LineBuffer

LOG = logging.getLogger("ewg7")


class ServiceConfigError(RuntimeError):
    """Controlled diagnostics that never include service credentials."""


def service_config():
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        raise ServiceConfigError("Chybí SUPERVISOR_TOKEN; ověřte spuštění přes with-contenv.")
    request = urllib.request.Request("http://supervisor/services/mqtt",
                                     headers={"Authorization": "Bearer " + token})
    # The fixed local endpoint never requires redirecting credentials elsewhere.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=10) as response:
        result = json.load(response)
    if not isinstance(result, dict) or result.get("result") != "ok":
        raise ServiceConfigError("Supervisor zatím neposkytuje službu MQTT.")
    config = result.get("data")
    if not isinstance(config, dict):
        raise ServiceConfigError("Supervisor vrátil neplatnou konfiguraci MQTT.")
    if any(not isinstance(config.get(key), str) or not config[key]
           for key in ("host", "username", "password")):
        raise ServiceConfigError("Služba MQTT neposkytla hostitele nebo přihlašovací údaje.")
    try:
        raw_port = config.get("port", 0)
        port = int(raw_port) if type(raw_port) in (str, int) else 0
    except (ValueError, TypeError):
        port = 0
    if not 1 <= port <= 65535:
        raise ServiceConfigError("Služba MQTT poskytla neplatný port.")
    if type(config.get("ssl", False)) is not bool:
        raise ServiceConfigError("Služba MQTT poskytla neplatnou volbu TLS.")
    return {**config, "port": port}


def open_serial(serial_module, path):
    # VID/PID check prevents accidentally selecting a Zigbee/Z-Wave coordinator.
    from serial.tools import list_ports
    real = os.path.realpath(path)
    matches = [p for p in list_ports.comports() if os.path.realpath(p.device) == real]
    if not matches or (matches[0].vid, matches[0].pid) != (0x303A, 0x1001):
        raise RuntimeError("selected port is not Espressif USB Serial/JTAG")
    port = serial_module.Serial(port=None, baudrate=115200, timeout=2,
                                write_timeout=1, exclusive=True, rtscts=False, dsrdtr=False)
    # No bootloader reset sequence. OS/USB opening can still affect control lines.
    port.dtr = False
    port.rts = False
    port.port = path
    try:
        port.open()
    except Exception:
        port.close()
        raise
    return port


def option_int(options, key, default, minimum, maximum):
    value = options.get(key, default)
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("invalid numeric option")
    return value


def shutdown(meter, port, capture, client, publisher):
    """Attempt every cleanup step, even when disk or USB closing fails."""
    commit_error = None
    try:
        meter.commit()
    except OSError as exc:
        commit_error = exc
    for resource in (port, capture):
        if resource is not None:
            try:
                resource.close()
            except OSError:
                LOG.warning("Chyba při uzavírání USB nebo diagnostického souboru.")
    offline_confirmed = False
    try:
        if publisher.connected.is_set():
            info = client.publish(meter.base + "/availability", "offline", qos=1, retain=True)
            if info.rc == 0:
                info.wait_for_publish(timeout=3)
                offline_confirmed = info.is_published()
    except (OSError, RuntimeError):
        pass
    try:
        if offline_confirmed:
            client.disconnect()
        # Otherwise retain the Last Will: process exit closes the socket.
        # A clean DISCONNECT without an acknowledged offline state cancels the will.
    finally:
        client.loop_stop()
    if commit_error is not None:
        raise commit_error


def run():
    import paho.mqtt.client as mqtt
    import serial
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    options = json.loads(Path("/data/options.json").read_text())
    if not isinstance(options, dict):
        LOG.error("Neplatná struktura /data/options.json. Zkontrolujte konfiguraci doplňku.")
        return 1
    path = options.get("serial_port", "")
    if not isinstance(path, str) or not path.startswith("/dev/"):
        LOG.error("Vyberte USB cestu v položce serial_port a doplněk znovu spusťte.")
        return 1
    log_interval = option_int(options, "status_log_minutes", 15, 0, 60) * 60
    capture_minutes = option_int(options, "diagnostic_capture_minutes", 0, 0, 30)
    try:
        meter = Meter("/data")
    except ValueError:
        LOG.error("Neplatný /data/meter_state.json. Soubor ponechán beze změny. "
                  "Zkontrolujte zálohu identity a čítačů tohoto elektroměru.")
        return 1
    diag = Diagnostics()
    LOG.info("EWG7 USB Meter %s. Čtení bez sériových příkazů. Sloučené zápisy čítačů.", VERSION)
    while not stop.is_set():
        try:
            config = service_config()
            break
        except ServiceConfigError as exc:
            LOG.warning("MQTT konfigurace: %s", exc)
            stop.wait(10)
        except Exception as exc:
            LOG.warning("Čekám na interní službu MQTT (%s).", type(exc).__name__)
            stop.wait(10)
    else:
        return 0
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id="ewg7_" + meter.state["instance"],
                         protocol=mqtt.MQTTv311, clean_session=True)
    client.max_queued_messages_set(64)
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.username_pw_set(config["username"], config["password"])
    if config.get("ssl"):
        client.tls_set()
    client.will_set(meter.base + "/availability", "offline", qos=1, retain=True)
    publisher = Publisher(client, meter, diag)
    client.connect_async(config["host"], int(config["port"]), keepalive=30)
    client.loop_start()
    port = None
    framing = LineBuffer()
    capture = Capture(0, time.monotonic())
    retry = 0
    last_status = time.monotonic()
    last_warning = last_boot = float("-inf")
    usb_connections = 0
    try:
        try:
            capture = Capture(capture_minutes, time.monotonic())
            if capture_minutes:
                LOG.info("Diagnostický záznam zapnut na %d minut; nejvýše 1 MiB.", capture_minutes)
        except OSError:
            diag.capture_status = "chyba zápisu"
            LOG.warning("Nelze otevřít diagnostický soubor v /share; měření pokračuje.")
        while not stop.is_set():
            mono = time.monotonic()
            try:
                capture.tick(mono)
            except OSError:
                try:
                    capture.close("chyba zápisu")
                except OSError:
                    pass
                LOG.warning("Diagnostický zápis selhal; měření pokračuje.")
            if diag.capture_status != "chyba zápisu":
                diag.capture_status = capture.status
            publisher.housekeeping(mono)
            if log_interval and mono - last_status >= log_interval:
                LOG.info("Příjem: %d měřicích zpráv; chybné rámce: %d; MQTT: %s; USB: %s; data: %s.",
                         diag.counts["measurements"], diag.counts["invalid"],
                         "připojeno" if publisher.connected.is_set() else "odpojeno",
                         "připojeno" if diag.usb else "odpojeno", diag.status(meter, mono))
                last_status = mono
            if port is None:
                if mono < retry:
                    stop.wait(min(2, retry - mono))
                    continue
                try:
                    port = open_serial(serial, path)
                    framing = LineBuffer()
                    usb_connections += 1
                    diag.usb = True
                    diag.counts["usb_reconnects"] = usb_connections - 1
                    LOG.info("USB otevřeno. Čekám na měření (obvykle do 90 sekund).")
                except (OSError, RuntimeError, serial.SerialException) as exc:
                    # Backoff retries still run every 10 s; warnings at most once/minute.
                    if mono - last_warning >= 60:
                        LOG.warning("USB nelze otevřít (%s); ověřte cestu a obsazenost portu. Obnova za 10 s.", type(exc).__name__)
                        last_warning = mono
                    retry = mono + 10
                    continue
            try:
                data = port.read(max(1, min(port.in_waiting, 4096)))
            except (OSError, serial.SerialException) as exc:
                LOG.warning("USB odpojeno (%s); obnovuji čtení.", type(exc).__name__)
                try:
                    port.close()
                except OSError:
                    pass
                port = None
                diag.usb = False
                publisher.invalidate()
                retry = time.monotonic() + 10
                continue
            lines, oversize = framing.feed(data)
            diag.counts["invalid"] += oversize
            if lines:
                publisher.before_input(time.monotonic())
            for line in lines:
                # Ignore routine firmware logs without decoding or running regexes.
                if b"ESP-ROM:" in line or b"Onstart service init: done." in line:
                    now = time.monotonic()
                    publisher.invalidate()
                    if now - last_boot >= 30:
                        diag.counts["ewg_restarts"] += 1
                        last_boot = now
                        LOG.info("Zachycen start EWG7; čekám na nové měření.")
                if b"PB packet:" not in line:
                    continue
                try:
                    decoded = list(packets(line.decode("utf-8", errors="replace")))
                    if not decoded:
                        raise ValueError("empty packet")
                except (ValueError, KeyError, TypeError):
                    diag.counts["invalid"] += 1
                    continue
                for sensor, fields in decoded:
                    now = time.monotonic()
                    stamp = utc_now()
                    diag.counts["packets"] += 1
                    values, rejected = meter.accept(sensor, fields, now)
                    diag.counts["counter_drops"] += sum(key.startswith("energy_") for key in rejected)
                    if rejected and now - last_warning >= 60:
                        LOG.warning("Odmítnuta neplatná hodnota, pokles čítače nebo jiný senzor. Původní data zachována.")
                        last_warning = now
                    diag.received(values, stamp)
                    publisher.receive(values, now)
                    if sensor == meter.state["sensor"]:
                        try:
                            capture.packet(fields, now, stamp)
                        except OSError:
                            try:
                                capture.close("chyba zápisu")
                            except OSError:
                                pass
                            LOG.warning("Diagnostický zápis selhal; měření pokračuje.")
    finally:
        shutdown(meter, port, capture, client, publisher)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except Exception as exc:
        logging.error("Doplněk ukončen (%s). Ověřte konfiguraci a /data; nic nebylo zapsáno do EWG7.", type(exc).__name__)
        raise SystemExit(1)
