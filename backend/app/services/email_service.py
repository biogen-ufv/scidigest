from __future__ import annotations

import asyncio
import html
import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

from app.config import Settings
from app.models import Subscription, WeeklyDigest

logger = logging.getLogger(__name__)


def build_digest_email_content(
    *,
    subscription: Subscription,
    digest: WeeklyDigest,
    settings: Settings,
) -> tuple[str, str, str]:
    """Build (subject, plain_text, html_body) for a weekly scientific digest email."""
    digest_url = f"{settings.app_base_url}/digest/{subscription.access_token}?week={digest.week_key}"
    manage_url = f"{settings.app_base_url}/manage/{subscription.manage_token}"

    count = len(digest.articles)
    subject = f"[SciDigest] {count} new article(s) on {subscription.topic} ({digest.week_key})"

    # Plain-text version
    text_lines = [
        f"Weekly Scientific Curation — {subscription.topic}",
        f"Issue: {digest.week_key}",
        "",
        digest.executive_overview or "Here are this week's selected scientific articles:",
        "",
        "THIS WEEK'S REFERENCES:",
        "-" * 60,
    ]
    for idx, art in enumerate(digest.articles, start=1):
        doi_line = f"DOI: https://doi.org/{art.doi}" if art.doi else f"Link: {art.canonical_url}"
        text_lines.append(f"{idx}. {art.bibliographic_reference}")
        text_lines.append(f"   {doi_line}")
        text_lines.append("")

    text_lines.extend(
        [
            "-" * 60,
            f"Full analyses and weekly history: {digest_url}",
            f"Manage preferences or pause the subscription: {manage_url}",
        ]
    )
    plain_text = "\n".join(text_lines)

    # Clean, responsive HTML version
    articles_html_items = []
    for idx, art in enumerate(digest.articles, start=1):
        safe_title = html.escape(art.title)
        safe_ref = html.escape(art.bibliographic_reference)
        safe_summary = html.escape(art.executive_summary[:260] + ("..." if len(art.executive_summary) > 260 else ""))
        safe_url = html.escape(art.canonical_url, quote=True)
        badge_label = {
            "verified_doi": "Verified DOI",
            "verified_pmid": "Verified PubMed",
            "verified_preprint": "arXiv Preprint",
            "grounded_web": "Grounded Web Source",
        }.get(art.verification_status, "Verified")

        articles_html_items.append(
            f"""
            <tr>
              <td style="padding: 16px 0; border-bottom: 1px solid #e2e8f0;">
                <div style="font-size: 12px; color: #0f766e; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; margin-bottom: 4px;">
                  #{idx} &middot; {html.escape(badge_label)} &middot; {html.escape(art.source_platform.upper())}
                </div>
                <a href="{safe_url}" style="font-size: 16px; font-weight: 700; color: #0f172a; text-decoration: none; line-height: 1.4;">
                  {safe_title}
                </a>
                <p style="margin: 8px 0 6px 0; font-size: 13px; color: #334155; line-height: 1.5;">
                  {safe_ref}
                </p>
                <p style="margin: 0; font-size: 13px; color: #64748b; line-height: 1.5;">
                  {safe_summary}
                </p>
              </td>
            </tr>
            """
        )

    safe_topic = html.escape(subscription.topic)
    safe_overview = html.escape(digest.executive_overview or "")
    safe_digest_url = html.escape(digest_url, quote=True)
    safe_manage_url = html.escape(manage_url, quote=True)

    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(subject)}</title>
</head>
<body style="margin: 0; padding: 0; background-color: #f8fafc; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #0f172a;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background-color: #f8fafc; padding: 28px 12px;">
    <tr>
      <td align="center">
        <table role="presentation" width="640" cellspacing="0" cellpadding="0" style="max-width: 640px; width: 100%; background-color: #ffffff; border-radius: 12px; border: 1px solid #e2e8f0; overflow: hidden;">
          <tr>
            <td style="background: linear-gradient(135deg, #0f172a 0%, #134e4a 100%); padding: 28px 32px; color: #ffffff;">
              <div style="font-size: 12px; letter-spacing: 0.08em; text-transform: uppercase; color: #99f6e4; font-weight: 600;">
                SciDigest &middot; Weekly Scientific Curation
              </div>
              <h1 style="margin: 8px 0 4px 0; font-size: 22px; line-height: 1.3; font-weight: 700; color: #ffffff;">
                {safe_topic}
              </h1>
              <div style="font-size: 13px; color: #cbd5e1;">
                Issue {html.escape(digest.week_key)} &middot; {count} new article(s) selected
              </div>
            </td>
          </tr>

          <tr>
            <td style="padding: 24px 32px 8px 32px;">
              <p style="margin: 0; font-size: 15px; line-height: 1.6; color: #334155;">
                {safe_overview}
              </p>
            </td>
          </tr>

          <tr>
            <td style="padding: 16px 32px 8px 32px;">
              <div style="font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase; letter-spacing: 0.05em; border-bottom: 2px solid #0f766e; padding-bottom: 8px;">
                References found this week
              </div>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
                {''.join(articles_html_items)}
              </table>
            </td>
          </tr>

          <tr>
            <td align="center" style="padding: 28px 32px 24px 32px;">
              <a href="{safe_digest_url}" style="display: inline-block; background-color: #0f766e; color: #ffffff; text-decoration: none; font-weight: 600; font-size: 15px; padding: 14px 28px; border-radius: 8px;">
                Open Full Digest Page &rarr;
              </a>
              <p style="margin: 12px 0 0 0; font-size: 12px; color: #64748b;">
                Includes structured analysis (problem, methods, findings, limitations), weekly filters and direct links to the original articles.
              </p>
            </td>
          </tr>

          <tr>
            <td style="background-color: #f1f5f9; padding: 18px 32px; font-size: 12px; color: #64748b; text-align: center;">
              You received this e-mail because you have an active SciDigest subscription.<br/>
              <a href="{safe_manage_url}" style="color: #0f766e; text-decoration: underline;">
                Change day/time, adjust keywords or pause deliveries
              </a>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""

    return subject, plain_text, html_body


def build_welcome_email_content(
    *,
    subscription: Subscription,
    settings: Settings,
) -> tuple[str, str, str]:
    digest_url = f"{settings.app_base_url}/digest/{subscription.access_token}"
    manage_url = f"{settings.app_base_url}/manage/{subscription.manage_token}"
    day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    day_label = day_names[subscription.day_of_week % 7]

    subject = f"[SciDigest] Subscription confirmed: {subscription.topic}"
    plain_text = (
        f"Your weekly scientific curation for '{subscription.topic}' is active!\n\n"
        f"Schedule: every {day_label} at {subscription.preferred_time} ({subscription.timezone}).\n"
        f"Your dedicated digest page: {digest_url}\n"
        f"Manage subscription: {manage_url}\n"
    )
    html_body = f"""<!DOCTYPE html>
<html lang="en">
<body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; color: #0f172a; padding: 24px; background: #f8fafc;">
  <div style="max-width: 580px; margin: 0 auto; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 28px;">
    <h2 style="margin-top: 0; color: #0f766e;">SciDigest Subscription Confirmed</h2>
    <p>Your weekly curation for <strong>{html.escape(subscription.topic)}</strong> has been set up.</p>
    <p><strong>Schedule:</strong> every {day_label} at {html.escape(subscription.preferred_time)} ({html.escape(subscription.timezone)}).</p>
    <p style="margin: 24px 0;">
      <a href="{html.escape(digest_url, quote=True)}" style="background: #0f766e; color: #fff; text-decoration: none; padding: 12px 20px; border-radius: 8px; font-weight: 600;">
        Go to Digest Page
      </a>
    </p>
    <p style="font-size: 13px; color: #64748b;">
      To edit the topic or time, or to run a manual curation now: <a href="{html.escape(manage_url, quote=True)}">Manage Subscription</a>
    </p>
  </div>
</body>
</html>"""
    return subject, plain_text, html_body


def build_confirmation_email_content(
    *,
    subscription: Subscription,
    settings: Settings,
) -> tuple[str, str, str]:
    manage_url = f"{settings.app_base_url}/manage/{subscription.manage_token}"
    day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    day_label = day_names[subscription.day_of_week % 7]
    ttl = settings.unconfirmed_subscription_ttl_days

    subject = f"[SciDigest] Confirm your subscription: {subscription.topic}"
    plain_text = (
        f"We received a request for a weekly scientific curation on '{subscription.topic}' "
        f"for this address (every {day_label} at {subscription.preferred_time}, {subscription.timezone}).\n\n"
        f"To confirm, open the link below and click 'Confirm subscription':\n{manage_url}\n\n"
        f"If this was not you, ignore this e-mail: nothing will be sent and the request expires in {ttl} days.\n"
    )
    html_body = f"""<!DOCTYPE html>
<html lang="en">
<body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; color: #0f172a; padding: 24px; background: #f8fafc;">
  <div style="max-width: 580px; margin: 0 auto; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 28px;">
    <h2 style="margin-top: 0; color: #0f766e;">Confirm your SciDigest subscription</h2>
    <p>We received a request for a weekly curation on <strong>{html.escape(subscription.topic)}</strong> for this address
       (every {day_label} at {html.escape(subscription.preferred_time)}, {html.escape(subscription.timezone)}).</p>
    <p style="margin: 24px 0;">
      <a href="{html.escape(manage_url, quote=True)}" style="background: #0f766e; color: #fff; text-decoration: none; padding: 12px 20px; border-radius: 8px; font-weight: 600;">
        Open and confirm subscription
      </a>
    </p>
    <p style="font-size: 13px; color: #64748b;">
      Keep this e-mail: the link above also lets you manage or cancel the subscription.
      If this was not you, ignore this message: nothing will be sent and the request expires in {ttl} days.
    </p>
  </div>
</body>
</html>"""
    return subject, plain_text, html_body


class EmailService:
    """SMTP email delivery supporting Gmail with App Password (STARTTLS 587 or SSL 465)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _send_sync(self, *, to_email: str, subject: str, plain_text: str, html_body: str) -> None:
        msg = MIMEMultipart("alternative")
        # Defence in depth: CR/LF in a header value makes the message unsendable.
        msg["Subject"] = " ".join(subject.split())
        msg["From"] = formataddr((self.settings.smtp_from_name, self.settings.effective_from_email))
        msg["To"] = to_email

        msg.attach(MIMEText(plain_text, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        password = self.settings.cleaned_smtp_password
        if self.settings.smtp_use_ssl:
            with smtplib.SMTP_SSL(self.settings.smtp_host, self.settings.smtp_port, timeout=20) as server:
                server.login(self.settings.smtp_username, password)
                server.sendmail(self.settings.effective_from_email, [to_email], msg.as_string())
        else:
            with smtplib.SMTP(self.settings.smtp_host, self.settings.smtp_port, timeout=20) as server:
                server.ehlo()
                if self.settings.smtp_use_tls:
                    server.starttls()
                    server.ehlo()
                server.login(self.settings.smtp_username, password)
                server.sendmail(self.settings.effective_from_email, [to_email], msg.as_string())

    async def send_email(
        self,
        *,
        to_email: str,
        subject: str,
        plain_text: str,
        html_body: str,
    ) -> tuple[bool, str]:
        if not self.settings.is_smtp_configured:
            msg = "SMTP not configured (set SMTP_USERNAME and SMTP_PASSWORD in .env to send through Gmail)."
            logger.info("Skipping email to %s: %s", to_email, msg)
            return False, msg

        try:
            await asyncio.to_thread(
                self._send_sync,
                to_email=to_email,
                subject=subject,
                plain_text=plain_text,
                html_body=html_body,
            )
            logger.info("Email sent successfully to %s (subject=%r)", to_email, subject)
            return True, "E-mail sent successfully."
        except Exception as exc:
            err = f"Failed to send e-mail through SMTP ({self.settings.smtp_host}:{self.settings.smtp_port}): {exc}"
            logger.error(err)
            return False, err

    async def send_digest_email(self, *, subscription: Subscription, digest: WeeklyDigest) -> tuple[bool, str]:
        subject, plain_text, html_body = build_digest_email_content(
            subscription=subscription,
            digest=digest,
            settings=self.settings,
        )
        return await self.send_email(
            to_email=subscription.email,
            subject=subject,
            plain_text=plain_text,
            html_body=html_body,
        )

    async def send_confirmation_email(self, *, subscription: Subscription) -> tuple[bool, str]:
        subject, plain_text, html_body = build_confirmation_email_content(
            subscription=subscription,
            settings=self.settings,
        )
        return await self.send_email(
            to_email=subscription.email,
            subject=subject,
            plain_text=plain_text,
            html_body=html_body,
        )

    async def send_welcome_email(self, *, subscription: Subscription) -> tuple[bool, str]:
        subject, plain_text, html_body = build_welcome_email_content(
            subscription=subscription,
            settings=self.settings,
        )
        return await self.send_email(
            to_email=subscription.email,
            subject=subject,
            plain_text=plain_text,
            html_body=html_body,
        )
