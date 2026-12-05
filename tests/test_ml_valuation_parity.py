"""ML valuation follows the reference (dev) valuation form: inputs, outputs and their encoding."""
import unittest
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from homenest.valuation.ml.client import MLPredictionAPIError
from homenest.valuation.ml.export_runtime import MODEL_SHA256, VERSION
from homenest.valuation.ml.gateway import (ModelInputError, explanation_vi, inputs_for_type, model_features,
                                           predict_valuation)
from tests.test_data_model_gateway import prediction, subject
from tests import test_user_valuation_ui

MODEL_EXPLANATIONS = [
    'Area is the strongest numeric signal for the valuation.',
    'District and province help the model capture local market level.',
    'Listing text contributes semantic signals such as legal status, furniture, and frontage.',
    'Confidence range uses the model validation residual, currently about 4.58B VND.',
]


def full_prediction(**changes):
    signals = dict(confidence_low_vnd=0.0, confidence_high_vnd=6.58e9, confidence_score=0.708,
                   feature_quality_score=1.0, latency_ms=12.5, explanations=MODEL_EXPLANATIONS)
    return prediction(**{**signals, **changes})


@pytest.mark.parametrize('direction, legal, sent_direction, sent_legal', [
    ('southeast', 'pinkbook', 'Đông Nam', 'Sổ hồng'),
    ('north', 'redbook', 'Bắc', 'Sổ đỏ'),
    ('Tây Bắc', 'Hợp đồng mua bán', 'Tây Bắc', 'Hợp đồng mua bán'),
    (None, 'waiting', None, 'Đang chờ sổ'),
])
def test_direction_and_legal_use_the_models_training_vocabulary(direction, legal, sent_direction, sent_legal):
    features = model_features(subject(direction=direction, legal=legal))
    assert features.get('direction') == sent_direction
    assert features.get('legal') == sent_legal


@pytest.mark.parametrize('changes', [dict(direction='up'), dict(legal='forged'), dict(direction=3),
                                     dict(property_subtype='shophouse', type='Căn hộ'),
                                     dict(property_subtype='castle')])
def test_unsupported_choices_are_rejected(changes):
    with pytest.raises(ModelInputError):
        model_features(subject(**changes))


def test_shophouse_subtype_reaches_the_model_and_rent_stays_unsupported():
    assert model_features(subject(property_subtype='shophouse'))['property_type'] == 'shophouse'
    assert model_features(subject(type='Biệt thự'))['property_type'] == 'villa_townhouse'
    with pytest.raises(ModelInputError):
        model_features(subject(status='Cho thuê', transaction='rent'))


def test_inputs_follow_property_type():
    assert 'floors' in inputs_for_type('Căn hộ') and 'frontage' not in inputs_for_type('Căn hộ')
    assert 'bedrooms' not in inputs_for_type('Đất nền') and 'floors' not in inputs_for_type('Đất nền')
    assert set(inputs_for_type('Nhà phố')) >= {'bedrooms', 'bathrooms', 'floors', 'frontage', 'road_width'}


def test_prediction_keeps_every_model_output(monkeypatch):
    monkeypatch.setenv('HOMENEST_ML_SERVICE_TOKEN', 'service-test-key-' * 3)
    with patch('homenest.valuation.ml.client.predict_price', return_value=full_prediction()):
        result = predict_valuation(subject())
    assert result['confidence_score'] == 0.708
    assert result['feature_quality_score'] == 1.0
    assert result['latency_ms'] == 12.5
    assert result['prediction_range']['confidence_high_vnd'] == 6.58e9
    assert result['explanations'][0].startswith('Diện tích')
    assert result['explanations'][-1] == 'Khoảng giá dùng sai số kiểm định của model, hiện khoảng 4,58 tỷ đồng.'


@pytest.mark.parametrize('changes', [dict(confidence_score=1.5), dict(confidence_score='high'),
                                     dict(explanations='text')])
def test_invalid_model_signals_are_rejected(monkeypatch, changes):
    monkeypatch.setenv('HOMENEST_ML_SERVICE_TOKEN', 'service-test-key-' * 3)
    with patch('homenest.valuation.ml.client.predict_price', return_value=full_prediction(**changes)):
        with pytest.raises(MLPredictionAPIError):
            predict_valuation(subject())


def test_unknown_explanations_are_kept_verbatim():
    assert explanation_vi('Something new from the model.') == 'Something new from the model.'
    assert explanation_vi('') is None


SNAPSHOT_APP = '''
import streamlit as st
from homenest.portal.valuation_history_view import render_snapshot
render_snapshot(st.session_state.snapshot, "t")
'''


def test_ml_snapshot_shows_reference_outputs():
    result = {'status': 'ml_prediction', 'method': 'export-price-model', 'price': 1_496_114_158.7,
              'unit_price_vnd_m2': 14_961_141.587, 'generated_at': '2026-12-04T05:00:00+00:00',
              'confidence_score': 0.708, 'feature_quality_score': 1.0, 'latency_ms': 12.5,
              'prediction_range': {'confidence_low_vnd': 0.0, 'confidence_high_vnd': 6_074_239_460.8},
              'explanations': ['Diện tích là tín hiệu số ảnh hưởng mạnh nhất đến giá dự đoán.'],
              'model': {'used': True, 'model_version': VERSION}, 'artifact_sha256': MODEL_SHA256,
              'sample_count': 0, 'samples': [], 'data_mode': 'real'}
    snapshot = {'mode': 'ml', 'subject': {'type': 'Căn hộ', 'area': 100.0, 'status': 'Bán', 'transaction': 'sale',
                                          'location': 'Hà Nội'}, 'result': result, 'government_land': {}}
    app = AppTest.from_string(SNAPSHOT_APP)
    app.session_state['snapshot'] = snapshot
    app.run()
    assert not app.exception
    metrics = {metric.label: metric.value for metric in app.metric}
    assert metrics['Giá dự đoán'] == '1,496 tỷ đồng'
    assert metrics['Giá trị đầy đủ'] == '1.496.114.159 ₫'
    assert metrics['Đơn giá / m²'] == '14.961.142 ₫'
    assert metrics['Độ tin cậy'] == '71%'
    assert metrics['Thời gian xử lý'] == '12.5 ms'
    assert any('Độ đầy đủ dữ liệu đầu vào: 100%' in item.value for item in app.caption)
    assert any('Khoảng giá AI: 0,000 tỷ đồng – 6,074 tỷ đồng' in item.value for item in app.success)
    assert any('Diện tích là tín hiệu' in item.value for item in app.text)


class MLValuationFormTests(unittest.TestCase):
    # Reuse the disposable portal harness without re-running its own tests.
    setUp = test_user_valuation_ui.UserValuationUITests.setUp
    open_default = test_user_valuation_ui.UserValuationUITests.open_default
    estimate = test_user_valuation_ui.UserValuationUITests.estimate

    def open_ml(self, kind):
        self.open_default()
        self.app.selectbox(key='cp_value_mode').select('ml').run()
        self.app.selectbox(key='cp_value_type').select(kind).run()
        self.fixture.clean()

    def labels(self):
        return {widget.label for widget in [*self.app.number_input, *self.app.selectbox]}

    def test_fields_follow_property_type_and_rent_is_not_offered(self):
        self.open_ml('Nhà phố')
        labels = self.labels()
        for label in ('Phòng ngủ', 'Phòng tắm', 'Số tầng', 'Chiều rộng mặt tiền (m)',
                      'Chiều rộng đường trước nhà (m)', 'Hướng nhà', 'Hồ sơ pháp lý', 'Phân loại nhà phố'):
            self.assertIn(label, labels)
        self.assertEqual(self.app.selectbox(key='cp_value_transaction').options, ['Bán'])
        self.app.selectbox(key='cp_value_type').select('Căn hộ').run()
        labels = self.labels()
        self.assertIn('Phòng ngủ', labels)
        self.assertIn('Số tầng', labels)
        self.assertNotIn('Chiều rộng mặt tiền (m)', labels)
        self.app.selectbox(key='cp_value_type').select('Đất nền').run()
        labels = self.labels()
        self.assertNotIn('Phòng ngủ', labels)
        self.assertNotIn('Số tầng', labels)
        self.assertIn('Chiều rộng mặt tiền (m)', labels)

    def test_ml_estimate_sends_reference_inputs_and_renders_model_outputs(self):
        self.open_ml('Nhà phố')
        self.app.selectbox(key='cp_value_province_code').select('79').run()
        self.app.selectbox(key='cp_value_ward_code').select('26737').run()
        self.app.number_input(key='cp_value_area').set_value(100.0)
        self.app.number_input(key='cp_value_ml_bedrooms').set_value(3)
        self.app.number_input(key='cp_value_ml_floors').set_value(4)
        self.app.number_input(key='cp_value_ml_frontage').set_value(4.5)
        self.app.selectbox(key='cp_value_ml_direction').select('southeast')
        self.app.selectbox(key='cp_value_ml_legal').select('pinkbook')
        self.app.selectbox(key='cp_value_ml_property_subtype').select('shophouse')
        self.app.text_area(key='cp_value_ml_description').input('Hẻm xe hơi, nội thất đầy đủ')
        sent = []

        def answer(features, token):
            sent.append(features)
            return full_prediction(price_per_m2_vnd=2e9 / features['area_m2'])
        with patch.dict('os.environ', {'HOMENEST_ML_SERVICE_TOKEN': 'service-test-key-' * 3}), \
                patch('homenest.valuation.ml.client.predict_price', side_effect=answer):
            self.estimate()
        self.assertFalse(self.app.exception)
        self.assertTrue(sent, [item.value for item in self.app.error])
        features = sent[0]
        self.assertEqual(features['property_type'], 'shophouse')
        self.assertEqual(features['direction'], 'Đông Nam')
        self.assertEqual(features['legal'], 'Sổ hồng')
        self.assertEqual((features['bedroom_count'], features['floor_count'], features['front_width_m']), (3, 4, 4.5))
        self.assertEqual(features['description'], 'Hẻm xe hơi, nội thất đầy đủ')
        labels = {metric.label for metric in self.app.metric}
        self.assertTrue({'Giá dự đoán', 'Giá trị đầy đủ', 'Đơn giá / m²', 'Độ tin cậy', 'Thời gian xử lý',
                         'Dịch vụ ML', 'Model', 'Độ trễ'} <= labels, labels)
        self.assertTrue(any('Khoảng giá AI' in item.value for item in self.app.success))


def test_legacy_ml_tab_encodes_choices_and_offers_sale_only():
    import homenest.valuation.ml.prediction_view as view
    user = {'id': 'u', 'email': 'u@example.com', 'role': 'user'}
    with patch.object(view.ml_api, 'health', return_value={'status': 'ready', 'model_exists': True}), \
            patch.object(view.ml_api, 'current_user', return_value=user), \
            patch.object(view.ml_api, 'predict_price', return_value=full_prediction()) as predict:
        app = AppTest.from_string('from homenest.valuation.ml.prediction_view import render_ml_prediction\n'
                                  'render_ml_prediction()')
        app.session_state['ml_prediction_token'] = 'token'
        app.run()
        assert app.selectbox(key='ml_prediction_listing_type').options == ['Mua bán']
        app.selectbox(key='ml_prediction_direction').select('southeast')
        app.selectbox(key='ml_prediction_legal').select('redbook')
        app.button[-1].click().run()
    assert not app.exception
    features = predict.call_args.args[0]
    assert features['direction'] == 'Đông Nam' and features['legal'] == 'Sổ đỏ'
    assert features['listing_type'] == 'sell'
