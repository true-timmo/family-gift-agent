"""Spracheingabe im Chat: eine kurze Aufnahme wird zu Text (Deutsch, Englisch – die Sprache erkennt das Modell selbst).

Die Aufnahme geht nur an den Spracherkennungs-Dienst und wird nicht gespeichert. Der erkannte Text landet im
Eingabefeld; erst beim Abschicken geht er – mit Decknamen statt echter Namen – an das Chat-Modell.
"""
import base64
import binascii
import logging
import re
from dataclasses import dataclass

import httpx

from ..config import LlmSettings

log = logging.getLogger("uvicorn.error")

MAX_BYTES = 5 * 1024 * 1024        # die App nimmt höchstens 2 Minuten auf – das sind ~1 MB
MAX_DATA_URL = MAX_BYTES * 4 // 3 + 100

_DATA_URL = re.compile(r"data:(audio/[a-z0-9+.-]+)(;[a-z0-9=.+-]+)*;base64,(.+)", re.S | re.I)
_FORMATS = {                       # erkannt am Inhalt, nicht an der Angabe des Browsers
    "webm": lambda b: b.startswith(b"\x1a\x45\xdf\xa3"),           # Chrome, Firefox (Android)
    "m4a": lambda b: b[4:8] == b"ftyp",                             # Safari (iPhone)
    "ogg": lambda b: b.startswith(b"OggS"),
    "wav": lambda b: b[:4] == b"RIFF" and b[8:12] == b"WAVE",
    "mp3": lambda b: b.startswith(b"ID3") or b[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"),
}


class InvalidRecording(ValueError):
    pass


class TranscriptionFailed(RuntimeError):
    pass


@dataclass(frozen=True)
class Recording:
    format: str
    data: bytes

    @classmethod
    def from_data_url(cls, url: str) -> "Recording":
        if len(url) > MAX_DATA_URL:
            raise InvalidRecording("Die Aufnahme ist zu lang.")
        match = _DATA_URL.fullmatch(url.strip())
        if not match:
            raise InvalidRecording("Die Aufnahme konnte nicht gelesen werden.")
        try:
            data = base64.b64decode(match.group(3), validate=True)
        except (binascii.Error, ValueError):
            raise InvalidRecording("Die Aufnahme konnte nicht gelesen werden.") from None
        if len(data) > MAX_BYTES:
            raise InvalidRecording("Die Aufnahme ist zu lang.")
        fmt = next((f for f, matches in _FORMATS.items() if matches(data)), None)
        if not fmt:
            raise InvalidRecording("Dieses Aufnahmeformat kenne ich leider nicht.")
        return cls(fmt, data)


class Transcriber:
    """Fragt die Spracherkennungs-Modelle der Reihe nach, bis eines antwortet."""

    PATH = "/audio/transcriptions"

    def __init__(self, http: httpx.AsyncClient, models: tuple[str, ...]):
        self._http = http
        self._models = models

    @staticmethod
    def client_for(settings: LlmSettings) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=settings.base_url, timeout=30,
                                 headers={"Authorization": f"Bearer {settings.api_key}"})

    async def transcribe(self, recording: Recording) -> str:
        audio = base64.b64encode(recording.data).decode()
        for model in self._models:
            try:
                response = await self._http.post(self.PATH, json={
                    "model": model,
                    "input_audio": {"data": audio, "format": recording.format},
                    "provider": {"data_collection": "deny"},
                })
                response.raise_for_status()
                return " ".join(str(response.json().get("text") or "").split())   # ohne doppelte Leerzeichen
            except (httpx.HTTPError, ValueError) as e:
                log.warning("Spracherkennung mit %s fehlgeschlagen: %s", model, e)
        raise TranscriptionFailed("Die Spracherkennung ist gerade nicht erreichbar. Bitte nochmal versuchen.")
