import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from bridge import service_config, ServiceConfigError


class ServiceTests(unittest.TestCase):
    def test_missing_token_is_specific_and_does_not_request_network(self):
        with patch.dict(os.environ, {}, clear=True), patch('urllib.request.build_opener') as opener:
            with self.assertRaisesRegex(ServiceConfigError, 'Chybí SUPERVISOR_TOKEN'):
                service_config()
            opener.assert_not_called()

    def fetch(self, result):
        opener = MagicMock()
        opener.open.return_value = io.StringIO(json.dumps(result))
        with patch.dict(os.environ, {'SUPERVISOR_TOKEN': 'test-token'}), patch('urllib.request.build_opener', return_value=opener):
            config = service_config()
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, 'http://supervisor/services/mqtt')
        self.assertEqual(request.get_header('Authorization'), 'Bearer test-token')
        return config

    def test_service_credentials_pass_to_client(self):
        data = dict(host='core-mosquitto', port=1883, username='local', password='secret', ssl=False)
        self.assertEqual(self.fetch(dict(result='ok', data=data)), data)

    def test_missing_credentials_are_not_reported_as_generic_runtime_error(self):
        with self.assertRaisesRegex(ServiceConfigError, 'přihlašovací údaje') as caught:
            self.fetch(dict(result='ok', data=dict(host='core-mosquitto', username='private-value')))
        self.assertNotIn('private-value', str(caught.exception))

    def test_unavailable_service_has_specific_message(self):
        with self.assertRaisesRegex(ServiceConfigError, 'neposkytuje službu MQTT'):
            self.fetch(dict(result='error', message='private-value'))

    def test_bad_service_structure_has_controlled_diagnostic(self):
        for data in [None, [], 'not a service']:
            with self.assertRaises(ServiceConfigError):
                self.fetch(data)

    def test_invalid_port_types_cannot_silently_become_valid_ports(self):
        for port in [True, 1883.9, None, 'abc', 0, 65536]:
            with self.assertRaisesRegex(ServiceConfigError, 'port'):
                self.fetch(dict(result='ok',data=dict(host='broker',username='user',password='secret',port=port)))

    def test_string_false_is_not_treated_as_enabled_tls(self):
        with self.assertRaisesRegex(ServiceConfigError, 'TLS'):
            self.fetch(dict(result='ok',data=dict(host='broker',username='user',password='secret',port=1883,ssl='false')))
