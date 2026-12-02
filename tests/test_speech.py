"""Spracheingabe: Prüfung der Aufnahme und Weitergabe an die Spracherkennung."""
import asyncio
import base64
import json

import httpx
import pytest

from app.agent.speech import MAX_BYTES, InvalidRecording, Recording, TranscriptionFailed, Transcriber

WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 20
M4A = b"\x00\x00\x00\x1cftypM4A " + b"\x00" * 20


def url(data: bytes, mime="audio/webm;codecs=opus") -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


@pytest.mark.parametrize("data, mime, fmt", [
    (WEBM, "audio/webm;codecs=opus", "webm"),      # Chrome auf Android
    (M4A, "audio/mp4", "m4a"),                     # Safari auf dem iPhone
    (M4A, "audio/webm", "m4a"),                    # Browser-Angabe falsch – egal
    (b"OggS" + b"\x00" * 20, "audio/ogg", "ogg"),
])
def test_format_wird_am_inhalt_erkannt(data, mime, fmt):
    recording = Recording.from_data_url(url(data, mime))
    assert recording.format == fmt and recording.data == data


@pytest.mark.parametrize("bad", [
    "kein data-url", "data:audio/webm;base64,***", url(b"%PDF-1.7"), url(b"\xff\xd8\xff", "image/jpeg"),
])
def test_ungueltige_aufnahmen(bad):
    with pytest.raises(InvalidRecording):
        Recording.from_data_url(bad)


def test_zu_lang():
    with pytest.raises(InvalidRecording, match="zu lang"):
        Recording.from_data_url(url(WEBM + b"\x00" * MAX_BYTES))


def transcriber(handler, models=("erst/modell", "zweit/modell")):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://example.test/api/v1")
    return Transcriber(http, models)


def test_aufnahme_geht_an_die_spracherkennung():
    seen = []

    def handler(request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"text": "  Ich wünsche mir ein Fahrrad.  In Blau. "})

    assert asyncio.run(transcriber(handler).transcribe(Recording("m4a", M4A))) == "Ich wünsche mir ein Fahrrad. In Blau."
    path, body = seen[0]
    assert path == "/api/v1/audio/transcriptions"
    assert body["model"] == "erst/modell"
    assert body["input_audio"] == {"data": base64.b64encode(M4A).decode(), "format": "m4a"}
    assert body["provider"] == {"data_collection": "deny"}
    assert "language" not in body              # Deutsch und Englisch: das Modell erkennt die Sprache selbst


def test_naechstes_modell_wenn_eines_ausfaellt():
    models = []

    def handler(request):
        models.append(json.loads(request.content)["model"])
        if len(models) == 1:
            return httpx.Response(503, json={"error": {"message": "überlastet"}})
        return httpx.Response(200, json={"text": "Hello"})

    assert asyncio.run(transcriber(handler).transcribe(Recording("webm", WEBM))) == "Hello"
    assert models == ["erst/modell", "zweit/modell"]


def test_alle_modelle_fallen_aus():
    with pytest.raises(TranscriptionFailed):
        asyncio.run(transcriber(lambda request: httpx.Response(500)).transcribe(Recording("webm", WEBM)))
