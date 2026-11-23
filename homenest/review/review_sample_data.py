"""Isolated, reproducible Vietnamese property-review scenarios.

These are fictional asking-price observations, never verified market prices.
Original records stay labeled and excluded from training. Analysis projections
are allowed only for this dataset in the dedicated administrator sample source.
"""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

from homenest.paths import PROJECT_ROOT

DATASET_ID = 'homenest-review-scenarios-v1'
LOCAL_TIME = timezone(timedelta(hours=7))
ROOT = PROJECT_ROOT
MAX_RECORDS = 100


def _moment(now=None):
    if now is None:
        return datetime.now(LOCAL_TIME).replace(microsecond=0)
    if isinstance(now, str):
        now = datetime.fromisoformat(now.replace('Z', '+00:00'))
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError('Thời điểm tạo dữ liệu phải có múi giờ.')
    return now.astimezone(LOCAL_TIME).replace(microsecond=0)


def sample_data_dir():
    configured = os.environ.get('HOMENEST_REVIEW_SAMPLE_DIR')
    return Path(configured).expanduser().resolve() if configured else ROOT / 'runtime' / 'review-test'


def build_review_sample_dataset(now=None):
    moment = _moment(now)
    records, scenarios = [], []

    def listing(number, scenario, **changes):
        title = changes.pop('title', 'Nhà phố có sân trước và hai phòng ngủ')
        record = {
            'id': 910000 + number, 'title': title, 'type': 'Nhà phố', 'status': 'Bán',
            'price': 5_600_000_000, 'area': 80, 'area_basis': 'land',
            'house_number': str(900 + number), 'street': 'Đường số 12',
            'ward': 'Phường Bình Trưng', 'district': 'Thủ Đức', 'province': 'Thành phố Hồ Chí Minh',
            'address': f'{900 + number} Đường số 12, Phường Bình Trưng, Thành phố Hồ Chí Minh',
            'location': 'Thủ Đức, Thành phố Hồ Chí Minh',
            'description': (f'Căn nhà mã hồ sơ VH-{number:03d}, có sân trước để xe, phòng khách riêng, '
                            'bếp cuối nhà và hai phòng ngủ thông thoáng. Hiện trạng cần được xem trực tiếp; '
                            'diện tích và giấy tờ được người đăng khai báo, chưa có xác minh độc lập.'),
            'bedroom_count': 2, 'bathroom_count': 2, 'floor_count': 2,
            'front_width_m': 4.5, 'road_width_m': 8, 'legal_status': 'Người đăng khai có giấy chứng nhận',
            'user_id': f'nguoidang-{number:03d}@review.example.test',
            # 000 is deliberately not a callable Vietnamese subscriber prefix.
            'contact': f'000 100 {number:04d}',
            'url': f'https://listings.review.example.test/tin/{910000 + number}',
            'source_url': f'https://listings.review.example.test/tin/{910000 + number}',
            'created_at': (moment - timedelta(days=3)).isoformat(),
            'observed_at': (moment - timedelta(days=2)).isoformat(),
            'images': ['assets/properties/modern-home.jpg'],
            'image_hashes': [sha256(f'{DATASET_ID}:photo:{number}'.encode()).hexdigest()],
            'image_provenance': 'Ảnh thư viện chỉ minh họa; mã băm là tín hiệu giả lập của kịch bản.',
            'is_synthetic': True, 'test_fixture': True, 'training_excluded': True,
            'source_type': 'review_fixture', 'review_sample_dataset_id': DATASET_ID,
            'review_sample_scenario_id': scenario, 'review_sample_record_role': 'subject',
            'sample_disclaimer': 'Dữ liệu hư cấu để kiểm thử, không phải tin bán hoặc giá giao dịch thực tế.',
            'publication_status': 'sample_private', 'visibility': 'private', 'is_public': False,
        }
        record.update(changes)
        if record['type'] == 'Căn hộ':
            # Distinguish the floor of a unit from the storeys of its tower.
            match = re.fullmatch(r'[A-Z]+(\d{2})\d{2}', str(record.get('unit_number') or ''))
            record['floor'] = int(match[1]) if match else None
            record['floor_count'] = 24
            record['images'] = ['assets/properties/interior-living.jpg']
        elif record['type'] == 'Đất nền':
            record['images'] = ['assets/properties/landscape-concept.svg']
        records.append(record)
        return record

    def scenario(code, title, description, members, *, relation, group=False, kind=None,
                 conflicts=(), action='REQUEST_VERIFICATION', steps=(), caution='',
                 expected_pairs=None, forbidden_pairs=None, group_count=None, search_listing_id=None):
        pairs = [[members[left]['id'], members[right]['id']]
                 for left in range(len(members)) for right in range(left + 1, len(members))]
        scenarios.append({
            'id': code, 'title': title, 'description': description,
            'listing_ids': [item['id'] for item in members], 'ground_truth_relation': relation,
            'search_listing_id': search_listing_id if search_listing_id is not None else members[0]['id'],
            'expected_group': group, 'expected_group_kind': kind,
            'expected_conflict_codes': list(conflicts), 'suggested_admin_action': action,
            'verification_steps': list(steps), 'caution': caution,
            'expected_pairs': expected_pairs if expected_pairs is not None else pairs if group else [],
            'expected_separate_pairs': forbidden_pairs if forbidden_pairs is not None else [] if group else pairs,
            'expected_group_count': group_count,
        })

    apartment = {'type': 'Căn hộ', 'area_basis': 'floor', 'area': 70, 'price': 4_900_000_000,
        'province': 'Thành phố Hà Nội', 'district': 'Nam Từ Liêm', 'ward': 'Phường Từ Liêm',
        'street': 'Hàm Nghi', 'house_number': '901', 'building_id': 'VH-AN-HOA-T1',
        'unit_number': 'A1208', 'address': '901 Hàm Nghi, tòa An Hòa T1, căn A1208, Hà Nội',
        'location': 'Nam Từ Liêm, Hà Nội', 'latitude': 21.0281, 'longitude': 105.7679,
        'coordinate_accuracy_m': 15, 'coordinate_precision': 'entrance',
        'description': 'Căn góc A1208 tòa An Hòa T1, diện tích thông thủy 70 m², hai phòng ngủ và hai vệ sinh. '
                       'Ban công phòng khách hướng sân nội khu, bếp có cửa riêng, bàn giao nội thất cơ bản. '
                       'Phí dịch vụ và hiện trạng pháp lý cần đối chiếu khi xem căn hộ.'}
    a = listing(1, 'S01', title='Căn góc A1208 An Hòa T1, 70 m², hai phòng ngủ', **apartment)
    b = listing(2, 'S01', title=a['title'], **apartment)
    b.update(url=a['url'] + '?utm_source=nhom-moi-gioi', source_url=a['source_url'] + '?utm_source=nhom-moi-gioi',
             user_id=a['user_id'], contact=a['contact'], image_hashes=deepcopy(a['image_hashes']))
    scenario('S01', 'Đăng lại nguyên tin, URL có mã theo dõi',
        'Cùng mã căn, diện tích, ảnh giả lập và URL nguồn; bản thứ hai chỉ có mã theo dõi quảng cáo.', [a,b],
        relation='same_property_repost', group=True, kind='duplicate_candidate', action='LINK_AS_DUPLICATE',
        steps=('Đối chiếu URL đã bỏ utm_source và mã căn A1208.', 'Chọn một bản đại diện, giữ lịch sử của cả hai tin.'))

    a = listing(3, 'S02', house_number='928', address='928 Đường số 12, Phường Bình Trưng, Thành phố Hồ Chí Minh',
                title='Nhà phố 928 Đường số 12, 80 m², sân trước rộng')
    b = listing(4, 'S02', house_number='928', address=a['address'], title=a['title'], description=a['description'],
                price=9_200_000_000, image_hashes=deepcopy(a['image_hashes']))
    scenario('S02', 'Cùng nhà nhưng chênh giá lớn', 'Hai môi giới cùng chào một nhà, giá 5,6 và 9,2 tỷ trong cùng ngày.',
        [a,b], relation='same_property_price_conflict', group=True, kind='duplicate_candidate',
        conflicts=('price_difference','unit_price_difference'),
        steps=('Đối chiếu giá từng tin với các mẫu độc lập S20.', 'Yêu cầu xác nhận giá đang áp dụng; không tự kết luận tin nào gian lận.'))

    a = listing(5, 'S03', house_number='715', street='Nguyễn Văn Linh', district='Hải Châu', province='Đà Nẵng',
                ward='Phường Hòa Cường', address='715 Nguyễn Văn Linh, Đà Nẵng', location='Hải Châu, Đà Nẵng',
                title='Nhà 715 Nguyễn Văn Linh, ba phòng ngủ', area=90, price=7_200_000_000, bedroom_count=3)
    b = listing(6, 'S03', house_number='715', street=a['street'], district=a['district'], province=a['province'],
                ward=a['ward'], address=a['address'], location=a['location'], title=a['title'], area=112,
                price=a['price'], source_url=a['source_url'], url=a['url'], image_hashes=deepcopy(a['image_hashes']), bedroom_count=3)
    scenario('S03', 'Diện tích cùng cơ sở bị khai khác', 'Cùng URL và thửa nhà nhưng diện tích đất là 90 và 112 m².',
        [a,b], relation='same_property_area_conflict', group=True, kind='duplicate_candidate', conflicts=('area_difference',),
        steps=('Đối chiếu giấy tờ và cơ sở diện tích đất.', 'Giữ khỏi huấn luyện cho tới khi mâu thuẫn trọng yếu được xử lý.'))

    rental = dict(apartment, unit_number='B0906', building_id='VH-AN-HOA-T2',
                  address='903 Hàm Nghi, tòa An Hòa T2, căn B0906, Hà Nội', house_number='903',
                  status='Cho thuê', title='Cho thuê căn B0906 An Hòa T2, 70 m², nội thất cơ bản')
    a = listing(7, 'S04', **dict(rental, price=15_000_000, rental_period='month'))
    b = listing(8, 'S04', **dict(rental, price=180_000_000, rental_period='year'))
    scenario('S04', 'Giá thuê theo tháng và theo năm', 'Cùng tài sản, 15 triệu/tháng và 180 triệu/năm; không được so trực tiếp hai tổng giá.',
        [a,b], relation='same_property_different_rental_period', group=True, kind='duplicate_candidate',
        conflicts=('transaction_or_period_difference',), action='NEEDS_MANUAL_REVIEW',
        steps=('Đọc chu kỳ thuê trước khi xem tỷ lệ chênh giá.', 'Xác minh điều kiện thanh toán; không gộp hai target tháng/năm.'))

    dual = dict(apartment, unit_number='C1503', building_id='VH-AN-HOA-T3', house_number='905',
                address='905 Hàm Nghi, tòa An Hòa T3, căn C1503, Hà Nội')
    a = listing(9, 'S05', **dual, title='Bán căn C1503 An Hòa T3 có thể nhận nhà ngay')
    b = listing(10, 'S05', **dict(dual, status='Cho thuê', price=16_000_000), rental_period='month',
                title='Cho thuê căn C1503 An Hòa T3, hợp đồng tối thiểu một năm')
    scenario('S05', 'Cùng căn hộ vừa bán vừa cho thuê', 'Danh tính tài sản trùng nhưng hai nhu cầu khác nhau và có thể cùng hợp lệ.',
        [a,b], relation='same_property_different_transaction', group=True, kind='duplicate_candidate',
        conflicts=('transaction_or_period_difference',), action='NEEDS_MANUAL_REVIEW',
        steps=('Giữ riêng ngữ nghĩa giá bán và giá thuê.', 'Không tự coi tin cho thuê là một bản trùng cần ẩn của tin bán.'),
        caution='Nhóm rà soát không đồng nghĩa xác nhận hai giao dịch là tin đăng trùng.')

    a = listing(11, 'S06', **dict(apartment, unit_number='A0801',
                address='901 Hàm Nghi, tòa An Hòa T1, căn A0801, Hà Nội'), title='Căn A0801 An Hòa T1, 70 m²')
    b = listing(12, 'S06', **dict(apartment, unit_number='A0802',
                address='901 Hàm Nghi, tòa An Hòa T1, căn A0802, Hà Nội'), title='Căn A0802 An Hòa T1, 70 m²')
    scenario('S06', 'Hai căn cạnh nhau cùng tòa và diện tích', 'Mã căn A0801 và A0802 khác nhau dù mọi tiện ích và diện tích tương tự.',
        [a,b], relation='different_apartment_units', action='MARK_AS_NOT_DUPLICATE',
        steps=('Kiểm tra mã căn trước khi dựa vào tọa độ hoặc diện tích.',), caution='Không được ghép thành nhóm trùng.')

    a = listing(13, 'S07', house_number='941', address='941 Đường số 12, Phường Bình Trưng, Thành phố Hồ Chí Minh')
    b = listing(14, 'S07', house_number='943', address='943 Đường số 12, Phường Bình Trưng, Thành phố Hồ Chí Minh',
                contact=a['contact'], user_id=a['user_id'], description=a['description'])
    scenario('S07', 'Nhà liền kề khác số nhà', 'Cùng môi giới và mẫu mô tả, nhưng số nhà 941 và 943 khác nhau.', [a,b],
        relation='different_numbered_houses', action='MARK_AS_NOT_DUPLICATE', steps=('Đối chiếu số nhà trên hai bản ghi.',))

    broker = 'moi-gioi-an@review.example.test'
    a = listing(15, 'S08', user_id=broker, contact='000 200 0015', house_number='951',
                address='951 Đường số 12, Phường Bình Trưng, Thành phố Hồ Chí Minh', title='Nhà phố có sân sau, hẻm ô tô')
    b = listing(16, 'S08', user_id=broker, contact=a['contact'], house_number='953',
                address='953 Đường số 12, Phường Bình Trưng, Thành phố Hồ Chí Minh', title='Nhà ba tầng mặt đường cần bán', area=100)
    b['floor_count'] = 3
    c = listing(17, 'S08', user_id=broker, contact=a['contact'], house_number='955',
                address='955 Đường số 12, Phường Bình Trưng, Thành phố Hồ Chí Minh', title='Nhà một trệt một lầu gần công viên', area=65)
    scenario('S08', 'Một môi giới đăng ba tài sản', 'Cùng liên hệ là tín hiệu hỗ trợ, không phải danh tính bất động sản.', [a,b,c],
        relation='same_broker_different_properties', action='MARK_AS_NOT_DUPLICATE', steps=('So địa chỉ từng tài sản, không ghép theo số liên hệ.',))

    a = listing(18, 'S09', **dict(apartment, unit_number='D0501', building_id='VH-AN-HOA-T4', house_number='907',
                address='907 Hàm Nghi, tòa An Hòa T4, căn D0501, Hà Nội'),
                title='Căn D0501 An Hòa T4, hình phối cảnh dự án', image_type='illustration')
    b = listing(19, 'S09', **dict(apartment, unit_number='D0502', building_id='VH-AN-HOA-T4', house_number='907',
                address='907 Hàm Nghi, tòa An Hòa T4, căn D0502, Hà Nội'),
                title='Căn D0502 An Hòa T4, hình phối cảnh dự án', image_type='illustration', image_hashes=deepcopy(a['image_hashes']))
    scenario('S09', 'Hai tin dùng cùng ảnh phối cảnh có nhãn', 'Ảnh đã được ghi là minh họa dự án, không được dùng làm bằng chứng cùng căn.',
        [a,b], relation='different_units_shared_illustration', action='MARK_AS_NOT_DUPLICATE', steps=('Kiểm tra nhãn loại ảnh và mã căn.',))

    a = listing(20, 'S10', house_number='968', street='Nguyễn Đình Chiểu', address='968 Nguyễn Đình Chiểu, Thành phố Hồ Chí Minh',
                title='Nhà 968 Nguyễn Đình Chiểu, mặt tiền 4,5 m', description='Nhà số 968 Nguyễn Đình Chiểu, có giếng trời giữa nhà, '
                'sân thượng phía sau và hai phòng ngủ. Gia đình đang sử dụng, lịch xem nhà cần hẹn trước. Diện tích đất khai báo 80 m².')
    b = listing(21, 'S10', house_number='968', street='Duong Nguyen Dinh Chieu',
                address='968 Nguyen Dinh Chieu, Thanh pho Ho Chi Minh', title='Nha 968 Nguyen Dinh Chieu mat tien 4,5 m',
                description=a['description'], contact=a['contact'])
    scenario('S10', 'Địa chỉ có dấu và không dấu', 'Cách viết địa chỉ khác nhau, nhưng số nhà và tên đường chuẩn hóa trùng khớp.',
        [a,b], relation='same_property_address_variant', group=True, kind='duplicate_candidate', action='LINK_AS_DUPLICATE',
        steps=('Đọc địa chỉ sau chuẩn hóa dấu, số nhà và tên đường.',))

    a = listing(22, 'S11', **dict(apartment, unit_number='', house_number='', address='Khu vực Hàm Nghi, Hà Nội',
                latitude=21.0277, longitude=105.7682, map_location_approximate=True, coordinate_accuracy_m=500),
                title='Căn hộ hai phòng ngủ gần công viên')
    b = listing(23, 'S11', **dict(apartment, unit_number='', house_number='', address='Khu vực Hàm Nghi, Hà Nội',
                latitude=21.02771, longitude=105.76821, map_location_approximate=True, coordinate_accuracy_m=500),
                title='Căn hộ thoáng sáng cần bán')
    scenario('S11', 'Hai điểm bản đồ gần nhau nhưng vị trí chỉ xấp xỉ', 'Tọa độ cách nhau vài mét do cùng ghim dự án; thiếu mã căn và số nhà.',
        [a,b], relation='insufficient_identity_nearby_map_pins', action='REQUEST_VERIFICATION',
        steps=('Yêu cầu mã căn và vị trí cụ thể.',), caution='Không kết luận trùng chỉ vì khoảng cách bản đồ nhỏ.')

    a = listing(24, 'S12', title='Nhà cần bán, chưa bổ sung thông tin', price=None, area=0,
                house_number='', street='', address='Khu vực Bình Trưng', contact='', url='', source_url='', description='')
    b = listing(25, 'S12', title='Căn hộ chưa khai diện tích và kỳ thuê', type='Căn hộ', status='Cho thuê',
                price=12_000_000, area=None, rental_period=None, house_number='', unit_number='',
                street='', address='Khu vực Từ Liêm, Hà Nội', province='Hà Nội', district='Nam Từ Liêm',
                location='Nam Từ Liêm, Hà Nội', url='', source_url='')
    b.pop('id')
    b['source_listing_id'] = 910025
    # Keep the manifest addressable while explicitly testing a missing primary ID.
    b['review_sample_display_id'] = 910025
    scenario('S12', 'Thiếu trường dữ liệu và mã tin chính', 'Một tin thiếu giá/diện tích; tin còn lại chỉ có source_listing_id và thiếu kỳ thuê.',
        [a, dict(b, id=910025)], relation='incomplete_independent_records', action='REQUEST_VERIFICATION',
        steps=('Xem bảng điểm chất lượng và các trường bắt buộc bị thiếu.', 'Không suy đoán giá hoặc kỳ thuê để đưa vào huấn luyện.'))
    scenarios[-1]['expected_quality_codes'] = {'910024':['missing_or_invalid_price','missing_or_invalid_area'],
                                              '910025':['missing_or_invalid_area','missing_rental_period']}

    a = listing(26, 'S13', house_number='981', address='981 Đường số 12, Phường Bình Trưng, Thành phố Hồ Chí Minh',
                title='Nhà số 981 Đường số 12, 80 m²', price=6_000_000_000,
                observed_at=(moment-timedelta(days=35)).isoformat(), created_at=(moment-timedelta(days=36)).isoformat())
    b = listing(27, 'S13', house_number='981', address=a['address'], title=a['title'], description=a['description'],
                user_id=a['user_id'], contact=a['contact'], price=5_800_000_000,
                image_hashes=deepcopy(a['image_hashes']))
    scenario('S13', 'Đăng lại hợp lệ sau khi điều chỉnh giá', 'Cùng người đăng, bản cũ 35 ngày trước và bản mới giảm giá; có thể là cập nhật hợp lệ.',
        [a,b], relation='legitimate_repost_after_price_update', group=True, kind='duplicate_candidate',
        conflicts=('possible_price_update',), action='KEEP_CANONICAL',
        steps=('Đọc thứ tự ngày quan sát và người đăng.', 'Liên hệ xác nhận bản giá mới; giữ bản cũ như lịch sử, không coi là gian lận.'))

    common = {'province':'Đà Nẵng','district':'Sơn Trà','ward':'Phường An Hải','street':'Phạm Cự Lượng',
              'house_number':'875','address':'875 Phạm Cự Lượng, Đà Nẵng','location':'Sơn Trà, Đà Nẵng',
              'title':'Nhà 875 Phạm Cự Lượng, ba tầng, có sân để xe','area':100,'floor_count':3}
    a = listing(28, 'S14', **common, price=8_200_000_000)
    b = listing(29, 'S14', **common, price=8_300_000_000, image_hashes=deepcopy(a['image_hashes']))
    c = listing(30, 'S14', **common, price=8_900_000_000, image_hashes=deepcopy(a['image_hashes']))
    scenario('S14', 'Một tài sản được ba môi giới đăng', 'Nhóm ba bản đăng cùng nhà; admin phải xem đủ các cặp trước khi chọn bản đại diện.',
        [a,b,c], relation='three_advertisements_same_property', group=True, kind='duplicate_candidate',
        conflicts=('price_difference',), steps=('Chuyển giữa cả ba cặp trong một hồ sơ.', 'Kiểm tra giá và nguồn từng bản, lưu một quyết định chung.'))

    a = listing(31, 'S15', house_number='991', address='991 Đường số 12, Phường Bình Trưng, Thành phố Hồ Chí Minh',
                title='Nhà số 991 có sân trước, ảnh người đăng cung cấp')
    b = listing(32, 'S15', house_number='993', address='993 Đường số 12, Phường Bình Trưng, Thành phố Hồ Chí Minh',
                title='Nhà số 993 mặt tiền rộng, ảnh người đăng cung cấp', image_hashes=deepcopy(a['image_hashes']))
    scenario('S15', 'Dùng chung ảnh nhưng số nhà mâu thuẫn', 'Ảnh chưa ghi là minh họa xuất hiện ở hai địa chỉ khác số nhà.',
        [a,b], relation='reused_photo_incompatible_identity', group=True, kind='evidence_reuse',
        conflicts=('image_reuse_uncertain_identity','location_or_identity_conflict'), action='REQUEST_VERIFICATION',
        steps=('Yêu cầu ảnh thực tế riêng cho từng nhà.', 'Không tự xác nhận cùng tài sản hoặc giả mạo ảnh.'))

    a = listing(33, 'S16', house_number='997', address='997 Đường số 12, Phường Bình Trưng, Thành phố Hồ Chí Minh',
                title='Nhà số 997 cần bán giá 4,2 tỷ', price=5_600_000_000)
    b = listing(34, 'S16', house_number='997', address=a['address'], title='Nhà số 997 cần bán, thông tin đang đối chiếu',
                price=a['price'], image_hashes=deepcopy(a['image_hashes']))
    scenario('S16', 'Giá trong tiêu đề khác trường giá', 'Tiêu đề ghi 4,2 tỷ nhưng trường giá là 5,6 tỷ; bản thứ hai không có giá trong tiêu đề.',
        [a,b], relation='same_property_internal_advertised_price_mismatch', group=True, kind='duplicate_candidate',
        conflicts=('advertised_price_mismatch',), steps=('So giá cấu trúc với nội dung quảng cáo.', 'Yêu cầu cập nhật thông tin nhất quán trước khi duyệt.'))

    a = listing(35, 'S17', house_number='611', street='Lê Văn Việt', address='611 Lê Văn Việt, Thành phố Hồ Chí Minh',
                title='Nhà 611 Lê Văn Việt, đất 50 m², ba tầng', area=50, area_basis='land', floor_count=3)
    b = listing(36, 'S17', house_number='611', street=a['street'], address=a['address'], title=a['title'],
                area=150, area_basis='floor', source_url=a['source_url'], url=a['url'], floor_count=3)
    scenario('S17', 'Diện tích đất và tổng sàn khác cơ sở', 'Bản A ghi đất 50 m²; bản B ghi tổng sàn 150 m². Không được tính chênh đơn giá trên hai cơ sở.',
        [a,b], relation='same_property_different_area_basis', group=True, kind='duplicate_candidate',
        conflicts=('different_area_basis',), action='NEEDS_MANUAL_REVIEW',
        steps=('Đọc cơ sở diện tích từng bản.', 'Tách diện tích đất và sàn, không tự sửa một số thành số còn lại.'))

    a = listing(37, 'S18', house_number='621', street='Lê Văn Việt', address='621 Lê Văn Việt, Thành phố Hồ Chí Minh',
                title='Nhà 621 Lê Văn Việt, bản ghi nguồn cũ', observed_at=(moment-timedelta(days=260)).isoformat())
    b = listing(38, 'S18', house_number='621', street=a['street'], address=a['address'], title='Nhà 621 Lê Văn Việt, ngày nguồn cần kiểm tra',
                observed_at=(moment+timedelta(days=2)).isoformat(), source_url=a['source_url'], url=a['url'])
    scenario('S18', 'Ngày quan sát quá cũ và ngày trong tương lai', 'Bản cũ 260 ngày và bản có ngày tương lai không được dùng làm giá tham chiếu cập nhật.',
        [a,b], relation='same_property_unreliable_dates', group=True, kind='duplicate_candidate',
        conflicts=('future_observation',), steps=('Kiểm tra ngày nguồn và múi giờ.', 'Không lấy ngày tương lai làm bằng chứng bản mới hơn đáng tin.'))

    a = listing(39, 'S19', house_number='631', street='Lê Văn Việt', address='631 Lê Văn Việt, Thành phố Hồ Chí Minh',
                source_url='https://portal.review.example.test/listing?id=631', url='https://portal.review.example.test/listing?id=631')
    b = listing(40, 'S19', house_number='633', street='Lê Văn Việt', address='633 Lê Văn Việt, Thành phố Hồ Chí Minh',
                source_url='https://portal.review.example.test/listing?id=633', url='https://portal.review.example.test/listing?id=633')
    scenario('S19', 'URL cùng đường dẫn nhưng mã tin khác trong query', 'id=631 và id=633 là tham số định danh, không phải mã theo dõi được phép bỏ.',
        [a,b], relation='different_properties_meaningful_query_ids', action='MARK_AS_NOT_DUPLICATE',
        steps=('Giữ tham số id khi chuẩn hóa URL.',))

    comparables = []
    for offset, (area, price) in enumerate(((78,5_382_000_000),(82,5_740_000_000),(85,6_035_000_000),(90,6_480_000_000)), start=41):
        comparable = listing(offset, 'S20', house_number=str(1000+offset*2),
            address=f'{1000+offset*2} Đường số 12, Phường Bình Trưng, Thành phố Hồ Chí Minh',
            title=f'Nhà riêng mã đối chiếu BT-{offset}, diện tích {area} m²', area=area, price=price,
            review_sample_record_role='market_comparable')
        comparables.append(comparable)
    for offset, (unit, area, price) in enumerate((('A0603',68,4_624_000_000),('A1005',72,4_968_000_000),
                                               ('A1606',75,5_250_000_000),('A1809',80,5_680_000_000)), start=45):
        comparable = listing(offset, 'S20', **dict(apartment, unit_number=unit, area=area, price=price,
            address=f'901 Hàm Nghi, tòa An Hòa T1, căn {unit}, Hà Nội'),
            title=f'Căn {unit} An Hòa T1, {area} m², hồ sơ độc lập',
            review_sample_record_role='market_comparable')
        comparables.append(comparable)
    scenario('S20', 'Tám tài sản tham chiếu độc lập',
        'Bốn nhà Bình Trưng và bốn căn Hàm Nghi có mã riêng, ngày gần hiện tại, giá chào hợp lý trong bối cảnh hư cấu.',
        comparables, relation='independent_market_comparables', action='MARK_AS_NOT_DUPLICATE',
        steps=('Xem số mẫu độc lập của S01 và S02.', 'Kiểm tra không trộn căn hộ Hà Nội vào giá nhà Thành phố Hồ Chí Minh.'),
        caution='Các số tiền được thiết kế để kiểm thử thuật toán; không phải dữ liệu thị trường đã khảo sát.')

    land = {'type': 'Đất nền', 'area_basis': 'land', 'area': 100, 'price': 2_100_000_000,
        'province': 'Cần Thơ', 'district': 'Cái Răng', 'ward': 'Phường Hưng Phú',
        'street': 'Đường nội bộ số 5', 'house_number': 'Lô 29',
        'address': 'Lô 29 Đường nội bộ số 5, khu dân cư Hưng Phú, Cần Thơ',
        'location': 'Cái Răng, Cần Thơ', 'front_width_m': 5, 'road_width_m': 7,
        'bedroom_count': None, 'bathroom_count': None, 'floor_count': None,
        'parcel_number': 'VH-29', 'map_sheet_number': 'VH-12',
        'latitude': 10.0107, 'longitude': 105.7891, 'coordinate_accuracy_m': 20,
        'coordinate_precision': 'parcel',
        'description': 'Lô đất ký hiệu VH-29, ngang 5 m dài 20 m, đường nội bộ khai báo rộng 7 m. '
                       'Hiện trạng là đất trống, ranh giới có cọc tạm. Người đăng khai đất ở đô thị; '
                       'pháp lý, quy hoạch, lộ giới và mốc ranh cần được kiểm tra riêng với hồ sơ hợp lệ.'}
    a = listing(49, 'S21', **land, title='Lô VH-29 Hưng Phú, 100 m², đường nội bộ 7 m')
    b = listing(50, 'S21', **dict(land, price=2_150_000_000), title='Bán lô VH-29 Hưng Phú, ngang 5 m',
                source_url=a['source_url'], url=a['url'], image_hashes=deepcopy(a['image_hashes']))
    scenario('S21', 'Đất nền đăng qua hai kênh, giá làm tròn khác nhau',
        'Cùng URL nguồn, ký hiệu lô và diện tích; giá 2,10 và 2,15 tỷ cần được đối chiếu, không tự sửa theo bản rẻ hơn.',
        [a,b], relation='same_land_parcel_reposted', group=True, kind='duplicate_candidate',
        steps=('Đối chiếu ký hiệu lô VH-29 và URL nguồn.', 'Kiểm tra giá hiện hành, quy hoạch và ranh giới bằng hồ sơ riêng.'))

    a = listing(51, 'S22', **dict(land, house_number='Lô 30', parcel_number='VH-30',
        address='Lô 30 Đường nội bộ số 5, khu dân cư Hưng Phú, Cần Thơ', latitude=10.01075, longitude=105.7891,
        description='Lô đất ký hiệu VH-30, ngang 5 m dài 20 m. '
                    'Đất trống bên cạnh VH-29, có lối đi riêng. Mọi số liệu và pháp lý cần kiểm tra tại hiện trường.'),
        title='Lô VH-30 Hưng Phú, 100 m²')
    b = listing(52, 'S22', **dict(land, house_number='Lô 31', parcel_number='VH-31',
        address='Lô 31 Đường nội bộ số 5, khu dân cư Hưng Phú, Cần Thơ', latitude=10.01080, longitude=105.7891,
        description='Lô đất ký hiệu VH-31, ngang 5 m dài 20 m. '
                    'Đất trống tách biệt VH-30, chủ đăng khác. Mọi số liệu và pháp lý cần kiểm tra tại hiện trường.'),
        title='Lô VH-31 Hưng Phú, 100 m²')
    scenario('S22', 'Hai lô liền kề cùng kích thước, ghim bản đồ gần nhau',
        'VH-30 và VH-31 là hai lô khác nhau dù diện tích, đường và tọa độ gần như giống nhau.',
        [a,b], relation='adjacent_distinct_land_parcels', action='MARK_AS_NOT_DUPLICATE',
        steps=('Đọc số lô và mã thửa trước khi so khoảng cách.',), caution='Không ghép hai lô đất chỉ vì gần nhau và cùng diện tích.')

    bridge = {'province':'Hải Phòng', 'district':'Ngô Quyền', 'ward':'Phường Gia Viên',
        'street':'Nguyễn Bỉnh Khiêm', 'location':'Ngô Quyền, Hải Phòng', 'price':4_800_000_000,
        'title':'Nhà phố Nguyễn Bỉnh Khiêm, 80 m², có sân để xe'}
    a = listing(53, 'S23', **bridge, house_number='771', address='771 Nguyễn Bỉnh Khiêm, Hải Phòng',
        description='Nhà số 771 có hai phòng ngủ, sân nhỏ phía trước và giếng trời cuối nhà. '
                    'Ảnh chụp là của hồ sơ VH-771, lịch xem cần hẹn trước với người đăng.')
    c = listing(55, 'S23', **bridge, house_number='775', address='775 Nguyễn Bỉnh Khiêm, Hải Phòng',
        description='Nhà số 775 có ba phòng ngủ và sân sau, hiện còn đồ đạc của chủ sử dụng. '
                    'Ảnh chụp là của hồ sơ VH-775, diện tích cần đối chiếu bản vẽ trước khi đặt cọc.')
    b = listing(54, 'S23', **bridge, house_number='', address='Khu vực Nguyễn Bỉnh Khiêm, Hải Phòng',
        address_masked=True, address_precision='street', source_url=a['source_url'], url=a['url'],
        description=c['description'], image_hashes=deepcopy(c['image_hashes']))
    scenario('S23', 'Bản trung gian tạo cầu nối giữa hai nhà khác nhau',
        'B dùng URL của A nhưng ảnh/nội dung của C. A và C khác số nhà; không được suy luận bắc cầu rằng cả ba cùng tài sản.',
        [a,b,c], relation='ambiguous_bridge_between_distinct_properties', group=True, kind='unresolved_bridge',
        action='NEEDS_MANUAL_REVIEW', expected_pairs=[[a['id'],b['id']],[b['id'],c['id']]],
        forbidden_pairs=[[a['id'],c['id']]], group_count=2, search_listing_id=b['id'],
        steps=('Mở hai nhóm có chung bản trung gian 910054.', 'Đối chiếu ảnh và URL bản B với bản gốc, không ghép toàn bộ ba tin.'),
        caution='A và C là hai tài sản khác nhau; liên kết qua B chỉ là bằng chứng cần xác minh.')

    rental_house = {'province':'Thành phố Hồ Chí Minh', 'district':'Bình Thạnh', 'ward':'Phường Bình Lợi Trung',
        'street':'Đường số 8', 'house_number':'782', 'address':'782 Đường số 8, Thành phố Hồ Chí Minh',
        'location':'Bình Thạnh, Thành phố Hồ Chí Minh', 'type':'Biệt thự', 'area':120,
        'status':'Cho thuê', 'bedroom_count':3, 'bathroom_count':3, 'road_width_m':6,
        'title':'Nhà sân vườn 782 Đường số 8, ba phòng ngủ'}
    a = listing(56, 'S24', **rental_house, price=1_200_000, rental_period='day')
    b = listing(57, 'S24', **rental_house, price=24_000_000, rental_period='month')
    scenario('S24', 'Thuê ngắn ngày và thuê nguyên tháng',
        'Cùng nhà, hai sản phẩm 1,2 triệu/ngày và 24 triệu/tháng. Không dùng tỷ lệ tổng giá để kết luận sai giá.',
        [a,b], relation='same_property_day_vs_month_rental', group=True, kind='duplicate_candidate',
        conflicts=('transaction_or_period_difference',), action='NEEDS_MANUAL_REVIEW',
        steps=('Đọc chu kỳ và điều kiện hợp đồng, số khách, phụ phí.', 'Không gộp hai đơn vị thuê thành một target huấn luyện.'))

    a = listing(58, 'S25', **dict(apartment, unit_number='F1106', building_id='VH-HA-AN-T1',
        house_number='915', address='915 Hàm Nghi, tòa Hà An T1, căn F1106, Hà Nội'),
        title='Căn F1106 Hà An T1, hồ sơ Hà Nội')
    b = listing(59, 'S25', province='Đà Nẵng', district='Sơn Trà', ward='Phường An Hải',
        street='Ngô Quyền', house_number='915', address='915 Ngô Quyền, Đà Nẵng', location='Sơn Trà, Đà Nẵng',
        type='Căn hộ', unit_number='F1106', building_id='VH-DN-T1', area_basis='floor', area=70,
        title='Căn F1106, URL nguồn bị gắn nhầm địa phương', source_url=a['source_url'], url=a['url'],
        latitude=16.0714, longitude=108.2324, coordinate_accuracy_m=10, coordinate_precision='rooftop')
    scenario('S25', 'URL nguồn trùng nhưng địa phương và tòa nhà mâu thuẫn',
        'Một URL bị bộ tổng hợp gắn cho hai tỉnh/thành. Điểm URL cao vẫn phải hiển thị mâu thuẫn vật lý, không cho hợp nhất vội.',
        [a,b], relation='source_url_collision_incompatible_physical_identity', group=True, kind='duplicate_candidate',
        conflicts=('location_or_identity_conflict',), action='REQUEST_VERIFICATION',
        steps=('So tỉnh/thành, tòa và tọa độ chính xác của từng bản.', 'Kiểm tra lại nguồn trước khi coi URL là danh tính tài sản.'),
        caution='Dấu hiệu trùng URL không phủ nhận hai địa điểm khác nhau; chưa đủ cơ sở chọn tin gốc.')

    land_comparables = []
    for number, area, price in ((60,95,1_995_000_000),(61,100,2_150_000_000),
                               (62,105,2_310_000_000),(63,110,2_365_000_000)):
        parcel = 'VH-' + str(number)
        row = listing(number, 'S26', **dict(land, area=area, price=price, house_number='Lô '+str(number),
            parcel_number=parcel, address=f'Lô {number} Đường nội bộ số 5, khu dân cư Hưng Phú, Cần Thơ',
            latitude=10.0107+(number-60)*.00005, longitude=105.7902,
            description=f'Lô đất {parcel} có ký hiệu và địa chỉ riêng, diện tích khai báo {area} m². '
                        'Đây là hồ sơ đối chiếu độc lập trong bộ kiểm thử; giá chào và pháp lý chưa được xác minh.'),
            title=f'Lô {parcel} Hưng Phú, diện tích {area} m², hồ sơ độc lập',
            review_sample_record_role='market_comparable')
        land_comparables.append(row)
    scenario('S26', 'Bốn lô đất tham chiếu độc lập cùng khu vực',
        'Các lô riêng có đơn giá chào quanh 21–22 triệu/m² trong bối cảnh mô phỏng, phục vụ đối chiếu S21.',
        land_comparables, relation='independent_land_market_comparables', action='MARK_AS_NOT_DUPLICATE',
        steps=('Xác nhận bốn mẫu có mã lô riêng và không trùng nhóm đang xét.', 'Không trộn giá đất Cần Thơ vào giá căn hộ Hà Nội.'))

    return {'metadata': {'dataset_id':DATASET_ID, 'schema_version':1, 'generated_at':moment.isoformat(),
        'record_count':len(records), 'scenario_count':len(scenarios), 'is_synthetic':True,
        'training_excluded':True, 'purpose':'Admin review acceptance testing in an isolated source only',
        'provenance':'Toàn bộ tài sản, người đăng, URL và giá được tạo hư cấu. Tên vùng/đường chỉ làm bối cảnh.',
        'contact_policy':'Email/URL dùng miền example.test; số liên hệ bắt đầu bằng 000 và không dùng để gọi.',
        'price_policy':'Giá chào mô phỏng, không phải giá giao dịch hoặc kết quả định giá đã xác minh.',
        'image_policy':'Ảnh thư viện HomeNest có tính minh họa; fingerprint ảnh là tín hiệu giả lập có chủ đích.',
        'time_policy':'Mốc thời gian được cố định khi tạo gói; tạo lại gói để làm mới tuổi tin cho lần kiểm thử sau.',
        'readme':'Tên đường/khu vực tạo bối cảnh địa lý; số nhà, dự án, căn/lô và chủ thể đều là hư cấu.'},
        'records':records, 'scenarios':scenarios}


def _validate_records(records):
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_RECORDS:
        raise ValueError('Bộ dữ liệu kiểm thử cần từ 1 đến 100 bản ghi.')
    identifiers = set()
    for record in records:
        if (not isinstance(record, dict) or record.get('review_sample_dataset_id') != DATASET_ID
                or record.get('is_synthetic') is not True or record.get('test_fixture') is not True
                or record.get('training_excluded') is not True
                or record.get('publication_status') != 'sample_private'
                or record.get('visibility') != 'private' or record.get('is_public') is not False):
            raise ValueError('Bản ghi không thuộc bộ kiểm thử được gắn nhãn và cách ly.')
        identifier = record.get('id', record.get('source_listing_id', record.get('review_sample_display_id')))
        if (isinstance(identifier, bool) or not isinstance(identifier, (int, str))
                or not str(identifier).strip() or str(identifier) in identifiers):
            raise ValueError('Mã bản ghi kiểm thử bị thiếu hoặc trùng nhau.')
        identifiers.add(str(identifier))
        for field in ('price', 'area', 'latitude', 'longitude'):
            value = record.get(field)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
                raise ValueError('Bản ghi kiểm thử có số không hợp lệ.')
        for field in ('url', 'source_url'):
            value = record.get(field)
            if value:
                if not isinstance(value, str):
                    raise ValueError('URL của bản ghi kiểm thử phải là chuỗi văn bản.')
                parsed = urlsplit(value)
                if parsed.scheme != 'https' or not (parsed.hostname or '').endswith('.example.test'):
                    raise ValueError('Nguồn kiểm thử phải dùng miền hư cấu example.test.')
        if record.get('contact') and not str(record['contact']).startswith('000 '):
            raise ValueError('Bộ kiểm thử không được chứa số liên hệ có thể gọi thực tế.')
    return records


def sample_analysis_records(records):
    """Explicit private analysis copies; never persist these as catalog data.

    Production duplicate detectors intentionally ignore synthetic data. Only the
    dedicated sample source should call this function. Backend sample reports
    must restore training exclusion regardless of administrator decisions.
    """
    _validate_records(records)
    output = deepcopy(records)
    for record in output:
        for name in ('is_synthetic','test_fixture','training_excluded','is_demo'):
            record.pop(name, None)
        record['source_type'] = 'catalog'
        record.update(publication_status='published', visibility='public', is_public=True)
        record['_review_sample_dataset_id'] = DATASET_ID
    return output


def load_sample_records():
    path = sample_data_dir() / 'properties.json'
    return deepcopy(_validate_records(_read_sample_json(path)))


def _read_sample_json(path):
    if not path.is_file():
        raise ValueError('Chưa có bộ dữ liệu kiểm thử. Chạy scripts/create_review_samples.py để tạo nguồn riêng.')
    if path.stat().st_size > 5 * 1024 * 1024:
        raise ValueError('File dữ liệu kiểm thử vượt giới hạn 5 MB.')
    return json.loads(path.read_text(encoding='utf-8'))


def load_sample_dataset():
    directory = sample_data_dir()
    records = load_sample_records()
    metadata = _read_sample_json(directory / 'metadata.json')
    scenarios = _read_sample_json(directory / 'scenarios.json')
    if (not isinstance(metadata, dict) or metadata.get('dataset_id') != DATASET_ID
            or metadata.get('is_synthetic') is not True or metadata.get('training_excluded') is not True
            or metadata.get('record_count') != len(records)
            or not isinstance(scenarios, list) or not 1 <= len(scenarios) <= MAX_RECORDS
            or metadata.get('scenario_count') != len(scenarios)):
        raise ValueError('Mô tả bộ kiểm thử không khớp dữ liệu; hãy tạo lại gói.')
    available = {str(row.get('id', row.get('source_listing_id'))) for row in records}
    codes = set()
    for scenario in scenarios:
        if (not isinstance(scenario, dict) or not isinstance(scenario.get('id'), str)
                or scenario['id'] in codes or not isinstance(scenario.get('listing_ids'), list)
                or not scenario['listing_ids'] or not all(str(value) in available for value in scenario['listing_ids'])
                or str(scenario.get('search_listing_id')) not in {str(value) for value in scenario['listing_ids']}):
            raise ValueError('Kịch bản kiểm thử tham chiếu mã bản ghi không hợp lệ.')
        codes.add(scenario['id'])
    return {'metadata': metadata, 'records': records, 'scenarios': scenarios}


def load_sample_scenarios():
    return load_sample_dataset()['scenarios']


def load_sample_evaluation():
    dataset = load_sample_dataset()
    report = _read_sample_json(sample_data_dir() / 'expected_vs_observed.json')
    if (not isinstance(report, dict) or report.get('dataset_id') != DATASET_ID
            or report.get('generated_at') != dataset['metadata'].get('generated_at')
            or report.get('records_fingerprint') != _records_fingerprint(dataset['records'])):
        raise ValueError('Báo cáo kỳ vọng đã cũ hoặc khác dữ liệu; hãy tạo lại gói kiểm thử.')
    return report


load_review_sample_records = load_sample_records


def _records_fingerprint(records):
    encoded = json.dumps(records, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
    return sha256(encoded.encode('utf-8')).hexdigest()


def evaluate_sample_dataset(dataset):
    """Report observed detector behavior separately from intended ground truth."""
    from homenest.listings.listing_integrity_engine import scan_integrity

    projected = sample_analysis_records(dataset['records'])
    report = scan_integrity(projected, now=_moment(dataset['metadata']['generated_at']))
    return evaluate_sample_report(dataset, report)


def evaluate_sample_report(dataset, report):
    """Compare a captured sample report without rescanning or changing it."""
    _validate_records(dataset['records'])
    report = deepcopy(report)
    results = []
    for scenario in dataset['scenarios']:
        ids = set(str(value) for value in scenario['listing_ids'])
        groups = [group for group in report['groups'] if len(ids & {
            str(member.get('id')) for member in group.get('members', [])}) >= 2]
        codes = {item['code'] for group in groups for item in group.get('conflicts', [])}
        # Internal conflicts may be present only in per-listing quality details.
        for key, quality in report['listing_quality'].items():
            if key.rsplit(':',1)[-1] in ids:
                codes.update(item['code'] for item in quality.get('conflicts', []))
        kinds = {group['kind'] for group in groups}
        member_sets = [{str(member.get('id')) for member in group.get('members', [])}
                       for group in report['groups']]
        quality_checks = []
        for identifier, expected in scenario.get('expected_quality_codes', {}).items():
            disposition = report['training_dispositions'].get('catalog:' + str(identifier), {})
            quality = report['listing_quality'].get('catalog:' + str(identifier), {})
            observed = set(disposition.get('base_reason_codes', [])) | {
                item['code'] for item in quality.get('conflicts', [])}
            quality_checks.append(set(expected) <= observed)
        checks = {'group_presence': bool(groups) == scenario['expected_group'],
                  'expected_conflicts': set(scenario['expected_conflict_codes']) <= codes,
                  'expected_group_kind': not scenario['expected_group_kind'] or scenario['expected_group_kind'] in kinds,
                  'expected_pairs': all(any({str(value) for value in pair} <= members for members in member_sets)
                                        for pair in scenario.get('expected_pairs', [])),
                  'separate_pairs': all(not any({str(value) for value in pair} <= members for members in member_sets)
                                        for pair in scenario.get('expected_separate_pairs', [])),
                  'group_count': scenario.get('expected_group_count') is None or len(groups) == scenario['expected_group_count'],
                  'quality_fields': all(quality_checks),
                  'group_member_scope': all({str(member.get('id')) for member in group['members']} <= ids for group in groups)}
        results.append({'scenario_id':scenario['id'], 'title':scenario['title'], 'checks':checks,
            'matches_expectation':all(checks.values()), 'observed_group_ids':[group['group_id'] for group in groups],
            'observed_conflict_codes':sorted(codes), 'ground_truth_relation':scenario['ground_truth_relation']})
    # Reports from isolated sample analysis never authorize model training.
    for value in report['training_dispositions'].values():
        value['eligible'] = value['base_eligible'] = False
        value['reason_codes'] = sorted(set(value.get('reason_codes', []) + ['isolated_sample_dataset']))
        value['base_reason_codes'] = sorted(set(value.get('base_reason_codes', []) + ['isolated_sample_dataset']))
    report['summary']['training_eligible_count'] = 0
    report['sample_mode'] = True
    return {'dataset_id':DATASET_ID, 'generated_at':dataset['metadata']['generated_at'],
            'evaluated_at':report['generated_at'],
            'records_fingerprint':_records_fingerprint(dataset['records']),
            'scenario_count':len(results), 'matched_count':sum(item['matches_expectation'] for item in results),
            'scenarios':results, 'engine_report':report}


def write_review_sample_dataset(directory=None, *, now=None):
    target = Path(directory).resolve() if directory else sample_data_dir()
    catalog_dir = Path(os.environ.get('HOMENEST_DATA_DIR', ROOT)).resolve()
    if target in {ROOT, catalog_dir}:
        raise ValueError('Chọn thư mục riêng cho bộ kiểm thử; không ghi đè thư mục dữ liệu vận hành.')
    if (target/'properties.json').exists():
        existing = _read_sample_json(target/'properties.json')
        if not isinstance(existing, list) or not existing or not all(isinstance(row, dict) and row.get('review_sample_dataset_id') == DATASET_ID for row in existing):
            raise ValueError('Thư mục đích chứa danh mục khác; không được ghi đè dữ liệu này.')
    target.mkdir(parents=True, exist_ok=True)
    dataset = build_review_sample_dataset(now)
    evaluation = evaluate_sample_dataset(dataset)
    dataset['metadata']['records_fingerprint'] = evaluation['records_fingerprint']
    files = {'properties.json':dataset['records'], 'scenarios.json':dataset['scenarios'],
             'expected_vs_observed.json':evaluation, 'metadata.json':dataset['metadata']}
    for name, payload in files.items():
        content = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)+'\n'
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=target, suffix='.tmp', delete=False) as output:
                temporary = Path(output.name)
                output.write(content)
            os.replace(temporary, target/name)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    (target/'README.md').write_text(
        '# Dữ liệu kiểm thử kiểm duyệt HomeNest\n\n'
        f'Bộ {DATASET_ID}: {len(dataset["records"])} bản ghi, {len(dataset["scenarios"])} kịch bản.\n\n'
        'Đây là dữ liệu hư cấu, được cách ly khỏi danh mục thật và loại khỏi huấn luyện. '
        'Không dùng số tiền như giá thị trường, không gọi số liên hệ, không coi miền example.test là nguồn có thật.\n\n'
        'Trong admin mở Kiểm duyệt tin đăng, chọn nguồn Bộ tình huống kiểm thử. '
        'Đối chiếu từng mã S01–S26 với scenarios.json và expected_vs_observed.json.\n\n'
        'properties.json giữ các cờ synthetic/test_fixture/training_excluded. '
        'Chỉ nguồn kiểm thử riêng mới tạo bản sao phân tích, bản gốc không bị sửa.\n', encoding='utf-8')
    return {'directory':str(target), 'metadata':dataset['metadata'],
            'matched_count':evaluation['matched_count'], 'scenario_count':evaluation['scenario_count']}
