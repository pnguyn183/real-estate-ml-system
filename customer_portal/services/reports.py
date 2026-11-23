"""PDF export reads a saved snapshot only; it never calls a valuation engine."""
from io import BytesIO
from pathlib import Path
from threading import Lock
from xml.sax.saxutils import escape
import json
import os

from customer_portal.repositories.store import PortalError
from customer_portal.services.valuation import DEMO_DISCLAIMER

_font_lock = Lock()


def font_path():
    candidates = [os.environ.get('HOMENEST_PDF_FONT', ''),
        str(Path(__file__).parents[1] / 'assets/fonts/DejaVuSans.ttf'),
        'C:/Windows/Fonts/arial.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        '/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf']
    return next((Path(path) for path in candidates if path and Path(path).is_file()), None)


def build_pdf(snapshot):
    try:
        from reportlab.lib import colors
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    except ImportError as error:
        raise PortalError('Chưa cài thư viện xuất PDF (reportlab).', 503) from error
    path = font_path()
    if path is None:
        raise PortalError('Chưa có font Unicode. Cấu hình HOMENEST_PDF_FONT tới font TrueType hỗ trợ tiếng Việt.', 503)
    with _font_lock:
        if 'HomeNestUnicode' not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont('HomeNestUnicode', str(path)))
    style = ParagraphStyle('body', fontName='HomeNestUnicode', fontSize=10, leading=16, textColor=colors.HexColor('#24352f'), spaceAfter=8)
    title = ParagraphStyle('title', parent=style, fontSize=19, leading=26, spaceAfter=18)
    lines = []
    def paragraph(text, heading=False):
        lines.append(Paragraph(escape(str(text)).replace('\n', '<br/>'), title if heading else style))
    def value(item):
        return 'Chưa có dữ liệu' if item is None or item == '' else json.dumps(item, ensure_ascii=False) if isinstance(item, (dict, list)) else str(item)
    def money(item):
        return f'{item:,.0f}'.replace(',', '.') + ' VNĐ' if isinstance(item, (int, float)) else 'Chưa có dữ liệu'
    paragraph('HomeNest · Báo cáo giá tham khảo', True)
    paragraph('Mã bản ghi: ' + snapshot['id'])
    subject, result = snapshot['subject'], snapshot['result']
    if snapshot.get('demo_mode') or result.get('data_mode') == 'demo':
        paragraph(snapshot.get('demo_disclaimer') or result.get('disclaimer') or DEMO_DISCLAIMER, True)
    paragraph('Thời điểm định giá: ' + value(result.get('generated_at')))
    paragraph('Thời điểm lưu: ' + snapshot['created_at'])
    for key, label in (('title', 'Tài sản'), ('location', 'Khu vực'), ('province', 'Tỉnh/thành'), ('ward', 'Phường/xã'),
                       ('type', 'Loại tài sản'), ('area', 'Diện tích (m²)'), ('status', 'Nhu cầu')):
        paragraph(label + ': ' + value(subject.get(key)))
    transaction = subject.get('transaction') == 'rent' or subject.get('status') == 'Cho thuê'
    suffix = (' / ' + {'month': 'tháng', 'day': 'ngày', 'year': 'năm'}.get(subject.get('rental_period') or 'month', 'chu kỳ')) if transaction else ''
    paragraph(('Giá thuê chào của người đăng: ' if transaction else 'Giá bán chào của người đăng: ')
              + money(subject.get('price')) + suffix)
    paragraph(('Giá thuê tham khảo: ' if transaction else 'Giá bán tham khảo: ')
              + money(result.get('price')) + suffix)
    paragraph(('Đơn giá thuê tham khảo / m²: ' if transaction else 'Đơn giá bán tham khảo / m²: ')
              + money(result.get('unit_price_vnd_m2', result.get('unit_price'))) + suffix)
    paragraph('Phương pháp: ' + value(result.get('method')))
    paragraph('Trạng thái: ' + value(result.get('status')))
    paragraph('Số mẫu sử dụng: ' + value(result.get('sample_count')))
    if result.get('data_mode') == 'demo':
        paragraph('Số mẫu đầu vào: ' + value(result.get('input_count'))
                  + ' · Sau lọc: ' + value(result.get('candidate_count')))
        paragraph('Phạm vi so sánh: ' + value(result.get('comparison_scope')))
        paragraph('Lý do loại mẫu: ' + value(result.get('excluded')))
    if result.get('status') == 'insufficient_data':
        paragraph('Chưa đủ dữ liệu đáng tin cậy để đưa ra mức giá.')
    if result.get('status') == 'baseline_fallback':
        paragraph('Đang sử dụng phương pháp cơ sở; chưa đủ mẫu vi mô đã xác minh.')
    model = result.get('model') or {}
    if model.get('used'):
        paragraph('Phiên bản mô hình: ' + value(model.get('model_version')))
    if result.get('method') == 'export-price-model':
        paragraph('Giá dự đoán ML; không phải giá chào, giá giao dịch hoặc giá hành chính.')
        paragraph('Checksum artifact: ' + value(result.get('artifact_sha256')))
        interval = result.get('prediction_range') or {}
        if interval.get('confidence_low_vnd') is not None and interval.get('confidence_high_vnd') is not None:
            paragraph('Dải residual tham khảo: ' + ('0 ₫' if interval['confidence_low_vnd'] == 0 else money(interval['confidence_low_vnd'])) + ' – '
                      + money(interval['confidence_high_vnd']) + '. Chưa phải khoảng tin cậy được hiệu chỉnh.')
    paragraph('Giá đất Nhà nước · tham chiếu hành chính riêng', True)
    government = snapshot.get('government_land') or {}
    if government.get('status') == 'matched':
        paragraph('Đơn giá đất theo bảng giá: ' + money(government.get('price_per_m2')) + ' / m²')
        for key, label in (('legal_document', 'Văn bản'), ('source_url', 'Nguồn'), ('effective_date', 'Hiệu lực từ'),
                           ('source_page', 'Trang nguồn'), ('land_position', 'Vị trí')):
            paragraph(label + ': ' + value(government.get(key)))
    else:
        paragraph(government.get('message') or 'Chưa có dữ liệu giá đất Nhà nước đã xác minh cho vị trí này.')
    paragraph('Không phải giá thị trường và không điều chỉnh kết quả HomeNest. Vị trí thửa đất do người dùng tự khai.')
    paragraph('Dữ kiện và nguồn tham chiếu', True)
    paragraph('Thuộc tính đã sử dụng: ' + value(result.get('features_used')))
    paragraph('Thuộc tính chưa được hỗ trợ: ' + value(result.get('unsupported_features')))
    for key, observation in result.get('features', {}).items():
        paragraph(key + ': ' + value(observation))
    sources = result.get('sources') or [{'kind': result.get('source', 'Chưa có dữ liệu')}]
    for source in sources:
        paragraph(value(source))
    for sample in result.get('samples') or []:
        paragraph('Mẫu: ' + value({key: sample.get(key) for key in ('id', 'title', 'location', 'price', 'area', 'observed_at')}))
    paragraph('Giới hạn của kết quả', True)
    for limitation in result.get('limitations') or []:
        paragraph(limitation)
    paragraph('Kết quả tham khảo từ snapshot đã lưu, không phải chứng thư thẩm định hoặc xác nhận pháp lý. '
              'Dữ liệu tự khai chưa được xem là đã xác minh. Lịch sử cá nhân không được dùng làm dữ liệu huấn luyện.')
    output = BytesIO()
    document = SimpleDocTemplate(output, title='HomeNest · Báo cáo giá tham khảo', author='HomeNest',
        leftMargin=45, rightMargin=45, topMargin=40, bottomMargin=40)
    document.build(lines)
    return output.getvalue()
