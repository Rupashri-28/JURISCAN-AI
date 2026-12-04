"""Minimal outgoing email over SMTP, with a development-only log fallback."""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage

from app.config import settings
from app.core.logging import logger


class EmailNotConfiguredError(RuntimeError):
    """Raised when an email must be sent but no delivery channel exists."""


def smtp_configured() -> bool:
    return bool(settings.smtp_host.strip())


def dev_log_fallback_enabled() -> bool:
    return not smtp_configured() and settings.app_env == "development"


def can_send_email() -> bool:
    return smtp_configured() or dev_log_fallback_enabled()


def send_email(to: str, subject: str, body: str) -> None:
    """Deliver ``body`` to ``to``.

    Without SMTP the message is written to the server log, but only in
    development. Everywhere else a missing SMTP configuration is an error so a
    reset code is never silently dropped or leaked into production logs.
    """

    if not smtp_configured():
        if dev_log_fallback_enabled():
            logger.warning(
                "DEVELOPMENT EMAIL (SMTP not configured) to=%s subject=%s\n%s",
                to,
                subject,
                body,
            )
            return
        raise EmailNotConfiguredError("Outgoing email is not configured.")

    message = EmailMessage()
    message["From"] = settings.smtp_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
        if settings.smtp_use_tls:
            smtp.starttls(context=ssl.create_default_context())
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(message)


__all__ = [
    "EmailNotConfiguredError",
    "can_send_email",
    "dev_log_fallback_enabled",
    "send_email",
    "smtp_configured",
]
