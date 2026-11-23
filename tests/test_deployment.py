"""Fresh-setup and packaged-application regressions, using temporary files only."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from run_local import env_entries, initialize_local_env, load_local_auth_secret


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class LocalConfigurationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="homenest-config-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.template = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
        (self.root / ".env.example").write_text(self.template, encoding="utf-8")

    def test_fresh_template_generates_loadable_key_and_preserves_it_on_rerun(self):
        self.assertTrue(initialize_local_env(self.root))
        configured = (self.root / ".env").read_bytes()
        entries = env_entries(configured.decode())
        for name in ("AUTH_JWT_SECRET", "AUTH_SECRET_KEY", "GRAFANA_ADMIN_PASSWORD"):
            self.assertGreaterEqual(len(entries[name][1].encode()), 32)
            self.assertNotIn(entries[name][1], self.template)
        self.assertFalse(initialize_local_env(self.root))
        self.assertEqual((self.root / ".env").read_bytes(), configured)
        with patch.dict(os.environ, {}, clear=True):
            load_local_auth_secret(self.root)
            self.assertEqual(os.environ["AUTH_JWT_SECRET"], entries["AUTH_JWT_SECRET"][1])
            self.assertEqual(os.environ["AUTH_SECRET_KEY"], entries["AUTH_SECRET_KEY"][1])
            self.assertEqual(os.environ["GRAFANA_ADMIN_PASSWORD"], entries["GRAFANA_ADMIN_PASSWORD"][1])
            self.assertEqual(os.environ["AUTH_ADMIN_GROUPS"], "homenest-admin")

    def test_existing_file_missing_key_and_placeholders_are_repaired_without_losing_text(self):
        for ending in ("", "AUTH_JWT_SECRET=\n", "AUTH_JWT_SECRET='CHANGE_ME'\n"):
            with self.subTest(ending=ending):
                previous = "# Cấu hình đang dùng\nKEEP_THIS=value\n" + ending
                (self.root / ".env").write_text(previous, encoding="utf-8")
                self.assertTrue(initialize_local_env(self.root))
                configured = (self.root / ".env").read_text(encoding="utf-8")
                self.assertTrue(configured.startswith("# Cấu hình đang dùng\nKEEP_THIS=value\n"))
                entries = env_entries(configured)
                for name in ("AUTH_JWT_SECRET", "AUTH_SECRET_KEY", "GRAFANA_ADMIN_PASSWORD"):
                    self.assertGreaterEqual(len(entries[name][1]), 32)

    def test_existing_real_but_short_key_is_rejected_without_rotating_it(self):
        path = self.root / ".env"
        previous = b"AUTH_JWT_SECRET=existing-key\nKEEP_THIS=untouched\n"
        path.write_bytes(previous)
        with self.assertRaisesRegex(RuntimeError, "32 byte"):
            initialize_local_env(self.root)
        self.assertEqual(path.read_bytes(), previous)

    def test_missing_key_and_invalid_terminal_override_fail_before_starting_services(self):
        for contents in ("", "OTHER=value\n", "AUTH_JWT_SECRET=CHANGE_ME\n"):
            with self.subTest(contents=contents), patch.dict(os.environ, {}, clear=True):
                (self.root / ".env").write_text(contents, encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "--init-env"):
                    load_local_auth_secret(self.root)
        initialize_local_env(self.root)
        with patch.dict(os.environ, {"AUTH_JWT_SECRET": "short-override"}, clear=True):
            with self.assertRaises(RuntimeError):
                load_local_auth_secret(self.root)
        with patch.dict(os.environ, {}, clear=True):
            # A remote API owns its signing secret; web-only launch needs none.
            (self.root / ".env").unlink()
            load_local_auth_secret(self.root, required=False)

    def test_oidc_and_role_settings_load_but_explicit_terminal_settings_win(self):
        (self.root / ".env").write_text(
            'AUTH_JWT_SECRET="' + "x" * 48 + '"\n'
            'AUTH_OIDC_ISSUER=https://issuer.example.test\n'
            'AUTH_OIDC_METADATA_URL=https://issuer.example.test/metadata\n'
            'AUTH_OIDC_CLIENT_ID=local-client\n'
            'AUTH_ADMIN_EMAILS=owner@example.test\n', encoding="utf-8")
        with patch.dict(os.environ, {"AUTH_OIDC_CLIENT_ID": "terminal-client"}, clear=True):
            load_local_auth_secret(self.root)
            self.assertEqual(os.environ["AUTH_OIDC_CLIENT_ID"], "terminal-client")
            self.assertEqual(os.environ["AUTH_OIDC_ISSUER"], "https://issuer.example.test")
            self.assertEqual(os.environ["AUTH_ADMIN_EMAILS"], "owner@example.test")

    def test_duplicate_key_is_rejected_without_modifying_configuration(self):
        path = self.root / ".env"
        contents = "AUTH_JWT_SECRET=\nAUTH_JWT_SECRET=CHANGE_ME\n"
        path.write_text(contents, encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "AUTH_JWT_SECRET"):
            initialize_local_env(self.root)
        self.assertEqual(path.read_text(encoding="utf-8"), contents)

    def test_optional_review_settings_load_without_overriding_terminal(self):
        (self.root / '.env').write_text(
            'AUTH_JWT_SECRET=' + 'x' * 48 + '\n'
            'MONGO_URI=mongodb://localhost:27017/\n'
            'MONGO_DB=review-data\n'
            'MONGO_FEATURE_COLLECTION=training_features\n'
            'TAVILY_API_KEY=file-key\n', encoding='utf-8')
        with patch.dict(os.environ, {'TAVILY_API_KEY': 'terminal-key'}, clear=True):
            load_local_auth_secret(self.root)
            self.assertEqual(os.environ['TAVILY_API_KEY'], 'terminal-key')
            self.assertEqual(os.environ['MONGO_URI'], 'mongodb://localhost:27017/')
            self.assertEqual(os.environ['MONGO_DB'], 'review-data')


class PackagedApplicationTests(unittest.TestCase):
    def test_docker_source_subset_starts_and_smoke_check_detects_missing_module(self):
        with tempfile.TemporaryDirectory(prefix="homenest-package-test-") as directory:
            package = Path(directory)
            for source in PROJECT_ROOT.glob("*.py"):
                shutil.copy2(source, package / source.name)
            shutil.copytree(PROJECT_ROOT / "homenest", package / "homenest")
            shutil.copytree(PROJECT_ROOT / "customer_portal", package / "customer_portal")
            shutil.copytree(PROJECT_ROOT / "shared_data", package / "shared_data")
            shutil.copytree(PROJECT_ROOT / "assets", package / "assets")
            (package / ".streamlit").mkdir()
            shutil.copy2(PROJECT_ROOT / ".streamlit/config.toml", package / ".streamlit/config.toml")
            environment = {**os.environ, "PYTHONPATH": ""}
            command = [sys.executable, str(package / "deployment_check.py")]
            started = subprocess.run(command, cwd=package, env=environment,
                                     capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
            self.assertIn("first-page startup passed", started.stdout)
            # Reproduce the package omission; a green server healthcheck alone
            # would miss this API import failure.
            shutil.rmtree(package / "customer_portal")
            missing = subprocess.run(command, cwd=package, env=environment,
                                     capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("customer_portal", missing.stdout + missing.stderr)
            shutil.copytree(PROJECT_ROOT / "customer_portal", package / "customer_portal")
            shutil.rmtree(package / "homenest")
            missing = subprocess.run(command, cwd=package, env=environment,
                                     capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("homenest", missing.stdout + missing.stderr)
            shutil.copytree(PROJECT_ROOT / "homenest", package / "homenest")
            shutil.rmtree(package / "shared_data")
            missing = subprocess.run(command, cwd=package, env=environment,
                                     capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("shared_data", missing.stdout + missing.stderr)


if __name__ == "__main__":
    unittest.main()
