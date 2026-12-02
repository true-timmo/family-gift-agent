"""Fotos im Chat (z.B. eine Katalogseite): werden nur ans Sprachmodell weitergereicht, nie gespeichert."""
import base64
import binascii
import re
from dataclasses import dataclass

MAX_BYTES = 4 * 1024 * 1024        # die App verkleinert Fotos vorher auf ~1600 px – das reicht dicke
MAX_DATA_URL = MAX_BYTES * 4 // 3 + 100

_DATA_URL = re.compile(r"data:(image/[a-z+.-]+);base64,(.+)", re.S)
_SIGNATURES = {                    # erkannt am Inhalt, nicht an der Angabe des Browsers
    "image/jpeg": lambda b: b.startswith(b"\xff\xd8\xff"),
    "image/png": lambda b: b.startswith(b"\x89PNG\r\n\x1a\n"),
    "image/webp": lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP",
    "image/gif": lambda b: b[:6] in (b"GIF87a", b"GIF89a"),
}


class InvalidImage(ValueError):
    pass


@dataclass(frozen=True)
class ChatImage:
    mime: str
    data: bytes

    @classmethod
    def from_data_url(cls, url: str) -> "ChatImage":
        if len(url) > MAX_DATA_URL:
            raise InvalidImage("Das Foto ist zu groß.")
        match = _DATA_URL.fullmatch(url.strip())
        if not match:
            raise InvalidImage("Das Foto konnte nicht gelesen werden.")
        try:
            data = base64.b64decode(match.group(2), validate=True)
        except (binascii.Error, ValueError):
            raise InvalidImage("Das Foto konnte nicht gelesen werden.") from None
        if len(data) > MAX_BYTES:
            raise InvalidImage("Das Foto ist zu groß.")
        mime = next((m for m, matches in _SIGNATURES.items() if matches(data)), None)
        if not mime:
            raise InvalidImage("Bitte ein Foto als JPEG, PNG, WebP oder GIF schicken.")
        return cls(mime, data)

    @property
    def data_url(self) -> str:
        return f"data:{self.mime};base64,{base64.b64encode(self.data).decode()}"

    def content_part(self) -> dict:
        return {"type": "image_url", "image_url": {"url": self.data_url}}
