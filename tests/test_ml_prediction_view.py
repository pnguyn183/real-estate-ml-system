from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from homenest.valuation import ml_prediction_view as view


APP_SOURCE = 'from homenest.valuation.ml_prediction_view import render_ml_prediction\nrender_ml_prediction()'
READY = {'status': 'ready', 'model_exists': True}


def _test_app(token=None):
    app = AppTest.from_string(APP_SOURCE)
    if token:
        app.session_state['ml_prediction_token'] = token
    return app


def test_ml_sign_in_is_separate_and_anonymous_user_cannot_access_prediction():
    with patch.object(view.ml_api, 'health', return_value=READY), \
            patch.object(view.ml_api, 'predict_price') as predict:
        app = _test_app().run()
    assert not app.exception
    assert any('tách biệt với HomeNest' in item.value for item in app.info)
    assert not any(button.label == 'Phân tích bằng mô hình ML' for button in app.button)
    predict.assert_not_called()


def test_valuation_page_exposes_ml_as_a_distinct_method():
    from streamlit.testing.v1 import AppTest

    source = 'from homenest.valuation.valuation import render_valuation\nrender_valuation([])'
    with patch.object(view.ml_api, 'health', return_value=READY):
        app = AppTest.from_string(source).run()
        assert not app.exception
        method = app.segmented_control(key='valuation_source')
        method.set_value(method.options[1])
        app.run()
    assert not app.exception
    assert any('Dự đoán bằng mô hình ML' in element.value for element in app.subheader)


def test_prediction_form_sends_ml_token_and_selected_features_to_api():
    user = {'id': 'user-1', 'email': 'user@example.com', 'role': 'user'}
    result = {
        'predicted_price_vnd': 1_230_000_000, 'price_per_m2_vnd': 10_000_000,
        'confidence_score': .8, 'feature_quality_score': .9, 'latency_ms': 5,
        'explanations': ['Diện tích 90 m²'],
    }
    with patch.object(view.ml_api, 'health', return_value=READY), \
            patch.object(view.ml_api, 'current_user', return_value=user), \
            patch.object(view.ml_api, 'predict_price', return_value=result) as predict:
        app = _test_app('ml-user-token').run()
        app.button[-1].click().run()
    assert not app.exception
    features, token = predict.call_args.args
    assert token == 'ml-user-token'
    assert features['area_m2'] == 90.0
    assert features['province_slug'] == 'ha-noi'
    assert features['listing_type'] == 'sell'
    assert any(metric.label == 'Giá dự đoán bằng mô hình ML' for metric in app.metric)


def test_model_info_and_user_management_are_gated_by_ml_roles():
    manager = {'id': 'manager-1', 'email': 'manager@example.com', 'role': 'manager'}
    with patch.object(view.ml_api, 'health', return_value={'status': 'initializing', 'model_exists': False}), \
            patch.object(view.ml_api, 'current_user', return_value=manager), \
            patch.object(view.ml_api, 'model_info', return_value={'version': 'v1'}) as model_info, \
            patch.object(view.ml_api, 'list_users') as list_users:
        app = _test_app('manager-token').run()
    assert not app.exception
    model_info.assert_called_once_with('manager-token')
    list_users.assert_not_called()
    assert not any(button.label == 'Phân tích bằng mô hình ML' for button in app.button)
