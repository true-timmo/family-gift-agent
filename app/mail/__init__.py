"""Mailversand: Vorlagen (Jinja2), Zustellung (SMTP, Microsoft Graph oder Log) und Hintergrund-Benachrichtigungen."""
from .mailer import Mailer
from .notifier import BackgroundMailNotifier
from .transport import ConsoleTransport, GraphTransport, MailTransport, SmtpTransport

__all__ = ["BackgroundMailNotifier", "ConsoleTransport", "GraphTransport", "Mailer", "MailTransport", "SmtpTransport"]
