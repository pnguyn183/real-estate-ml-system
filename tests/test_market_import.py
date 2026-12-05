"""Crawled listings become source-labelled market references without touching member listings."""
from homenest.data.market_import import _usable, merge, to_listing
from homenest.portal.services.catalog import public_catalog

DOC = {
    'title': 'Bán nhà 3 tầng hẻm xe hơi', 'url': 'https://alonhadat.com.vn/tin-1.html',
    'source_url': 'https://alonhadat.com.vn/tin-1.html', 'source': 'alonhadat',
    'listing_type': 'sell', 'property_type': 'house', 'price_vnd': 7_800_000_000, 'area_m2': 90,
    'bedroom_count': 5, 'province': 'Hồ Chí Minh', 'ward': 'Phường 7',
    'address_current': 'Đường Bành Văn Trân , Phường Tân Sơn Nhất , Hồ Chí Minh',
    'extraction_status': 'valid', 'is_synthetic': False, 'training_excluded': False,
    'is_price_anomaly': False, 'crawl_timestamp': '2026-11-23T10:56:13+00:00',
}
MEMBER = {'id': 15, 'title': 'Nhà của thành viên', 'user_id': 'member@example.com', 'price': 3e9}


def test_usable_rejects_synthetic_and_priceless_documents():
    assert _usable(DOC)
    assert not _usable({**DOC, 'is_synthetic': True})
    assert not _usable({**DOC, 'price_vnd': None})
    assert not _usable({**DOC, 'is_price_anomaly': True})


def test_listing_keeps_source_and_hides_contact_and_photos():
    record = to_listing(DOC, 99)
    assert record['market_reference'] is True and record['source_label'] == 'Alonhadat'
    assert record['source_url'] == DOC['source_url']
    assert record['contact'] == '' and record['images'] == []
    assert record['type'] == 'Nhà phố' and record['status'] == 'Bán'
    assert record['ward'] == 'Phường Tân Sơn Nhất'
    assert public_catalog([record])


def test_merge_is_idempotent_and_never_changes_member_listings():
    records, added, updated = merge([dict(MEMBER)], [DOC])
    assert (added, updated) == (1, 0) and records[0] == MEMBER and records[1]['id'] == 16
    records, added, updated = merge(records, [DOC])
    assert (added, updated) == (0, 0) and len(records) == 2
    records, added, updated = merge(records, [{**DOC, 'price_vnd': 7_500_000_000}])
    assert (added, updated) == (0, 1) and records[1]['price'] == 7_500_000_000 and records[1]['id'] == 16


def test_listing_in_a_merged_old_province_gets_the_current_province():
    # Bình Dương and Bà Rịa Vũng Tàu merged into TP Hồ Chí Minh, Long An into Tây Ninh (07/2025).
    old = {**DOC, 'property_type': 'land', 'province': 'Bình Dương', 'province_slug': 'binh-duong', 'ward': None,
           'address_current': None, 'address_raw': 'Bán Đất nền Phường Tân Bình - Thành phố Dĩ An , Bình Dương'}
    record = to_listing(old, 7)
    assert record['province_code'] == '79' and record['type'] == 'Đất nền'
    assert record['location'].endswith('Bình Dương')  # the source address itself is kept
    assert to_listing({**old, 'province': 'Long An', 'province_slug': 'long-an'}, 8)['province_code'] == '80'
    assert to_listing({**old, 'province': 'Nowhere', 'province_slug': 'nowhere'}, 9)['province_code'] is None


def test_province_fix_updates_an_already_imported_listing():
    old = {**DOC, 'province': 'Bình Dương', 'province_slug': None}
    records, added, _ = merge([], [old])
    assert added == 1 and records[0]['province_code'] is None
    records, added, updated = merge(records, [{**old, 'province_slug': 'binh-duong'}])
    assert (added, updated) == (0, 1) and records[0]['province_code'] == '79'
