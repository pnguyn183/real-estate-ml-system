"""Verify the user-supplied export before importing its executable Python/pickle."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from homenest.paths import PROJECT_ROOT

VERSION = '20261120_092027'
EXPORT_NAME = 'real-estate-price-model-' + VERSION
MODEL_SHA256 = '9c21a695703e21bc1411b2f50dfd870a4d21c51bf8dae716350d486d64f6c766'
# Trust is pinned in application code, not inferred from a replaceable manifest.
TRUSTED_FILES = {
    'model/price_model.joblib': MODEL_SHA256,
    'model/metadata.json': 'dfb9b7d7e57c42cb224f4041e865967ddcc43a07ba952763af25552f1cc0e23e',
    'model/metrics.json': '8bea8cea9cea430036cb442b4075e62fe43781ad6afb0ae3a65de0cb124688bb',
    'requirements.txt': '2fa8b0d34594920ea7c30288d31331acc6e86a1f950460211c34f12ed90631d6',
    'sample_input.json': '707e17b1bc187751f518ce737004c932e58e764d9b58d11c0bf0da434147a265',
    'README.md': '642a3ecf31d7f8460401c952e0fcb01f1ee36720811044d9e2f90f5bdca5d96c',
    'src/agents/__init__.py': '4c60fde85507d893da520e1135c76d22d6617a867d3db6f76732c65ed8e5df3c',
    'src/agents/safety.py': '42a2cfd1504581a1b3254a6e27d0f2ec362ef15e75d9299a9611e35566b8b509',
    'src/modeling/predict_price.py': '2eea777f0f2983e4e88f0388a561def83c0c3f5b6afdf50ec208a0d5d48643a4',
    'src/modeling/price_model.py': '83d7ae532fdebac7398a88c228b58cc5f9d1a672c0babef7313f6ba86e939bc3',
    'src/processing/feature_engineering.py': '695d4bc7525a48738735c44eda9f531edac788837501e9f2a758298abd312ef9',
    'src/processing/price_anomaly.py': 'e74002d43e849bb4723253fea8f9bab84613d5ede93a1cae9d452db92f40723f',
    'src/processing/text_enrichment.py': 'b497a997bfb79d4e98610559efe89ac310394a628a857c38ba89dd1ede23cafb',
    'src/utils/logging_utils.py': 'f602d2dfbd4f332502d1b815b154c10f08f8a41cfd4cf572243d0080f42743a5',
}


def extracted_export_dir():
    """Byte-exact export unpacked from the backend archive by scripts/run_system.py.

    Git normalizes line endings in ../model-export/<name>/, so only the archive next to it
    reproduces the pinned bytes; the checked-out directory remains the fallback.
    """
    return PROJECT_ROOT / 'runtime' / 'model-export' / EXPORT_NAME


def export_root():
    configured = os.environ.get('HOMENEST_MODEL_EXPORT_DIR')
    if configured:
        return Path(configured).resolve()
    extracted = extracted_export_dir()
    return (extracted if extracted.is_dir() else PROJECT_ROOT.parent / 'model-export' / EXPORT_NAME).resolve()


def configured_model_path():
    return Path(os.environ.get('MODEL_PATH', export_root() / 'model/price_model.joblib')).resolve()


def verify_export(root=None):
    root = Path(root or export_root()).resolve()
    for name, expected in TRUSTED_FILES.items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise RuntimeError(f'Export file missing or outside trusted directory: {name}')
        with path.open('rb') as handle:
            actual = hashlib.file_digest(handle, 'sha256').hexdigest()
        if actual != expected:
            raise RuntimeError(f'Export SHA-256 mismatch: {name}')
    metadata = json.loads((root / 'model/metadata.json').read_text(encoding='utf-8'))
    if metadata.get('version') != VERSION:
        raise RuntimeError('Unexpected export model version')
    return metadata


def verify_loaded_model(model, module_file):
    metadata = verify_export()
    if Path(module_file).resolve() != export_root() / 'src/modeling/price_model.py':
        raise RuntimeError('Run scripts/run_export_ml.py to preserve exported inference imports')
    if model.metadata != metadata:
        raise RuntimeError('Embedded metadata does not match the verified export')
    from modeling.price_model import NUMERIC_FEATURES, CATEGORICAL_FEATURES, TEXT_FEATURE
    schema = metadata['feature_schema']
    if (schema['numeric'] != NUMERIC_FEATURES or schema['categorical'] != CATEGORICAL_FEATURES
            or schema['text'] != TEXT_FEATURE):
        raise RuntimeError('Export feature schema is incompatible')
    return metadata
