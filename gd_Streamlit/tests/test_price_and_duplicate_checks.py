"""Price entry sanity, market check on submissions, and duplicates without house numbers."""
import copy
from itertools import combinations
import random

from homenest.integrity import engine
from homenest.integrity.engine import scan_integrity
from homenest.listings.price_input import (default_unit, format_vnd, price_problem, price_summary,
                                           to_vnd)
from homenest.publication.market_check import market_check


# ---- (a) units and readable amounts ----
def test_amount_and_unit_become_vnd_and_read_back_naturally():
    assert to_vnd(7.8, 'tỷ') == 7_800_000_000
    assert to_vnd(15, 'triệu') == 15_000_000
    assert to_vnd(None, 'tỷ') == 0
    assert format_vnd(7_800_000_000) == '7,8 tỷ'
    assert format_vnd(1_234_500_000_000) == '1.234,5 tỷ'
    assert format_vnd(86_666_667) == '86,7 triệu'
    assert price_summary(7_800_000_000, 90, 'Bán') == '= 7,8 tỷ · 86,7 triệu/m²'
    assert price_summary(15_000_000, 50, 'Cho thuê', 'month') == '= 15 triệu/tháng · 300.000 đ/m²/tháng'
    assert default_unit(0, 'Bán') == 'tỷ' and default_unit(0, 'Cho thuê') == 'triệu'
    assert default_unit(950_000_000, 'Bán') == 'triệu'


# ---- (b) impossible prices are stopped in the form ----
def test_typing_mistakes_are_caught_but_real_prices_pass():
    assert price_problem(7, 90, 'Bán') is not None                  # "7,8" typed with unit "đồng"
    assert price_problem(780_000_000_000, 90, 'Bán') is not None    # two zeros too many
    assert price_problem(7_800_000_000, 90, 'Bán') is None
    assert price_problem(300_000_000, 2_000, 'Bán') is None         # cheap rural land is real
    assert price_problem(15_000_000, 50, 'Cho thuê', 'month') is None
    assert price_problem(15_000_000_000, 50, 'Cho thuê', 'month') is not None
    assert price_problem(500_000, 30, 'Cho thuê', 'day') is None


# ---- (c) submissions are compared with the live catalogue ----
def _catalog(count=8, unit=80_000_000):
    return [{'id': i, 'status': 'Bán', 'type': 'Nhà phố', 'price': unit * 90, 'area': 90,
             'province': 'Thành phố Hồ Chí Minh', 'ward': 'Phường Tân Sơn Nhất', 'user_id': f'u{i}'}
            for i in range(count)]


def _subject(price):
    return {'id': 999, 'status': 'Bán', 'type': 'Nhà phố', 'price': price, 'area': 90,
            'province': 'Thành phố Hồ Chí Minh', 'ward': 'Phường Tân Sơn Nhất', 'user_id': 'owner'}


def test_market_check_flags_far_off_prices_only():
    normal = market_check(_subject(7_500_000_000), _catalog(), use_model=False)
    assert normal['status'] == 'ok' and normal['catalog']['sample_count'] == 8
    assert normal['catalog']['scope'] == 'phường/xã'
    high = market_check(_subject(780_000_000_000), _catalog(), use_model=False)
    assert high['status'] == 'unusual' and 'cao hơn' in high['flags'][0]
    low = market_check(_subject(300_000_000), _catalog(), use_model=False)
    assert low['status'] == 'unusual' and 'thấp hơn' in low['flags'][0]


def test_market_check_needs_enough_peers_and_ignores_own_listings():
    assert market_check(_subject(7_500_000_000), _catalog(3), use_model=False)['status'] == 'no_reference'
    own = [{**row, 'user_id': 'owner'} for row in _catalog()]
    assert market_check(_subject(7_500_000_000), own, use_model=False)['status'] == 'no_reference'


# ---- (d) duplicates of crawled listings (no house number, photo or phone) ----
BASE = {'id': 1, 'title': 'Bán nhà 3 tầng hẻm xe hơi Bành Văn Trân 90m2', 'type': 'Nhà phố', 'status': 'Bán',
        'price': 7_800_000_000, 'area': 90.0, 'province': 'Thành phố Hồ Chí Minh',
        'ward': 'Phường Tân Sơn Nhất', 'ward_code': '26968', 'street': 'Đường Bành Văn Trân',
        'location': 'Đường Bành Văn Trân, Phường Tân Sơn Nhất, Hồ Chí Minh',
        'description': 'Chủ nhà cần bán gấp căn nhà hẻm xe hơi, 3 tầng, sổ hồng riêng, khu dân cư yên tĩnh.',
        'source': 'alonhadat', 'source_url': 'https://alonhadat.com.vn/tin-1.html', 'market_reference': True}


def _copy(**changes):
    record = copy.deepcopy(BASE)
    record.update(id=2, source='homedy', source_url='https://homedy.com/tin-9.html', **changes)
    return record


def test_same_property_on_two_sites_is_flagged_for_review():
    for variant in (_copy(), _copy(price=7_600_000_000, title='Cần bán gấp nhà 3 tầng hẻm xe hơi Bành Văn Trân 90m2'),
                    _copy(area=91.0)):
        report = scan_integrity([BASE, variant])
        assert report['summary']['group_count'] == 1, variant
        assert 'similar_listing_same_area' in report['groups'][0]['pairs'][0]['codes'] \
            if 'pairs' in report['groups'][0] else True


def test_different_price_or_place_is_not_a_duplicate():
    assert scan_integrity([BASE, _copy(price=6_200_000_000)])['summary']['group_count'] == 0
    assert scan_integrity([BASE, _copy(ward='Phường Bến Thành', ward_code='26740', street='Đường Lê Lợi')]
                          )['summary']['group_count'] == 0
    template = _copy(title='Bán nhà 3 tầng hẻm xe hơi Phạm Văn Đồng 90m2', street='Đường Phạm Văn Đồng',
                     description='Nhà mới xây, gần chợ, hướng đông nam, phù hợp gia đình đông người ở.')
    assert scan_integrity([BASE, template])['summary']['group_count'] == 0


# ---- (e) province blocking keeps big catalogues complete ----
def test_large_catalogue_is_scanned_without_truncation():
    records = []
    for index in range(1200):
        records.append({**BASE, 'id': 100 + index, 'source_url': f'https://example.test/{index}',
                        'title': f'Tin số {index}', 'description': f'Mô tả riêng {index}',
                        'price': 1_000_000_000 + index * 37_000_000, 'area': 40.0 + index,
                        'street': f'Đường số {index}',
                        'province': ['Thành phố Hồ Chí Minh', 'Thành phố Hà Nội', 'Thành phố Đà Nẵng'][index % 3]})
    report = scan_integrity(records)
    assert report['summary']['analyzed_count'] == 1200
    assert not report['truncated']


def _mixed_catalogue(count, seed):
    """Listings that overlap on every kind of evidence the engine can match on."""
    rng = random.Random(seed)
    records = []
    for index in range(count):
        ward, code = rng.choice([('Phường Tân Sơn Nhất', '26968'), ('Phường Bến Thành', '26743'), (None, None)])
        record = {**BASE, 'id': 1000 + index, 'source': rng.choice(['alonhadat', 'homedy']),
                  'source_url': f'https://example.test/{rng.randint(0, count)}',
                  'title': rng.choice([BASE['title'], 'Nhà phố mặt tiền kinh doanh', f'Tin {index}']),
                  'description': rng.choice([BASE['description'] * 2, f'Mô tả {index}']),
                  'price': rng.choice([7_800_000_000, 7_900_000_000, 5e9, 0]),
                  'area': rng.choice([90.0, 91.0, 92.0, 60.0, 0]),
                  'street': rng.choice(['Đường Bành Văn Trân', 'Đường Lê Lợi', None]),
                  'ward': ward, 'ward_code': code,
                  'province': rng.choice(['Thành phố Hồ Chí Minh', 'Thành phố Hà Nội', None]),
                  'type': rng.choice(['Nhà phố', 'Căn hộ', 'Đất nền']), 'status': rng.choice(['Bán', 'Cho thuê']),
                  'house_number': rng.choice([None, '12', '14']), 'phone': rng.choice([None, '0909123456']),
                  'latitude': 10.8 + rng.random() * 1e-4, 'longitude': 106.66,
                  'coordinate_precision': rng.choice(['exact', None]),
                  'image_hashes': rng.choice([[], ['a' * 64], ['b' * 64, 'c' * 64]])}
        records.append(record)
    return records


def test_evidence_blocking_finds_exactly_what_an_all_pairs_scan_finds(monkeypatch):
    records = _mixed_catalogue(160, seed=3)
    now = engine._moment(None)
    fast = scan_integrity(records, now=now)

    def every_comparable_pair(listings):
        return ((left, right) if left['key'] <= right['key'] else (right, left)
                for left, right in combinations(listings, 2) if engine._comparable(left, right))

    monkeypatch.setattr(engine, '_candidate_pairs', every_comparable_pair)
    slow = scan_integrity(records, now=now)
    assert fast['summary']['group_count'] > 10
    assert [group['member_keys'] for group in fast['groups']] == [group['member_keys'] for group in slow['groups']]
    assert fast['groups'] == slow['groups']


def test_distinct_listings_are_not_compared_pairwise():
    records = []
    for index in range(4000):
        records.append({**BASE, 'id': 100 + index, 'source_url': f'https://example.test/{index}',
                        'title': f'Tin số {index}', 'description': f'Mô tả riêng số {index} ' * 8,
                        'price': 1_000_000_000 + index * 7_000_000, 'area': 30.0 + index % 270,
                        'street': f'Đường số {index % 300}', 'ward': f'Phường {index % 90}', 'ward_code': None})
    prepared = [engine._prepare(record) for record in records]
    pairs = sum(1 for _ in engine._candidate_pairs(prepared))
    # Comparing every pair in the province would be about 8 million comparisons.
    assert pairs < len(records) * 10


# ---- (f) official land price table as evidence ----
from homenest.government_land.street_evidence import street_land_evidence  # noqa: E402


def _gov_snapshot(usable=True, price=120_000_000):
    doc = {'id': 'd1', 'usable': usable, 'sha256': 'ab' * 32,
           'metadata': {'document_number': '87/2025/NQ-HĐND', 'source_url': 'https://tphcm.chinhphu.vn/x.htm',
                        'effective_from': '2026-01-01'}}
    rows = [{'document_id': 'd1', 'ward_code': '26968', 'street': 'BÀNH VĂN TRÂN', 'segment_from': 'TRỌN ĐƯỜNG',
             'segment_to': 'TRỌN ĐƯỜNG', 'land_type': 'residential', 'position_code': 'VT1',
             'price_vnd_per_m2': price, 'source_page': '214'},
            {'document_id': 'd1', 'ward_code': '26968', 'street': 'BÀNH VĂN TRÂN', 'segment_from': 'TRỌN ĐƯỜNG',
             'segment_to': 'TRỌN ĐƯỜNG', 'land_type': 'commercial', 'position_code': 'VT1',
             'price_vnd_per_m2': price * 0.7, 'source_page': '214'}]
    return {'government_land': {'documents': [doc], 'rows': rows}}


def test_listing_is_compared_with_the_official_street_price():
    result = street_land_evidence(BASE, _gov_snapshot())
    assert result['status'] == 'matched' and result['low_vnd_m2'] == 120_000_000
    assert result['legal_document'] == '87/2025/NQ-HĐND' and result['rows'][0]['source_page'] == '214'
    assert result['flags'] == []                       # 86,7 triệu/m² is a normal house price on a 120 triệu/m² street
    low = street_land_evidence({**BASE, 'price': 2_000_000_000}, _gov_snapshot())
    assert 'thấp hơn cả giá đất' in low['flags'][0]   # 22 triệu/m² < 32 % of the frontage price
    high = street_land_evidence({**BASE, 'price': 78_000_000_000}, _gov_snapshot())
    assert 'cao gấp' in high['flags'][0]


def test_official_table_is_not_used_without_a_usable_matching_row():
    assert street_land_evidence(BASE, _gov_snapshot(usable=False))['status'] == 'no_data'
    assert street_land_evidence({**BASE, 'street': 'Đường Lê Lợi'}, _gov_snapshot())['status'] == 'no_data'
    assert street_land_evidence({**BASE, 'status': 'Cho thuê'}, _gov_snapshot())['status'] == 'not_applicable'
    assert street_land_evidence({**BASE, 'type': 'Căn hộ'}, _gov_snapshot())['status'] == 'not_applicable'


def test_model_never_overrules_local_listings(monkeypatch):
    # The exported model underprices central Ho Chi Minh City several times over.
    import homenest.publication.market_check as market
    monkeypatch.setattr(market, 'model_estimate', lambda record: {'price': 800_000_000, 'unit_price_vnd_m2': 8_000_000})
    check = market_check(_subject(7_500_000_000), _catalog())
    assert check['status'] == 'ok' and check['flags'] == []
    assert check['model']['role'] == 'reference' and check['model']['agrees_with_listings'] is False


def test_model_alone_flags_only_extreme_prices(monkeypatch):
    import homenest.publication.market_check as market
    monkeypatch.setattr(market, 'model_estimate', lambda record: {'price': 7_000_000_000, 'unit_price_vnd_m2': 80_000_000})
    assert market_check(_subject(15_000_000_000), _catalog(2))['flags'] == []
    far = market_check(_subject(40_000_000_000), _catalog(2))
    assert far['status'] == 'unusual' and 'gấp' in far['flags'][0]


def test_province_wide_comparison_allows_more_room():
    rows = [{**row, 'ward': f'Phường {row["id"]}'} for row in _catalog()]
    # 50 % above the province median: unusual within one ward, normal across a whole province.
    assert market_check(_subject(80_000_000 * 90 * 1.5), rows, use_model=False)['flags'] == []
    assert market_check(_subject(80_000_000 * 90 * 1.5), _catalog(), use_model=False)['status'] == 'unusual'


def test_description_facts_are_read_only_from_explicit_wording():
    from homenest.integrity.engine import _text_facts
    facts = _text_facts({'description': 'Nhà 3 tầng, hẻm xe hơi, DT 4,5 x 15m, số nhà 45/12 Bành Văn Trân'}, 'Bán nhà')
    assert facts == {'dimensions': (4.5, 15.0), 'floors': 3, 'access': 'hẻm/ngõ', 'house': '45/12'}
    assert _text_facts({'description': 'Mặt tiền đường, ngang 5m dài 20m, 1 trệt 2 lầu, gần chợ ngoài'}, '') == \
        {'dimensions': (5.0, 20.0), 'floors': 3, 'access': 'mặt tiền'}
    assert _text_facts({'description': 'Nhà đẹp, giá tốt, liên hệ ngay'}, '') == {}


def test_description_facts_confirm_or_rule_out_a_duplicate():
    from homenest.integrity.engine import _prepare, _similar_listing

    def listing(key, text):
        return _prepare({'id': key, 'title': 'Bán nhà hẻm xe hơi Bành Văn Trân Tân Bình', 'type': 'Nhà phố',
                         'status': 'Bán', 'price': 7_800_000_000, 'area': 90, 'street': 'Bành Văn Trân',
                         'province': 'Thành phố Hồ Chí Minh', 'ward': 'Phường Tân Sơn Nhất', 'description': text})

    def check(a, b):
        return _similar_listing(a, b, area_close=True, same_kind=True, same_province=True, same_street=True)

    same = check(listing(1, 'Nhà 3 tầng, 4,5 x 20m, hẻm xe hơi.'), listing(2, 'Cần bán gấp, 3 tầng, DT 4,5x20m, hẻm 6m.'))
    assert same is not None and 'matching_description_facts' in same[1] and same[0] > .7
    assert check(listing(1, 'Nhà 3 tầng, 4,5 x 20m.'), listing(2, 'Nhà 3 tầng, 5 x 18m.')) is None
    assert check(listing(1, 'Nhà 3 tầng.'), listing(2, 'Nhà 5 tầng.')) is None


def test_street_without_accents_still_matches_the_table():
    assert street_land_evidence({**BASE, 'street': 'Banh Van Tran'}, _gov_snapshot())['status'] == 'matched'
    assert street_land_evidence({**BASE, 'street': 'Banh Van Tra'}, _gov_snapshot())['status'] == 'no_data'


def test_lowest_position_comes_from_the_table_when_it_lists_vt4():
    snapshot = _gov_snapshot()
    snapshot['government_land']['rows'].append({**snapshot['government_land']['rows'][0], 'position_code': 'VT4',
                                                'price_vnd_per_m2': 20_000_000})
    # 22 triệu/m² is above this street's own VT4 (20 triệu), so it is not flagged as too low.
    assert street_land_evidence({**BASE, 'price': 2_000_000_000}, snapshot)['flags'] == []
