"""Run the real orchestration loop with simulated Supervisor, MQTT and USB."""
import json
from pathlib import Path
import signal
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import bridge
from meter import Meter


def vi(value):
    out=bytearray()
    while value>127:
        out.append((value&127)|128);value>>=7
    out.append(value)
    return bytes(out)


def pb(fields):
    out=b''
    for key,value in fields.items():
        if isinstance(value,bytes):
            out+=vi(key*8+2)+vi(len(value))+value
        else:
            out+=vi(key*8)+vi(value)
    return out


def line(fields):
    return b'PB packet: '+pb({2:7,11:pb({1:pb(fields)})}).hex().encode()+b'\n'


class MainLoopTests(unittest.TestCase):
    def test_full_loop_tariff_switch_commit_and_clean_stop(self):
        self.run_loop()

    def test_reconnect_and_ha_birth_while_waiting_for_usb(self):
        self.run_loop(interrupt_reads=True)

    def run_loop(self, interrupt_reads=False):
        clock=[0]
        handlers={}
        class Result:
            rc=0
            def wait_for_publish(self,timeout): pass
            def is_published(self):return True
        class Client:
            def __init__(self): self.sent=[];self.stopped=False;self.disconnected=False
            def max_queued_messages_set(self,*a):pass
            def reconnect_delay_set(self,**kw):pass
            def username_pw_set(self,*a):pass
            def will_set(self,*a,**kw):pass
            def connect_async(self,*a,**kw):pass
            def subscribe(self,*a,**kw):return (0,1)
            def publish(self,t,v,**kw):self.sent.append((clock[0],t,v));return Result()
            def loop_start(self):self.on_connect(self,None,None,types.SimpleNamespace(is_failure=False),None)
            def disconnect(self):self.disconnected=True
            def loop_stop(self):self.stopped=True
        class Port:
            in_waiting=4096
            def __init__(self):
                self.closed=False
                self.records={2:line({1:98,2:0,3:100,4:0}),
                              8:line({11:0,12:100,13:0,14:0}),
                              12:line({22:b'T2',23:0}),
                              62:line({1:0,2:0,3:101,4:0}),
                              68:line({11:0,12:101,13:0,14:0}),
                              72:line({22:b'T3',23:0})}
            def read(self,amount):
                clock[0]+=2
                if interrupt_reads and clock[0] == 2:
                    client.on_disconnect(client, None, None, None, None)
                    client.on_connect(client, None, None, types.SimpleNamespace(is_failure=False), None)
                if interrupt_reads and clock[0] == 62:
                    client.on_message(client, None, types.SimpleNamespace(
                        topic="homeassistant/status", payload=b"online"))
                if clock[0]>=90:handlers[signal.SIGTERM](None,None)
                return self.records.get(clock[0],b'')
            def close(self):self.closed=True
        client=Client();port=Port()
        paho=types.ModuleType('paho');mqtt=types.ModuleType('paho.mqtt');mc=types.ModuleType('paho.mqtt.client')
        paho.mqtt=mqtt;mqtt.client=mc
        mc.Client=lambda *a,**k:client
        mc.CallbackAPIVersion=types.SimpleNamespace(VERSION2=2);mc.MQTTv311=4
        serial=types.ModuleType('serial');serial.SerialException=OSError
        config=dict(host='core-mosquitto',port=1883,username='test',password='test',ssl=False)
        with tempfile.TemporaryDirectory() as tmp:
            meter=Meter(tmp)
            with patch.dict(sys.modules,{'paho':paho,'paho.mqtt':mqtt,'paho.mqtt.client':mc,'serial':serial}), \
                 patch.object(bridge.logging,'basicConfig'), \
                 patch.object(bridge,'service_config',return_value=config), \
                 patch.object(bridge,'Meter',return_value=meter), \
                 patch.object(bridge,'Path',return_value=types.SimpleNamespace(read_text=lambda:json.dumps({'serial_port':'/dev/test'}))), \
                 patch.object(bridge,'open_serial',return_value=port), \
                 patch.object(bridge.time,'monotonic',side_effect=lambda:clock[0]), \
                 patch.object(bridge.signal,'signal',side_effect=lambda s,h:handlers.update({s:h})), \
                 self.assertLogs('ewg7',level='INFO') as logs:
                self.assertEqual(bridge.run(),0)
            tariff=[v for _,t,v in client.sent if t==meter.base+'/tariff']
            self.assertEqual(tariff,['VT','NT'])
            self.assertIn('Aktuální tarif: VT.', '\n'.join(logs.output))
            self.assertIn('Aktuální tarif: NT.', '\n'.join(logs.output))
            energies=[v for _,t,v in client.sent if t==meter.base+'/energy_import']
            self.assertEqual(energies,['0.100','0.101'])
            self.assertEqual(Meter(tmp).state['maxima']['3'],101)
            self.assertEqual(client.sent[-1][2],'offline')
        self.assertTrue(port.closed and client.stopped and client.disconnected)
