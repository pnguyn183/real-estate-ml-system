from homenest.publication.price_conclusion import price_conclusion


def test_ok_when_catalog_close_and_land_matched():
    report = {'unit_price_vnd_m2': 100e6,
              'market_check': {'status': 'ok', 'unit_price_vnd_m2': 100e6, 'flags': [],
                               'catalog': {'unit_price_vnd_m2': 95e6, 'sample_count': 8, 'scope': 'phường/xã', 'deviation_pct': 5.3},
                               'model': {'unit_price_vnd_m2': 90e6, 'deviation_pct': 11.1}},
              'government_evidence': {'status': 'matched', 'low_vnd_m2': 60e6, 'high_vnd_m2': 60e6,
                                      'legal_document': '52/2025/NQ-HĐND', 'comparison': {'ratio_range': [1.67, 1.67]}},
              'publication_gate': {'status': 'review'}}
    result = price_conclusion(report)
    assert result['level'] == 'ok'
    assert any('cao hơn 5%' in point for point in result['points'])
    assert any('1.7 lần' in point for point in result['points'])
    assert 'fingerprint' not in str(result)


def test_warning_carries_agent_flags():
    report = {'unit_price_vnd_m2': 1e9, 'market_check': {'status': 'unusual', 'flags': ['Đơn giá cao hơn 400% so với 5 tin.']}}
    result = price_conclusion(report)
    assert result['level'] == 'warning' and result['flags'] == ['Đơn giá cao hơn 400% so với 5 tin.']


def test_unknown_without_any_reference():
    result = price_conclusion({'unit_price_vnd_m2': 5e7, 'market_check': {'status': 'no_reference', 'flags': []},
                               'government_evidence': {'status': 'no_data', 'explanation': 'Chưa có bảng giá.'}})
    assert result['level'] == 'unknown' and 'Chưa có bảng giá.' in result['points']


def test_blocked_gate_wins():
    result = price_conclusion({'publication_gate': {'status': 'blocked', 'reason': 'Giá không hợp lý.'}})
    assert result['level'] == 'warning' and result['headline'] == 'Giá không hợp lý.'


def _pending(flags, price=12_000_000_000):
    from homenest.publication.price_review import listing_price_fingerprint
    prop = {'id': 7, 'user_id': 'alice', 'title': 'T', 'type': 'Nhà phố', 'status': 'Bán', 'price': price, 'area': 100.0,
            'province_code': '01', 'ward_code': '00001', 'street': 'Duy Tân', 'publication_status': 'pending_price_review'}
    prop['pricing_review'] = {'record_fingerprint': listing_price_fingerprint(prop), 'price_flag': 'unusual' if flags else None,
                              'market_check': {'status': 'unusual' if flags else 'ok', 'flags': flags}}
    return prop


def test_poster_sees_agent_price_flags_for_current_listing_only():
    from homenest.listings.listing_detail_view import poster_price_notice
    prop = _pending(['Đơn giá cao hơn 900% so với 8 tin cùng loại trong phường/xã.'])
    assert poster_price_notice(prop) == ['Đơn giá cao hơn 900% so với 8 tin cùng loại trong phường/xã.']
    edited = {**prop, 'price': 1_200_000_000}
    assert poster_price_notice(edited) is None           # stale review: the price changed since
    assert poster_price_notice(_pending([])) is None      # nothing unusual: no notice
