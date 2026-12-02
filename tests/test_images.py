"""Fotos im Chat: Prüfung von Format und Größe."""
import base64

import pytest

from app.agent.images import MAX_BYTES, ChatImage, InvalidImage

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20


def url(data: bytes, mime="image/jpeg") -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def test_format_wird_am_inhalt_erkannt():
    image = ChatImage.from_data_url(url(PNG, mime="image/jpeg"))     # Browser-Angabe falsch – egal
    assert image.mime == "image/png" and image.data == PNG
    assert image.data_url.startswith("data:image/png;base64,")


@pytest.mark.parametrize("bad", [
    "kein data-url", "data:image/jpeg;base64,***", url(b"<svg></svg>", "image/svg+xml"), url(b"%PDF-1.7"),
    "data:text/plain;base64,aGFsbG8=",
])
def test_ungueltige_fotos(bad):
    with pytest.raises(InvalidImage):
        ChatImage.from_data_url(bad)


def test_zu_gross():
    with pytest.raises(InvalidImage, match="zu groß"):
        ChatImage.from_data_url(url(b"\xff\xd8\xff" + b"\x00" * MAX_BYTES))
