"""Run the HomeNest (Streamlit) frontend on the shared backend in docker-compose.yml.

Only the homenest-* services are started or removed here; the backend and the React
frontend (port 3000) keep being managed by docker-compose.yml / scripts/start_full.ps1.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path, PurePosixPath
import secrets
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'gd_Streamlit'))
from run_local import env_entries

HOMENEST_SERVICES = ('homenest-ml', 'homenest-api', 'homenest-web')
# Same files as scripts/start_full.ps1, plus the HomeNest overlay.
COMPOSE_FILES = ('docker-compose.yml', 'docker-compose.full.yml', 'docker-compose.homenest.yml')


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


def prepare_export(target=None):
    """Unpack the backend's export archive for HomeNest and verify the pinned checksums.

    The archive model-export/<name>.zip is byte-exact; the checked-out directory beside it
    has git-normalized line endings and cannot match the pins. Nothing in model-export/ is
    modified; the copy goes to gd_Streamlit/runtime/ (ignored by git).
    """
    from homenest.valuation.ml.export_runtime import EXPORT_NAME, extracted_export_dir, verify_export
    target = Path(target or extracted_export_dir())
    try:
        return verify_export(target)
    except RuntimeError:
        pass
    staging = target.with_name(f'.{target.name}.partial')
    shutil.rmtree(staging, ignore_errors=True)
    with zipfile.ZipFile(ROOT / 'model-export' / f'{EXPORT_NAME}.zip') as archive:
        for member in archive.infolist():
            parts = PurePosixPath(member.filename).parts
            if (member.is_dir() or len(parts) < 2 or parts[0] != EXPORT_NAME
                    or '..' in parts or '__pycache__' in parts):
                continue
            destination = staging.joinpath(*parts[1:])
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(archive.read(member))
    metadata = verify_export(staging)
    shutil.rmtree(target, ignore_errors=True)
    staging.rename(target)
    return metadata


def compose_command():
    command = ['docker', 'compose']
    # Keep the user's optional mail/OIDC settings; the integration env overrides
    # service ports and explicit opt-in gates from the HomeNest configuration.
    for path in (ROOT / 'gd_Streamlit' / '.env', ROOT / '.env'):
        if path.is_file():
            command += ['--env-file', str(path)]
    # No --project-name: Compose derives the same project as docker-compose.yml, so
    # HomeNest joins the running backend network and MongoDB instead of a copy.
    for name in COMPOSE_FILES:
        if (ROOT / name).is_file():
            command += ['--file', str(ROOT / name)]
    return command


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('init-env', 'export', 'check', 'up', 'status', 'down', 'logs'))
    args = parser.parse_args(argv)
    if args.action == 'init-env':
        initialize_environment()
        return 0
    if args.action in {'export', 'check', 'up'}:
        version = prepare_export()['version']
        print(f'Verified model export {version} for HomeNest.')
        if args.action == 'export':
            return 0
    # up/down/logs are limited to HomeNest; `up` may only start its MongoDB dependency.
    actions = {'check': ['config', '--quiet'], 'up': ['up', '-d', '--build', *HOMENEST_SERVICES],
               'status': ['ps'], 'down': ['rm', '--stop', '--force', *HOMENEST_SERVICES],
               'logs': ['logs', '--tail', '80', *HOMENEST_SERVICES]}
    return subprocess.run(compose_command() + actions[args.action], cwd=ROOT,
                          creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0).returncode


if __name__ == '__main__':
    raise SystemExit(main())
