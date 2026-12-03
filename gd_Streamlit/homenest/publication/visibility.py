"""Server-side visibility rules for listing publication and price moderation.

The storage layer retains drafts for their owner and administrators. Public
catalogs and price comparables must use these predicates rather than treating a
stored record as permission to publish it.
"""

from collections.abc import Mapping


_PUBLIC_STATES = frozenset({'published'})
_MODERATION_PUBLIC_STATES = frozenset({'published', 'approved', 'accepted', 'verified', 'passed'})
_TRUE = frozenset({'true', '1', 'yes'})
_FALSE = frozenset({'false', '0', 'no'})
_PRIVATE_REVIEW_FIELDS = frozenset({'pricing_review', 'publication_review_job', 'duplicate_review',
                                  'publication_history', 'admin_price_decision', 'property_uid',
                                  'auto_publication'})


def _state(value):
    return '_'.join(value.strip().casefold().replace('-', '_').split()) if isinstance(value, str) else None


def _flag(value):
    if type(value) is bool:
        return value
    if type(value) in (int, float) and value in (0, 1):
        return bool(value)
    normalized = _state(value)
    return True if normalized in _TRUE else False if normalized in _FALSE else None


def is_public_listing(record):
    """Legacy records are public; explicit draft/unknown moderation is closed.

    Publication status is server owned. A passing price-review payload by
    itself never makes a pending record public.
    """
    if not isinstance(record, Mapping):
        return False
    if 'publication_status' in record:
        state = _state(record['publication_status'])
        if state not in _PUBLIC_STATES:
            return False
    if 'moderation_status' in record:
        state = _state(record['moderation_status'])
        if state not in (None, '') and state not in _MODERATION_PUBLIC_STATES:
            return False
        if record['moderation_status'] is not None and state is None:
            return False
    if 'visibility' in record:
        state = _state(record['visibility'])
        if state not in (None, '') and state != 'public':
            return False
        if record['visibility'] is not None and state is None:
            return False
    for field in ('is_public', 'is_active', 'active', 'is_visible', 'visible', 'is_available', 'available'):
        if field in record and _flag(record[field]) is False:
            return False
    for field in ('is_hidden', 'hidden', 'is_deleted', 'deleted', 'is_removed', 'removed',
                  'closed', 'is_closed', 'is_archived', 'archived'):
        if field in record and _flag(record[field]) is True:
            return False
    return True


def public_listings(records):
    """Return a new public view while leaving stored records intact."""
    return [record for record in records if is_public_listing(record)]


def public_listing_payload(record):
    """A published ad never grants access to private moderation/history snapshots."""
    if not is_public_listing(record):
        return None
    return {key: value for key, value in record.items() if key not in _PRIVATE_REVIEW_FIELDS}


def can_view_listing(record, *, viewer_id=None, role=None):
    """An authenticated owner or administrator can inspect a nonpublic draft."""
    if not isinstance(record, Mapping):
        return False
    if is_public_listing(record):
        return True
    if role == 'Admin':
        return True
    return (role in {'User', 'Manager'} and isinstance(viewer_id, str) and bool(viewer_id)
            and isinstance(record.get('user_id'), str) and record['user_id'] == viewer_id)
