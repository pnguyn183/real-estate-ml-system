"""Hai thẻ tin giữ nguyên nội dung và chỉ dùng ảnh cục bộ hợp lệ."""

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from streamlit.testing.v1 import AppTest

from homenest.graph.graph_demo_data import build_demo_graph, evaluate_demo_graph
from homenest.review import review_case_view
from homenest.data import storage


PAIR_SCRIPT = '''import streamlit as st
from homenest.review.review_case_view import render_listing_pair
render_listing_pair(st.session_state["pair_case"], prefix="pair_test", synthetic=True)
'''


def card_block(app, side):
    return next(block for block in app.get('flex_container')
                if block.proto.id.endswith(f'-pair_test_listing_{side}'))


def visible_text(block):
    parts = []
    for kind in ('markdown', 'text', 'caption', 'subheader', 'info', 'warning', 'error'):
        parts.extend(str(item.value) for item in block.get(kind))
    parts.extend(f'{item.label}: {item.value}' for item in block.get('metric'))
    return '\n'.join(parts)


class ListingPairCardTests(unittest.TestCase):
    def setUp(self):
        graph = build_demo_graph(datetime(2026, 10, 30, 12, tzinfo=timezone.utc))
        self.case = next(case for case in evaluate_demo_graph(graph)['report']['cases']
                         if {case['left']['id'], case['right']['id']} == {1001, 1002})
        temporary = tempfile.TemporaryDirectory(prefix='homenest-listing-cards-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.images = self.root / 'images'
        self.images.mkdir()
        isolated_images = patch.object(storage, 'IMAGES_DIR', self.images)
        isolated_images.start()
        self.addCleanup(isolated_images.stop)

    def render(self, case=None, *, role='Admin'):
        app = AppTest.from_string(PAIR_SCRIPT, default_timeout=15)
        app.session_state['role'] = role
        app.session_state['pair_case'] = deepcopy(case or self.case)
        app.run()
        self.assertEqual(list(app.exception), [])
        return app

    def test_card_data_preserves_original_values_and_full_description(self):
        record = deepcopy(self.case['left'])
        description = ('<script>không thực thi</script>\n**Nội dung do người đăng cung cấp**\n'
                       + 'Thông tin căn nhà. ' * 100).rstrip()
        record['raw'].update(description=description, images=[], user_id='chu-nha@example.test', contact='0901234567')
        data = review_case_view.listing_card_data(record)
        self.assertEqual(data['id'], 1001)
        self.assertEqual(data['title'], record['title'])
        self.assertEqual(data['description'], description)
        self.assertEqual(data['price'], 5_000_000_000)
        self.assertEqual(data['area'], 100)
        self.assertEqual(data['unit_price'], 50_000_000)
        self.assertEqual(data['poster'], 'chu-nha@example.test')
        self.assertEqual(data['contact'], '0901234567')

    def test_only_valid_images_inside_upload_folder_reach_the_card(self):
        valid = self.images / 'can-nha.png'
        Image.new('RGB', (20, 20), 'white').save(valid)
        outside = self.root / 'private.png'
        Image.new('RGB', (20, 20), 'red').save(outside)
        (self.images / 'hong.png').write_text('không phải ảnh', encoding='utf-8')
        record = deepcopy(self.case['left'])
        batches = [
            ['can-nha.png', 'hong.png', 'khong-ton-tai.png', '../private.png', 'https://example.test/anh.png'],
            ['can-nha.png', '..\\private.png', str(outside), '//example.test/anh.png', 'file:///private.png'],
        ]
        for images in batches:
            with self.subTest(images=images):
                record['raw']['images'] = images
                data = review_case_view.listing_card_data(record)
                self.assertEqual([Path(path).resolve() for path in data['image_paths']], [valid.resolve()])
        case = deepcopy(self.case)
        case['left'] = record
        with patch.object(review_case_view.st, 'image') as image:
            self.render(case)
        accepted = [str(call.args[0]) for call in image.call_args_list]
        self.assertTrue(any(str(valid) in value for value in accepted))
        self.assertFalse(any('example.test' in value or str(outside) in value for value in accepted))

    def test_two_cards_show_original_posts_and_only_the_evidenced_price_alert(self):
        app = self.render()
        for side, record in (('A', self.case['left']), ('B', self.case['right'])):
            with self.subTest(side=side):
                block = card_block(app, side)
                text = visible_text(block)
                self.assertIn(f'Tin {side}', text)
                self.assertIn(str(record['id']), text)
                self.assertIn(record['title'], text)
                self.assertIn(record['raw']['description'], '\n'.join(item.value for item in block.get('text')))
                self.assertIn(record['address'], text)
                self.assertIn(f'{record["price"]:,.0f}'.replace(',', '.'), text)
        self.assertNotIn('Ưu tiên xác minh giá', visible_text(card_block(app, 'A')))
        self.assertIn('Ưu tiên xác minh giá', visible_text(card_block(app, 'B')))
        self.assertFalse(any(item.key and item.key.endswith('_node') for item in app.selectbox))
        self.assertEqual(list(app.error), [])

    def test_stale_price_ranking_without_market_evidence_does_not_mark_either_card(self):
        case = deepcopy(self.case)
        self.assertEqual(case['more_suspicious_key'], case['right']['key'])
        for field in ('left_market', 'right_market'):
            case[field].update(status='insufficient_data', sample_count=0, comparables=[])
        app = self.render(case)
        for side in ('A', 'B'):
            self.assertNotIn('Ưu tiên xác minh giá', visible_text(card_block(app, side)))

    def test_full_description_remains_plain_text_inside_the_expandable_content(self):
        case = deepcopy(self.case)
        body = '<script>không thực thi</script>\n' + '**Nội dung người đăng**\n' * 60
        case['left']['raw']['description'] = body.rstrip()
        app = self.render(case)
        left = card_block(app, 'A')
        self.assertIn(body.rstrip(), [item.value for item in left.get('text')])
        self.assertTrue(any('toàn bộ nội dung tin A' in item.label for item in left.get('expander')))
        self.assertFalse(any('<script>' in item.value for item in left.get('markdown')))

    def test_non_admin_cannot_read_posts_or_contacts_by_calling_the_renderer(self):
        for role in ('User', 'Manager', None):
            with self.subTest(role=role):
                app = self.render(role=role)
                self.assertEqual(len(app.error), 1)
                self.assertFalse(any(block.proto.id.endswith(('_listing_A', '_listing_B'))
                                     for block in app.get('flex_container')))
                self.assertNotIn(self.case['left']['raw']['contact'], visible_text(app))

    def test_missing_price_area_and_body_do_not_look_like_a_zero_price_listing(self):
        case = deepcopy(self.case)
        case['left'].update(price=None, area=None, unit_price=None)
        case['left']['raw'].update(price=None, area=None, description=None, images=[])
        case['more_suspicious_key'] = None
        data = review_case_view.listing_card_data(case['left'])
        self.assertIsNone(data['price'])
        self.assertIsNone(data['area'])
        self.assertIsNone(data['unit_price'])
        app = self.render(case)
        left = card_block(app, 'A')
        self.assertIn('Chưa', visible_text(left))
        self.assertFalse(any(item.value in {'0', '0 VNĐ', '0 đồng'} for item in left.get('metric')))


if __name__ == '__main__':
    unittest.main()
