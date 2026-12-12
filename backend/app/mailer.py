"""Email notifications: new inquiries (a background task after the response) and alerts."""
import logging
import smtplib
import ssl
from email.message import EmailMessage

from .config import settings

log = logging.getLogger("syntro.mail")


def mail_configured() -> bool:
    return bool(settings.smtp_host and settings.mail_from and settings.notify_to)


def send_inquiry_notification(inquiry: dict) -> None:
    if not mail_configured():
        log.info("SMTP not configured; inquiry %s stored without email notification", inquiry.get("id"))
        return
    msg = EmailMessage()
    msg["Subject"] = f"New inquiry: {inquiry['category']} from {inquiry['organization']}"[:200]
    msg["From"] = settings.mail_from
    msg["To"] = ", ".join(settings.notify_to)
    msg["Reply-To"] = inquiry["email"]
    msg.set_content(
        "A new inquiry was submitted on the SYNTRO Capital website.\n\n"
        f"Reference: #{inquiry['id']}\n"
        f"Name: {inquiry['full_name']}\n"
        f"Organization: {inquiry['organization']}\n"
        f"Email: {inquiry['email']}\n"
        f"Category: {inquiry['category']}\n"
        f"Subject: {inquiry['subject']}\n\n"
        f"{inquiry['message']}\n\n"
        "Manage it in the admin area under Inquiries.\n"
    )
    if not _send(msg):
        log.error("Failed to send notification for inquiry %s", inquiry.get("id"))


def _send(msg: EmailMessage) -> bool:
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as s:
            if settings.smtp_starttls:
                s.starttls(context=ssl.create_default_context())
            if settings.smtp_user:
                s.login(settings.smtp_user, settings.smtp_password)
            s.send_message(msg)
        return True
    except (smtplib.SMTPException, OSError):
        log.exception("Failed to send email: %s", msg["Subject"])
        return False


def alert_mail_configured() -> bool:
    return bool(settings.alert_email and settings.smtp_host and settings.mail_from and settings.alert_notify_to)


def send_alert_email(items: list[dict]) -> bool:
    """One email listing new notifications ({title, body}). False when not sent."""
    if not items or not alert_mail_configured():
        return False
    msg = EmailMessage()
    msg["Subject"] = (items[0]["title"] if len(items) == 1 else f"{len(items)} SYNTRO alerts: {items[0]['title']}")[:200]
    msg["From"] = settings.mail_from
    msg["To"] = ", ".join(settings.alert_notify_to)
    lines = [f"- {i['title']}" + (f"\n  {i['body']}" if i.get("body") else "") for i in items]
    msg.set_content("From the SYNTRO admin:\n\n" + "\n".join(lines) + "\n\nSee them in the admin area under Alerts.\n")
    return _send(msg)


def digest_configured() -> bool:
    return bool(settings.smtp_host and settings.mail_from)


def send_digest(subject: str, text: str, html: str, to: list[str]) -> bool:
    """The weekly digest, as HTML with a plain-text alternative. False when not sent."""
    if not to or not digest_configured():
        return False
    msg = EmailMessage()
    msg["Subject"] = subject[:200]
    msg["From"] = settings.mail_from
    msg["To"] = ", ".join(to)
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    return _send(msg)


def send_password_reset(to: str, link: str, minutes: int) -> bool:
    """The reset link, to the admin's own address. False when not sent."""
    if not digest_configured():
        return False
    msg = EmailMessage()
    msg["Subject"] = "Reset your SYNTRO admin password"
    msg["From"] = settings.mail_from
    msg["To"] = to
    msg.set_content(
        "Someone (hopefully you) asked to reset the password for the SYNTRO admin.\n\n"
        f"Choose a new password here, within {minutes} minutes:\n{link}\n\n"
        "The link works once. If two-factor sign-in is on, you'll also need a code from your authenticator app "
        "or a recovery code.\n\nIf you didn't ask for this, ignore this email: your password stays as it is.\n")
    return _send(msg)


def send_security_notice(to: str, what: str, detail: str = "") -> bool:
    """A short note that something about sign-in changed or looked wrong, so a change nobody made is noticed."""
    if not digest_configured():
        return False
    msg = EmailMessage()
    msg["Subject"] = f"SYNTRO admin: {what}"
    msg["From"] = settings.mail_from
    msg["To"] = to
    body = f"{what}."
    if detail:
        body += f"\n\n{detail}"
    msg.set_content(body + "\n\nIf this wasn't you, reset your password now, check two-factor sign-in and "
                    "end any sessions you don't recognise under Account in the admin.\n")
    return _send(msg)
