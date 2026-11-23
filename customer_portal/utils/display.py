from customer_portal.services.catalog import number, transaction_unit


STATUS_LABELS = {
    'pending_price_review': 'Chờ duyệt', 'published': 'Đã công khai',
    'legacy_public': 'Tin công khai hiện có', 'changes_requested': 'Cần bổ sung thông tin',
    'price_rejected': 'Đã từ chối', 'draft': 'Đang chỉnh sửa',
}


def money(value):
    parsed = number(value)
    return f'{parsed:,.0f}'.replace(',', '.') + ' ₫' if parsed is not None and parsed > 0 else 'Chưa có dữ liệu'


def price_suffix(record):
    kind, period = transaction_unit(record)
    return ' / ' + {'month': 'tháng', 'day': 'ngày', 'year': 'năm'}.get(period, 'chưa rõ kỳ thuê') if kind == 'rent' else ''


def text(value):
    if value is None or value == '' or value == []:
        return 'Chưa có dữ liệu'
    return ', '.join(str(item) for item in value) if isinstance(value, list) else str(value)
