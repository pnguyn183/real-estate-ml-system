"""Admin page: which price model is in use, how good it is and whether it is intact."""
from __future__ import annotations

import pandas as pd
import streamlit as st

import homenest.valuation.ml.model_report as model_report
import homenest.valuation.ml.client as ml_prediction_client
from homenest.valuation.ml.panels import render_model_quality


@st.cache_data(ttl=20, show_spinner=False)
def _service_status():
    try:
        health = ml_prediction_client.ready()
    except ml_prediction_client.MLPredictionAPIError as error:
        return {'online': False, 'message': str(error)}
    metadata = health.get('model_metadata') or {}
    return {'online': health.get('status') == 'ready', 'status': health.get('status'),
            'version': metadata.get('version'), 'sha256': metadata.get('artifact_sha256')}


def _service_port():
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(ml_prediction_client.api_base_url())
        return parts.port or (443 if parts.scheme == 'https' else 80)
    except ml_prediction_client.MLPredictionAPIError:
        return 8010


def _vnd(value):
    return '—' if value is None else f'{value:,.0f}'.replace(',', '.') + ' ₫'


def render_model_status(heading):
    heading('Trạng thái model định giá', 'Phiên bản, chất lượng kiểm thử và tính toàn vẹn của model ML.', 'model_training')
    card = model_report.load_model_card()
    service = _service_status()
    with st.container(horizontal=True, key='hn-model-status-kpis'):
        st.metric('Phiên bản', card.get('version', '—'), border=True)
        st.metric('Huấn luyện lúc', card.get('trained_at') or '—', border=True)
        st.metric('Số tin huấn luyện / kiểm thử',
                  f"{card.get('train_size') or '—'} / {card.get('test_size') or '—'}", border=True)
        st.metric(f'Dịch vụ ML (cổng {_service_port()})', 'Đang chạy' if service['online'] else 'Không kết nối', border=True)
    if not service['online']:
        st.warning('Dịch vụ ML chưa phản hồi: ' + service['message'] + ' Trang Định giá sẽ dùng giá trung vị '
                   'và đối chiếu vi mô cho đến khi dịch vụ chạy lại. Khởi động bằng: python scripts/run_export_ml.py --port '
                   + str(_service_port()))
    elif service.get('version') and service['version'] != card.get('version'):
        st.error(f"Dịch vụ đang chạy model {service['version']}, khác bản export {card.get('version')}.")

    left, right = st.columns([1.1, 0.9], gap='medium')
    with left:
        render_model_quality(card, audience='admin')
        if card.get('available'):
            metrics = card['metrics']
            rows = [('R²', f"{metrics['r2']:.4f}" if metrics['r2'] is not None else '—'),
                    ('MAE', _vnd(metrics['mae_vnd'])),
                    ('RMSE', _vnd(metrics['rmse_vnd'])),
                    ('Sai số % trung vị', f"{metrics['mdape'] * 100:.2f}%" if metrics['mdape'] is not None else '—'),
                    ('Tổng số mẫu', f"{card['sample_count']:,}".replace(',', '.'))]
            rows += [(f'Sai số kiểm thử {key.upper()}', _vnd(value))
                     for key, value in card['residual_quantiles'].items()]
            rows += [(f'Giá mục tiêu {key.upper()}', _vnd(value))
                     for key, value in card['target_quantiles'].items()]
            st.dataframe(pd.DataFrame(rows, columns=['Chỉ số', 'Giá trị']), hide_index=True, width='stretch')
    with right, st.container(border=True, key='hn-model-integrity'):
        st.markdown('**Model có bị thay đổi không?**')
        integrity = card['integrity']
        if integrity['status'] == 'verified':
            st.success('Không. Các tệp model giống hệt bản đã xuất.')
        else:
            st.error(integrity['message'])
        if service['online'] and service.get('sha256') and service['sha256'] != card.get('sha256'):
            st.error('Dịch vụ đang chạy dùng một model khác với bản đã xuất.')
        with st.expander('Chi tiết kỹ thuật'):
            st.caption('SHA-256 của price_model.joblib')
            st.code(card.get('sha256', '—'), language=None, wrap_lines=True)
            st.caption('Thư mục export: ' + card.get('root', '—'))
            if card.get('files'):
                st.text('\n'.join(card['files']))
    if card.get('available'):
        with st.container(border=True, key='hn-model-features'):
            st.markdown('**Đặc trưng đầu vào**')
            features = card['features']
            labels = model_report.FEATURE_GROUP_LABELS
            frame = pd.DataFrame(
                [{'Đặc trưng': labels.get(name, name), 'Tên kỹ thuật': name, 'Kiểu': 'Số'}
                 for name in features['numeric']]
                + [{'Đặc trưng': labels.get(name, name), 'Tên kỹ thuật': name, 'Kiểu': 'Phân loại'}
                   for name in features['categorical']]
                + [{'Đặc trưng': labels.get(features['text'], features['text']), 'Tên kỹ thuật': features['text'],
                    'Kiểu': 'Văn bản'}]
                + [{'Đặc trưng': 'Vector ngữ nghĩa của mô tả', 'Tên kỹ thuật':
                    f"text_embedding_000…{features['text_embedding_dimensions'] - 1:03d}",
                    'Kiểu': f"{features['text_embedding_dimensions']} chiều số"}])
            st.dataframe(frame, hide_index=True, width='stretch')
