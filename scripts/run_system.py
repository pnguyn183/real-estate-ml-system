"""Run HomeNest with the pipeline replenished from he, from any directory."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import secrets
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'gd_Streamlit'))
from run_local import env_entries


def initialize_environment():
    target = ROOT / '.env'
    content = target.read_text(encoding='utf-8-sig') if target.is_file() else (
        ROOT / '.env.example').read_text(encoding='utf-8')
    existing = env_entries(content)
    home = ROOT / 'gd_Streamlit' / '.env'
    inherited = env_entries(home.read_text(encoding='utf-8-sig')) if home.is_file() else {}
    for key in ('AUTH_JWT_SECRET', 'AUTH_SECRET_KEY', 'HOMENEST_ML_SERVICE_TOKEN'):
        current = existing.get(key, (None, ''))[1]
        if len(current.encode('utf-8')) >= 32 and 'CHANGE_ME' not in current.upper():
            continue
        previous = inherited.get(key, (None, ''))[1]
        value = previous if len(previous.encode('utf-8')) >= 32 and 'CHANGE_ME' not in previous.upper() else secrets.token_urlsafe(48)
        lines = content.splitlines()
        if key in existing:
            lines[existing[key][0]] = f'{key}={value}'
        else:
            lines.append(f'{key}={value}')
        content = '\n'.join(lines) + '\n'
        existing = env_entries(content)
    # Exclusive creation prevents an initializer racing another writer.
    if target.exists():
        if target.read_text(encoding='utf-8-sig') != content:
            target.write_text(content, encoding='utf-8')
    else:
        with target.open('x', encoding='utf-8') as handle:
            handle.write(content)
    print('Configured .env; secret values are not displayed.')


def compose_command():
    command = ['docker', 'compose']
    # Keep the user's optional mail/OIDC settings; the integration env overrides
    # service ports and explicit opt-in gates from the HomeNest configuration.
    for path in (ROOT / 'gd_Streamlit' / '.env', ROOT / '.env'):
        if path.is_file():
            command += ['--env-file', str(path)]
    return command + ['--project-name', 'real-estate-pipeline', '--file', str(ROOT / 'compose.yaml')]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('init-env', 'check', 'up', 'status', 'down', 'logs'))
    args = parser.parse_args(argv)
    if args.action == 'init-env':
        initialize_environment()
        return 0
    if args.action in {'check', 'up'}:
        from homenest.valuation.ml.export_runtime import verify_export
        verify_export()
    actions = {'check': ['config', '--quiet'], 'up': ['up', '-d', '--build'],
               'status': ['ps'], 'down': ['down'], 'logs': ['logs', '--tail', '80']}
    return subprocess.run(compose_command() + actions[args.action], cwd=ROOT,
                          creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0).returncode


if __name__ == '__main__':
    raise SystemExit(main())
