"""Send short-lived recovery codes through the server's verified Gmail channel."""

from dataclasses import dataclass
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
import os
import re
import smtplib
import ssl


_EMAIL = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}$")


def _valid_email(value):
    if not isinstance(value, str) or len(value) > 254 or not _EMAIL.fullmatch(value):
        return False
    try:
        address = Address(addr_spec=value)
        return bool(address.username and address.domain)
    except (ValueError, IndexError):
        return False


@dataclass(frozen=True, repr=False)
class _SenderSettings:
    enabled: bool
    sender: str
    password: str

    @property
    def configured(self):
        return bool(self.enabled and _valid_email(self.sender)
                    and re.fullmatch(r'[A-Za-z0-9]{16}', self.password))


def _settings():
    return _SenderSettings(
        enabled=os.environ.get('HOMENEST_GMAIL_ENABLED', '').strip().casefold() == 'true',
        sender=os.environ.get('HOMENEST_GMAIL_SENDER', '').strip().casefold(),
        password=os.environ.get('HOMENEST_GMAIL_APP_PASSWORD', '').replace(' ', ''),
    )


def sender_configured():
    """Recovery needs a sender, never the feedback administrator's recipient."""
    return _settings().configured


def send_email_verification_code(email, code, *, purpose, expires_in=600):
    """Send a purpose-specific OTP without returning mail contents or secrets."""
    settings = _settings()
    if (not settings.configured or not _valid_email(email) or not isinstance(code, str)
            or not re.fullmatch(r'[0-9]{6}', code) or type(expires_in) is not int
            or not 1 <= expires_in <= 600 or purpose not in ('registration', 'password_reset')):
        return False
    try:
        is_registration = purpose == 'registration'
        operation = 'đăng ký tài khoản' if is_registration else 'đặt lại mật khẩu'
        lifetime = (f'{expires_in // 60} phút' if expires_in % 60 == 0
                    else f'{expires_in} giây')
        message = EmailMessage()
        message['From'] = Address('HomeNest', addr_spec=settings.sender)
        message['To'] = Address(addr_spec=email)
        message['Subject'] = f'[HomeNest] Mã xác nhận {operation}'
        message['Date'] = formatdate(localtime=False, usegmt=True)
        message['Message-ID'] = make_msgid(domain=settings.sender.rsplit('@', 1)[1])
        message.set_content(
            'Kính chào bạn,\n\n'
            f'HomeNest nhận được yêu cầu {operation} sử dụng địa chỉ email này.\n\n'
            f'MÃ XÁC NHẬN CỦA BẠN: {code}\n\n'
            f'Mã có hiệu lực trong {lifetime} kể từ khi yêu cầu và chỉ sử dụng một lần.\n'
            + ('Vui lòng nhập mã tại bước Xác nhận email trên trang đăng ký HomeNest '
               'đang mở để hoàn tất tạo tài khoản.\n\n' if is_registration else
               'Vui lòng nhập mã tại bước Xác minh email trên trang Quên tài khoản '
               'đang mở. Sau khi xác nhận thành công, bạn có thể đặt mật khẩu mới.\n\n')
            + 'Không chia sẻ mã này với bất kỳ ai. HomeNest không yêu cầu bạn cung cấp '
              'mã xác nhận hoặc mật khẩu qua email hay điện thoại.\n\n'
            f'Nếu bạn không yêu cầu {operation}, vui lòng bỏ qua email này. '
            + ('Tài khoản sẽ không được tạo khi chưa xác nhận mã.\n\n' if is_registration else
               'Mật khẩu hiện tại của bạn chưa bị thay đổi.\n\n')
            + 'Trân trọng,\nĐội ngũ HomeNest\n\n'
              'Đây là email tự động. Vui lòng không trả lời email này.\n',
        )
        with smtplib.SMTP_SSL('smtp.gmail.com', 465, timeout=10,
                              context=ssl.create_default_context()) as smtp:
            smtp.login(settings.sender, settings.password)
            refused = smtp.send_message(message, from_addr=settings.sender, to_addrs=[email])
            return not bool(refused)
    except (OSError, smtplib.SMTPException, ValueError, IndexError):
        return False


def send_password_reset_code(email, code, *, expires_in=600):
    """Deliver only to the login email selected from the credential store."""
    return send_email_verification_code(email, code, purpose='password_reset', expires_in=expires_in)
