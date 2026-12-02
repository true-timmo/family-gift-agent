"""Eingaben der API. Längenbegrenzungen hier; inhaltliche Prüfung in domain.values und den Services."""
from pydantic import BaseModel, Field, model_validator

from ..agent.images import MAX_DATA_URL
from ..agent.speech import MAX_DATA_URL as MAX_AUDIO_URL


class NameIn(BaseModel):
    name: str = Field(max_length=60)


class LoginStartIn(NameIn):
    resend: bool = False      # True = neuen Code schicken, auch wenn der letzte noch gilt
    code: bool = False        # True = Code per Mail, auch wenn Face ID eingerichtet ist


class OptionalNameIn(BaseModel):
    name: str | None = Field(default=None, max_length=60)


class PasskeyIn(BaseModel):
    credential: dict          # Antwort des Geräts (WebAuthn, als JSON)
    device: str = Field(default="", max_length=40)


class RegisterIn(NameIn):
    email: str = Field(max_length=200)
    family_code: str = Field(max_length=100)


class VerifyIn(NameIn):
    code: str = Field(max_length=10)


class TokenIn(BaseModel):
    token: str = Field(max_length=100)


class InvitationIn(NameIn):
    email: str = Field(max_length=200)


class TranscribeIn(BaseModel):
    audio: str = Field(max_length=MAX_AUDIO_URL)   # data:-URL der Aufnahme


class ChatIn(BaseModel):
    message: str = Field(default="", max_length=2000)
    image: str | None = Field(default=None, max_length=MAX_DATA_URL)   # data:-URL, nur für das Sprachmodell

    @model_validator(mode="after")
    def _not_empty(self) -> "ChatIn":
        if not self.message.strip() and not self.image:
            raise ValueError("Bitte eine Nachricht schreiben oder ein Foto anhängen.")
        return self
