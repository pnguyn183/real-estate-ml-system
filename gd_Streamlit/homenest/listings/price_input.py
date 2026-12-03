"""Price entry helpers for the listing editor: units people actually use, and sanity bounds.

Members think in "tỷ" and "triệu", not in nine-digit numbers, so the editor asks for an
amount plus a unit. ``price_problem`` rejects only prices that cannot be real (typing
"7,8" while the unit is "đồng", an extra zero or two); anything plausible but unusual is
left to the publication review, which compares it with the market.
"""
from __future__ import annotations

import math

UNITS = {'tỷ': 1_000_000_000, 'triệu': 1_000_000, 'đồng': 1}

# VND per m² that no real listing in Vietnam falls outside of (very wide on purpose).
SALE_UNIT_RANGE = (100_000, 2_000_000_000)          # rural farmland … prime central street
RENT_UNIT_RANGE_MONTH = (5_000, 5_000_000)           # per m² per month
RENT_PERIOD_FACTOR = {'month': 1, 'day': 1 / 30, 'year': 12}
MIN_TOTAL = {'Bán': 50_000_000, 'Cho thuê': 200_000}  # below this it is almost surely a typo


def default_unit(price, status):
    if price and price >= UNITS['tỷ']:
        return 'tỷ'
    if price and price >= UNITS['triệu']:
        return 'triệu'
    if price:
        return 'đồng'
    return 'tỷ' if status == 'Bán' else 'triệu'


def amount_in_unit(price, unit):
    return float(price) / UNITS[unit] if price else 0.0


def to_vnd(amount, unit):
    if amount is None or unit not in UNITS:
        return 0
    value = float(amount) * UNITS[unit]
    return int(round(value)) if math.isfinite(value) and value > 0 else 0


def format_vnd(value):
    """7_800_000_000 -> '7,8 tỷ'; 15_500_000 -> '15,5 triệu'; 850_000 -> '850.000 đ'."""
    if not value or value <= 0:
        return '0 đ'
    if value >= UNITS['tỷ']:
        return f'{value / UNITS["tỷ"]:,.2f}'.rstrip('0').rstrip('.').replace(',', ' ').replace('.', ',').replace(' ', '.') + ' tỷ'
    if value >= UNITS['triệu']:
        return f'{value / UNITS["triệu"]:,.1f}'.rstrip('0').rstrip('.').replace(',', ' ').replace('.', ',').replace(' ', '.') + ' triệu'
    return f'{value:,.0f}'.replace(',', '.') + ' đ'


def price_summary(price, area, status, rental_period='month'):
    """One readable line shown under the price field while the member types."""
    if not price:
        return ''
    period = {'month': '/tháng', 'day': '/ngày', 'year': '/năm'}.get(rental_period, '') if status == 'Cho thuê' else ''
    text = f'= {format_vnd(price)}{period}'
    if area and area > 0:
        text += f' · {format_vnd(price / area)}/m²{period}'
    return text


def price_problem(price, area, status, rental_period='month'):
    """Return a plain-language reason when the price cannot be right, else None."""
    if not price or price <= 0 or not area or area <= 0:
        return None  # the "must be greater than 0" checks already cover these
    if price < MIN_TOTAL.get(status, 0):
        return (f'Giá {format_vnd(price)} quá thấp cho một tin {status.lower()}. '
                'Bạn kiểm tra lại đơn vị (tỷ / triệu / đồng) nhé.')
    unit = price / area
    if status == 'Bán':
        low, high = SALE_UNIT_RANGE
    else:
        factor = RENT_PERIOD_FACTOR.get(rental_period, 1)
        low, high = (bound * factor for bound in RENT_UNIT_RANGE_MONTH)
    if unit < low:
        return (f'Đơn giá {format_vnd(unit)}/m² thấp bất thường. '
                'Có thể bạn chọn nhầm đơn vị hoặc nhập thiếu số 0.')
    if unit > high:
        return (f'Đơn giá {format_vnd(unit)}/m² cao bất thường. '
                'Có thể bạn chọn nhầm đơn vị, nhập thừa số 0, hoặc diện tích chưa đúng.')
    return None
