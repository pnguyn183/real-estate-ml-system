"""A conventional localhost URL in .env must not disable the local backend."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import run_local


class LauncherLocalURLTests(unittest.TestCase):
    def launch(self, configured, *, from_file=False, arguments=()):
        backend, web = MagicMock(), MagicMock()
        backend.poll.return_value = None
        web.poll.return_value = web.returncode = 0
        with tempfile.TemporaryDirectory(prefix='launcher-local-url-') as directory:
            root = Path(directory)
            settings = 'AUTH_JWT_SECRET=' + 'x' * 48 + '\n'
            environment = {}
            if from_file:
                settings += 'VALUATION_API_URL=' + configured + '\n'
            else:
                environment['VALUATION_API_URL'] = configured
            (root / '.env').write_text(settings, encoding='utf-8')
            with patch.dict(os.environ, environment, clear=True), \
                    patch.object(run_local, '__file__', str(root / 'run_local.py')), \
                    patch.object(run_local.sys, 'argv', ['run_local.py', *arguments]), \
                    patch.object(run_local, 'start_backend', return_value=backend) as start, \
                    patch.object(run_local, 'wait_for_backend') as wait, \
                    patch.object(run_local, 'wait_for_web'), \
                    patch.object(run_local, 'ensure_port_available'), \
                    patch.object(run_local.subprocess, 'Popen', return_value=web) as frontend:
                self.assertEqual(run_local.main(), 0)
        return backend, start, wait, frontend

    def test_default_loopback_url_in_env_file_starts_and_cleans_owned_backend(self):
        backend, start, wait, frontend = self.launch('http://127.0.0.1:8000', from_file=True)
        start.assert_called_once()
        self.assertEqual(start.call_args.args[1], 'http://127.0.0.1:8000')
        wait.assert_not_called()
        backend.terminate.assert_called_once()
        self.assertEqual(frontend.call_args.kwargs['env']['VALUATION_API_URL'], 'http://127.0.0.1:8000')

    def test_default_loopback_url_from_terminal_and_common_suffix_starts_owned_backend(self):
        for configured, expected in (
            ('http://127.0.0.1:8000/api/v1/', 'http://127.0.0.1:8000'),
            ('http://localhost:8000/', 'http://localhost:8000'),
        ):
            with self.subTest(configured=configured):
                backend, start, wait, frontend = self.launch(configured)
                start.assert_called_once()
                self.assertEqual(start.call_args.args[1], expected)
                wait.assert_not_called()
                backend.terminate.assert_called_once()
                self.assertEqual(frontend.call_args.kwargs['env']['VALUATION_API_URL'], expected)

    def test_custom_api_urls_remain_external_and_are_not_restarted(self):
        for configured, expected in (
            ('https://api.example.test/homenest/api/v1/', 'https://api.example.test/homenest'),
            ('http://127.0.0.1:9000', 'http://127.0.0.1:9000'),
            ('http://localhost:8000/proxy', 'http://localhost:8000/proxy'),
            ('http://127.0.0.1:8000.example.test', None),
        ):
            if expected is None:
                # A malformed port declaration is rejected before any process.
                from homenest.integrations.api_client import ValuationAPIError
                with self.subTest(configured=configured), self.assertRaises(ValuationAPIError):
                    self.launch(configured)
                continue
            with self.subTest(configured=configured):
                backend, start, wait, frontend = self.launch(configured)
                start.assert_not_called()
                wait.assert_called_once_with(expected)
                backend.terminate.assert_not_called()
                self.assertEqual(frontend.call_args.kwargs['env']['VALUATION_API_URL'], expected)

    def test_explicit_external_flag_reuses_default_api_without_forwarding_flag_to_streamlit(self):
        backend, start, wait, frontend = self.launch('http://127.0.0.1:8000', from_file=True,
            arguments=('--external-api', '--server.port', '8505'))
        start.assert_not_called()
        wait.assert_called_once_with('http://127.0.0.1:8000')
        backend.terminate.assert_not_called()
        command = frontend.call_args.args[0]
        self.assertNotIn('--external-api', command)
        self.assertEqual(command[-2:], ['--server.port', '8505'])


if __name__ == '__main__':
    unittest.main()
