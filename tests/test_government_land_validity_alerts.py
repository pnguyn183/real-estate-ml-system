from datetime import datetime, timedelta, timezone

from homenest.government_land.government_land_store import LEGAL_CHECK_MAX_DAYS, validity_alerts

NOW = datetime(2026, 12, 18, tzinfo=timezone.utc)


class _Store:
    def __init__(self, documents):
        self.documents = documents

    def list_documents(self):
        return self.documents


def _doc(checked_days_ago, *, status='active', legal='current', number='87/2025/NQ-HĐND'):
    checked = NOW - timedelta(days=checked_days_ago)
    return {'id': number, 'status': status, 'metadata': {'document_number': number},
            'verification': {'legal_status': legal, 'checked_at': checked.isoformat()}}


def test_warns_a_week_before_the_agent_stops_using_a_table():
    soon = validity_alerts(_Store([_doc(LEGAL_CHECK_MAX_DAYS - 5)]), now=NOW)
    assert len(soon) == 1 and not soon[0]['lapsed'] and 4 < soon[0]['days_left'] <= 5
    assert validity_alerts(_Store([_doc(3)]), now=NOW) == []


def test_lapsed_or_doubtful_tables_are_reported_and_inactive_ones_ignored():
    lapsed = validity_alerts(_Store([_doc(LEGAL_CHECK_MAX_DAYS + 1)]), now=NOW)
    assert lapsed[0]['lapsed'] is True
    assert validity_alerts(_Store([_doc(1, legal='amended')]), now=NOW)[0]['lapsed'] is True
    assert validity_alerts(_Store([_doc(LEGAL_CHECK_MAX_DAYS + 1, status='staged')]), now=NOW) == []
