"""Mail-Vorlagen: Text- und HTML-Fassung, Escaping."""
import asyncio
from email.message import EmailMessage

from app.domain.models import IssuedInvite
from app.domain.notifications import NewRegistration, WishListMail, WishListRow, WishRemoved
from app.mail import Mailer
from tests.conftest import RecordingTransport


def mailer(admin_email=""):
    transport = RecordingTransport()
    return Mailer(transport, "absender@example.de", "https://geschenke.example.de", admin_email), transport


def html_of(message):
    return message.get_body(("html",)).get_content()


def test_benachrichtigungsmail():
    m, t = mailer()
    asyncio.run(m.send_notification(WishRemoved("mama@example.de", "Mama", wished_by="Oma", removed_by="Lena",
                                                title="Wärmflasche")))
    assert t.messages[0]["To"] == "mama@example.de"
    assert "Lena hat „Wärmflasche“ von der Wunschliste für Oma genommen" in t.last_text()
    assert t.last_text().endswith("https://geschenke.example.de\n")


def test_benachrichtigung_eigene_liste():
    m, t = mailer()
    asyncio.run(m.send_notification(WishRemoved("m@example.de", "Mama", "Lena", "Lena", "Rad")))
    assert "von der eigenen Wunschliste" in t.last_text()


def test_einladungsmail():
    m, t = mailer()
    asyncio.run(m.send_invite(IssuedInvite("abc", "Gisela", "g@example.de", "Timmo"), 7))
    msg = t.messages[0]
    assert msg["Subject"] == "Timmo lädt dich zur Geschenke-Liste ein"
    assert "Dein Name zum Anmelden: Gisela" in t.last_text()
    assert "https://geschenke.example.de/#einladung=abc" in html_of(msg)


def test_html_wird_escaped():
    m, t = mailer()
    asyncio.run(m.send_login_code("x@example.de", "<b>Eve</b>", "123456", 10, "tok"))
    assert "&lt;b&gt;Eve&lt;/b&gt;" in html_of(t.messages[0])
    assert "Hallo <b>Eve</b>," in t.last_text()                 # Text-Fassung unverändert


def test_neuregistrierung_nur_mit_admin_adresse():
    m, t = mailer()
    asyncio.run(m.send_notification(NewRegistration("Gisela", invited_by="Timmo")))
    assert t.messages == []
    m, t = mailer(admin_email="admin@example.de")
    asyncio.run(m.send_notification(NewRegistration("Gisela", invited_by="Timmo")))
    assert t.messages[0]["Subject"] == "Neu dabei: Gisela" and "eingeladen von Timmo" in t.last_text()


def test_wunschliste_als_tabelle():
    m, t = mailer()
    rows = (WishListRow("Pfanne", "28 cm", "Manufactum", "https://example.de/pfanne", "59 €", "besorgt Lena"),
            WishListRow("<b>Buch</b>", url="javascript:alert(1)", status="offen", tip_from="Papa"))
    asyncio.run(m.send_notification(WishListMail("mama@example.de", "Mama", "Oma", False, rows)))
    msg = t.messages[0]
    assert msg["To"] == "mama@example.de" and msg["Subject"] == "Die Wunschliste von Oma"
    html = html_of(msg)
    assert "<table" in html and "<th" in html and "Status</th>" in html
    assert '<a href="https://example.de/pfanne"' in html and "besorgt Lena" in html and "🤫 Tipp von Papa" in html
    assert "&lt;b&gt;Buch" in html and "javascript:" not in html
    assert "- Pfanne (59 €)" in t.last_text() and "Manufactum: https://example.de/pfanne" in t.last_text()


def test_eigene_wunschliste_ohne_status():
    m, t = mailer()
    asyncio.run(m.send_notification(WishListMail("m@example.de", "Mama", "Mama", True, (WishListRow("Rad"),))))
    assert t.messages[0]["Subject"] == "Deine Wunschliste"
    assert "Status" not in html_of(t.messages[0]) and "Status" not in t.last_text()


def test_graph_transport_holt_token_einmal_und_sendet_mime():
    import base64
    import email

    import httpx

    from app.config import SmtpSettings
    from app.mail import GraphTransport

    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if "oauth2" in request.url.path:
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        return httpx.Response(202)

    settings = SmtpSettings(user="post@example.de", sender="post@example.de", graph_tenant_id="t",
                            graph_client_id="c", graph_client_secret="s")
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    m = Mailer(GraphTransport(settings, http), settings.sender, "https://geschenke.example.de")
    asyncio.run(m.send_notification(WishRemoved("mama@example.de", "Mama", "Lena", "Lena", "Rad")))
    asyncio.run(m.send_notification(WishRemoved("papa@example.de", "Papa", "Lena", "Lena", "Rad")))

    assert [c.url.path for c in calls] == ["/t/oauth2/v2.0/token", "/v1.0/users/post@example.de/sendMail",
                                           "/v1.0/users/post@example.de/sendMail"]
    send = calls[1]
    assert send.headers["Authorization"] == "Bearer tok"
    mime = base64.b64decode(send.content)
    assert email.message_from_bytes(mime)["To"] == "mama@example.de"
    assert mime.count(b"\n") == mime.count(b"\r\n")   # durchgehend CRLF, sonst zerlegt Exchange quoted-printable


def test_graph_transport_meldet_fehler():
    import httpx
    import pytest

    from app.config import SmtpSettings
    from app.mail import GraphTransport

    settings = SmtpSettings(user="p@example.de", graph_tenant_id="t", graph_client_id="c", graph_client_secret="s")
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(401, text="invalid_client")))
    with pytest.raises(RuntimeError, match="invalid_client"):
        asyncio.run(GraphTransport(settings, http).deliver(EmailMessage()))
