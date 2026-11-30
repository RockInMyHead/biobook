import logging
import os
import smtplib
import ssl
from email.message import EmailMessage


def password_mail_enabled() -> bool:
    return bool(os.environ.get("PASSWORD_SMTP_HOST") and os.environ.get("PASSWORD_SMTP_FROM"))


def send_password_mail(recipient: str, subject: str, body: str) -> None:
    try:
        message = EmailMessage()
        message["From"] = os.environ["PASSWORD_SMTP_FROM"]
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(body)
        tls = ssl.create_default_context()
        with smtplib.SMTP_SSL(
            os.environ["PASSWORD_SMTP_HOST"], int(os.environ.get("PASSWORD_SMTP_PORT", "465")),
            timeout=8, context=tls,
        ) as smtp:
            if username := os.environ.get("PASSWORD_SMTP_USERNAME"):
                smtp.login(username, os.environ["PASSWORD_SMTP_PASSWORD"])
            smtp.send_message(message)
    except (smtplib.SMTPException, OSError, KeyError, ValueError):
        logging.getLogger("uvicorn.error").warning("Не удалось отправить письмо для восстановления доступа")
