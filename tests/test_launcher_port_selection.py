"""Port conflicts select isolated endpoints without changing other services."""

from pathlib import Path
import os
import socket
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit

import run_local


class LocalEndpointSelectionTests(unittest.TestCase):
    def listener(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        self.addCleanup(listener.close)
        return listener

    def assert_listener_untouched(self, listener):
        port = listener.getsockname()[1]
        with socket.socket() as probe:
            probe.settimeout(1)
            self.assertEqual(probe.connect_ex(('127.0.0.1', port)), 0)

    def test_default_busy_web_and_api_get_distinct_free_endpoints_without_touching_listeners(self):
        api, web = self.listener(), self.listener()
        api_port, web_port = api.getsockname()[1], web.getsockname()[1]
        original = ['--server.headless', 'true', '--server.port', str(web_port)]
        with patch.object(run_local.subprocess, 'Popen') as launch, \
                patch.object(run_local, 'stop_owned_process') as stop:
            base_url, arguments, selected_web = run_local.select_local_endpoints(
                f'http://127.0.0.1:{api_port}', original, web_port, managed_backend=True)
        selected_api = urlsplit(base_url).port
        self.assertNotEqual(selected_api, api_port)
        self.assertNotEqual(selected_web, web_port)
        self.assertNotEqual(selected_api, selected_web)
        self.assertIn('--server.headless', arguments)
        self.assertEqual(arguments[arguments.index('--server.port') + 1], str(selected_web))
        self.assertEqual(original, ['--server.headless', 'true', '--server.port', str(web_port)])
        run_local.ensure_port_available(selected_api, 'API')
        run_local.ensure_port_available(selected_web, 'web')
        launch.assert_not_called()
        stop.assert_not_called()
        self.assert_listener_untouched(api)
        self.assert_listener_untouched(web)

    def test_explicit_busy_web_port_is_strict_and_cannot_stop_the_listener(self):
        web = self.listener()
        port = web.getsockname()[1]
        with patch.object(run_local.subprocess, 'Popen') as launch, \
                patch.object(run_local, 'stop_owned_process') as stop:
            with self.assertRaises(RuntimeError):
                run_local.select_local_endpoints('https://api.example.test/homenest',
                    ['--server.port=' + str(port)], port,
                    managed_backend=False, web_port_explicit=True)
        launch.assert_not_called()
        stop.assert_not_called()
        self.assert_listener_untouched(web)

    def test_external_api_url_is_preserved_while_default_web_moves(self):
        web = self.listener()
        port = web.getsockname()[1]
        external = 'https://api.example.test/homenest'
        base_url, arguments, selected = run_local.select_local_endpoints(
            external, ['--server.port', str(port)], port, managed_backend=False)
        self.assertEqual(base_url, external)
        self.assertNotEqual(selected, port)
        self.assertEqual(arguments[-2:], ['--server.port', str(selected)])
        self.assert_listener_untouched(web)

    def test_free_explicit_web_port_is_kept_and_api_cannot_choose_the_same_port(self):
        listener = self.listener()
        port = listener.getsockname()[1]
        listener.close()
        base_url, arguments, selected = run_local.select_local_endpoints(
            f'http://127.0.0.1:{port}', ['--server.port=' + str(port)], port,
            managed_backend=True, web_port_explicit=True)
        self.assertEqual(selected, port)
        self.assertNotEqual(urlsplit(base_url).port, port)
        self.assertEqual(arguments[-2:], ['--server.port', str(port)])

    def test_bounded_exhausted_scan_reports_failure_without_spawning(self):
        with patch.object(run_local, 'ensure_port_available', side_effect=RuntimeError('busy')) as probe, \
                patch.object(run_local.subprocess, 'Popen') as launch:
            with self.assertRaises(RuntimeError):
                run_local.select_local_endpoints('https://api.example.test',
                    ['--server.port', '8501'], 8501, managed_backend=False)
        self.assertLessEqual(probe.call_count, 101)
        launch.assert_not_called()


class MainSelectionModeTests(unittest.TestCase):
    def test_cli_and_environment_ports_are_explicit_but_default_port_is_automatic(self):
        cases = (({}, [], False), ({}, ['--server.port', '8852'], True),
                 ({}, ['--server.port=8852'], True), ({'STREAMLIT_SERVER_PORT': '8852'}, [], True))
        for environment, arguments, explicit in cases:
            with self.subTest(environment=environment, arguments=arguments), \
                    tempfile.TemporaryDirectory(prefix='launcher-main-select-') as directory:
                root = Path(directory)
                with patch.dict(os.environ, {'AUTH_JWT_SECRET': 'x' * 48, **environment}, clear=True), \
                        patch.object(run_local, '__file__', str(root / 'run_local.py')), \
                        patch.object(run_local.sys, 'argv', ['run_local.py', *arguments]), \
                        patch.object(run_local, 'load_local_auth_secret'), \
                        patch('homenest.integrations.api_client.api_base_url', return_value='http://127.0.0.1:8000'), \
                        patch.object(run_local, 'select_local_endpoints',
                                     return_value=('http://127.0.0.1:8917', ['--server.port', '8852'], 8852)) as select, \
                        patch.object(run_local, 'run_services', return_value=0) as run:
                    self.assertEqual(run_local.main(), 0)
                self.assertIs(select.call_args.kwargs['web_port_explicit'], explicit)
                self.assertIs(select.call_args.kwargs['managed_backend'], True)
                run.assert_called_once_with(root, 'http://127.0.0.1:8917', True,
                                            ['--server.port', '8852'], 8852)


class SelectedBackendLifecycleTests(unittest.TestCase):
    def test_backend_binds_the_selected_port_and_checks_its_own_instance(self):
        process = MagicMock()
        process.poll.return_value = None
        base_url = 'http://127.0.0.1:8917'
        with patch.object(run_local, 'ensure_port_available') as preflight, \
                patch.object(run_local.subprocess, 'Popen', return_value=process) as launch, \
                patch.object(run_local, 'wait_for_backend') as ready:
            self.assertIs(run_local.start_backend(Path('.'), base_url), process)
        command = launch.call_args.args[0]
        self.assertEqual(command[command.index('--port') + 1], '8917')
        preflight.assert_called_once_with(8917, 'API')
        instance = launch.call_args.kwargs['env']['HOMENEST_RUN_INSTANCE']
        self.assertTrue(instance)
        ready.assert_called_once_with(base_url, process, expected_instance=instance)

    def test_source_reload_keeps_the_selected_api_url_and_frontend_port(self):
        old, new, web = MagicMock(), MagicMock(), MagicMock()
        old.poll.return_value = new.poll.return_value = None
        web.poll.side_effect = [None, 0, 0]
        web.returncode = 0
        base_url, web_port = 'http://127.0.0.1:8917', 8852
        with tempfile.TemporaryDirectory(prefix='selected-launcher-') as directory:
            root = Path(directory)
            with patch.object(run_local, 'ensure_port_available'), \
                    patch.object(run_local, 'wait_for_web') as web_ready, \
                    patch.object(run_local, 'backend_source_signature', side_effect=[('old',), ('new',)]), \
                    patch.object(run_local, 'start_backend', side_effect=[old, new]) as start, \
                    patch.object(run_local.subprocess, 'Popen', return_value=web) as launch, \
                    patch.object(run_local.time, 'sleep'):
                result = run_local.run_services(root, base_url, True,
                    ['--server.headless', 'true', '--server.port', str(web_port)], web_port)
        self.assertEqual(result, 0)
        self.assertEqual(start.call_count, 2)
        for call in start.call_args_list:
            self.assertEqual(call.args, (root, base_url))
        self.assertEqual(launch.call_args.kwargs['env']['VALUATION_API_URL'], base_url)
        command = launch.call_args.args[0]
        self.assertEqual(command[command.index('--server.port') + 1], str(web_port))
        web_ready.assert_called_once_with(web_port, web)
        old.terminate.assert_called_once()
        new.terminate.assert_called_once()


if __name__ == '__main__':
    unittest.main()
