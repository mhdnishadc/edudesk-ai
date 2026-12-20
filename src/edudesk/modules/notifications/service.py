"""Outbound notifications: the reply email to the requester and Slack alerts for
approvals and escalations.

Delivery failures are logged and reported to the caller, never raised: a ticket
that was answered correctly must not fail because SMTP or Slack is down.
"""

from __future__ import annotations

import smtplib
from email.message import EmailMessage
from typing import Any

import httpx

from edudesk.core.config import EmailBackend, Settings, get_settings
from edudesk.core.logging import get_logger

log = get_logger(__name__)


def send_email(to: str, subject: str, body: str, *, settings: Settings | None = None) -> bool:
    s = settings or get_settings()
    if s.email_backend == EmailBackend.CONSOLE:
        log.info("email.console", to=to, subject=subject, body=body[:2000])
        return True
    msg = EmailMessage()
    msg["From"] = s.email_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
            if s.smtp_starttls:
                smtp.starttls()
            if s.smtp_username and s.smtp_password:
                smtp.login(s.smtp_username, s.smtp_password.get_secret_value())
            smtp.send_message(msg)
    except (OSError, smtplib.SMTPException) as exc:
        log.error("email.failed", to=to, error=str(exc))
        return False
    log.info("email.sent", to=to, subject=subject)
    return True


def notify_slack(
    text: str,
    *,
    fields: dict[str, Any] | None = None,
    url: str | None = None,
    settings: Settings | None = None,
) -> bool:
    s = settings or get_settings()
    if s.slack_webhook_url is None:
        log.info("slack.skipped", text=text, **(fields or {}))
        return False
    blocks: list[dict[str, Any]] = [{"type": "section", "text": {"type": "mrkdwn", "text": text}}]
    if fields:
        blocks.append(
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*{k}*\n{v}"} for k, v in list(fields.items())[:10]
                ],
            }
        )
    if url:
        blocks.append(
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Open in EduDesk"},
                        "url": url,
                    }
                ],
            }
        )
    try:
        r = httpx.post(
            s.slack_webhook_url.get_secret_value(),
            json={"text": text, "blocks": blocks},
            timeout=10.0,
        )
        r.raise_for_status()
    except httpx.HTTPError as exc:
        log.error("slack.failed", error=str(exc))
        return False
    return True
