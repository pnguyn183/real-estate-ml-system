"""Plain-language conclusion of the review agent's price check, for the person posting a listing.

Built only from the agent's own report (catalogue median and price model),
so the instant preview in the listing form and the dossier the administrator reads always agree.
It is advisory: the final decision stays with the administrator.
"""
import math


def _number(value):
    return float(value) if type(value) in (int, float) and math.isfinite(value) and value > 0 else None


def _money(value):
    value = _number(value)
    if value is None:
        return 'chưa rõ'
    if value >= 1e9:
        return f'{value / 1e9:,.2f} tỷ'.replace(',', 'X').replace('.', ',').replace('X', '.')
    if value >= 1e6:
        return f'{value / 1e6:,.1f} triệu'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return f'{value:,.0f} đồng'.replace(',', '.')


def price_conclusion(report):
    """Return {'level': 'ok'|'warning'|'unknown', 'headline', 'points', 'flags', 'evidence'}."""
    report = report if isinstance(report, dict) else {}
    check = report.get('market_check') if isinstance(report.get('market_check'), dict) else {}
    gate = report.get('publication_gate') if isinstance(report.get('publication_gate'), dict) else {}
    unit = _number(report.get('unit_price_vnd_m2')) or _number(check.get('unit_price_vnd_m2'))
    points, evidence = [], {'asking_unit_vnd_m2': unit}
    if unit is not None:
        points.append(f'Đơn giá bạn nhập: {_money(unit)}/m².')

    catalog = check.get('catalog') if isinstance(check.get('catalog'), dict) else None
    if catalog and _number(catalog.get('unit_price_vnd_m2')):
        deviation = catalog.get('deviation_pct')
        evidence['catalog'] = {'unit_price_vnd_m2': catalog['unit_price_vnd_m2'],
                               'sample_count': catalog.get('sample_count'), 'scope': catalog.get('scope'),
                               'deviation_pct': deviation}
        where = f"{catalog.get('sample_count')} tin cùng loại trong {catalog.get('scope')}"
        if type(deviation) in (int, float) and math.isfinite(deviation):
            side = 'cao hơn' if deviation > 0 else 'thấp hơn'
            points.append(f'So với {where}: trung vị {_money(catalog["unit_price_vnd_m2"])}/m², '
                          f'giá của bạn {side} {abs(deviation):.0f}%.')
        else:
            points.append(f'Trung vị của {where}: {_money(catalog["unit_price_vnd_m2"])}/m².')

    model = check.get('model') if isinstance(check.get('model'), dict) else None
    if model and _number(model.get('unit_price_vnd_m2')):
        evidence['model'] = {'unit_price_vnd_m2': model['unit_price_vnd_m2'], 'deviation_pct': model.get('deviation_pct')}
        points.append(f'Mô hình định giá ước tính {_money(model["unit_price_vnd_m2"])}/m² (chỉ để tham khảo).')

    flags = [str(flag) for flag in (check.get('flags') or [])][:6]
    if gate.get('status') == 'blocked':
        level, headline = 'warning', str(gate.get('reason') or 'Giá chưa hợp lý theo nguồn đối chiếu đã xác minh.')
    elif flags:
        level, headline = 'warning', 'Giá có điểm khác thường, bạn nên kiểm tra lại trước khi đăng.'
    elif catalog:
        level, headline = 'ok', 'Giá nằm trong mặt bằng chung của các nguồn đối chiếu.'
    else:
        level, headline = 'unknown', 'Chưa đủ dữ liệu cùng khu vực để kết luận; quản trị viên sẽ xem xét khi duyệt.'
    return {'level': level, 'headline': headline, 'points': points, 'flags': flags, 'evidence': evidence,
            'note': 'Kết luận tự động chỉ để tham khảo; quản trị viên quyết định khi duyệt tin.'}
