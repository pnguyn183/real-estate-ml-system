import json
import sys

import pytest

from processing import export_training_dataset


class FixtureMongoClient:
    def __init__(self, uri, records):
        self.uri = uri
        self.records = records
        self.closed = False

    def __getitem__(self, _name):
        return self

    def find(self, query, projection):
        assert isinstance(query, dict) and query
        assert projection == {'_id': 0}
        return iter(self.records)

    def close(self):
        self.closed = True


def test_export_screens_candidates_and_writes_integrity_report(tmp_path, monkeypatch, capsys):
    client = FixtureMongoClient('mongodb://fixture.test', [{'id': 'fixture-1', 'price_vnd': 10}])
    monkeypatch.setattr(export_training_dataset, 'MongoClient', lambda uri: client)
    monkeypatch.setattr(
        export_training_dataset,
        'filter_integrity_training_records',
        lambda records, *, source: (
            [{**next(iter(records)), 'integrity_listing_key': 'pipeline:fixture-1'}],
            {'scan_complete': True, 'input_records': 1, 'eligible_records': 1},
        ),
    )
    output = tmp_path / 'candidates.jsonl'
    report_path = tmp_path / 'integrity.json'
    monkeypatch.setattr(sys, 'argv', [
        'export_training_dataset.py',
        '--output', str(output),
        '--format', 'jsonl',
        '--integrity-report', str(report_path),
    ])

    export_training_dataset.main()

    row = json.loads(output.read_text(encoding='utf-8').strip())
    report = json.loads(report_path.read_text(encoding='utf-8'))
    assert row['integrity_listing_key'] == 'pipeline:fixture-1'
    assert report['scan_complete'] is True
    assert client.closed is True
    assert 'Exported 1 records' in capsys.readouterr().out


def test_export_writes_report_but_refuses_incomplete_screening(tmp_path, monkeypatch):
    client = FixtureMongoClient('mongodb://fixture.test', [{'id': 'fixture-1', 'price_vnd': 10}])
    monkeypatch.setattr(export_training_dataset, 'MongoClient', lambda uri: client)
    monkeypatch.setattr(
        export_training_dataset,
        'filter_integrity_training_records',
        lambda records, *, source: (
            [],
            {'scan_complete': False, 'input_records': 5001, 'eligible_records': 0},
        ),
    )
    output = tmp_path / 'blocked.jsonl'
    report_path = tmp_path / 'integrity.json'
    monkeypatch.setattr(sys, 'argv', [
        'export_training_dataset.py',
        '--output', str(output),
        '--format', 'jsonl',
        '--integrity-report', str(report_path),
    ])

    with pytest.raises(SystemExit, match='Integrity screening'):
        export_training_dataset.main()

    assert json.loads(report_path.read_text(encoding='utf-8'))['scan_complete'] is False
    assert not output.exists()
    assert client.closed is True
