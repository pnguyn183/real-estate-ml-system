"""Registration and recovery share the system Gmail sender, with separate mail purposes."""

from homenest.auth.password_reset_mail import sender_configured, send_email_verification_code


def registration_mail_configured():
    return sender_configured()


def send_registration_code(email, code, *, expires_in=600):
    """Send a signup OTP; the server, never the client, supplies the code."""
    return send_email_verification_code(email, code, purpose='registration', expires_in=expires_in)
