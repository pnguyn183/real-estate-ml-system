"""Run matching API/web code together and reload the owned API after edits."""
import json
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from urllib.parse import urlsplit, urlunsplit

from filelock import FileLock, Timeout


LOCAL_AUTH_VARIABLES = frozenset({
    'AUTH_JWT_SECRET', 'AUTH_OIDC_ISSUER', 'AUTH_OIDC_METADATA_URL',
    'AUTH_OIDC_CLIENT_ID', 'AUTH_ADMIN_GROUPS', 'AUTH_MANAGER_GROUPS',
    'AUTH_ADMIN_EMAILS', 'AUTH_MANAGER_EMAILS', 'AUTH_SECRET_KEY',
})
LOCAL_DEPLOYMENT_SECRET_VARIABLES = frozenset({'GRAFANA_ADMIN_PASSWORD'})
LOCAL_REVIEW_VARIABLES = frozenset({
    'MONGO_URI', 'MONGO_DB', 'MONGO_FEATURE_COLLECTION', 'TAVILY_API_KEY',
    'HOMENEST_GRAPH_URL', 'HOMENEST_GRAPH_USER', 'HOMENEST_GRAPH_PASSWORD',
})
LOCAL_MAIL_VARIABLES = frozenset({
    'HOMENEST_GMAIL_ENABLED', 'HOMENEST_GMAIL_SENDER',
    'HOMENEST_GMAIL_APP_PASSWORD', 'HOMENEST_FEEDBACK_ADMIN_EMAIL',
})
LOCAL_API_VARIABLES = frozenset({'VALUATION_API_URL', 'ML_PREDICTION_API_URL',
    'HOMENEST_ML_SERVICE_TOKEN', 'HOMENEST_MODEL_EXPORT_DIR', 'MODEL_PATH', 'HOMENEST_DATA_DIR'})


def env_entries(content):
    """Read the simple dotenv values used by our template without executing it."""
    entries = {}
    for index, line in enumerate(content.splitlines()):
        stripped = line.strip()
        if not stripped or stripped.startswith('#') or '=' not in stripped:
            continue
        name, value = stripped.split('=', 1)
        name = name.removeprefix('export ').strip()
        if name not in (LOCAL_AUTH_VARIABLES | LOCAL_DEPLOYMENT_SECRET_VARIABLES
                        | LOCAL_REVIEW_VARIABLES | LOCAL_MAIL_VARIABLES | LOCAL_API_VARIABLES):
            continue
        if name in entries:
            raise RuntimeError(f'{name} xuất hiện nhiều lần trong .env; hãy giữ một dòng cấu hình.')
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        else:
            value = value.split(' #', 1)[0].rstrip()
        entries[name] = (index, value)
    return entries


def validate_local_auth_secret(value, name='AUTH_JWT_SECRET'):
    if len(value.encode('utf-8')) < 32:
        raise RuntimeError(
            f'{name} phải có ít nhất 32 byte. '
            'Chạy python run_local.py --init-env để tạo khóa còn thiếu hoặc thay CHANGE_ME.'
        )


def initialize_local_env(root):
    """Create missing local config/key while preserving an existing signing key."""
    env_file = root / '.env'
    content = (env_file if env_file.exists() else root / '.env.example').read_text(encoding='utf-8-sig')
    entries = env_entries(content)
    required_secrets = ('AUTH_JWT_SECRET', 'AUTH_SECRET_KEY', 'GRAFANA_ADMIN_PASSWORD', 'HOMENEST_ML_SERVICE_TOKEN')
    replacements = {}
    for name in required_secrets:
        current = entries.get(name)
        if current and current[1] not in {'', 'CHANGE_ME'}:
            validate_local_auth_secret(current[1], name)
        else:
            replacements[name] = (current[0] if current else None, secrets.token_urlsafe(48))
    if not replacements:
        return False
    lines = content.splitlines(keepends=True)
    for name, (index, value) in replacements.items():
        setting = f'{name}={value}\n'
        if index is not None:
            lines[index] = setting
        else:
            if lines and not lines[-1].endswith(('\n', '\r')):
                lines[-1] += '\n'
            lines.append(setting)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=root,
                                         prefix='.env-', delete=False) as output:
            temporary = Path(output.name)
            output.write(''.join(lines))
        os.replace(temporary, env_file)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return True


def load_local_auth_secret(root, *, required=True):
    env_file = root / '.env'
    if env_file.is_file():
        for name, (_, value) in env_entries(env_file.read_text(encoding='utf-8-sig')).items():
            # An explicit terminal setting wins, including a deliberately empty one.
            os.environ.setdefault(name, value)
    from homenest.graph.graph_store import load_graph_environment
    load_graph_environment(root / '.env.graph-demo')
    if required:
        validate_local_auth_secret(os.environ.get('AUTH_JWT_SECRET', ''))


def validate_backend_contract(payload):
    if not isinstance(payload, dict) or payload.get('service') != 'homenest-valuation':
        raise RuntimeError('Địa chỉ API đang trỏ tới dịch vụ khác HomeNest. '
                           'Kiểm tra VALUATION_API_URL rồi chạy lại run_local.py.')
    capabilities = payload.get('capabilities')
    if (not isinstance(capabilities, dict)
            or any(capabilities.get(name) is not True
                   for name in ('account_settings', 'recommendation_preferences',
                                'micro_location_valuation', 'national_price_agent',
                                'listing_integrity_automation', 'unified_listing_review'))):
        raise RuntimeError('API đang chạy phiên bản cũ, chưa hỗ trợ đầy đủ hồ sơ, gợi ý và Agent kiểm tra tin trùng tự động. '
                           'Dừng API cũ, cập nhật mã nguồn và chạy lại run_local.py. '
                           'Kiểm tra VALUATION_API_URL nếu dùng API riêng.')


def wait_for_backend(base_url, process=None, *, expected_instance=None):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            raise RuntimeError(f'API không khởi động được tại {base_url}. Kiểm tra thông báo lỗi trong terminal.')
        try:
            with urllib.request.urlopen(base_url + '/health', timeout=1) as response:
                body = response.read(65537)
            if len(body) > 65536:
                raise ValueError('Invalid health response')
            payload = json.loads(body)
        except OSError:
            time.sleep(.5)
            continue
        except ValueError as error:
            raise RuntimeError('Địa chỉ API không trả về trạng thái HomeNest hợp lệ. '
                               'Kiểm tra VALUATION_API_URL rồi chạy lại run_local.py.') from error
        validate_backend_contract(payload)
        if expected_instance is not None and payload.get('instance_id') != expected_instance:
            raise RuntimeError('Cổng API đang do một phiên khác sử dụng. Hãy dùng phiên đang chạy hoặc dừng phiên đó trước khi chạy lại.')
        if process is not None and process.poll() is not None:
            raise RuntimeError('API vừa dừng trong lúc khởi động. Giao diện chưa được mở; kiểm tra lỗi backend trong terminal.')
        return
    if process is None:
        raise RuntimeError('Chưa kết nối được API riêng đã cấu hình. Hãy khởi động API đó hoặc '
                           'bỏ --external-api / cấu hình VALUATION_API_URL của API riêng để trình chạy mở cả API và giao diện.')
    raise RuntimeError('Chưa kết nối được API HomeNest do trình chạy tạo. Kiểm tra thông báo khởi động backend trong terminal rồi chạy lại.')


def backend_source_signature(root):
    """Watch backend source packages and root modules, never data or uploads."""
    signature = []
    paths = list(root.glob('*.py'))
    for package_name in ('homenest', 'shared_data'):
        package_root = root / package_name
        if package_root.is_dir():
            paths.extend(package_root.rglob('*.py'))
    for path in sorted(paths):
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        if path.is_file():
            signature.append((path.relative_to(root).as_posix(), info.st_mtime_ns, info.st_size))
    return tuple(signature)


def stop_owned_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def ensure_port_available(port, label):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(.5)
        if probe.connect_ex(('127.0.0.1', port)) == 0:
            raise RuntimeError(f'Cổng {label} {port} đang được sử dụng. Dùng phiên đã chạy hoặc dừng phiên cũ trước; '
                               'nếu đổi cổng giao diện, dùng --server.port với một cổng trống.')


def write_runner_state(root, phase, web_port):
    directory = root / 'runtime'
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / 'homenest-local.json'
    pending = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory,
                                         prefix='.homenest-local-', delete=False) as output:
            pending = Path(output.name)
            json.dump({'phase': phase, 'web_port': web_port, 'runner_pid': os.getpid()}, output)
        os.replace(pending, target)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


@contextmanager
def runner_guard(root):
    directory = root / 'runtime'
    directory.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(directory / 'homenest-local.lock'))
    try:
        lock.acquire(timeout=0)
    except Timeout:
        try:
            state = json.loads((directory / 'homenest-local.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            state = {}
        port = state.get('web_port') if isinstance(state, dict) else None
        if (isinstance(state, dict) and state.get('phase') == 'running'
                and type(port) is int and 1 <= port <= 65535):
            print(f'HomeNest đã có phiên đang chạy. Mở http://127.0.0.1:{port}', flush=True)
        else:
            print('Một phiên HomeNest đang khởi động hoặc đang dừng. Hãy chờ phiên đó hoàn tất.', flush=True)
        yield False
        return
    try:
        yield True
    finally:
        try:
            (directory / 'homenest-local.json').unlink(missing_ok=True)
        finally:
            lock.release()


def frontend_arguments(arguments):
    arguments = list(arguments)
    # 8502 keeps HomeNest beside the React demo (3000) and the backend API (8000).
    port = os.environ.get('STREAMLIT_SERVER_PORT', '8502')
    explicit = False
    for index, argument in enumerate(arguments):
        if argument == '--server.port':
            if index + 1 >= len(arguments):
                raise ValueError('Thiếu số cổng sau --server.port.')
            port, explicit = arguments[index + 1], True
        elif argument.startswith('--server.port='):
            port, explicit = argument.split('=', 1)[1], True
    try:
        port = int(port)
        if not 1 <= port <= 65535:
            raise ValueError('Invalid port')
    except (ValueError, TypeError) as error:
        raise ValueError('Cổng giao diện phải là số từ 1 đến 65535.') from error
    if not explicit:
        arguments.extend(['--server.port', str(port)])
    return arguments, port


def _available_local_port(preferred, label, *, excluded=()):
    for candidate in range(preferred, min(preferred + 100, 65536)):
        if candidate in excluded:
            continue
        try:
            ensure_port_available(candidate, label)
        except RuntimeError:
            continue
        return candidate
    raise RuntimeError(f'Chưa tìm được cổng trống cho {label} từ {preferred}. '
                       'Dừng phiên cũ hoặc chọn cổng khác trước khi chạy lại.')


def select_local_endpoints(base_url, frontend_args, web_port, *, managed_backend,
                           web_port_explicit=False):
    """Select both endpoints before spawning; explicit user settings stay strict."""
    selected_web = web_port
    if web_port_explicit:
        ensure_port_available(web_port, 'giao diện')
    else:
        selected_web = _available_local_port(web_port, 'giao diện')
    arguments = []
    index = 0
    while index < len(frontend_args):
        value = frontend_args[index]
        if value == '--server.port':
            index += 2
            continue
        if not value.startswith('--server.port='):
            arguments.append(value)
        index += 1
    arguments.extend(['--server.port', str(selected_web)])
    if selected_web != web_port:
        print(f'Cổng giao diện {web_port} đang bận; HomeNest dùng cổng {selected_web}.', flush=True)
    if managed_backend:
        parsed = urlsplit(base_url)
        preferred_api = parsed.port or 8000
        selected_api = _available_local_port(preferred_api, 'API', excluded={selected_web})
        if selected_api != preferred_api:
            print(f'Cổng API {preferred_api} đang bận hoặc dành cho giao diện; '
                  f'HomeNest dùng API riêng tại cổng {selected_api}.', flush=True)
            base_url = urlunsplit((parsed.scheme, f'{parsed.hostname}:{selected_api}', '', '', ''))
    return base_url, arguments, selected_web


def wait_for_web(port, process):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError('Giao diện không khởi động được. Kiểm tra cổng giao diện và thông báo trong terminal.')
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/_stcore/health', timeout=1) as reply:
                reply.read(64)
        except OSError:
            time.sleep(.5)
            continue
        if process.poll() is not None:
            raise RuntimeError('Giao diện vừa dừng trong lúc khởi động. Hãy kiểm tra thông báo trong terminal.')
        return
    raise RuntimeError('Giao diện chưa khởi động xong sau 30 giây. Kiểm tra thông báo trong terminal.')


def start_backend(root, base_url):
    parsed = urlsplit(base_url)
    port = parsed.port
    if (parsed.scheme != 'http' or parsed.hostname not in {'127.0.0.1', 'localhost'}
            or port is None or parsed.path or parsed.query or parsed.fragment
            or parsed.username is not None or parsed.password is not None):
        raise ValueError('API do trình chạy quản lý cần địa chỉ HTTP local và cổng hợp lệ.')
    ensure_port_available(port, 'API')
    instance = secrets.token_urlsafe(24)
    backend = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'api:app',
                                '--host', '127.0.0.1', '--port', str(port)], cwd=root,
                               env={**os.environ, 'HOMENEST_RUN_INSTANCE': instance})
    try:
        wait_for_backend(base_url, backend, expected_instance=instance)
    except BaseException:
        stop_owned_process(backend)
        raise
    return backend


def main():
    for output in (sys.stdout, sys.stderr):
        if hasattr(output, 'reconfigure'):
            output.reconfigure(encoding='utf-8')
    root = Path(__file__).resolve().parent
    if sys.argv[1:] == ['--init-env']:
        changed = initialize_local_env(root)
        print('Đã tạo các khóa dịch vụ trong .env.' if changed
              else 'Giữ nguyên các khóa dịch vụ hợp lệ trong .env.')
        return 0
    load_local_auth_secret(root, required=False)
    from homenest.integrations.api_client import api_base_url
    base_url = api_base_url()
    arguments = list(sys.argv[1:])
    external_api = '--external-api' in arguments
    provided_args = [argument for argument in arguments if argument != '--external-api']
    frontend_args, web_port = frontend_arguments(provided_args)
    web_port_explicit = ('STREAMLIT_SERVER_PORT' in os.environ or
        any(argument == '--server.port' or argument.startswith('--server.port=') for argument in provided_args))
    # A copied default local URL in .env must not disable local startup. Only
    # an explicit external mode or another API address selects a separate API.
    managed_backend = not external_api and base_url in {'http://127.0.0.1:8000', 'http://localhost:8000'}
    with runner_guard(root) as owned:
        if not owned:
            return 0
        if managed_backend:
            validate_local_auth_secret(os.environ.get('AUTH_JWT_SECRET', ''))
        base_url, selected_frontend_args, web_port = select_local_endpoints(
            base_url, frontend_args, web_port, managed_backend=managed_backend,
            web_port_explicit=web_port_explicit)
        return run_services(root, base_url, managed_backend, selected_frontend_args, web_port)


def run_services(root, base_url, managed_backend, frontend_args, web_port):
    children = []
    try:
        ensure_port_available(web_port, 'giao diện')
        write_runner_state(root, 'starting', web_port)
        signature = backend_source_signature(root)
        if managed_backend:
            backend = start_backend(root, base_url)
            children.append(backend)
        else:
            wait_for_backend(base_url)
        frontend = subprocess.Popen([sys.executable, '-m', 'streamlit', 'run', 'web.py',
                                     '--server.address', '127.0.0.1', *frontend_args], cwd=root,
                                    env={**os.environ, 'VALUATION_API_URL': base_url})
        children.append(frontend)
        wait_for_web(web_port, frontend)
        write_runner_state(root, 'running', web_port)
        print(f'HomeNest Streamlit sẵn sàng tại http://127.0.0.1:{web_port}', flush=True)
        print(f'API HomeNest: {base_url}', flush=True)
        while frontend.poll() is None:
            if managed_backend:
                if backend.poll() is not None:
                    raise RuntimeError('API đã dừng. Kiểm tra thông báo lỗi trong terminal rồi chạy lại run_local.py.')
                updated = backend_source_signature(root)
                if updated != signature:
                    print('Mã nguồn đã thay đổi; đang tải lại API HomeNest...', flush=True)
                    stop_owned_process(backend)
                    children.remove(backend)
                    backend = start_backend(root, base_url)
                    children.append(backend)
                    signature = updated
            time.sleep(0.5)
        return frontend.returncode
    except KeyboardInterrupt:
        return 0
    finally:
        for child in reversed(children):
            stop_owned_process(child)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (RuntimeError, ValueError, OSError) as error:
        print(f'HomeNest: {error}', file=sys.stderr, flush=True)
        sys.exit(1)
