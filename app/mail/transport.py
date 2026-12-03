"""Wie eine fertige Mail das Haus verlässt."""
import asyncio
import base64
import smtplib
import time
from email.message import EmailMessage
from typing import Protocol
from urllib.parse import quote

import httpx

from ..config import SmtpSettings


class MailTransport(Protocol):
    async def deliver(self, message: EmailMessage) -> None: ...


class SmtpTransport:
    """SMTP mit STARTTLS (Standard: Microsoft 365)."""

    def __init__(self, settings: SmtpSettings):
        self._settings = settings

    async def deliver(self, message: EmailMessage) -> None:
        if not self._settings.configured:
            raise RuntimeError("SMTP ist nicht konfiguriert (SMTP_USER/SMTP_PASSWORD in .env)")
        # smtplib blockiert – im Thread ausführen, damit der Server weiter antwortet
        await asyncio.to_thread(self._send, message)

    def _send(self, message: EmailMessage) -> None:
        s = self._settings
        with smtplib.SMTP(s.host, s.port, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(s.user, s.password)
            smtp.send_message(message)


class GraphTransport:
    """Microsoft Graph sendMail mit App-Berechtigung (OAuth2 Client Credentials, Mail.Send).

    Verschickt die fertige MIME-Mail unverändert aus dem Postfach SMTP_USER."""

    GRAPH = "https://graph.microsoft.com/v1.0"

    def __init__(self, settings: SmtpSettings, http: httpx.AsyncClient | None = None):
        self._settings = settings
        self._http = http
        self._token = ""
        self._token_expires = 0.0

    async def deliver(self, message: EmailMessage) -> None:
        if not self._settings.configured:
            raise RuntimeError("Graph-Mailversand ist nicht konfiguriert (SMTP_USER/GRAPH_* in .env)")
        if self._http:
            await self._send(self._http, message)
        else:
            async with httpx.AsyncClient(timeout=30) as http:
                await self._send(http, message)

    async def _send(self, http: httpx.AsyncClient, message: EmailMessage) -> None:
        token = await self._access_token(http)
        url = f"{self.GRAPH}/users/{quote(self._settings.user)}/sendMail"
        # Graph erwartet MIME mit CRLF – mit bloßem LF zerfallen quoted-printable-Zeilen („=“-Reste, kaputte Links)
        mime = message.as_bytes(policy=message.policy.clone(linesep="\r\n"))
        r = await http.post(url, content=base64.b64encode(mime),
                            headers={"Authorization": f"Bearer {token}", "Content-Type": "text/plain"})
        if r.status_code != 202:
            raise RuntimeError(f"Graph sendMail fehlgeschlagen ({r.status_code}): {r.text[:300]}")

    async def _access_token(self, http: httpx.AsyncClient) -> str:
        if self._token and time.monotonic() < self._token_expires:
            return self._token
        s = self._settings
        r = await http.post(f"https://login.microsoftonline.com/{quote(s.graph_tenant_id)}/oauth2/v2.0/token", data={
            "grant_type": "client_credentials", "client_id": s.graph_client_id,
            "client_secret": s.graph_client_secret, "scope": "https://graph.microsoft.com/.default"})
        if r.status_code != 200:
            raise RuntimeError(f"Graph-Anmeldung fehlgeschlagen ({r.status_code}): {r.text[:300]}")
        data = r.json()
        self._token = data["access_token"]
        self._token_expires = time.monotonic() + int(data.get("expires_in", 3600)) - 300
        return self._token


class ConsoleTransport:
    """Nur für lokale Tests (MAIL_DEBUG=1): Mail ins Log statt verschicken."""

    async def deliver(self, message: EmailMessage) -> None:
        text = message.get_body(("plain",)).get_content()
        print(f"[MAIL_DEBUG] An {message['To']}: {message['Subject']}\n{text}", flush=True)
