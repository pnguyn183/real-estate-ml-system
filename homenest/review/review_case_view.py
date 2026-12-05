"""Trình bày một trường hợp rà soát theo ngôn ngữ và công việc của quản trị viên."""

from datetime import datetime, timezone
from html import escape
from collections.abc import Mapping
import math
import re
from urllib.parse import urlsplit

import altair as alt
import pandas as pd
import streamlit as st

from homenest.admin.admin_ui import LOCAL_TIME, display_time, money, positive
from homenest.media.listing_media import readable_listing_image
from homenest.listings.listing_review import normalize_listing
from homenest.data import storage
from homenest.review.review_explanation import explain_case


def literal_text(value):
    """Render source text literally inside Streamlit's Markdown elements.

    Listing fields are untrusted: Markdown images and disguised action links
    must not become active UI merely because an administrator reads a case.
    Parentheses and ordinary punctuation remain readable in Vietnamese text.
    """
    text = re.sub(r'([\\`*_\[\]<>$])', r'\\\1', str(value))
    return re.sub(r'(?m)^(\s*)(#{1,6}\s|[+\-]\s|\d+\.\s)', r'\1\\\2', text)


def _safe_source_url(value):
    if not isinstance(value, str) or re.search(r'[\s\\\x00-\x1f\x7f]', value):
        return ''
    try:
        parsed = urlsplit(value)
        if (parsed.scheme not in {'http', 'https'} or not parsed.hostname
                or parsed.username or parsed.password):
            return ''
        # urlsplit defers malformed/non-numeric port validation until access.
        parsed.port
    except ValueError:
        return ''
    return value


def _percentage(value):
    return f'{value:.1f}'.replace('.', ',') + '%' if isinstance(value, (int, float)) and math.isfinite(value) else 'Chưa xác định'


def _actions(explanation, synthetic):
    return [('Tải phiếu rà soát để ghi lại kết quả thử nghiệm.'
             if synthetic and action.startswith('Lưu quyết định rà soát') else action)
            for action in explanation['recommended_actions']]


def listing_card_data(record):
    """Thông tin bài đăng gốc để đọc song song, không thay dữ liệu nguồn."""
    record = normalize_listing(record)
    raw = record.get('raw') if isinstance(record.get('raw'), Mapping) else {}
    def text(value):
        return str(value).strip() if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ''
    image_paths = []
    images = raw.get('images')
    if isinstance(images, list):
        directory = storage.IMAGES_DIR.resolve()
        for filename in images[:5]:
            if not isinstance(filename, str) or not filename or any(part in filename for part in ('/', '\\', ':')):
                continue
            try:
                candidate = (directory / filename).resolve()
                if candidate.parent == directory and candidate.is_file() and readable_listing_image(candidate):
                    image_paths.append(candidate)
            except (OSError, ValueError):
                continue
    url = _safe_source_url(record.get('url'))
    return {'id': record.get('id'), 'title': text(record.get('title')) or 'Bài đăng chưa có tiêu đề',
            'address': text(record.get('address') or record.get('location')),
            'street': text(record.get('street')), 'type': text(record.get('type')),
            'status': text(record.get('status')),
            'period_label': {'month': 'tháng', 'day': 'ngày', 'year': 'năm'}.get(record.get('rental_period'), ''),
            'price': positive(record.get('price')), 'area': positive(record.get('area')),
            'unit_price': positive(record.get('unit_price')),
            'description': text(raw.get('description') or raw.get('content')),
            'unit_number': text(raw.get('unit_number') or raw.get('apartment_number') or raw.get('unit')),
            'bedrooms': positive(raw.get('bedrooms', raw.get('bedroom_count'))),
            'bathrooms': positive(raw.get('bathrooms', raw.get('bathroom_count'))),
            'poster': text(raw.get('author_name') or raw.get('full_name') or raw.get('user_id')),
            'contact': text(raw.get('contact') or raw.get('phone') or raw.get('contact_phone')),
            'observed_at': record.get('observed_at'), 'url': url,
            'source': record.get('source'), 'image_paths': image_paths}


def render_listing_pair(case, *, prefix='review', synthetic=False, open_detail=None):
    """Hai bài đăng gốc đặt cạnh nhau để quản trị viên đối chiếu trực tiếp."""
    if st.session_state.get('role') != 'Admin':
        st.error('Chỉ quản trị viên có quyền xem bài đăng để rà soát.')
        return
    diagnosis = explain_case(case)
    st.subheader('Hai bài đăng đang đối chiếu', anchor=False)
    columns = st.columns(2, gap='medium')
    for column, side, record in zip(columns, ('A', 'B'), (case['left'], case['right'])):
        card = listing_card_data(record)
        with column, st.container(border=True, height='stretch', key=f'{prefix}_listing_{side}'):
            with st.container(horizontal=True, vertical_alignment='center'):
                st.badge(f'Tin {side}', color='blue', icon=':material/article:')
                if diagnosis['can_rank_price'] and diagnosis['suspect_side'] == side:
                    st.badge('Ưu tiên xác minh giá', color='red', icon=':material/priority_high:')
                if synthetic:
                    st.badge('Dữ liệu giả lập', color='gray')
            st.subheader(literal_text(card['title']), anchor=False)
            st.caption('Mã tin · ' + literal_text(card['id'] if card['id'] is not None else 'Chưa có mã')
                       + ' · ' + {'catalog': 'Danh mục HomeNest', 'mongo': 'Dữ liệu thu thập',
                                  'market': 'Nguồn thị trường'}.get(card['source'], 'Nguồn đối chiếu'))
            period = '/' + card['period_label'] if card['status'] == 'Cho thuê' and card['period_label'] else ''
            st.metric('Giá chào của bài đăng', money(card['price']) + period if card['price'] is not None else 'Chưa có giá hợp lệ')
            if card['price'] is not None:
                st.caption('Giá đầy đủ · ' + money(card['price'], compact=False) + period)
            with st.container(horizontal=True):
                st.write('Diện tích: ' + (f'{card["area"]:g}'.replace('.', ',') + ' m²' if card['area'] is not None else 'Chưa rõ'))
                st.write('Đơn giá: ' + (money(card['unit_price']) + '/m²' + period if card['unit_price'] is not None else 'Chưa tính được'))
            if card['image_paths']:
                st.image(str(card['image_paths'][0]), caption=f'Ảnh bài đăng {side}', width='stretch')
                if len(card['image_paths']) > 1:
                    with st.expander(f'Xem thêm {len(card["image_paths"]) - 1} ảnh của tin {side}'):
                        st.image([str(path) for path in card['image_paths'][1:]], width='stretch')
            else:
                with st.container(border=True):
                    st.caption('Chưa có ảnh thực tế để hiển thị.')
            st.write('Địa chỉ: ' + literal_text(card['address'] or 'Chưa có địa chỉ đầy đủ'))
            if card['street']:
                st.caption('Đường · ' + literal_text(card['street']))
            st.caption('Loại hình · ' + (card['type'] or 'Chưa rõ') + ' · '
                       + (card['status'] or 'Chưa rõ nhu cầu')
                       + (f' theo {card["period_label"]}' if period else ''))
            if card['status'] == 'Cho thuê' and not card['period_label']:
                st.caption('Chưa xác định giá thuê theo ngày, tháng hay năm.')
            details = []
            if card['unit_number']:
                details.append('Mã căn · ' + card['unit_number'])
            if card['bedrooms'] is not None:
                details.append(f'{card["bedrooms"]:g} phòng ngủ')
            if card['bathrooms'] is not None:
                details.append(f'{card["bathrooms"]:g} phòng tắm')
            if details:
                st.caption(literal_text(' · '.join(details)))
            st.markdown('**Nội dung bài đăng**')
            body = card['description']
            if not body:
                st.caption('Bài đăng chưa có mô tả.')
            elif len(body) <= 700:
                st.text(body)
            else:
                st.text(body[:700].rstrip() + '…')
                with st.expander(f'Đọc toàn bộ nội dung tin {side}'):
                    st.text(body)
            poster = card['poster']
            if synthetic:
                poster = {'broker-apartments': 'Môi giới căn hộ mô phỏng',
                          'broker-shared': 'Môi giới nhà phố mô phỏng'}.get(poster, poster)
                if poster.startswith('poster-'):
                    poster = 'Người đăng thử nghiệm ' + poster.removeprefix('poster-')
            st.caption('Người đăng · ' + literal_text(poster or 'Chưa có thông tin'))
            st.write('Liên hệ: ' + literal_text(card['contact'] or 'Chưa có thông tin'))
            st.caption('Ngày dữ liệu · ' + display_time(card['observed_at']))
            if open_detail is not None and card['source'] == 'catalog' and card['id'] is not None:
                st.button(f'Mở đầy đủ bài đăng {side}', key=f'{prefix}_open_listing_{side}',
                          icon=':material/open_in_new:', on_click=open_detail, args=(card['id'],), width='stretch')
            elif card['url'] and not synthetic:
                st.link_button(f'Mở bài đăng gốc {side}', card['url'], icon=':material/open_in_new:', width='stretch')


def render_case_brief(case, *, prefix='review', synthetic=False):
    explanation = explain_case(case)
    with st.container(border=True, key=f'{prefix}_case_brief'):
        with st.container(horizontal=True, vertical_alignment='center'):
            st.badge(explanation['priority_label'],
                     color={'high': 'red', 'medium': 'orange', 'low': 'blue'}[explanation['priority']],
                     icon=':material/priority_high:' if explanation['priority'] == 'high' else ':material/fact_check:')
            for label in explanation['issue_labels']:
                st.badge(label, color='gray')
        st.subheader(literal_text(explanation['title']), anchor=False)
        st.write(literal_text(explanation['summary']))
        if synthetic:
            st.caption('Nhận xét này được tính trên dữ liệu giả lập của kịch bản đang thử.')
        with st.container(horizontal=True):
            st.metric('Chênh tổng giá', _percentage(case.get('price_gap_pct')), border=True,
                      help='So mức giá cao hơn với mức thấp hơn của hai tin. Đây chưa phải độ lệch so với thị trường.')
            st.metric('Chênh đơn giá / m²', _percentage(case.get('unit_gap_pct')), border=True,
                      help='Giá chào chia diện tích; giúp tách chênh lệch diện tích khỏi chênh lệch tổng giá.')
            st.metric('Mẫu độc lập của A / B',
                      f'{case["left_market"]["sample_count"]} / {case["right_market"]["sample_count"]}', border=True,
                      help='Đã loại hai tin đang xét và các bản đăng lại khỏi tập tham chiếu.')
        evidence, action = st.columns([1.1, 1], gap='medium')
        with evidence:
            st.markdown('**Vì sao trường hợp này cần chú ý?**')
            facts = explanation['facts']
            if explanation['suspect_side']:
                preferred = [fact for fact in facts if fact.startswith('Tin ' + explanation['suspect_side'])]
                facts = preferred + [fact for fact in facts if fact not in preferred]
            for fact in facts[:5]:
                st.write('• ' + literal_text(fact))
            if len(facts) > 5:
                with st.expander(f'Xem thêm {len(facts) - 5} dấu hiệu đối chiếu'):
                    for fact in facts[5:]:
                        st.write('• ' + literal_text(fact))
            st.caption('Bằng chứng nhận diện: ' + explanation['identity_confidence_label'])
            st.caption('Bằng chứng về giá: ' + explanation['market_confidence_label'])
        with action:
            st.markdown('**Nên làm gì tiếp theo?**')
            for number, item in enumerate(_actions(explanation, synthetic), 1):
                st.write(f'{number}. {literal_text(item)}')
        if explanation['uncertainties']:
            st.markdown('**Những điểm còn cần xác minh**')
            for item in explanation['uncertainties']:
                st.caption('• ' + literal_text(item))
    return explanation


def render_comparison(case, *, prefix='review'):
    explanation = explain_case(case)
    st.subheader('Đối chiếu từng thông tin', anchor=False)
    st.dataframe(pd.DataFrame(explanation['evidence_rows']), hide_index=True, width='stretch',
                 key=f'{prefix}_evidence_table')
    return explanation


def render_price_position(case, *, prefix='review', synthetic=False):
    left, right = case['left'], case['right']
    if (left.get('status') != right.get('status') or left.get('type') != right.get('type')
            or left.get('status') == 'Cho thuê' and (not left.get('rental_period') or left.get('rental_period') != right.get('rental_period'))):
        st.info('Hai tin chưa cùng nhu cầu, loại hình hoặc kỳ tính giá; cần xác minh trước khi đặt giá lên cùng biểu đồ.')
        return
    rows = []
    for side, record, market in (('A', case['left'], case['left_market']), ('B', case['right'], case['right_market'])):
        rate = record.get('unit_price')
        if not isinstance(rate, (float, int)) or not math.isfinite(rate) or rate <= 0:
            continue
        available = market.get('status') == 'available'
        rows.append({'Tin': f'Tin {side}', 'Đơn giá chào': rate / 1e6,
                     'Trung vị': market['median_unit_price'] / 1e6 if available else None,
                     'Cận dưới': market['lower_unit_price'] / 1e6 if available else None,
                     'Cận trên': market['upper_unit_price'] / 1e6 if available else None,
                     'Nhận xét': 'Ngoài dải tham chiếu' if available and market['outlier'] else 'Trong dải tham chiếu' if available else 'Chưa đủ bằng chứng giá',
                     'Mẫu độc lập': market['sample_count']})
    if not rows:
        return
    rental = case['left'].get('status') == 'Cho thuê'
    period = {'month': '/tháng', 'day': '/ngày', 'year': '/năm'}.get(case['left'].get('rental_period'), '') if rental else ''
    unit = 'Triệu đồng/m²' + period
    source = alt.Chart(pd.DataFrame(rows))
    band = source.transform_filter('isValid(datum["Cận dưới"]) && isValid(datum["Cận trên"])').mark_bar(
        color='#d7e6ee', height=22).encode(y=alt.Y('Tin:N', title=None),
        x=alt.X('Cận dưới:Q', title=unit, scale=alt.Scale(zero=True)), x2='Cận trên:Q',
        tooltip=['Tin:N', alt.Tooltip('Cận dưới:Q', format=',.2f'), alt.Tooltip('Cận trên:Q', format=',.2f'), 'Mẫu độc lập:Q'])
    midpoint = source.transform_filter('isValid(datum["Trung vị"])').mark_tick(color='#244a64', thickness=2, size=28).encode(
        y='Tin:N', x=alt.X('Trung vị:Q', title=unit), tooltip=['Tin:N', alt.Tooltip('Trung vị:Q', format=',.2f')])
    points = source.mark_circle(size=180, stroke='white', strokeWidth=1).encode(
        y='Tin:N', x=alt.X('Đơn giá chào:Q', title=unit), color=alt.Color('Nhận xét:N',
        scale=alt.Scale(domain=['Ngoài dải tham chiếu', 'Trong dải tham chiếu', 'Chưa đủ bằng chứng giá'],
                        range=['#cb4932', '#356e8c', '#b9792c']), legend=alt.Legend(title=None)),
        tooltip=['Tin:N', alt.Tooltip('Đơn giá chào:Q', format=',.2f'), 'Nhận xét:N'])
    st.altair_chart((band + midpoint + points).properties(height=155), width='stretch', key=f'{prefix}_price_position')
    st.caption(('Giá giả lập. ' if synthetic else '')
               + 'Chấm tròn là đơn giá của tin; vạch xanh là trung vị; vùng xanh nhạt là dải sàng lọc theo mẫu. '
                 'Không có vùng tham chiếu nghĩa là chưa đủ dữ liệu để vẽ dải giá.')


def case_report_html(case, *, synthetic=False):
    """Phiếu đọc/in được, chỉ đưa dữ liệu đã thoát HTML vào nội dung."""
    explanation = explain_case(case)
    esc = lambda value: escape(str(value if value is not None else ''), quote=True)
    def items(values):
        return '<ul>' + ''.join('<li>' + esc(value) + '</li>' for value in values) + '</ul>'
    headings = ['Nội dung', 'Tin A', 'Tin B', 'Nhận xét']
    table = '<table><thead><tr>' + ''.join('<th>' + label + '</th>' for label in headings) + '</tr></thead><tbody>'
    table += ''.join('<tr>' + ''.join('<td>' + esc(row.get(label, '')) + '</td>' for label in headings) + '</tr>'
                     for row in explanation['evidence_rows']) + '</tbody></table>'
    seen, sources = set(), []
    for market in (case['left_market'], case['right_market']):
        for record in market['comparables']:
            url = _safe_source_url(record.get('url'))
            key = record.get('key') or url
            if key in seen:
                continue
            seen.add(key)
            title = esc(record.get('title') or record.get('id') or 'Mẫu tham chiếu')
            sources.append('<li>' + (f'<a href="{esc(url)}" rel="noopener noreferrer">{title}</a>' if url else title)
                           + ' · ' + esc(display_time(record.get('observed_at'))) + '</li>')
    return ('<!doctype html><html lang="vi"><meta charset="utf-8"><title>Phiếu rà soát tin đăng</title>'
            '<meta name="referrer" content="no-referrer">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'
            '<style>body{font:16px/1.6 system-ui,sans-serif;max-width:1040px;margin:40px auto;padding:0 24px;color:#203544}'
            'table{border-collapse:collapse;width:100%;font-size:14px}td,th{border:1px solid #ccd6dc;padding:9px;text-align:left;vertical-align:top}'
            'th{background:#edf3f6}.notice{padding:12px;background:#e1eaf8}h2{margin-top:28px}@media print{body{margin:0;font-size:12px}a{color:inherit}}</style>'
            '<h1>Phiếu rà soát tin đăng</h1>'
            + ('<p class="notice">DỮ LIỆU GIẢ LẬP — chỉ dùng kiểm thử.</p>' if synthetic else '')
            + '<p>' + esc(explanation['priority_label']) + ' · ' + esc(datetime.now(timezone.utc).astimezone(LOCAL_TIME).strftime('%d/%m/%Y %H:%M')) + ' (giờ Việt Nam)</p>'
            + '<h2>' + esc(explanation['title']) + '</h2><p>' + esc(explanation['summary']) + '</p>'
            + '<h2>Bằng chứng cần chú ý</h2>' + items(explanation['facts'])
            + '<p>' + esc(explanation['identity_confidence_label']) + ' · ' + esc(explanation['market_confidence_label']) + '</p>'
            + '<h2>Đối chiếu thông tin</h2>' + table
            + '<h2>Những điểm còn cần xác minh</h2>' + items(explanation['uncertainties'])
            + '<h2>Đề xuất bước xử lý</h2>' + items(_actions(explanation, synthetic))
            + '<h2>Nguồn tham chiếu</h2>' + ('<ul>' + ''.join(sources) + '</ul>' if sources else '<p>Chưa có mẫu tham chiếu độc lập đủ điều kiện.</p>')
            + '<p>Giá tham chiếu là giá chào. Quyết định xử lý thuộc quản trị viên sau khi xác minh.</p></html>')


def render_case_download(case, *, prefix='review', synthetic=False):
    st.download_button('Tải phiếu rà soát để đọc hoặc in', case_report_html(case, synthetic=synthetic).encode('utf-8'),
                       file_name='phieu_ra_soat_tin_dang.html', mime='text/html', key=f'{prefix}_case_html')
