"""Read-only ML support for an administrator's price review."""
from homenest.data.gateway import gateway, provenance


def inspect_price(listing_id, principal):
    if principal.get('app_role') != 'Admin':
        raise PermissionError('Administrator role required for internal price review')
    record = next((r for r in gateway.listings.all() if r.get('id') == listing_id), None)
    if record is None:
        raise LookupError('Không tìm thấy tin đăng.')
    prediction = gateway.predict(record)
    from homenest.listings.publication_service import assess_publication
    dossier = assess_publication(record)
    # Each method retains its own units and evidence; no weighted/blended price.
    return {'listing_id': listing_id, 'asking_price_vnd': record.get('price'),
            'ml_prediction': prediction, 'comparable_benchmark': dossier.get('benchmark'),
            'government_land': dossier.get('government_price'), 'provenance': provenance(record),
            'advisory_only': True,
            'message': 'Các nguồn giá có ý nghĩa riêng. ML không tự duyệt/từ chối tin và không phải bằng chứng pháp lý.'}
