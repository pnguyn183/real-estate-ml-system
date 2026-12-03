"""Graph fixtures reuse the isolated review scenarios, never production seeds."""
from copy import deepcopy
from homenest.review.review_sample_data import build_review_sample_dataset


def build_relationship_demo(now=None):
    dataset = build_review_sample_dataset(now=now)
    for record in dataset['records'][:4]:
        record['micro_features'] = ({'building_id':'GRAPH-DEMO-A','floor':8} if record['type']=='Căn hộ'
                                    else {'access_type':'alley','alley_width_m':3.0})
    references = []
    for number, record in enumerate(dataset['records'][:4], 1):
        references.append({'reference_id': f'GRAPH-DEMO-{number}',
            'source_kind': 'market' if number < 4 else 'government_land',
            'source_url': f'https://prices.graph.example.test/reference/{number}',
            'price_vnd_per_m2': record['price']/record['area'],
            'province': record['province'], 'ward': record['ward'], 'street': record['street'],
            'source_verified': False, 'active': False, 'is_synthetic': True,
            'is_demo': True, 'training_excluded': True})
    return {'dataset_id': 'homenest-relationship-graph-demo-v1', 'synthetic': True,
            'training_excluded': True, 'records': deepcopy(dataset['records']),
            'references': references, 'scenarios': deepcopy(dataset['scenarios']),
            'notice': 'Dữ liệu hư cấu để kiểm thử quan hệ; không phải giá thị trường hoặc bảng giá Nhà nước.'}
