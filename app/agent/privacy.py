"""Datenschutz: Namen und E-Mail-Adressen gehen nie im Klartext an das Sprachmodell.

Vor dem Senden werden alle bekannten Familiennamen durch Platzhalter ersetzt („Andrea“ → „PERSON_7“, auch im
Genitiv „Andreas“ → „PERSON_7s“), E-Mail-Adressen durch „MAIL_1“ usw. Was das Modell zurückgibt – Text und
Tool-Argumente –, wird wieder in Klartext übersetzt. Die Platzhalter je Person sind stabil (Personen-Nummer),
damit das Modell über mehrere Nachrichten hinweg dieselbe Person wiedererkennt.

Grenze: Namen, die die App noch nicht kennt (z.B. jemand, der gerade erst angelegt werden soll), bleiben stehen.
"""
import re
from typing import Iterable

from ..domain.models import Person

_EMAIL = re.compile(r"[^@\s<>()\[\]\"',;:]+@[^@\s<>()\[\]\"',;:]+\.[A-Za-z]{2,}")
_URL = re.compile(r"https?://\S+")
_TOKEN_PREFIXES = ("PERSON", "MAIL")
# Im Code-Stil (PERSON_3) übernehmen Modelle Platzhalter verlässlich. Zur Sicherheit wird auch „PERSON 3“,
# „PERSON-3“ oder „Person_3“ erkannt – nicht aber „Person 3“, das kann normaler Text sein („pro Person 2 Teller“).
_SEPARATORS = " \u00a0\u202f_-"
_TOKEN = re.compile(rf"(?<![A-Za-z0-9])(?:(PERSON|MAIL)[{_SEPARATORS}]?|(?i:(person|mail))_)(\d+)")
_TOKEN_TAIL = re.compile(rf"([A-Za-z]+)([{_SEPARATORS}]?)(\d*)$")


class Pseudonymizer:
    def __init__(self, persons: Iterable[Person]):
        self._to_token: dict[str, str] = {}      # Kleinschreibung des Namens → Platzhalter
        self._to_text: dict[str, str] = {}       # Platzhalter → Klartext
        for p in persons:
            token = f"PERSON_{p.id}"
            self._to_token[p.name.lower()] = token
            self._to_text[token] = p.name
        names = sorted(self._to_token, key=len, reverse=True)          # „Oma Gisela“ vor „Oma“
        # Name als ganzes Wort, gern mit Genitiv-s („Andreas Liste“) – das s bleibt stehen
        self._names = re.compile(r"(?<!\w)(" + "|".join(map(re.escape, names)) + r")(?=s?(?!\w))",
                                 re.IGNORECASE) if names else None
        self._emails: dict[str, str] = {}        # Adresse (klein) → Platzhalter

    @property
    def instructions(self) -> str:
        return ("Datenschutz: Namen und E-Mail-Adressen sind durch Platzhalter wie PERSON_3 oder MAIL_1 "
                "ersetzt. Übernimm sie unverändert (mit Unterstrich, ohne Leerzeichen) – auch in Antworten, "
                "Überschriften und Tool-Aufrufen, im Genitiv z.B. „PERSON_3s“. Nummeriere Personen nie selbst durch. "
                "Die App zeigt den Nutzern automatisch die echten Namen.")

    def mask(self, text: str) -> str:
        """Klartext → Platzhalter (Links bleiben unverändert, nur Adressen darin werden ersetzt)."""
        parts, last = [], 0
        for url in _URL.finditer(text):
            parts += [self._mask_plain(text[last:url.start()]), url.group()]
            last = url.end()
        return "".join(parts + [self._mask_plain(text[last:])])

    def _mask_plain(self, text: str) -> str:
        text = _EMAIL.sub(self._email_token, text)
        return self._names.sub(lambda m: self._to_token[m.group(1).lower()], text) if self._names else text

    def _email_token(self, m: re.Match) -> str:
        address = m.group()
        if address.lower() not in self._emails:
            token = f"MAIL_{len(self._emails) + 1}"
            self._emails[address.lower()] = token
            self._to_text[token] = address
        return self._emails[address.lower()]

    def unmask(self, text: str) -> str:
        """Platzhalter → Klartext. Unbekannte Platzhalter bleiben stehen."""
        def replace(m: re.Match) -> str:
            prefix = (m.group(1) or m.group(2)).upper()
            return self._to_text.get(f"{prefix}_{m.group(3)}", m.group())
        return _TOKEN.sub(replace, text)

    def stream(self) -> "StreamUnmasker":
        return StreamUnmasker(self)


class StreamUnmasker:
    """Übersetzt gestreamten Text zurück. Ein Platzhalter kann auf zwei Stücke verteilt ankommen („Pers“+„on3“) –
    das mögliche Anfangsstück wird zurückgehalten, bis klar ist, was es ist."""

    def __init__(self, privacy: Pseudonymizer):
        self._privacy = privacy
        self._pending = ""

    def feed(self, delta: str) -> str:
        text = self._pending + delta
        cut = _unfinished_token_start(text)
        self._pending = text[cut:]
        return self._privacy.unmask(text[:cut])

    def flush(self) -> str:
        text, self._pending = self._pending, ""
        return self._privacy.unmask(text)


def _unfinished_token_start(text: str) -> int:
    """Position, ab der das Ende von `text` noch ein (wachsender) Platzhalter sein könnte."""
    tail = _TOKEN_TAIL.search(text)
    if not tail:
        return len(text)
    letters, separator, digits = tail.groups()
    upper = letters.upper()
    for prefix in _TOKEN_PREFIXES:
        # „PERSON“, „PERSON_“ oder „PERSON_12“ – vielleicht folgen noch Ziffern
        if upper.endswith(prefix):
            return tail.start() + len(letters) - len(prefix)
        # „PERS“ – Anfang des Präfixes
        if not separator and not digits and prefix.startswith(upper):
            return tail.start()
    return len(text)
