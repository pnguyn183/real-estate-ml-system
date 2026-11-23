"""Reuse the durable HomeNest message store, without pretending to be live chat."""
from uuid import uuid4

from homenest.data import storage
from homenest.data.gateway import load_properties
from customer_portal.repositories.store import PortalError, utc_now
from customer_portal.services.catalog import public_catalog


def own_messages(owner):
    return [message_payload(row, owner) for row in reversed(storage.load_messages())
            if row.get('from') == owner or row.get('to') == owner][:200]


def message_payload(row, owner):
    return {key: row.get(key) for key in ('id', 'listing_id', 'subject', 'content', 'created_at')} | {
        'direction': 'sent' if row.get('from') == owner else 'received',
        'recipient': 'HomeNest' if row.get('to') == 'support' else 'Người đăng' if row.get('from') == owner else 'Bạn',
        'status': 'Đã lưu vào hộp thư người nhận' if row.get('from') == owner else 'Đã nhận',
    }


def send_contact(owner, request, store):
    with storage.transaction('messages'):
        messages = storage.load_messages()
        old = next((row for row in messages if row.get('from') == owner and row.get('request_id') == str(request.request_id)), None)
        if old:
            if any(old.get(key) != getattr(request, key) for key in ('subject', 'content', 'listing_id')):
                raise PortalError('Mã yêu cầu đã được dùng cho nội dung khác.', 409)
            return message_payload(old, owner)
        recipient = 'support'
        if request.listing_id is not None:
            record = next((row for row in public_catalog(load_properties()) if row.get('id') == request.listing_id), None)
            if record is None:
                raise PortalError('Tin không còn công khai để liên hệ.', 404)
            recipient = record.get('user_id')
            if not isinstance(recipient, str) or not recipient.strip():
                raise PortalError('Tin chưa có tài khoản nhận yêu cầu. Bạn có thể liên hệ qua thông tin công khai hoặc gửi hỗ trợ HomeNest.')
            if recipient == owner:
                raise PortalError('Bạn không thể gửi yêu cầu đến tin của chính mình.')
        store.check_rate(owner, 'contact', 10)
        message = {'id': str(uuid4()), 'request_id': str(request.request_id), 'from': owner, 'to': recipient,
            'listing_id': request.listing_id, 'subject': request.subject, 'content': request.content,
            'created_at': utc_now()}
        messages.append(message)
        storage.save_messages(messages)
    return message_payload(message, owner)
