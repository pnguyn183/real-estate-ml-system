"""Run the existing ML API with only the verified export's inference modules."""
from pathlib import Path
import os
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# HomeNest's model-serving API (modeling/api.py, modeling/auth.py with the service key and
# pinned-export checks) lives in ml_service/; the backend's own ../modeling stays untouched.
# HOMENEST_PIPELINE_DIR overrides the location.
PIPELINE = Path(os.environ.get('HOMENEST_PIPELINE_DIR') or ROOT / 'ml_service')
if (PIPELINE / 'modeling' / 'api.py').is_file():
    sys.path.insert(1, str(PIPELINE))

from homenest.valuation.ml.export_runtime import configured_model_path, export_root, verify_export


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8010)
    parser.add_argument('--check', action='store_true', help='Verify, load and predict without serving')
    parser.add_argument('--report', type=Path, help='Optional UTF-8 JSON evidence file for --check')
    args = parser.parse_args()
    from run_local import env_entries
    config = ROOT / '.env'
    if config.is_file():
        for name, (_, value) in env_entries(config.read_text(encoding='utf-8-sig')).items():
            os.environ.setdefault(name, value)
    if args.check:
        import secrets
        os.environ.setdefault('AUTH_SECRET_KEY', secrets.token_urlsafe(48))
    verify_export()
    if configured_model_path() != export_root() / 'model/price_model.joblib':
        raise RuntimeError('MODEL_PATH must select the pinned export artifact')
    # Namespace packages retain their original names used by joblib references.
    # This path change is confined to this process; pipeline files stay intact.
    sys.path.insert(0, str(export_root() / 'src'))
    from modeling import api
    if args.check:
        import json
        import platform
        import importlib.metadata
        model = api.get_model()
        sample = json.loads((export_root() / 'sample_input.json').read_text(encoding='utf-8'))
        prediction = model.predict(sample)
        report = {'version': model.metadata['version'], 'model_path': str(api.MODEL_PATH),
            'sha256': api._model_metadata['artifact_sha256'], 'python': platform.python_version(),
            'dependencies': {n: importlib.metadata.version(n) for n in ('numpy', 'pandas', 'scikit-learn', 'joblib')},
            'observed_categories': api._model_metadata.get('observed_categories'),
            'prediction': prediction}
        serialized = json.dumps(report, ensure_ascii=True, indent=2)
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(serialized + '\n', encoding='utf-8')
        print(serialized)
    else:
        import socket
        import uvicorn
        with socket.socket() as probe:
            if probe.connect_ex((args.host, args.port)) == 0:
                # Usually the Docker pipeline's own API (real_estate_api) publishes this port; HomeNest
                # would then talk to a service that does not know its key and every ML valuation fails.
                raise SystemExit(
                    f'Cổng {args.port} đang bị chương trình khác dùng (thường là container real_estate_api '
                    'của Docker). Hãy dừng container đó, hoặc chạy với --port 8011 và đặt '
                    'ML_PREDICTION_API_URL=http://127.0.0.1:8011 cho HomeNest.')
        uvicorn.run(api.app, host=args.host, port=args.port)


if __name__ == '__main__':
    main()
