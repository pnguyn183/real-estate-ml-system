"""Compare a submitted price with the live catalogue and the valuation model.

The verified reference store is often empty, so on its own the publication review
cannot say whether "780 tỷ for 90 m²" is odd. This check uses what HomeNest always has:
public listings of the same type in the same ward or province, and the price model.
It only flags; it never blocks or rejects, and the administrator still decides.
"""
from __future__ import annotations

import math
from statistics import median

MIN_SAMPLES = 5
CATALOG_TOLERANCE = 0.40   # flag when the asking price per m² is 40 % above/below the ward median
PROVINCE_TOLERANCE = 0.60  # a province mixes central and outer wards, so allow more room
MODEL_AGREEMENT = 0.50     # the model counts only where it is within 50 % of local listings
MODEL_ALONE_FACTOR = 4.0   # with no local listings, flag only prices 4x above or below the model


def _number(value):
    return float(value) if type(value) in (int, float) and math.isfinite(value) and value > 0 else None


def _same(a, b):
    return bool(a) and bool(b) and str(a).strip().casefold() == str(b).strip().casefold()


def catalog_benchmark(record, catalog):
    """Median price/m² of comparable public listings: same ward if enough, else same province."""
    price, area = _number(record.get('price')), _number(record.get('area'))
    if price is None or area is None or record.get('status') != 'Bán':
        return None
    peers = []
    for row in catalog:
        if row.get('id') == record.get('id') or (record.get('user_id') and row.get('user_id') == record.get('user_id')):
            continue
        if row.get('status') != 'Bán' or row.get('type') != record.get('type'):
            continue
        p, a = _number(row.get('price')), _number(row.get('area'))
        if p is None or a is None:
            continue
        peers.append((row, p / a))
    for scope, field in (('phường/xã', 'ward_code'), ('phường/xã', 'ward'), ('tỉnh/thành', 'province')):
        rates = [rate for row, rate in peers if _same(row.get(field), record.get(field))]
        if len(rates) >= MIN_SAMPLES:
            return {'unit_price_vnd_m2': median(rates), 'sample_count': len(rates), 'scope': scope}
    return None


def model_estimate(record):
    if record.get('status') != 'Bán':
        return None
    try:
        from homenest.valuation.ml.gateway import predict_valuation
        result = predict_valuation(record)
    except Exception:  # model offline or input outside its schema: simply no second opinion
        return None
    price = _number(result.get('price'))
    return {'price': price, 'unit_price_vnd_m2': _number(result.get('unit_price'))} if price else None


def market_check(record, catalog, *, use_model=True):
    price, area = _number(record.get('price')), _number(record.get('area'))
    if price is None or area is None:
        return {'status': 'skipped'}
    unit = price / area
    result = {'status': 'ok', 'unit_price_vnd_m2': unit, 'catalog': catalog_benchmark(record, catalog),
              'model': model_estimate(record) if use_model else None, 'flags': []}
    bench = result['catalog']
    if bench:
        deviation = unit / bench['unit_price_vnd_m2'] - 1
        bench['deviation_pct'] = deviation * 100
        if abs(deviation) > (CATALOG_TOLERANCE if bench['scope'] == 'phường/xã' else PROVINCE_TOLERANCE):
            direction = 'cao' if deviation > 0 else 'thấp'
            result['flags'].append(f"Đơn giá {direction} hơn {abs(deviation) * 100:.0f}% so với "
                                   f"{bench['sample_count']} tin cùng loại trong {bench['scope']}.")
    model = result['model']
    if model and model.get('unit_price_vnd_m2'):
        deviation = unit / model['unit_price_vnd_m2'] - 1
        model['deviation_pct'] = deviation * 100
        if bench:
            # Local asking prices are the better yardstick. The model only shows whether it
            # agrees with them here; it never adds a flag of its own (it underprices some
            # areas, for example central Ho Chi Minh City, by several times).
            gap = model['unit_price_vnd_m2'] / bench['unit_price_vnd_m2'] - 1
            model['agrees_with_listings'] = abs(gap) <= MODEL_AGREEMENT
            model['role'] = 'reference'
        else:
            model['role'] = 'only_reference'
            ratio = unit / model['unit_price_vnd_m2']
            if ratio >= MODEL_ALONE_FACTOR or ratio <= 1 / MODEL_ALONE_FACTOR:
                direction = 'cao' if ratio > 1 else 'thấp'
                times = ratio if ratio > 1 else 1 / ratio
                result['flags'].append(f"Không có đủ tin cùng khu vực để so; giá chào {direction} gấp "
                                       f"{times:.1f} lần giá ước tính của model, cần hỏi lại người đăng.")
    if result['flags']:
        result['status'] = 'unusual'
    elif not bench and not (model and model.get('unit_price_vnd_m2')):
        result['status'] = 'no_reference'
    return result
