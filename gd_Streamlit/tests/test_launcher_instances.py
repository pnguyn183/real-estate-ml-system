"""Repeated launches must not mistake another API for the child they just spawned."""

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import run_local


HEALTH = {'service': 'homenest-valuation', 'status': 'ok',
          'capabilities': {'account_settings': True, 'recommendation_preferences': True,
                           'micro_location_valuation': True, 'national_price_agent': True,
                           'listing_integrity_automation': True, 'unified_listing_review': True}}


class BackendProcessReadinessTests(unittest.TestCase):
    def test_child_exit_during_health_request_is_not_a_successful_start(self):
        owned = MagicMock()
        owned.poll.side_effect = [None, 1]
        with patch.object(run_local.urllib.request, 'urlopen',
                          return_value=io.BytesIO(json.dumps(HEALTH).encode())):
            with self.assertRaises(RuntimeError):
                run_local.wait_for_backend('http://127.0.0.1:8000', owned)

    def test_health_from_another_instance_cannot_make_the_new_child_ready(self):
        owned = MagicMock()
        owned.poll.return_value = None
        payload = {**HEALTH, 'instance_id': 'another-runner'}
        with patch.object(run_local.urllib.request, 'urlopen',
                          return_value=io.BytesIO(json.dumps(payload).encode())), \
                patch.object(run_local.time, 'monotonic', side_effect=[0, .1, 31]), \
                patch.object(run_local.time, 'sleep'):
            with self.assertRaises(RuntimeError):
                run_local.wait_for_backend('http://127.0.0.1:8000', owned,
                                           expected_instance='this-runner')

    def test_matching_instance_health_and_live_child_are_ready(self):
        owned = MagicMock()
        owned.poll.return_value = None
        payload = {**HEALTH, 'instance_id': 'this-runner'}
        with patch.object(run_local.urllib.request, 'urlopen',
                          return_value=io.BytesIO(json.dumps(payload).encode())):
            run_local.wait_for_backend('http://127.0.0.1:8000', owned,
                                       expected_instance='this-runner')
        self.assertGreaterEqual(owned.poll.call_count, 2)


class FrontendReadinessTests(unittest.TestCase):
    def test_child_exit_during_health_request_is_not_a_successful_start(self):
        frontend = MagicMock()
        frontend.poll.side_effect = [None, 1]
        with patch.object(run_local.urllib.request, 'urlopen',
                          return_value=io.BytesIO(b'ok')):
            with self.assertRaises(RuntimeError):
                run_local.wait_for_web(8501, frontend)

    def test_frontend_has_a_fixed_default_port_instead_of_silent_fallback(self):
        with patch.dict(run_local.os.environ, {}, clear=True):
            arguments, port = run_local.frontend_arguments([])
        self.assertEqual(port, 8502)
        self.assertEqual(arguments, ['--server.port', '8502'])

    def test_explicit_port_forms_are_preserved(self):
        for original in (['--server.port', '8507'], ['--server.port=8507']):
            with self.subTest(arguments=original):
                arguments, port = run_local.frontend_arguments(original)
                self.assertEqual(port, 8507)
                self.assertEqual(arguments, original)


class RunnerGuardTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='homenest-runner-guard-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_duplicate_running_launcher_prints_existing_url_without_starting_processes(self):
        output = io.StringIO()
        with patch.object(run_local.subprocess, 'Popen') as popen:
            with run_local.runner_guard(self.root) as first:
                self.assertTrue(first)
                run_local.write_runner_state(self.root, 'running', 8502)
                with redirect_stdout(output), run_local.runner_guard(self.root) as duplicate:
                    self.assertFalse(duplicate)
            popen.assert_not_called()
        self.assertIn('http://127.0.0.1:8502', output.getvalue())

    def test_duplicate_while_starting_does_not_bypass_the_lock(self):
        output = io.StringIO()
        with run_local.runner_guard(self.root) as first:
            self.assertTrue(first)
            run_local.write_runner_state(self.root, 'starting', 8501)
            with redirect_stdout(output), run_local.runner_guard(self.root) as duplicate:
                self.assertFalse(duplicate)
        self.assertIn('khởi động', output.getvalue())

    def test_stale_state_without_a_live_lock_does_not_block_restart(self):
        run_local.write_runner_state(self.root, 'running', 8501)
        with run_local.runner_guard(self.root) as first:
            self.assertTrue(first)
        with run_local.runner_guard(self.root) as later:
            self.assertTrue(later)

    def test_failed_start_releases_the_guard_for_a_later_attempt(self):
        with self.assertRaisesRegex(RuntimeError, 'test failure'):
            with run_local.runner_guard(self.root) as first:
                self.assertTrue(first)
                raise RuntimeError('test failure')
        with run_local.runner_guard(self.root) as retry:
            self.assertTrue(retry)

    def test_unknown_busy_state_is_not_treated_as_permission_to_spawn(self):
        with run_local.runner_guard(self.root) as first:
            self.assertTrue(first)
            state = self.root / 'runtime' / 'homenest-local.json'
            for invalid in ('not-json', '[]', 'null', 'true', '"text"',
                            '{"phase":"running","web_port":true}',
                            '{"phase":"running","web_port":70000}'):
                with self.subTest(state=invalid):
                    state.write_text(invalid, encoding='utf-8')
                    output = io.StringIO()
                    with redirect_stdout(output), run_local.runner_guard(self.root) as duplicate:
                        self.assertFalse(duplicate)
                    self.assertNotIn('http://', output.getvalue())

    def test_guard_excludes_an_independent_python_process(self):
        source = ('import run_local, sys\n'
                  'from pathlib import Path\n'
                  'with run_local.runner_guard(Path(sys.argv[1])) as owned:\n'
                  '    print("CHILD_OWNS_LOCK=" + str(owned))\n')
        with run_local.runner_guard(self.root) as first:
            self.assertTrue(first)
            run_local.write_runner_state(self.root, 'running', 8502)
            child = subprocess.run([sys.executable, '-X', 'utf8', '-c', source, str(self.root)],
                                   cwd=Path(run_local.__file__).resolve().parent,
                                   capture_output=True, text=True, encoding='utf-8', timeout=15)
            self.assertEqual(child.returncode, 0, child.stderr)
            self.assertIn('CHILD_OWNS_LOCK=False', child.stdout)
            self.assertIn('http://127.0.0.1:8502', child.stdout)

    def test_releasing_guard_removes_state_before_the_next_acquisition(self):
        with run_local.runner_guard(self.root):
            run_local.write_runner_state(self.root, 'running', 8501)
        self.assertFalse((self.root / 'runtime' / 'homenest-local.json').exists())
        with run_local.runner_guard(self.root) as retry:
            self.assertTrue(retry)


class PortPreflightTests(unittest.TestCase):
    def test_busy_port_is_reported_without_killing_or_starting_any_process(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            port = listener.getsockname()[1]
            with patch.object(run_local.subprocess, 'Popen') as popen, \
                    patch.object(run_local, 'stop_owned_process') as stop:
                with self.assertRaises(RuntimeError):
                    run_local.ensure_port_available(port, 'API')
                popen.assert_not_called()
                stop.assert_not_called()
            self.assertEqual(listener.getsockname()[1], port)
        run_local.ensure_port_available(port, 'API')


if __name__ == '__main__':
    unittest.main()
