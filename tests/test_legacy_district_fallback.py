"""Comparable valuation falls back to listings of the same old district; ML is flagged when far off.

Pure fixtures: the production catalog and stores are never read.
"""
from homenest.listings.listing_address import address_catalog_metadata
from homenest.valuation.ml.legacy_location import district_key_for_listing, district_key_for_ward
from homenest.valuation.ml.model_report import method_comparison
from tests.test_micro_location_engine_hardening import NOW, estimate, listing

TAN_SON_NHAT = '26968'  # Phường Tân Sơn Nhất: formerly Quận Tân Bình (NQ 1685/NQ-UBTVQH15)


def subject(**extra):
    return {'type': 'Nhà phố', 'area': 100, 'status': 'Bán', 'transaction': 'sale',
            'province_code': '79', 'ward_code': TAN_SON_NHAT, 'province': 'Thành phố Hồ Chí Minh',
            'ward': 'Phường Tân Sơn Nhất', 'micro_features': {}, **extra}


def crawled(identifier, location, price):
    """A crawled listing with only the old address, as Homedy/Alonhadat give it."""
    return listing(identifier, price=price, area=100, location=location, province='Thành phố Hồ Chí Minh',
                   province_code='79', ward=None, micro_location_evidence={},
                   title=f'Bán nhà {identifier}', source_type='scraped', market_reference=True)


def test_old_district_is_read_from_ward_code_or_listing_address():
    assert district_key_for_ward(TAN_SON_NHAT) == ('ho-chi-minh', 'tan-binh')
    assert district_key_for_listing({'province_code': '79', 'location': 'Phường 4, Quận Tân Bình, TP Hồ Chí Minh'}) \
        == ('ho-chi-minh', 'tan-binh')
    assert district_key_for_listing({'province_code': '79', 'location': 'Hẻm 5m Phường 11, Quận 11'}) == ('ho-chi-minh', 'quan-11')
    # "Quận 1" must not match "Quận 11"; two districts or a bare street name give no answer.
    assert district_key_for_listing({'province_code': '79', 'location': 'Phường 1, Quận 1'}) == ('ho-chi-minh', 'quan-1')
    assert district_key_for_listing({'province_code': '79', 'location': 'Giáp ranh Quận 1 và Quận 3'}) is None
    assert district_key_for_listing({'province_code': '79', 'location': 'Đường Quang Trung, Gò Vấp'}) is None
    # Districts merged into TP Thủ Đức in 2021 are still written in listings.
    for old in ('Phường Thảo Điền, Quận 2, TP Hồ Chí Minh', 'Phường Long Bình, Quận 9', 'Phường Linh Tây, Quận Thủ Đức'):
        assert district_key_for_listing({'province_code': '79', 'location': old}) == ('ho-chi-minh', 'thu-duc')
    assert district_key_for_listing({'province_code': '79', 'location': 'Phường 4, Quận 12'}) == ('ho-chi-minh', 'quan-12')


def test_ward_without_enough_listings_uses_listings_of_its_old_district():
    rows = [crawled(1, 'Phường 2, Quận Tân Bình, TP Hồ Chí Minh', 15_000_000_000),
            crawled(2, 'Phường 4, Quận Tân Bình, TP Hồ Chí Minh', 17_000_000_000),
            crawled(3, 'Phường 13, Quận Tân Bình, TP Hồ Chí Minh', 19_000_000_000),
            crawled(4, 'Phường Bến Nghé, Quận 1, TP Hồ Chí Minh', 90_000_000_000),
            crawled(5, 'Quận 1 và Quận Tân Bình', 1_000_000_000)]
    result = estimate(subject(), rows)
    assert result['comparison_level'] == 'legacy_district'
    assert result['status'] == 'baseline_fallback'
    assert result['sample_count'] == 3
    assert result['price'] == 17_000_000_000
    assert any('Quận Tân Bình' in text for text in result['explanations'])


def test_enough_listings_in_the_ward_keep_the_ward_scope():
    same_ward = [listing(i, price=10_000_000_000 + i, province='Thành phố Hồ Chí Minh', province_code='79',
                         ward='Phường Tân Sơn Nhất', ward_code=TAN_SON_NHAT, address_resolution_status='resolved',
                         address_catalog_version=address_catalog_metadata()['dataset_version'],
                         micro_location_evidence={}) for i in (11, 12, 13)]
    result = estimate(subject(), same_ward + [crawled(1, 'Quận Tân Bình', 30_000_000_000)])
    assert result['comparison_level'] != 'legacy_district'
    assert result['sample_count'] == 3


def test_ml_price_far_below_listing_comparables_is_flagged():
    outcomes = {'ml': {'result': {'status': 'ml_prediction', 'price': 1_000_000_000}},
                'micro': {'result': {'status': 'baseline_fallback', 'price': 14_000_000_000, 'sample_count': 9,
                                     'comparison_level': 'legacy_district'}}}
    table = method_comparison(outcomes)
    assert table['ml_vs_market']['unreliable'] is True
    assert round(table['ml_vs_market']['ratio'], 2) == 0.07
    micro_row = next(row for row in table['rows'] if row['mode'] == 'micro')
    assert 'quận/huyện cũ' in micro_row['note']
    close = method_comparison({'ml': {'result': {'price': 12e9}}, 'micro': {'result': {'price': 14e9}}})
    assert close['ml_vs_market']['unreliable'] is False
