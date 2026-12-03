"""Copy declared property facts to the existing editor without publishing anything."""
from copy import deepcopy


def listing_draft(subject):
    fields = {'title', 'type', 'area', 'province', 'province_code', 'ward', 'ward_code',
              'street', 'house_number', 'apartment_number', 'location', 'legal'}
    draft = {key: deepcopy(value) for key, value in subject.items() if key in fields}
    for key, value in (subject.get('micro_features') or {}).items():
        if key in {'access_type', 'alley_width_m', 'alley_depth_m', 'terrain', 'road_surface'}:
            if key != 'access_type' or value in {'frontage', 'alley'}:
                draft[key] = value
    # No source ID, owner, images, prediction or moderation flags are copied.
    draft.update(status='Bán', price=0)
    return draft
