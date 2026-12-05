"""Shared validation for the complete profile required by public signup."""

import re


PURPOSE_LABELS = {
    'buy': 'Mua bất động sản',
    'rent': 'Tìm nơi thuê',
    'sell': 'Đăng tin bán',
    'lease': 'Đăng tin cho thuê',
    'invest': 'Đầu tư bất động sản',
    'research': 'Tìm hiểu thị trường',
}


def _text(value, label, minimum, maximum, *, multiline=False):
    if not isinstance(value, str):
        raise ValueError(f'{label} phải là văn bản.')
    value = value.strip()
    controls = r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]' if multiline else r'[\x00-\x1f\x7f]'
    if re.search(controls, value):
        raise ValueError(f'{label} chứa ký tự điều khiển không hợp lệ.')
    if not minimum <= len(value) <= maximum:
        raise ValueError(f'{label} cần có từ {minimum} đến {maximum} ký tự.')
    return value


def normalize_registration_phone(value):
    value = _text(value, 'Số điện thoại', 10, 30)
    if not re.fullmatch(r'[+0-9 ().-]+', value, flags=re.ASCII):
        raise ValueError('Số điện thoại cần dùng đầu số 0 hoặc +84 của Việt Nam.')
    compact = re.sub(r'[ ().-]', '', value)
    if compact.startswith('+84'):
        compact = '0' + compact[3:]
    if not re.fullmatch(r'0(?:[35789][0-9]{8}|2[0-9]{9})', compact):
        raise ValueError('Số điện thoại Việt Nam chưa hợp lệ; ví dụ 0912345678 hoặc +84912345678.')
    return compact


def normalize_registration_city(value):
    value = _text(value, 'Tỉnh/thành phố', 2, 120)
    return ' '.join(value.split())


def normalize_registration_purpose(value):
    if not isinstance(value, str) or value not in PURPOSE_LABELS:
        raise ValueError('Vui lòng chọn một nhu cầu sử dụng hợp lệ.')
    return value


def normalize_registration_bio(value):
    return _text(value, 'Giới thiệu bản thân', 10, 2000, multiline=True)


def validate_registration_profile(*, phone, city, purpose, bio):
    """Return normalized profile fields without changing account privileges."""
    return {
        'phone': normalize_registration_phone(phone),
        'city': normalize_registration_city(city),
        'purpose': normalize_registration_purpose(purpose),
        'bio': normalize_registration_bio(bio),
    }
