# -*- coding: utf-8 -*-
"""
Email sending service for ContestTrade.

Ported from stock_analysis_report project, simplified without stock routing.
"""
import logging
from typing import Optional, List
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.image import MIMEImage
from email.header import Header
from email.utils import formataddr
import smtplib

from contest_trade.utils.markdown_utils import markdown_to_html_document

logger = logging.getLogger(__name__)

# SMTP server auto-detection by email domain
SMTP_CONFIGS = {
    "qq.com": {"server": "smtp.qq.com", "port": 465, "ssl": True},
    "foxmail.com": {"server": "smtp.qq.com", "port": 465, "ssl": True},
    "163.com": {"server": "smtp.163.com", "port": 465, "ssl": True},
    "126.com": {"server": "smtp.126.com", "port": 465, "ssl": True},
    "gmail.com": {"server": "smtp.gmail.com", "port": 587, "ssl": False},
    "outlook.com": {"server": "smtp-mail.outlook.com", "port": 587, "ssl": False},
    "hotmail.com": {"server": "smtp-mail.outlook.com", "port": 587, "ssl": False},
    "live.com": {"server": "smtp-mail.outlook.com", "port": 587, "ssl": False},
    "sina.com": {"server": "smtp.sina.com", "port": 465, "ssl": True},
    "sohu.com": {"server": "smtp.sohu.com", "port": 465, "ssl": True},
    "aliyun.com": {"server": "smtp.aliyun.com", "port": 465, "ssl": True},
    "139.com": {"server": "smtp.139.com", "port": 465, "ssl": True},
}


class EmailSender:
    """Email sender with SMTP auto-detection and inline image support."""

    def __init__(
        self,
        sender: str,
        password: str,
        sender_name: str = "ContestTrade",
        receivers: Optional[List[str]] = None,
    ) -> None:
        self._sender = sender
        self._sender_name = sender_name
        self._password = password
        self._receivers = receivers or ([sender] if sender else [])

    def _is_configured(self) -> bool:
        return bool(self._sender and self._password)

    def _format_sender_address(self) -> str:
        return formataddr((str(Header(self._sender_name, 'utf-8')), self._sender))

    @staticmethod
    def _close_server(server: Optional[smtplib.SMTP]) -> None:
        if server is None:
            return
        try:
            server.quit()
        except Exception:
            try:
                server.close()
            except Exception:
                pass

    def _connect_smtp(self) -> smtplib.SMTP:
        """Auto-detect SMTP config and connect."""
        domain = self._sender.split('@')[-1].lower()
        smtp_config = SMTP_CONFIGS.get(domain)

        if smtp_config:
            server_host = smtp_config['server']
            port = smtp_config['port']
            use_ssl = smtp_config['ssl']
            logger.info(f"Auto-detected email provider: {domain} -> {server_host}:{port}")
        else:
            server_host = f"smtp.{domain}"
            port = 465
            use_ssl = True
            logger.warning(f"Unknown email provider {domain}, trying: {server_host}:{port}")

        if use_ssl:
            server = smtplib.SMTP_SSL(server_host, port, timeout=30)
        else:
            server = smtplib.SMTP(server_host, port, timeout=30)
            server.starttls()

        server.login(self._sender, self._password)
        return server

    def send_to_email(
        self,
        content: str,
        subject: Optional[str] = None,
        receivers: Optional[List[str]] = None,
    ) -> bool:
        """Send Markdown content as email (auto-converted to HTML).

        Args:
            content: Email body in Markdown.
            subject: Email subject (auto-generated if None).
            receivers: Recipients (uses config default if None).

        Returns:
            True if sent successfully.
        """
        if not self._is_configured():
            logger.warning("Email not configured, skipping send")
            return False

        receivers = receivers or self._receivers
        server: Optional[smtplib.SMTP] = None

        try:
            if subject is None:
                date_str = datetime.now().strftime('%Y-%m-%d')
                subject = f"ContestTrade 分析报告 - {date_str}"

            html_content = markdown_to_html_document(content)

            msg = MIMEMultipart('alternative')
            msg['Subject'] = Header(subject, 'utf-8')
            msg['From'] = self._format_sender_address()
            msg['To'] = ', '.join(receivers)

            msg.attach(MIMEText(content, 'plain', 'utf-8'))
            msg.attach(MIMEText(html_content, 'html', 'utf-8'))

            server = self._connect_smtp()
            server.send_message(msg)
            logger.info(f"Email sent successfully to: {receivers}")
            return True

        except smtplib.SMTPAuthenticationError:
            logger.error("Email auth failed: check email and app password")
            return False
        except smtplib.SMTPConnectError as e:
            logger.error(f"SMTP connection failed: {e}")
            return False
        except Exception as e:
            logger.error(f"Email send failed: {e}")
            return False
        finally:
            self._close_server(server)

    def send_email_with_inline_image(
        self,
        content: str,
        image_bytes: bytes,
        image_content_id: str = "report-chart",
        image_filename: str = "chart.png",
        subject: Optional[str] = None,
        receivers: Optional[List[str]] = None,
    ) -> bool:
        """Send email with Markdown body and an inline embedded image.

        The image is embedded via CID reference in the HTML body.
        Use <img src="cid:{image_content_id}"> in the markdown to place it.

        Args:
            content: Email body in Markdown (use `<img src="cid:...">` for image).
            image_bytes: PNG image data.
            image_content_id: Content-ID for the inline image.
            image_filename: Filename for the image attachment.
            subject: Email subject (auto-generated if None).
            receivers: Recipients (uses config default if None).

        Returns:
            True if sent successfully.
        """
        if not self._is_configured():
            logger.warning("Email not configured, skipping send")
            return False

        receivers = receivers or self._receivers
        server: Optional[smtplib.SMTP] = None

        try:
            if subject is None:
                date_str = datetime.now().strftime('%Y-%m-%d')
                subject = f"ContestTrade 分析报告 - {date_str}"

            html_content = markdown_to_html_document(content)

            msg = MIMEMultipart('related')
            msg['Subject'] = Header(subject, 'utf-8')
            msg['From'] = self._format_sender_address()
            msg['To'] = ', '.join(receivers)

            alt = MIMEMultipart('alternative')
            alt.attach(MIMEText(content, 'plain', 'utf-8'))
            alt.attach(MIMEText(html_content, 'html', 'utf-8'))
            msg.attach(alt)

            img_part = MIMEImage(image_bytes, _subtype='png')
            img_part.add_header('Content-Disposition', 'inline', filename=image_filename)
            img_part.add_header('Content-ID', f'<{image_content_id}>')
            msg.attach(img_part)

            server = self._connect_smtp()
            server.send_message(msg)
            logger.info(f"Email with inline image sent to: {receivers}")
            return True

        except smtplib.SMTPAuthenticationError:
            logger.error("Email auth failed: check email and app password")
            return False
        except smtplib.SMTPConnectError as e:
            logger.error(f"SMTP connection failed: {e}")
            return False
        except Exception as e:
            logger.error(f"Email send failed: {e}")
            return False
        finally:
            self._close_server(server)
