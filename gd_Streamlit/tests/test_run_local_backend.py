"""The launcher refuses stale APIs and refreshes only its own backend process."""

import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import run_local


CURRENT_HEALTH = {'service': 'homenest-valuation', 'status': 'ok',
                  'capabilities': {'account_settings': True, 'recommendation_preferences': True,
                                   'micro_location_valuation': True, 'national_price_agent': True,
                                   'listing_integrity_automation': True, 'unified_listing_review': True}}


class BackendContractTests(unittest.TestCase):
    def test_current_capabilities_are_required_even_when_health_is_ok(self):
        run_local.validate_backend_contract(CURRENT_HEALTH)
        for payload in ({'service': 'homenest-valuation', 'status': 'ok'},
                        {**CURRENT_HEALTH, 'capabilities': {key: value for key, value in CURRENT_HEALTH['capabilities'].items()
                                                          if key != 'unified_listing_review'}},
                        {**CURRENT_HEALTH, 'capabilities': {'account_settings': True}},
                        {**CURRENT_HEALTH, 'capabilities': {'account_settings': True,
                                                          'recommendation_preferences': 'true'}}):
            with self.subTest(payload=payload), self.assertRaisesRegex(RuntimeError, 'phiên bản cũ'):
                run_local.validate_backend_contract(payload)
        with self.assertRaisesRegex(RuntimeError, 'dịch vụ khác'):
            run_local.validate_backend_contract({'status': 'ok', 'service': 'ml-predictor'})

    def test_readiness_does_not_accept_a_healthy_old_api_or_html_page(self):
        for payload, message in ((json.dumps({'status': 'ok', 'service': 'homenest-valuation'}).encode(),
                                  'phiên bản cũ'), (b'<html>Not Found</html>', 'không trả về')):
            with self.subTest(payload=payload), patch.object(run_local.urllib.request, 'urlopen',
                    return_value=io.BytesIO(payload)), self.assertRaisesRegex(RuntimeError, message):
                run_local.wait_for_backend('http://127.0.0.1:8000')

    def test_failed_start_cleans_up_only_the_spawned_backend(self):
        owned = MagicMock()
        owned.poll.return_value = None
        with patch.object(run_local.subprocess, 'Popen', return_value=owned), \
                patch.object(run_local, 'ensure_port_available'), \
                patch.object(run_local, 'wait_for_backend', side_effect=RuntimeError('old API')):
            with self.assertRaisesRegex(RuntimeError, 'old API'):
                run_local.start_backend(Path('.'), 'http://127.0.0.1:8000')
        owned.terminate.assert_called_once()
        owned.wait.assert_called_once_with(timeout=5)

    def test_signature_ignores_data_and_virtualenv_but_tracks_new_and_changed_modules(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'api.py').write_text('old', encoding='utf-8')
            original = run_local.backend_source_signature(root)
            (root / 'users.json').write_text('{}', encoding='utf-8')
            (root / 'venv').mkdir()
            (root / 'venv' / 'dependency.py').write_text('dependency', encoding='utf-8')
            self.assertEqual(run_local.backend_source_signature(root), original)
            (root / 'api.py').write_text('updated source', encoding='utf-8')
            changed = run_local.backend_source_signature(root)
            self.assertNotEqual(changed, original)
            (root / 'new_backend.py').write_text('new module', encoding='utf-8')
            root_module_changed = run_local.backend_source_signature(root)
            self.assertNotEqual(root_module_changed, changed)
            package = root / 'homenest' / 'listings'
            package.mkdir(parents=True)
            (package / 'publication_service.py').write_text('feature module', encoding='utf-8')
            self.assertNotEqual(run_local.backend_source_signature(root), root_module_changed)


class LauncherLifecycleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='launcher-lifecycle-')
        self.addCleanup(directory.cleanup)
        for item in (
            patch.object(run_local, '__file__', str(Path(directory.name) / 'run_local.py')),
            patch.object(run_local, 'ensure_port_available'),
            patch.object(run_local, 'wait_for_web'),
        ):
            item.start()
            self.addCleanup(item.stop)

    def test_local_source_edit_restarts_owned_backend_and_passes_same_url_to_web(self):
        old, new, web = MagicMock(), MagicMock(), MagicMock()
        old.poll.return_value = new.poll.return_value = None
        web.poll.side_effect = [None, 0, 0]
        web.returncode = 0
        with patch.dict(os.environ, {'AUTH_JWT_SECRET': 'x' * 48,
                                     'ML_PREDICTION_API_URL': 'http://127.0.0.1:8010'}, clear=True), \
                patch.object(run_local.sys, 'argv', ['run_local.py']), \
                patch.object(run_local, 'load_local_auth_secret'), \
                patch.object(run_local, 'backend_source_signature', side_effect=[('old',), ('new',)]), \
                patch.object(run_local, 'start_backend', side_effect=[old, new]) as start, \
                patch.object(run_local.subprocess, 'Popen', return_value=web) as launch_web, \
                patch.object(run_local.time, 'sleep'):
            self.assertEqual(run_local.main(), 0)
        self.assertEqual(start.call_count, 2)
        old.terminate.assert_called_once()
        new.terminate.assert_called_once()
        self.assertEqual(launch_web.call_args.kwargs['env']['VALUATION_API_URL'], 'http://127.0.0.1:8000')
        self.assertEqual(launch_web.call_args.kwargs['env']['ML_PREDICTION_API_URL'],
                         'http://127.0.0.1:8010')

    def test_external_api_is_checked_and_normalized_without_starting_or_stopping_it(self):
        web = MagicMock()
        web.poll.return_value = web.returncode = 0
        with patch.dict(os.environ, {'VALUATION_API_URL': 'http://example.test/homenest/api/v1/'}, clear=True), \
                patch.object(run_local.sys, 'argv', ['run_local.py']), \
                patch.object(run_local, 'load_local_auth_secret'), \
                patch.object(run_local, 'wait_for_backend') as ready, \
                patch.object(run_local, 'start_backend') as local, \
                patch.object(run_local.subprocess, 'Popen', return_value=web) as launch_web:
            self.assertEqual(run_local.main(), 0)
        ready.assert_called_once_with('http://example.test/homenest')
        local.assert_not_called()
        self.assertEqual(launch_web.call_args.kwargs['env']['VALUATION_API_URL'], 'http://example.test/homenest')

    def test_external_old_api_stops_before_launching_web(self):
        with patch.dict(os.environ, {'VALUATION_API_URL': 'http://example.test'}, clear=True), \
                patch.object(run_local.sys, 'argv', ['run_local.py']), \
                patch.object(run_local, 'load_local_auth_secret'), \
                patch.object(run_local, 'wait_for_backend', side_effect=RuntimeError('API phiên bản cũ')), \
                patch.object(run_local.subprocess, 'Popen') as launch:
            with self.assertRaisesRegex(RuntimeError, 'phiên bản cũ'):
                run_local.main()
        launch.assert_not_called()

    def test_api_url_loads_from_env_file_but_terminal_override_wins(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.env').write_text(
                'VALUATION_API_URL=http://example.test/api/v1\n'
                'ML_PREDICTION_API_URL=http://ml.example.test\n', encoding='utf-8')
            with patch.dict(os.environ, {}, clear=True):
                run_local.load_local_auth_secret(root, required=False)
                self.assertEqual(os.environ['VALUATION_API_URL'], 'http://example.test/api/v1')
                self.assertEqual(os.environ['ML_PREDICTION_API_URL'], 'http://ml.example.test')
            with patch.dict(os.environ, {'VALUATION_API_URL': 'http://terminal.test',
                                         'ML_PREDICTION_API_URL': 'http://terminal-ml.test'}, clear=True):
                run_local.load_local_auth_secret(root, required=False)
                self.assertEqual(os.environ['VALUATION_API_URL'], 'http://terminal.test')
                self.assertEqual(os.environ['ML_PREDICTION_API_URL'], 'http://terminal-ml.test')

if __name__ == '__main__':
    unittest.main()
