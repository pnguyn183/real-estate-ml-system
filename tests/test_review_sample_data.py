"""Real detector acceptance cases and isolation of the fictional admin source."""

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from homenest.listings.listing_integrity_engine import scan_integrity
from homenest.listings.publication_visibility import is_public_listing
from homenest.review import review_sample_data as samples


NOW = '2026-11-11T09:00:00+07:00'


@pytest.fixture(scope='module')
def dataset():
    return samples.build_review_sample_dataset(NOW)


@pytest.fixture(scope='module')
def evaluation(dataset):
    return samples.evaluate_sample_dataset(dataset)


def test_dataset_is_reproducible_detailed_and_covers_different_property_markets(dataset):
    assert dataset == samples.build_review_sample_dataset(NOW)
    assert len(dataset['records']) == 63
    assert len(dataset['scenarios']) == 26
    assert len({row['province'] for row in dataset['records']}) >= 5
    assert {'Căn hộ', 'Nhà phố', 'Đất nền', 'Biệt thự'} <= {row['type'] for row in dataset['records']}
    assert sum(row['review_sample_record_role'] == 'market_comparable' for row in dataset['records']) == 12
    assert all(row.get('review_sample_scenario_id') for row in dataset['records'])
    assert all(row.get('sample_disclaimer') for row in dataset['records'])


@pytest.mark.parametrize('scenario_id', [f'S{index:02d}' for index in range(1, 27)])
def test_each_documented_scenario_matches_real_detector_output(evaluation, scenario_id):
    case = next(row for row in evaluation['scenarios'] if row['scenario_id'] == scenario_id)
    assert case['matches_expectation'], case
    assert all(case['checks'].values()), case


def test_negatives_and_ambiguous_bridge_are_not_merged(evaluation):
    groups = evaluation['engine_report']['groups']
    members = [{row['id'] for row in group['members']} for group in groups]
    for pair in ({910011,910012}, {910013,910014}, {910018,910019}, {910022,910023},
                 {910039,910040}, {910051,910052}, {910053,910055}):
        assert not any(pair <= group for group in members), pair
    bridge = [group for group in groups if group['kind'] == 'unresolved_bridge']
    assert any({910054,910055} == {row['id'] for row in group['members']} for group in bridge)


def test_bridge_navigation_searches_shared_middle_listing_to_show_both_groups(dataset, evaluation):
    scenario = next(row for row in dataset['scenarios'] if row['id'] == 'S23')
    ids = set(scenario['listing_ids'])
    members = [{row['id'] for row in group['members']} for group in evaluation['engine_report']['groups']
               if len(ids.intersection(row['id'] for row in group['members'])) >= 2]
    assert len(members) == 2
    assert set.intersection(*members) == {scenario['search_listing_id']} == {910054}


def test_groups_and_supporting_identity_signals_do_not_leak_across_scenarios(dataset, evaluation):
    from collections import defaultdict
    index = {str(row.get('id', row.get('source_listing_id'))):row for row in dataset['records']}
    for group in evaluation['engine_report']['groups']:
        assert len({index[str(row['id'])]['review_sample_scenario_id'] for row in group['members']}) == 1
    for field in ('contact','user_id','source_url'):
        values = defaultdict(set)
        for row in dataset['records']:
            if row.get(field):
                values[row[field]].add(row['review_sample_scenario_id'])
        assert all(len(scenarios) == 1 for scenarios in values.values()), field


def test_original_data_stays_private_and_never_authorizes_training(dataset):
    original = deepcopy(dataset)
    raw = scan_integrity(dataset['records'], now=datetime.fromisoformat(NOW))
    assert raw['groups'] == []
    assert all(not item['eligible'] and not item['base_eligible'] for item in raw['training_dispositions'].values())
    assert all(not is_public_listing(row) for row in dataset['records'])
    assert dataset == original


def test_analysis_projection_is_an_isolated_copy_and_reports_restore_training_exclusion(dataset, evaluation):
    original = deepcopy(dataset['records'])
    projected = samples.sample_analysis_records(original)
    assert all(is_public_listing(row) for row in projected)
    assert all('is_synthetic' not in row and row['_review_sample_dataset_id'] == samples.DATASET_ID for row in projected)
    projected[0]['description'] = 'Changed only the private analysis copy'
    assert original == dataset['records']
    report = evaluation['engine_report']
    assert report['summary']['training_eligible_count'] == 0
    assert all(not item['eligible'] and not item['base_eligible'] and 'isolated_sample_dataset' in item['reason_codes']
               for item in report['training_dispositions'].values())


def test_market_comparables_are_independent_of_selected_subject_and_compatible(dataset, evaluation):
    from homenest.review.unified_review import group_pair_dossier
    for subject_id in (910001,910003,910049):
        group = next(group for group in evaluation['engine_report']['groups'] if subject_id in {row['id'] for row in group['members']})
        dossier = group_pair_dossier(group, dataset['records'], generated_at=evaluation['engine_report']['generated_at'], sample_mode=True)
        case = dossier['pair_cases'][0]
        excluded = set(group['member_keys'])
        for side in ('left', 'right'):
            market = case[side + '_market']
            assert market['status'] == 'available' and market['sample_count'] >= 4
            assert all(row['key'] not in excluded for row in market['comparables'])
            assert all(row['type'] == case[side]['type'] and row['province'] == case[side]['province']
                       for row in market['comparables'])
        if subject_id == 910003:
            assert case['left_market']['outlier'] is False
            assert case['right_market']['outlier'] is True


def test_pure_report_evaluator_checks_current_evidence_without_mutating_it(dataset, evaluation):
    current = deepcopy(evaluation['engine_report'])
    first = next(iter(current['training_dispositions'].values()))
    first['eligible'] = first['base_eligible'] = True
    current['summary']['training_eligible_count'] = 1
    current['groups'] = [group for group in current['groups'] if not {910001,910002} <= {row['id'] for row in group['members']}]
    original = deepcopy(current)
    checked = samples.evaluate_sample_report(dataset, current)
    assert checked['matched_count'] == 25
    assert next(row for row in checked['scenarios'] if row['scenario_id'] == 'S01')['checks']['group_presence'] is False
    assert current == original
    assert checked['engine_report']['summary']['training_eligible_count'] == 0


def test_written_package_loads_independently_and_detects_stale_evaluation(tmp_path, monkeypatch):
    target = tmp_path / 'isolated-package'
    monkeypatch.setenv('HOMENEST_REVIEW_SAMPLE_DIR', str(target))
    result = samples.write_review_sample_dataset(now=NOW)
    loaded = samples.load_sample_dataset()
    assert result['matched_count'] == result['scenario_count'] == 26
    assert result['metadata']['record_count'] == len(loaded['records']) == 63
    assert samples.load_sample_scenarios() == loaded['scenarios']
    assert samples.load_sample_evaluation()['matched_count'] == 26
    assert {path.name for path in target.iterdir()} == {'properties.json','scenarios.json','metadata.json','expected_vs_observed.json','README.md'}
    assert list(target.glob('*.tmp')) == []
    records = samples.load_sample_records()
    records[0]['description'] = 'Admin edited the test package after generation'
    (target/'properties.json').write_text(json.dumps(records), encoding='utf-8')
    with pytest.raises(ValueError, match='cũ|khác dữ liệu'):
        samples.load_sample_evaluation()


def test_generator_refuses_live_catalog_paths_or_foreign_records(tmp_path, monkeypatch):
    monkeypatch.setenv('HOMENEST_DATA_DIR', str(tmp_path))
    sentinel = [{'id':1,'title':'Existing real listing'}]
    (tmp_path/'properties.json').write_text(json.dumps(sentinel), encoding='utf-8')
    with pytest.raises(ValueError, match='vận hành'):
        samples.write_review_sample_dataset(tmp_path, now=NOW)
    another = tmp_path/'foreign'
    another.mkdir()
    (another/'properties.json').write_text(json.dumps(sentinel), encoding='utf-8')
    with pytest.raises(ValueError, match='không được ghi đè'):
        samples.write_review_sample_dataset(another, now=NOW)
    assert json.loads((tmp_path/'properties.json').read_text()) == sentinel
    assert json.loads((another/'properties.json').read_text()) == sentinel


@pytest.mark.parametrize('change', [{'is_synthetic':False}, {'training_excluded':False}, {'publication_status':'published'},
                                   {'source_url':'https://real-listings.vn/tin/1'}, {'contact':'0912345678'}])
def test_analysis_projection_rejects_records_outside_labelled_private_sample_source(dataset, change):
    record = dict(dataset['records'][0], **change)
    with pytest.raises(ValueError):
        samples.sample_analysis_records([record])


def test_default_generation_time_is_not_in_future():
    before = datetime.now(timezone.utc)
    dataset = samples.build_review_sample_dataset()
    after = datetime.now(timezone.utc)
    generated = datetime.fromisoformat(dataset['metadata']['generated_at']).astimezone(timezone.utc)
    assert before.replace(microsecond=0) <= generated <= after


def test_command_checks_package_without_changing_data_or_environment(tmp_path, monkeypatch, capsys):
    from scripts.create_review_samples import main
    target = tmp_path/'package'
    samples.write_review_sample_dataset(target, now=NOW)
    originals = {path.name:path.read_bytes() for path in target.iterdir()}
    monkeypatch.setenv('HOMENEST_REVIEW_SAMPLE_DIR', 'untouched-value')
    assert main(['--check','--output',str(target)]) == 0
    assert '"matched_count": 26' in capsys.readouterr().out
    assert {path.name:path.read_bytes() for path in target.iterdir()} == originals
    assert samples.os.environ['HOMENEST_REVIEW_SAMPLE_DIR'] == 'untouched-value'
