"""Mapping of the verified model export into display data for the valuation UI."""
import json
import shutil
import tempfile
from pathlib import Path

import pytest

import homenest.valuation.ml.model_report as model_report
from homenest.valuation.ml.export_runtime import MODEL_SHA256, VERSION, export_root

EXPORT = export_root()
needs_export = pytest.mark.skipif(not (EXPORT / 'model' / 'metadata.json').is_file(),
                                  reason='model export is not present beside the project')


def card_with(**metrics):
    base = {'r2': 0.435, 'mae_vnd': 4.44e9, 'rmse_vnd': 1.29e10, 'mdape': 0.273}
    return {'metrics': {**base, **metrics},
            'residual_quantiles': {'p50': 1.67e9, 'p80': 4.58e9, 'p90': 8.75e9}}


@needs_export
def test_card_reads_real_export_metrics_and_checksum():
    card = model_report.load_model_card()
    assert card['available'] is True
    assert card['version'] == VERSION
    assert card['integrity']['status'] == 'verified'
    assert card['sha256'] == MODEL_SHA256
    assert card['sample_count'] == 5247
    assert (card['train_size'], card['test_size']) == (4197, 1050)
    assert card['metrics']['r2'] == pytest.approx(0.4350, abs=1e-4)
    assert card['metrics']['mdape'] == pytest.approx(0.2730, abs=1e-4)
    assert card['residual_quantiles']['p80'] == pytest.approx(4578125302.1, rel=1e-9)
    assert card['trained_at'] == '20/11/2026 16:20'
    # Embedding columns are summarized, not listed one by one.
    assert 'area_m2' in card['features']['numeric']
    assert not any(name.startswith('text_embedding_') for name in card['features']['numeric'])
    assert card['features']['text_embedding_dimensions'] == 32


@pytest.fixture
def scratch():
    with tempfile.TemporaryDirectory() as directory:
        yield Path(directory)


def test_missing_export_is_reported_instead_of_raising(scratch):
    card = model_report.load_model_card(scratch)
    assert card['available'] is False
    assert card['integrity']['status'] == 'missing'


@needs_export
def test_altered_export_is_flagged_as_checksum_mismatch(scratch):
    copy = scratch / 'export'
    shutil.copytree(EXPORT, copy, ignore=shutil.ignore_patterns('__pycache__'))
    metrics = copy / 'model' / 'metrics.json'
    data = json.loads(metrics.read_text(encoding='utf-8'))
    data['r2'] = 0.99
    metrics.write_text(json.dumps(data), encoding='utf-8')
    card = model_report.load_model_card(copy)
    assert card['integrity']['status'] == 'mismatch'
    assert 'metrics.json' in card['integrity']['message']


def test_current_model_quality_is_described_as_limited():
    summary = model_report.quality_summary(card_with())
    assert summary['grade'] == 'limited'
    assert '27%' in summary['headline'] and '44%' in summary['headline']
    assert 'không dùng làm căn cứ chốt giá' in summary['explanation']


@pytest.mark.parametrize('r2,mdape,grade', [(0.8, 0.10, 'good'), (0.6, 0.18, 'fair'),
                                            (0.8, 0.25, 'limited'), (0.3, 0.05, 'limited')])
def test_quality_grade_needs_both_metrics(r2, mdape, grade):
    assert model_report.quality_summary(card_with(r2=r2, mdape=mdape))['grade'] == grade


def test_quality_without_metrics_is_unknown():
    assert model_report.quality_summary({'metrics': {}})['grade'] == 'unknown'


def test_residual_interval_uses_p80_and_never_goes_negative():
    card = card_with()
    interval = model_report.residual_interval(10e9, card)
    assert interval['low'] == pytest.approx(10e9 - 4.58e9)
    assert interval['high'] == pytest.approx(10e9 + 4.58e9)
    assert interval['coverage'] == 80
    assert model_report.residual_interval(2e9, card)['low'] == 0.0
    assert model_report.residual_interval(None, card) is None
    assert model_report.residual_interval(5e9, {'residual_quantiles': {}}) is None


def test_input_coverage_lists_missing_fields_that_lower_confidence():
    coverage = model_report.input_coverage({'area': 80, 'type': 'Nhà phố', 'province_code': '79'})
    provided = {row['field'] for row in coverage['rows'] if row['provided']}
    assert provided == {'area_m2', 'property_type', 'province_slug'}
    assert 'Phường/xã' in coverage['missing_important']
    assert 'Số tầng' in coverage['missing_important']
    assert 'kém tin cậy' in coverage['note']
    assert 0 < coverage['score'] < 1


def test_input_coverage_prefers_the_fields_the_model_actually_used():
    used = ['area_m2', 'property_type', 'province_slug', 'ward_slug', 'bedroom_count',
            'floor_count', 'front_width_m', 'road_width_m']
    coverage = model_report.input_coverage({'area': 50}, features_used=used)
    assert coverage['missing_important'] == []
    assert 'đã được cung cấp' in coverage['note']


def test_zero_counts_do_not_count_as_supplied():
    coverage = model_report.input_coverage({'area': 50, 'type': 'Căn hộ', 'bedrooms': 0})
    row = next(row for row in coverage['rows'] if row['field'] == 'bedroom_count')
    assert row['provided'] is False


def test_method_comparison_keeps_each_source_and_sample_count():
    outcomes = {
        'ml': {'result': {'status': 'ml_prediction', 'price': 6e9, 'unit_price_vnd_m2': 75e6, 'sample_count': 0}},
        'basic': {'result': {'status': 'ok', 'price': 5e9, 'unit_price': 62.5e6, 'sample_count': 7,
                             'source': 'Danh mục tin chào bán công khai HomeNest'}},
        'micro': {'error': 'Chưa đủ dữ kiện vị trí.'},
    }
    table = model_report.method_comparison(outcomes)
    rows = {row['mode']: row for row in table['rows']}
    assert [row['mode'] for row in table['rows']] == ['ml', 'basic', 'micro']
    assert rows['ml']['price'] == 6e9 and 'model' in rows['ml']['note']
    assert rows['basic']['sample_count'] == 7
    assert rows['basic']['source'] == 'Danh mục tin chào bán công khai HomeNest'
    assert rows['micro']['status'] == 'error' and rows['micro']['price'] is None
    assert table['spread'] == pytest.approx(0.2)


def test_insufficient_result_shows_no_price():
    table = model_report.method_comparison({'basic': {'result': {'status': 'insufficient_data',
                                                                 'price': 123, 'sample_count': 0}}})
    assert table['rows'][0]['price'] is None
    assert table['rows'][0]['status'] == 'insufficient'
    assert table['spread'] is None


def listing(identifier, price, area, province='Thành phố Hồ Chí Minh', kind='Nhà phố', status='Bán'):
    return {'id': identifier, 'price': price, 'area': area, 'province': province, 'type': kind, 'status': status}


def test_distribution_uses_same_province_and_type_and_places_subject():
    records = [listing(i, (i + 1) * 1e9, 100) for i in range(6)]
    records += [listing(10, 9e9, 100, province='Thành phố Hà Nội'),
                listing(11, 9e9, 100, kind='Căn hộ'),
                listing(12, 9e9, 100, status='Cho thuê'),
                listing(13, 0, 100)]
    subject = {'type': 'Nhà phố', 'province': 'Thành phố Hồ Chí Minh'}
    result = model_report.price_distribution(records, subject, unit_price=35e6)
    assert result['count'] == 6 and result['enough'] is True
    assert result['scope'] == 'Thành phố Hồ Chí Minh'
    assert result['points'] == [10, 20, 30, 40, 50, 60]
    assert result['subject_unit_million'] == 35
    assert result['percentile'] == 50


def test_distribution_falls_back_to_national_scope_when_province_is_thin():
    records = [listing(1, 3e9, 100), listing(2, 4e9, 100, province='Thành phố Hà Nội')]
    result = model_report.price_distribution(records, {'type': 'Nhà phố', 'province': 'Thành phố Hồ Chí Minh'})
    assert result['scope'] == 'Cả nước'
    assert result['count'] == 2 and result['enough'] is False
    assert result['percentile'] is None


def test_distribution_reads_province_from_legacy_location():
    records = [{'id': i, 'price': 5e9, 'area': 100, 'location': 'Quận 7, TP.HCM', 'type': 'Căn hộ',
                'status': 'Bán'} for i in range(5)]
    result = model_report.price_distribution(records, {'type': 'Căn hộ', 'province': 'TP HCM'})
    assert result['count'] == 5 and result['scope'] != 'Cả nước'
