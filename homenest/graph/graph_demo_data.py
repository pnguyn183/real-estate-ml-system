"""Deterministic, explicitly fictional property graph for isolated agent trials.

The fixture is never a market source. Synthetic tags remain on exported graph
data; only ``prepare_demo_records`` creates an in-memory sandbox projection.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256


DATASET_ID = 'homenest-review-demo-v1'
MAX_DEMO_LISTINGS = 500
DISCLAIMER = ('Dữ liệu, giá, người đăng và tọa độ đều giả lập để kiểm thử; '
              'không phải thông tin thị trường hoặc vị trí bất động sản thật.')


def _moment(value):
    if value is None:
        return datetime.now(timezone.utc).replace(microsecond=0)
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not isinstance(value, datetime):
        raise ValueError('now cần là datetime hoặc thời gian ISO hợp lệ.')
    return (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value).astimezone(timezone.utc)


def build_demo_graph(now=None):
    """Return 40 fictional ads and a reproducible graph with known outcomes."""
    moment = _moment(now)
    observed = (moment - timedelta(days=3)).isoformat()
    listings, scenarios = [], []

    def listing(identifier, *, property_id=None, scenario_id, number=100,
                street='Hoa Lan mô phỏng', district='Quận 7', province='TP.HCM',
                ward='Phường mô phỏng A', price=5_000_000_000, area=100,
                kind='Nhà phố', status='Bán', unit='', latitude=10.7350,
                longitude=106.7050, poster=None, contact=None, description=None,
                rental_period=None):
        physical_id = property_id or f'property-{identifier}'
        record = {
            'id': identifier, 'title': f'{kind} thử nghiệm tại {number} {street}',
            'type': kind, 'status': status, 'price': price, 'area': area,
            'address': f'{number} {street}, {district}, {province}',
            'location': f'{district}, {province}', 'street': street,
            'ward': ward, 'district': district, 'province': province,
            'latitude': latitude, 'longitude': longitude,
            'user_id': poster or f'poster-{identifier}',
            # Prefix 000 is intentionally not a valid Vietnamese subscriber.
            'contact': contact or f'000{identifier:07d}',
            'description': description or 'Nội dung giả lập dùng trong chế độ thử nghiệm đồ thị. ' + DISCLAIMER,
            'image_hashes': ['demo-sha256:' + sha256(physical_id.encode()).hexdigest()],
            'images': [], 'created_at': observed, 'observed_at': observed,
            'url': f'https://synthetic.invalid/graph-demo/{identifier}',
            'is_synthetic': True, 'source_type': 'synthetic',
            'generated_by': 'graph_demo_fixture', 'demo_dataset_id': DATASET_ID,
            'property_id': physical_id, 'scenario_id': scenario_id,
        }
        if unit:
            record['unit_number'] = unit
        if rental_period:
            record['rental_period'] = rental_period
        listings.append(record)
        return record

    def scenario(identifier, title, description, ids, pairs=(), suspicious=None,
                 behavior='no_duplicate'):
        scenarios.append({'id': identifier, 'title': title, 'description': description,
                          'listing_ids': list(ids),
                          'expected_duplicate_pairs': [list(pair) for pair in pairs],
                          'expected_suspicious_id': suspicious,
                          'expected_behavior': behavior})

    for identifier, price in ((1001, 5e9), (1002, 10e9)):
        listing(identifier, property_id='house-high', scenario_id='high-price',
                contact='0000001001', price=price)
    for offset, price in enumerate((4.8e9, 4.9e9, 5e9, 5.1e9, 5.2e9, 5e9)):
        listing(1010 + offset, scenario_id='high-price', number=200 + offset,
                price=price, latitude=10.7353 + offset * .0001)
    scenario('high-price', 'Một căn nhà được đăng giá cao gấp đôi',
             'Hai tin cùng căn, sáu bất động sản độc lập cùng đường làm mẫu giá giả lập.',
             [1001, 1002], [(1001, 1002)], 1002, 'rank_price')

    for identifier, price in ((1101, 5e9), (1102, 1e9)):
        listing(identifier, property_id='house-low', scenario_id='low-price',
                number=400, street='Anh Đào mô phỏng', contact='0000001101',
                price=price, latitude=10.7400)
    for offset, price in enumerate((4.8e9, 4.9e9, 5e9, 5.1e9, 5.2e9, 5e9)):
        listing(1110 + offset, scenario_id='low-price', number=410 + offset,
                street='Anh Đào mô phỏng', price=price,
                latitude=10.7403 + offset * .0001)
    scenario('low-price', 'Tin giá thấp bất thường cho cùng căn nhà',
             'Một tin giảm xuống một phần năm mức tham chiếu; mẫu không chứa bản đăng lại.',
             [1101, 1102], [(1101, 1102)], 1102, 'rank_price')

    for identifier, unit in ((1201, 'A-0101'), (1202, 'A-0102')):
        listing(identifier, scenario_id='different-units', number=500,
                street='Chung Cư mô phỏng', kind='Căn hộ', unit=unit, area=80,
                price=3.2e9, poster='broker-apartments', contact='0000001200',
                latitude=10.7450)
    scenario('different-units', 'Hai căn hộ khác mã căn trong cùng tòa nhà',
             'Cùng môi giới, diện tích và tọa độ không đủ để ghép hai mã căn khác nhau.',
             [1201, 1202])

    for identifier, number in ((1301, 601), (1302, 602)):
        listing(identifier, scenario_id='shared-broker', number=number,
                street='Sen mô phỏng', poster='broker-shared', contact='0000001300',
                price=5e9, latitude=10.7370)
    scenario('shared-broker', 'Môi giới đăng hai nhà khác nhau',
             'Cùng số liên hệ và mô tả nhưng số nhà khác; không được coi là tin trùng.',
             [1301, 1302])

    copied = ('Mẫu mô tả bị sao chép: nhà thoáng, đủ tiện nghi, ba phòng ngủ, '
              'gần khu sinh hoạt cộng đồng. Chỉ dùng kiểm thử, không phải tin thật. ') * 2
    listing(1401, scenario_id='far-location', number=750,
            street='Đường Sao Chép mô phỏng', contact='0000001400', description=copied)
    listing(1402, scenario_id='far-location', number=750,
            street='Đường Sao Chép mô phỏng', contact='0000001400', description=copied,
            province='Hà Nội', district='Thanh Xuân', ward='Phường mô phỏng B',
            latitude=20.9950, longitude=105.8150)
    scenario('far-location', 'Nội dung sao chép nhưng cách xa nhau',
             'Hai thành phố khác nhau ngăn ghép trùng dù liên hệ và nội dung giống nhau.',
             [1401, 1402])

    for identifier, price in ((1451, 5e9), (1452, 8e9)):
        listing(identifier, property_id='land-sparse', scenario_id='sparse-market',
                number=800, street='Đất Vườn mô phỏng', kind='Đất nền', area=200,
                district='Cần Giờ', ward='Xã mô phỏng C', price=price,
                contact='0000001451', latitude=10.4200, longitude=106.8700)
    for identifier, number, price in ((1460, 810, 4.9e9), (1461, 811, 5.1e9)):
        listing(identifier, scenario_id='sparse-market', number=number,
                street='Đất Vườn mô phỏng', kind='Đất nền', area=200,
                district='Cần Giờ', ward='Xã mô phỏng C', price=price,
                latitude=10.4205, longitude=106.8705)
    scenario('sparse-market', 'Tin trùng nhưng thiếu mẫu giá độc lập',
             'Chỉ hai mẫu đất độc lập; agent phải báo chưa đủ cơ sở xếp hạng giá.',
             [1451, 1452], [(1451, 1452)], behavior='insufficient_data')

    listing(1501, property_id='house-mixed-transaction', scenario_id='transaction-period',
            number=900, street='Cho Thuê mô phỏng', price=4.5e9)
    listing(1502, property_id='house-mixed-transaction', scenario_id='transaction-period',
            number=900, street='Cho Thuê mô phỏng', status='Cho thuê', price=20e6,
            rental_period='month')
    listing(1503, property_id='house-mixed-transaction', scenario_id='transaction-period',
            number=900, street='Cho Thuê mô phỏng', status='Cho thuê', price=1.5e6,
            rental_period='day')
    for offset, price in enumerate((19e6, 20e6, 21e6)):
        listing(1510 + offset, scenario_id='transaction-period', number=910 + offset,
                street='Cho Thuê mô phỏng', status='Cho thuê', price=price,
                rental_period='month')
    for offset, price in enumerate((1.4e6, 1.5e6, 1.6e6)):
        listing(1520 + offset, scenario_id='transaction-period', number=920 + offset,
                street='Cho Thuê mô phỏng', status='Cho thuê', price=price,
                rental_period='day')
    scenario('transaction-period', 'Tách giá bán, thuê tháng và thuê ngày',
             'Cùng nhà nhưng khác nhu cầu hoặc kỳ thuê; không ghép giá để kết luận bất thường.',
             [1501, 1502, 1503])

    for identifier, price in ((1601, 3.2e9), (1602, 6.4e9)):
        listing(identifier, property_id='apartment-repost', scenario_id='apartment-repost',
                number=950, street='Căn Hộ mô phỏng', kind='Căn hộ', unit='C-0301',
                area=80, price=price, contact='0000001601', latitude=10.7460)
    for offset, price in enumerate((3.1e9, 3.2e9, 3.3e9)):
        listing(1610 + offset, scenario_id='apartment-repost', number=960,
                street='Căn Hộ mô phỏng', kind='Căn hộ', unit=f'D-0{401 + offset}',
                area=80, price=price, latitude=10.7465)
    scenario('apartment-repost', 'Đăng lại đúng cùng căn hộ và thay giá',
             'Cùng địa chỉ và mã căn; ba căn độc lập cùng đường xác nhận mức lệch giả lập.',
             [1601, 1602], [(1601, 1602)], 1602, 'rank_price')

    nodes, relationships, index = [], [], set()

    def node(identifier, label, **properties):
        if identifier not in index:
            index.add(identifier)
            nodes.append({'id': identifier, 'labels': [label], 'properties': {
                **properties, 'is_synthetic': True, 'demo_dataset_id': DATASET_ID}})
        return identifier

    def relationship(kind, start, end):
        identifier = f'{kind}:{start}:{end}'
        if not any(edge['id'] == identifier for edge in relationships):
            relationships.append({'id': identifier, 'type': kind, 'start': start, 'end': end,
                                  'properties': {'is_synthetic': True, 'demo_dataset_id': DATASET_ID}})

    for record in listings:
        lid = node(f'listing:{record["id"]}', 'Listing', **record)
        pid = node(record['property_id'], 'Property', name=f'{record["type"]} thử nghiệm tại {record["address"]}',
                   address=record['address'], type=record['type'],
                   latitude=record['latitude'], longitude=record['longitude'],
                   unit_number=record.get('unit_number', ''))
        poster_name = {'broker-apartments': 'Môi giới căn hộ mô phỏng',
                       'broker-shared': 'Môi giới nhà phố mô phỏng'}.get(
                           record['user_id'], 'Người đăng thử nghiệm ' + record['user_id'].removeprefix('poster-'))
        poster = node(record['user_id'], 'Poster', name=poster_name)
        contact = node('contact:' + record['contact'], 'Contact', value=record['contact'])
        province = node('province:' + record['province'], 'Province', name=record['province'])
        district = node(province + ':district:' + record['district'], 'District', name=record['district'])
        ward = node(district + ':ward:' + record['ward'], 'Ward', name=record['ward'])
        street = node(ward + ':street:' + record['street'], 'Street', name=record['street'])
        observation = node('price:' + str(record['id']), 'PriceObservation',
                           price_vnd=record['price'], area_m2=record['area'],
                           unit_price_vnd=record['price'] / record['area'],
                           observed_at=record['observed_at'], status=record['status'],
                           rental_period=record.get('rental_period', ''))
        for kind, start, end in (
            ('ADVERTISES', lid, pid), ('POSTED_BY', lid, poster),
            ('HAS_CONTACT', lid, contact), ('USES_CONTACT', poster, contact),
            ('LOCATED_ON', pid, street), ('IN_WARD', pid, ward), ('IN_WARD', street, ward),
            ('IN_DISTRICT', ward, district), ('IN_PROVINCE', district, province),
            ('HAS_PRICE', lid, observation), ('OBSERVED_FOR', observation, pid),
        ):
            relationship(kind, start, end)
        for image_hash in record['image_hashes']:
            image = node('image:' + image_hash, 'Image', image_hash=image_hash)
            relationship('USES_IMAGE', lid, image)

    return {'dataset_id': DATASET_ID, 'generated_at': moment.isoformat(),
            'synthetic': True, 'disclaimer': DISCLAIMER, 'nodes': nodes,
            'relationships': relationships, 'listings': listings, 'scenarios': scenarios}


_ALGORITHM_FIELDS = frozenset({
    'id', 'title', 'type', 'status', 'price', 'area', 'address', 'location', 'street',
    'ward', 'district', 'province', 'latitude', 'longitude', 'user_id', 'contact',
    'description', 'images', 'image_hashes', 'created_at', 'observed_at',
    'unit_number', 'rental_period',
})


def prepare_demo_records(graph):
    """Project only this synthetic dataset into a fresh isolated scoring input.

    Never save this projection to the catalog, MongoDB, training data or a real
    market source. Ground-truth property/scenario IDs are not scoring features.
    """
    if (not isinstance(graph, dict) or graph.get('dataset_id') != DATASET_ID
            or graph.get('synthetic') is not True):
        raise ValueError('Chỉ cho phép bộ dữ liệu đồ thị giả lập HomeNest đã định danh.')
    listings = graph.get('listings')
    if not isinstance(listings, list) or not 1 <= len(listings) <= MAX_DEMO_LISTINGS:
        raise ValueError('Bộ dữ liệu đồ thị cần có từ 1 đến 500 tin giả lập.')
    seen, prepared = set(), []
    for record in listings:
        if (not isinstance(record, dict) or record.get('is_synthetic') is not True
                or record.get('source_type') != 'synthetic'
                or record.get('demo_dataset_id') != DATASET_ID
                or not isinstance(record.get('id'), int) or isinstance(record['id'], bool)
                or record['id'] in seen
                or not str(record.get('url', '')).startswith('https://synthetic.invalid/graph-demo/')):
            raise ValueError('Bộ dữ liệu có tin không thuộc cùng nguồn đồ thị giả lập.')
        seen.add(record['id'])
        projected = {key: deepcopy(value) for key, value in record.items() if key in _ALGORITHM_FIELDS}
        projected['url'] = f'https://example.test/graph-demo/{record["id"]}'
        prepared.append(projected)
    return prepared


def evaluate_demo_graph(graph):
    """Run the real evidence engine against sandbox inputs and check the oracle."""
    from homenest.review.review_service import scan_listings

    records = prepare_demo_records(graph)
    report = scan_listings(records, now=_moment(graph['generated_at']))
    report.update(synthetic=True, demo_dataset_id=DATASET_ID, disclaimer=DISCLAIMER)
    cases = {frozenset((case['left']['id'], case['right']['id'])): case for case in report['cases']}
    checks = []
    for scenario in graph['scenarios']:
        ids = set(scenario['listing_ids'])
        actual_pairs = {pair for pair in cases if pair <= ids}
        expected_pairs = {frozenset(pair) for pair in scenario['expected_duplicate_pairs']}
        expected_suspicious = scenario['expected_suspicious_id']
        actual_suspicious = []
        sparse_available = False
        for pair in actual_pairs:
            case = cases[pair]
            key = case['more_suspicious_key']
            if key is not None:
                actual_suspicious.extend(case[side]['id'] for side in ('left', 'right')
                                         if case[side]['key'] == key)
            sparse_available |= any(case[side + '_market']['status'] == 'available'
                                    for side in ('left', 'right'))
        passed = actual_pairs == expected_pairs and set(actual_suspicious) == (
            {expected_suspicious} if expected_suspicious is not None else set())
        if scenario['expected_behavior'] == 'insufficient_data':
            passed &= not sparse_available
        checks.append({'scenario_id': scenario['id'], 'title': scenario['title'], 'passed': passed,
                       'expected': {'duplicate_pairs': [sorted(pair) for pair in sorted(expected_pairs, key=lambda p: sorted(p))],
                                    'suspicious_id': expected_suspicious,
                                    'behavior': scenario['expected_behavior']},
                       'actual': {'duplicate_pairs': [sorted(pair) for pair in sorted(actual_pairs, key=lambda p: sorted(p))],
                                  'suspicious_ids': sorted(set(actual_suspicious)),
                                  'market_available': sparse_available}})
    expected_all = {frozenset(pair) for scenario in graph['scenarios']
                    for pair in scenario['expected_duplicate_pairs']}
    # Also reject unexpected cross-scenario matches; per-scenario checks alone
    # could otherwise miss accidental edges between two different test stories.
    unexpected = [sorted(pair) for pair in cases if pair not in expected_all]
    return {'report': report, 'checks': checks,
            'passed': all(check['passed'] for check in checks) and not unexpected,
            'unexpected_duplicate_pairs': sorted(unexpected)}
