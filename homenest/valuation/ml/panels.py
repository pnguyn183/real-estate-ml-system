"""Streamlit panels that show the price model honestly next to the other methods.

All numbers come from `homenest.valuation.ml.model_report`; this module only lays them out.
"""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

import homenest.valuation.ml.model_report as model_report


def _billion(value):
    if value is None:
        return '—'
    if abs(value) >= 1e9:
        return f'{value / 1e9:,.2f}'.replace(',', ' ').replace('.', ',').replace(' ', '.') + ' tỷ'
    if abs(value) >= 1e6:
        return f'{value / 1e6:,.0f}'.replace(',', '.') + ' triệu'
    return f'{value:,.0f}'.replace(',', '.') + ' ₫'


def _million_per_m2(value):
    return '—' if value is None else f'{value / 1e6:,.1f}'.replace(',', ' ').replace('.', ',').replace(' ', '.') + ' tr/m²'


@st.cache_data(ttl=300, show_spinner=False)
def model_card():
    return model_report.load_model_card()


def render_model_quality(card=None, *, compact=False, audience='member'):
    card = card or model_card()
    with st.container(border=True, key='hn-model-quality'):
        st.markdown('**Độ tin cậy của model ML**' if audience == 'admin'
                    else '**Kết quả ước tính chính xác đến đâu?**')
        if not card.get('available'):
            st.warning(card['integrity']['message'])
            return
        summary = model_report.quality_summary(card)
        metrics = card['metrics']
        if audience != 'admin':
            mdape = metrics.get('mdape')
            if mdape is not None:
                st.markdown(f"Với các căn đã biết giá thật, công cụ thường lệch khoảng "
                            f"**{mdape * 100:.0f}%**. Ví dụ căn 5 tỷ có thể được ước tính trong khoảng "
                            f"**{5 * (1 - mdape):.1f} – {5 * (1 + mdape):.1f} tỷ**.".replace('.', ','))
            st.caption('Hãy dùng con số này để tham khảo cùng giá các tin tương tự, '
                       'không nên dùng làm giá chốt khi mua bán.')
            with st.expander('Chi tiết kỹ thuật'):
                st.caption(f"R² {metrics['r2']:.2f} · sai số tuyệt đối trung bình {_billion(metrics['mae_vnd'])}"
                           if metrics.get('r2') is not None else 'Chưa có chỉ số kiểm thử.')
                st.caption(f"Phiên bản {card['version']} · {card['train_size'] or '—'} tin huấn luyện")
            return
        with st.container(horizontal=True, key='hn-model-quality-metrics'):
            st.metric('Số mẫu', f"{card['sample_count']:,}".replace(',', '.') if card.get('sample_count') else '—',
                      help='Số tin dùng để huấn luyện và kiểm thử model.')
            st.metric('R²', f"{metrics['r2']:.2f}".replace('.', ',') if metrics['r2'] is not None else '—',
                      help='Tỷ lệ chênh lệch giá giữa các tin mà model giải thích được. 1 là hoàn hảo.')
            st.metric('Sai số tuyệt đối TB', _billion(metrics['mae_vnd']),
                      help='Trung bình mức lệch giữa giá dự đoán và giá thật trên tập kiểm thử.')
            st.metric('RMSE', _billion(metrics.get('rmse_vnd')),
                      help='Căn bậc hai sai số bình phương trung bình; nhạy với các căn lệch giá lớn.')
            st.metric('Sai số % trung vị',
                      f"{metrics['mdape'] * 100:.0f}%" if metrics['mdape'] is not None else '—',
                      help='Một nửa số dự đoán lệch ít hơn mức này.')
        st.markdown(f"<span class='hn-quality-badge hn-quality-{summary['grade']}'>{summary['label']}</span> "
                    f"{summary['headline']}", unsafe_allow_html=True)
        st.caption(summary['explanation'])
        if not compact:
            st.caption(f"Phiên bản {card['version']} · huấn luyện {card['trained_at'] or 'chưa rõ'} · "
                       f"{card['train_size'] or '—'} tin huấn luyện, {card['test_size'] or '—'} tin kiểm thử")


def render_ml_detail(result, subject, card=None):
    """Interval, version and input coverage for one ML prediction."""
    card = card or model_card()
    price = result.get('price')
    interval = model_report.residual_interval(price, card)
    observed = result.get('prediction_range') or {}
    low, high = observed.get('confidence_low_vnd'), observed.get('confidence_high_vnd')
    if low is None and interval:
        low, high = interval['low'], interval['high']
    with st.container(border=True, key='hn-ml-detail'):
        st.markdown('**Khoảng giá có khả năng cao nhất**')
        if low is not None and high is not None:
            st.markdown(f"<div class='hn-range'><span>{_billion(low)}</span><b>{_billion(price)}</b>"
                        f"<span>{_billion(high)}</span></div>", unsafe_allow_html=True)
            st.caption('Khoảng 8 trên 10 căn tương tự có giá thật nằm trong khoảng này.')
        else:
            st.caption('Chưa tính được khoảng giá cho kết quả này.')
        st.caption(f"Model {card.get('version', '—')} · huấn luyện {card.get('trained_at') or 'chưa rõ'}")
        location = result.get('location_mapping') or {}
        if location.get('note'):
            # The model learned pre-2025 districts; say how (or whether) this ward was read.
            (st.info if location.get('recognized') else st.warning)(location['note'], icon=':material/location_on:')
        coverage = model_report.input_coverage(subject, result.get('features_used'))
        st.markdown('**Bạn đã cung cấp đủ thông tin chưa?**')
        st.progress(coverage['score'], text=f"Mức đầy đủ thông tin: {coverage['score'] * 100:.0f}%")
        frame = pd.DataFrame([{'Thông tin': row['label'], 'Mức ảnh hưởng': row['importance_label'],
                               'Đã có': 'Có' if row['provided'] else 'Thiếu'} for row in coverage['rows']])
        st.dataframe(frame, hide_index=True, width='stretch', height=min(36 * (len(frame) + 1) + 2, 320))
        if coverage['missing_important']:
            st.warning(coverage['note'])
        else:
            st.caption(coverage['note'])


def render_method_comparison(outcomes):
    table = model_report.method_comparison(outcomes)
    if not table['rows']:
        return
    with st.container(border=True, key='hn-method-comparison'):
        st.markdown('**So sánh các phương pháp**')
        rows = []
        for row in table['rows']:
            status = {'ok': row['note'] or 'Có kết quả', 'insufficient': row['note'],
                      'error': row['note'] or 'Không dùng được'}[row['status']]
            rows.append({'Phương pháp': row['method'], 'Giá ước tính': _billion(row['price']),
                         'Đơn giá': _million_per_m2(row['unit_price']),
                         'Số mẫu': '—' if row['sample_count'] is None else row['sample_count'],
                         'Nguồn dữ liệu': row['source'], 'Ghi chú': status})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
        deviation = table.get('ml_vs_market')
        if deviation and deviation['unreliable']:
            st.warning(f"Giá Model ML bằng khoảng {deviation['ratio'] * 100:.0f}% giá {deviation['market_method'].lower()} "
                       'từ tin rao thực tế cùng khu vực. Kết quả ML không đáng tin cho trường hợp này; hãy dùng giá đối chiếu.',
                       icon=':material/warning:')
        if table['spread'] is not None and table['spread'] > 0.25:
            st.caption(f"Các phương pháp chênh nhau {table['spread'] * 100:.0f}%. "
                       'Khi chênh lệch lớn, hãy ưu tiên xem các tin tương tự cụ thể.')


def render_price_distribution(records, subject, unit_price):
    data = model_report.price_distribution(records, subject, unit_price)
    with st.container(border=True, key='hn-price-distribution'):
        st.markdown('**Vị trí trong mặt bằng giá khu vực**')
        if not data['points']:
            st.caption('Chưa có tin bán cùng loại để vẽ phân bố giá.')
            return
        frame = pd.DataFrame({'Đơn giá (triệu ₫/m²)': data['points']})
        bars = alt.Chart(frame).mark_bar(color='#92A2BC', cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(
            x=alt.X('Đơn giá (triệu ₫/m²):Q', bin=alt.Bin(maxbins=24), title='Đơn giá (triệu ₫/m²)'),
            y=alt.Y('count():Q', title='Số tin'),
            tooltip=[alt.Tooltip('count():Q', title='Số tin')])
        layers = [bars]
        if data['subject_unit_million'] is not None:
            marker = pd.DataFrame({'x': [data['subject_unit_million']], 'label': ['BĐS đang định giá']})
            layers.append(alt.Chart(marker).mark_rule(color='#B4532A', strokeWidth=2.5).encode(
                x='x:Q', tooltip=[alt.Tooltip('x:Q', title='Đơn giá ước tính', format=',.1f')]))
            layers.append(alt.Chart(marker).mark_text(align='left', dx=6, dy=-6, color='#B4532A',
                                                      fontWeight='bold').encode(x='x:Q', y=alt.value(12),
                                                                                text='label:N'))
        st.altair_chart(alt.layer(*layers).properties(height=240), width='stretch')
        scope = f"{data['type'] or 'Mọi loại'} · {data['scope']} · {data['count']} tin bán công khai"
        if data['percentile'] is not None:
            st.caption(f"{scope}. Đơn giá ước tính cao hơn khoảng {data['percentile']}% số tin này.")
        else:
            st.caption(scope)
        if not data['enough']:
            st.caption('Ít hơn 5 tin nên phân bố chỉ mang tính minh họa.')
