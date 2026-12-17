"""Erkennt, ob eine Antwort behauptet oder ankündigt, etwas geändert zu haben („eingetragen“, „gelöscht“ …).

Kleine Modelle bestätigen gern Änderungen, ohne das Tool dafür aufzurufen – dann ist nichts gespeichert.
Die Erkennung darf großzügig sein: Ein Treffer löst nur eine Nachfrage beim Modell aus (siehe ChatAgent).
"""
import re

_VERB = re.compile(
    r"\b(eingetragen|hinzugefügt|gespeichert|notiert|aufgenommen|entfernt|gelöscht|gestrichen|geändert|aktualisiert"
    r"|korrigiert|ergänzt|hinterlegt|reserviert|freigegeben|umbenannt|übernommen"
    r"|trage\b[^.!?\n]{0,80}\bein|füge\b[^.!?\n]{0,80}\bhinzu|lösche|ändere|ergänze|reserviere|speichere|streiche)\b",
    re.IGNORECASE)
_NEGATION = re.compile(r"\b(kein|keine|keinen|keiner|nicht|nichts|noch nie)\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def claims_change(text: str) -> bool:
    """True, wenn ein Satz eine Änderung bestätigt oder ankündigt. Tabellenzeilen, Fragen und verneinte
    Sätze („Julian hat keine Wünsche eingetragen“) zählen nicht."""
    for line in text.splitlines():
        if line.lstrip().startswith("|"):            # Tabellen zeigen nur den Stand (z.B. Status „reserviert“)
            continue
        for sentence in _SENTENCE_END.split(line):
            if sentence.rstrip().endswith("?"):
                continue
            if (verb := _VERB.search(sentence)) and not _NEGATION.search(sentence[:verb.start()]):
                return True
    return False
