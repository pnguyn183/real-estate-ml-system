"""Gmail notification delivery from a durable, leased feedback outbox."""

from dataclasses import dataclass
from email.headerregistry import Address
from email.message import EmailMessage
import os
import re
import smtplib
import ssl

from homenest.community import feedback_store


MAIL_VARIABLES = frozenset({'HOMENEST_GMAIL_ENABLED', 'HOMENEST_GMAIL_SENDER',
                            'HOMENEST_GMAIL_APP_PASSWORD', 'HOMENEST_FEEDBACK_ADMIN_EMAIL'})
_EMAIL = re.compile(r'^[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}$')
_CATEGORY_LABELS = {'': 'Chung', 'general': 'Trải nghiệm chung', 'interface': 'Giao diện và cách sử dụng',
                    'agent': 'Trợ lý rà soát', 'data': 'Chất lượng dữ liệu',
                    'performance': 'Tốc độ và độ ổn định', 'other': 'Chủ đề khác'}


@dataclass(frozen=True, repr=False)
class _MailSettings:
    enabled: bool
    sender: str
    recipient: str
    password: str

    @property
    def configured(self):
        return bool(self.enabled and _valid_email(self.sender) and _valid_email(self.recipient)
                    and re.fullmatch(r'[A-Za-z0-9]{16}', self.password))


def _valid_email(value):
    return bool(len(value) <= 254 and _EMAIL.fullmatch(value))


def _settings():
    return _MailSettings(
        enabled=os.environ.get('HOMENEST_GMAIL_ENABLED', '').strip().casefold() == 'true',
        sender=os.environ.get('HOMENEST_GMAIL_SENDER', '').strip().casefold(),
        recipient=os.environ.get('HOMENEST_FEEDBACK_ADMIN_EMAIL', '').strip().casefold(),
        # Google displays its 16-character app password in groups of four.
        password=os.environ.get('HOMENEST_GMAIL_APP_PASSWORD', '').replace(' ', ''),
    )


def _masked_email(value):
    if not _valid_email(value):
        return ''
    local, domain = value.rsplit('@', 1)
    return local[:1] + '***@' + domain


def mail_configuration():
    """Public operator status; never return a password or account credential."""
    settings = _settings()
    return {'configured': settings.configured, 'enabled': settings.enabled,
            'provider': 'gmail', 'sender_masked': _masked_email(settings.sender),
            'recipient_masked': _masked_email(settings.recipient)}


def _message(item, settings):
    message = EmailMessage()
    message['From'] = Address('HomeNest', addr_spec=settings.sender)
    message['To'] = settings.recipient
    message['Subject'] = f'[HomeNest] Đánh giá {item["rating"]}/5 · {item["id"][:8]}'
    message['Message-ID'] = f'<feedback.{item["id"]}@homenest.local>'
    message.set_content(
        'Có đánh giá mới về hệ thống HomeNest.\n\n'
        f'Mã phản hồi: {item["id"]}\n'
        f'Người gửi: {item["actor"]}\n'
        f'Mức hài lòng: {item["rating"]}/5\n'
        f'Nhóm góp ý: {_CATEGORY_LABELS.get(item.get("category"), "Chung")}\n'
        f'Thời gian (UTC): {item["created_at"]}\n\n'
        'Nội dung góp ý:\n' + (item.get('comment') or '(Không có ghi chú)') +
        '\n\nMở HomeNest → Đánh giá người dùng để xử lý phản hồi.\n',
    )
    return message


def deliver_feedback_notification(item):
    """Delivery failure changes mail state, never the saved user's rating."""
    claimed = feedback_store.claim_feedback_notification(item['id'])
    if claimed is None:
        return None
    settings = _settings()
    state, error = 'disabled', ''
    if not settings.configured:
        error = 'Gmail chưa được bật hoặc thiếu cấu hình hợp lệ trên máy chủ.'
    else:
        try:
            # Fixed host, verified TLS, fixed recipient: no client can redirect
            # credentials, downgrade encryption or choose a mail destination.
            with smtplib.SMTP_SSL('smtp.gmail.com', 465, timeout=10,
                                  context=ssl.create_default_context()) as smtp:
                smtp.login(settings.sender, settings.password)
                refused = smtp.send_message(_message(claimed, settings),
                                            from_addr=settings.sender, to_addrs=[settings.recipient])
                if refused:
                    raise smtplib.SMTPRecipientsRefused(refused)
            state = 'sent'
        except smtplib.SMTPAuthenticationError:
            state, error = 'failed', 'Gmail từ chối xác thực. Kiểm tra email gửi và mật khẩu ứng dụng.'
        except (OSError, smtplib.SMTPException, ValueError):
            state, error = 'failed', 'Chưa gửi được email. Kiểm tra kết nối và cấu hình Gmail rồi thử lại.'
    feedback_store.complete_feedback_notification(
        claimed['id'], state=state, claim_token=claimed['notification_claim_token'], error=error)
    return feedback_store.get_feedback(claimed['id'])


def dispatch_pending_notifications(limit=20):
    """Bounded explicit batch for an operator's scheduler; never run at import."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('Số email mỗi lượt phải từ 1 đến 100.')
    if not _settings().configured:
        return {'processed': 0, 'sent': 0, 'configured': False}
    results = [deliver_feedback_notification(item)
               for item in feedback_store.list_pending_notifications(limit=limit)]
    return {'processed': sum(result is not None for result in results),
            'sent': sum(result is not None and result['notification_state'] == 'sent' for result in results),
            'configured': True}
