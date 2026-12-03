"""Giải thích kết quả rà soát bằng ngôn ngữ dành cho quản trị viên.

Mô-đun này không chấm điểm lại tin đăng. Việc ưu tiên một tin về giá chỉ xuất
hiện khi bộ rà soát đã chọn tin đó và có đủ bằng chứng tham chiếu có ngày.
"""

from __future__ import annotations

from collections.abc import Mapping
import math
import re
import unicodedata


PRIORITY_LABELS = {'high': 'Ưu tiên cao', 'medium': 'Cần kiểm tra', 'low': 'Cần bổ sung thông tin'}
RENTAL_PERIODS = {'month': 'theo tháng', 'day': 'theo ngày', 'year': 'theo năm',
                  'tháng': 'theo tháng', 'ngày': 'theo ngày', 'năm': 'theo năm'}
MISSING = 'Chưa có thông tin'


def _mapping(value):
    return value if isinstance(value, Mapping) else {}


def _text(value):
    return ' '.join(value.split()) if isinstance(value, str) else ''


def _number(value, *, positive=False):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    if not math.isfinite(number) or positive and number <= 0:
        return None
    return number


def _count(value):
    number = _number(value)
    return int(number) if number is not None and number >= 0 and number.is_integer() else 0


def _decimal(value, digits=1):
    return f'{value:,.{digits}f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def _money(value):
    number = _number(value, positive=True)
    return f'{number:,.0f}'.replace(',', '.') + ' đồng' if number is not None else MISSING


def _percent(value):
    number = _number(value)
    return _decimal(number) + '%' if number is not None else 'chưa tính được'


def _norm(value):
    value = unicodedata.normalize('NFKD', _text(value).casefold().replace('đ', 'd'))
    return ' '.join(''.join(character for character in value if not unicodedata.combining(character)).split())


def _unit_price(record):
    explicit = _number(record.get('unit_price'), positive=True)
    if explicit is not None:
        return explicit
    price, area = (_number(record.get(field), positive=True) for field in ('price', 'area'))
    return _number(price / area, positive=True) if price is not None and area is not None else None


def _gap(left, right):
    if left is None or right is None or min(left, right) <= 0:
        return None
    return _number((max(left, right) / min(left, right) - 1) * 100)


def _difference(left, right):
    return _number(abs(left - right)) if left is not None and right is not None else None


def _identity(record, side):
    identifier = record.get('id')
    if isinstance(identifier, (str, int)) and not isinstance(identifier, bool) and str(identifier).strip():
        return f'Tin {side} (mã {str(identifier).strip()[:80]})'
    return f'Tin {side}'


def _transaction(record):
    status = _text(record.get('status'))
    if status == 'Cho thuê':
        return 'Cho thuê · ' + RENTAL_PERIODS.get(record.get('rental_period'), 'chưa rõ kỳ tính giá')
    return status or MISSING


def _rental_period(record):
    value = record.get('rental_period')
    reverse = {'tháng': 'month', 'ngày': 'day', 'năm': 'year'}
    return reverse.get(value, value) if isinstance(value, str) else None


def _market_ready(market):
    return (market.get('status') == 'available' and _count(market.get('sample_count')) >= 3
            and _number(market.get('median_unit_price'), positive=True) is not None
            and _number(market.get('deviation_pct')) is not None
            and not market.get('has_undated_references'))


def _safe_reason(reason):
    # Generated reasons do not contain phone numbers. Redact unexpected contact
    # strings as a second boundary before explanations can reach exports.
    return re.sub(r'(?<!\d)(?:\+?84|0)(?:[ .-]?\d){8,10}(?!\d)', '[liên hệ đã ẩn]', _text(reason))


def _unique(values):
    return list(dict.fromkeys(value for value in values if value))


def _raw_field(record, field):
    return _text(record.get(field)) or _text(_mapping(record.get('raw')).get(field))


def _evidence(left, right, case, *, comparable):
    address_a = _text(left.get('address')) or _text(left.get('location'))
    address_b = _text(right.get('address')) or _text(right.get('location'))
    same_address = bool(address_a and address_b and _norm(address_a) == _norm(address_b))
    numbered = bool(re.match(r'^(?:số\s+)?\d', address_a, re.I))
    address_note = ('Cùng địa chỉ ghi trên tin; cần kiểm tra đúng căn hoặc thửa đất.' if same_address and numbered
                    else 'Chỉ khớp tên khu vực; chưa xác nhận cùng căn.' if same_address
                    else 'Địa chỉ ghi khác nhau hoặc còn thiếu; cần xác minh vị trí.')
    rows = [{'Nội dung': 'Địa chỉ', 'Tin A': address_a or MISSING, 'Tin B': address_b or MISSING,
             'Nhận xét': address_note}]
    unit_a, unit_b = _raw_field(left, 'unit_number'), _raw_field(right, 'unit_number')
    if unit_a or unit_b or left.get('type') == 'Căn hộ' or right.get('type') == 'Căn hộ':
        rows.append({'Nội dung': 'Mã căn hộ', 'Tin A': unit_a or MISSING, 'Tin B': unit_b or MISSING,
                     'Nhận xét': 'Cùng mã căn ghi trên tin.' if unit_a and _norm(unit_a) == _norm(unit_b)
                     else 'Cần đối chiếu mã căn; cùng tòa nhà chưa đủ để xác nhận trùng.'})
    rows.append({'Nội dung': 'Nhu cầu / kỳ giá', 'Tin A': _transaction(left), 'Tin B': _transaction(right),
                 'Nhận xét': 'Có thể đối chiếu cùng nhu cầu và kỳ giá.' if comparable
                 else 'Chưa cùng nhu cầu, loại hình hoặc kỳ giá; không so sánh giá trực tiếp.'})
    area_a, area_b = (_number(record.get('area'), positive=True) for record in (left, right))
    area_gap = _gap(area_a, area_b)
    rows.append({'Nội dung': 'Diện tích',
                 'Tin A': _decimal(area_a) + ' m²' if area_a is not None else MISSING,
                 'Tin B': _decimal(area_b) + ' m²' if area_b is not None else MISSING,
                 'Nhận xét': 'Diện tích bằng nhau.' if area_gap == 0
                 else f'Chênh {_percent(area_gap)}; xem thêm đơn giá/m².' if area_gap is not None
                 else 'Thiếu diện tích hợp lệ để tính đơn giá.'})
    for field, title in (('price', 'Tổng giá chào'), ('unit_price', 'Đơn giá / m²')):
        amounts = [_number(record.get('price'), positive=True) if field == 'price' else _unit_price(record)
                   for record in (left, right)]
        difference, gap = _difference(*amounts), _gap(*amounts)
        note = (f'Chênh {_money(difference)}' + ('/m²' if field == 'unit_price' else '')
                + f' ({_percent(gap)} so với mức thấp hơn).' if difference and gap is not None
                else 'Hai mức giá bằng nhau.' if difference == 0 else 'Chưa đủ số liệu giá hợp lệ.')
        if not comparable:
            note = 'Hai mức giá không cùng cơ sở so sánh; cần xác minh nhu cầu và kỳ tính giá.'
        rows.append({'Nội dung': title, 'Tin A': _money(amounts[0]) + ('/m²' if field == 'unit_price' and amounts[0] else ''),
                     'Tin B': _money(amounts[1]) + ('/m²' if field == 'unit_price' and amounts[1] else ''), 'Nhận xét': note})
    street_a, street_b = (_text(record.get('street')) for record in (left, right))
    rows.append({'Nội dung': 'Tên đường', 'Tin A': street_a or MISSING, 'Tin B': street_b or MISSING,
                 'Nhận xét': 'Cùng tên đường đã ghi nhận.' if street_a and _norm(street_a) == _norm(street_b)
                 else 'Thiếu hoặc khác tên đường; mẫu cùng quận chưa đại diện riêng từng đường.'})
    def coordinate(record):
        latitude, longitude = (_number(record.get(field)) for field in ('latitude', 'longitude'))
        if latitude is None or longitude is None or not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
            return MISSING
        return _decimal(latitude, 6) + '; ' + _decimal(longitude, 6)
    distance = _number(case.get('distance_m'))
    rows.append({'Nội dung': 'Vị trí / khoảng cách', 'Tin A': coordinate(left), 'Tin B': coordinate(right),
                 'Nhận xét': f'Cách nhau {_decimal(distance, 0)} m theo đường chim bay từ tọa độ đã cung cấp.'
                 if distance is not None and distance >= 0 else 'Chưa có đủ tọa độ để kiểm tra khoảng cách.'})
    return rows


def explain_case(case):
    """Return an auditable explanation without changing or strengthening findings."""
    case = _mapping(case)
    left, right = (_mapping(case.get(side)) for side in ('left', 'right'))
    markets = {'A': _mapping(case.get('left_market')), 'B': _mapping(case.get('right_market'))}
    records = {'A': left, 'B': right}
    names = {side: _identity(record, side) for side, record in records.items()}
    score = _number(case.get('score'))
    identity_confidence = ('Nhiều dấu hiệu trùng khớp' if score is not None and score >= .9
                           else 'Có dấu hiệu cần đối chiếu' if score is not None and score >= .75
                           else 'Chưa đủ dấu hiệu để xác nhận')
    comparable = bool(left.get('status') and left.get('status') == right.get('status')
                      and left.get('type') and left.get('type') == right.get('type'))
    if left.get('status') == 'Cho thuê':
        comparable &= bool(_rental_period(left) and _rental_period(left) == _rental_period(right))
    valid_prices = all(_number(record.get('price'), positive=True) is not None
                       and _number(record.get('area'), positive=True) is not None
                       and _unit_price(record) is not None for record in records.values())
    ready = all(_market_ready(market) for market in markets.values())
    winner = case.get('more_suspicious_key')
    suspect = next((side for side, record in records.items()
                    if winner is not None and record.get('key') == winner), None)
    can_rank = bool(suspect and ready and comparable and valid_prices
                    and markets[suspect].get('outlier') is True)
    if not can_rank:
        suspect = None
    prices = [_number(record.get('price'), positive=True) for record in (left, right)]
    units = [_unit_price(record) for record in (left, right)]
    price_gap = _number(case.get('price_gap_pct'))
    unit_gap = _number(case.get('unit_gap_pct'))
    price_gap = price_gap if price_gap is not None and price_gap >= 0 else _gap(*prices)
    unit_gap = unit_gap if unit_gap is not None and unit_gap >= 0 else _gap(*units)
    facts, uncertainties, actions = [], [], []
    labels = ['Nghi trùng tin đăng']

    if can_rank:
        market = markets[suspect]
        deviation = _number(market.get('deviation_pct'))
        direction = 'cao hơn' if deviation > 0 else 'thấp hơn' if deviation < 0 else 'bằng'
        title = f'{names[suspect]} có đơn giá {direction} mức tham chiếu'
        summary = (f'{names[suspect]} có đơn giá {_money(_unit_price(records[suspect]))}/m², '
                   f'{direction} {_percent(abs(deviation))} so với trung vị '
                   f'{_money(market["median_unit_price"])}/m² từ {_count(market.get("sample_count"))} mẫu độc lập. '
                   'Cặp tin có dấu hiệu cùng bất động sản; cần ưu tiên xác minh mức giá này.')
        priority, category = 'high', 'price_outlier'
        labels.append('Giá cao hơn tham chiếu' if deviation > 0 else 'Giá thấp hơn tham chiếu')
        actions.append(f'Ưu tiên liên hệ người đăng của {names[suspect]} để xác nhận giá chào, đơn vị tiền và thời điểm cập nhật.')
    elif not comparable:
        title, priority, category = 'Cần tách nhu cầu hoặc kỳ tính giá trước khi đối chiếu', 'low', 'insufficient_evidence'
        summary = ('Hai tin chưa có cùng loại hình, nhu cầu hoặc kỳ tính giá. '
                   'Không dùng chênh lệch giữa giá bán và giá thuê, hoặc giữa thuê ngày và thuê tháng, để chọn tin bất hợp lý hơn.')
        labels.append('Khác cơ sở so sánh giá')
    elif not valid_prices:
        title, priority, category = 'Nghi trùng tin nhưng thiếu giá hoặc diện tích hợp lệ', 'low', 'insufficient_evidence'
        summary = 'Cần bổ sung tổng giá và diện tích rõ đơn vị cho cả hai tin trước khi tính mức chênh và đối chiếu giá.'
        labels.append('Thiếu số liệu để tính giá')
    elif (unit_gap is not None and unit_gap >= 30) or (price_gap is not None and price_gap >= 30):
        title, priority, category = 'Tin nghi cùng bất động sản nhưng giá chưa thống nhất', 'medium', 'price_conflict'
        summary = (f'{names["A"]} và {names["B"]} có dấu hiệu trùng; '
                   f'giá chào chênh {_percent(price_gap)}, đơn giá/m² chênh {_percent(unit_gap)} so với mức thấp hơn. '
                   'Chưa đủ bằng chứng để chỉ ra một tin cần ưu tiên về giá.')
        labels.append('Chênh lệch giá cần xác minh')
    elif not ready:
        title, category = 'Nghi trùng tin, chưa đủ bằng chứng giá độc lập', 'insufficient_evidence'
        priority = 'medium' if score is not None and score >= .85 else 'low'
        summary = 'Các dấu hiệu nội dung cần được đối chiếu, nhưng mẫu giá hiện tại chưa đủ để chọn tin bất hợp lý hơn.'
    else:
        title, priority, category = 'Có dấu hiệu đăng lại cùng bất động sản', 'medium', 'possible_duplicate'
        summary = ('Hai tin cần xác minh có cùng căn hay không. '
                   'Đối chiếu giá hiện tại chưa cho thấy khác biệt đủ rõ để ưu tiên một tin về giá.')

    reasons = case.get('duplicate_reasons')
    if isinstance(reasons, (list, tuple)):
        facts.extend(_safe_reason(reason) for reason in reasons if _text(reason))
    if comparable and valid_prices:
        difference = _difference(*prices)
        if difference is not None:
            facts.append('Hai mức tổng giá bằng nhau.' if difference == 0 else
                         f'Chênh tổng giá {_money(difference)} ({_percent(price_gap)} so với mức thấp hơn).')
        if unit_gap is not None:
            facts.append(f'Chênh đơn giá/m² {_percent(unit_gap)}; tổng giá và đơn giá được xem riêng để tránh nhầm khác biệt diện tích.')
    for side, market in markets.items():
        count = _count(market.get('sample_count'))
        if _market_ready(market):
            deviation = _number(market.get('deviation_pct'))
            direction = 'cao hơn' if deviation > 0 else 'thấp hơn' if deviation < 0 else 'bằng'
            comparison = (f'{direction} {_percent(abs(deviation))} so với trung vị tham chiếu'
                          if deviation != 0 else 'bằng mức trung vị tham chiếu')
            facts.append(f'{names[side]}: {count} mẫu độc lập, đơn giá {comparison}.')
        elif count < 3:
            uncertainties.append(f'{names[side]} chỉ có {count} mẫu giá độc lập; cần ít nhất 3 mẫu để nhận xét giá.')
        else:
            uncertainties.append(f'{names[side]} có {count} mẫu nhưng chưa tạo được bằng chứng giá đủ tin cậy.')
        if market.get('has_undated_references'):
            uncertainties.append(f'Một số mẫu đối chiếu cho tin {side} thiếu ngày quan sát; chưa dùng để ưu tiên một tin.')
        if not _text(records[side].get('observed_at')):
            uncertainties.append(f'{names[side]} chưa có ngày dữ liệu rõ ràng để kiểm tra độ mới.')
    if not ready:
        labels.append('Chưa đủ bằng chứng giá')
    distance = _number(case.get('distance_m'))
    if distance is None or distance < 0:
        uncertainties.append('Chưa đủ tọa độ để kiểm tra khoảng cách; không tự gán tâm quận thành vị trí căn nhà.')
    elif distance > 150:
        labels.append('Vị trí cần xác minh')
        uncertainties.append(f'Tọa độ hai tin cách nhau {_decimal(distance, 0)} m; cần kiểm tra đúng vị trí trước khi xác nhận cùng căn.')
    if not all(_text(record.get('street')) for record in records.values()):
        uncertainties.append('Chưa có đủ tên đường của cả hai tin để đối chiếu giá riêng tại vị trí đó.')
    elif any(market.get('status') == 'available' and not _text(market.get('scope')).startswith('Cùng đường') for market in markets.values()):
        uncertainties.append('Phạm vi mẫu giá chưa được giới hạn riêng cùng đường; cần kiểm tra chênh lệch mặt tiền, hẻm và vị trí.')
    if any(market.get('status') == 'available' for market in markets.values()):
        uncertainties.append('Mẫu tham chiếu là giá chào; chưa điều chỉnh đầy đủ pháp lý, tầng, nội thất và tình trạng thực tế.')
    actions.append('Đối chiếu số nhà, mã căn và ảnh gốc để xác nhận hai tin có cùng bất động sản hay không.')
    if not comparable:
        actions.append('Xác nhận nhu cầu bán/thuê và kỳ giá theo ngày, tháng hoặc năm; tách đúng nhóm trước khi so sánh.')
    elif not valid_prices:
        actions.append('Bổ sung giá VNĐ và diện tích m² hợp lệ; kiểm tra nhầm giá tổng với giá mỗi m².')
    elif not can_rank:
        actions.append('Xác nhận với người đăng giá hiện tại, đơn vị tiền, phần diện tích được chào và thời điểm cập nhật của từng tin.')
    if not ready:
        actions.append('Bổ sung nguồn có ngày, cùng loại hình và vị trí để mỗi tin có ít nhất 3 mẫu độc lập; loại các bản đăng lại của cặp đang xét.')
    if distance is None or distance > 150 or not all(_text(record.get('street')) for record in records.values()):
        actions.append('Bổ sung địa chỉ đầy đủ và tọa độ đã xác minh để kiểm tra vị trí trên bản đồ.')
    actions.append('Lưu quyết định rà soát và ghi chú xác minh trước khi cập nhật hoặc xử lý tin.')
    market_label = ('Đủ mẫu có ngày để ưu tiên kiểm tra giá' if can_rank else
                    'Đủ mẫu đối chiếu, chưa ưu tiên một tin' if ready else 'Chưa đủ bằng chứng giá có ngày')
    return {'priority': priority, 'priority_label': PRIORITY_LABELS[priority], 'category': category,
            'title': title, 'summary': summary, 'suspect_side': suspect, 'issue_labels': _unique(labels),
            'evidence_rows': _evidence(left, right, case, comparable=comparable),
            'facts': _unique(facts), 'uncertainties': _unique(uncertainties),
            'recommended_actions': _unique(actions), 'identity_confidence_label': identity_confidence,
            'market_confidence_label': market_label, 'can_rank_price': can_rank}


def case_caption(case):
    explanation = explain_case(case)
    identifiers = [_identity(_mapping(case.get(side)), label) for side, label in (('left', 'A'), ('right', 'B'))]
    left = _mapping(case.get('left'))
    context = _text(left.get('address') or left.get('location') or left.get('title'))[:90]
    return (explanation['priority_label'] + ' · ' + ' ↔ '.join(identifiers) + ' · ' + explanation['title']
            + (' · ' + context if context else ''))


def case_sort_key(case):
    explanation = explain_case(case)
    gap = _number(case.get('unit_gap_pct')) or _number(case.get('price_gap_pct')) or 0
    return ({'high': 0, 'medium': 1, 'low': 2}[explanation['priority']], -gap, str(case.get('case_id') or ''))
