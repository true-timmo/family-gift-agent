"""Schutz vor erfundenen Geheimtipp-Hinweisen.

Das Modell soll Geheimtipps mit „🤫 Tipp von <Name>“ kennzeichnen. Kleine Modelle übernehmen das Muster aber
gern aus dem Verlauf und hängen es an beliebige Wünsche – mit irgendeinem Namen aus der Familie. Deshalb lässt
TipGuard einen solchen Hinweis nur durch, wenn ein Tool-Ergebnis dieser Antwort genau diese Person als
„geheimtipp_von“ genannt hat. Alles andere wird schon beim Streamen entfernt.
"""
import re

MARK = "🤫"
_END = re.compile(r"[|\n<*,.;)–]")            # Ende des Hinweises: Tabellenspalte, Zeile, <br>, Fettdruck …
_NAME = re.compile(r"von\s+(.+?)\s*$", re.S)
_MAX_HOLD = 80                                 # länger kann ein Hinweis nicht sein – dann ist es keiner


def tip_authors(result) -> set[str]:
    """Alle Namen, die in einem Tool-Ergebnis (beliebig verschachtelt) als geheimtipp_von stehen."""
    if isinstance(result, dict):
        found = {result["geheimtipp_von"]} if isinstance(result.get("geheimtipp_von"), str) else set()
        return found.union(*(tip_authors(v) for v in result.values()))
    if isinstance(result, list):
        return set().union(*(tip_authors(v) for v in result))
    return set()


class TipGuard:
    def __init__(self):
        self._allowed: set[str] = set()
        self._pending = ""

    def allow(self, result) -> None:
        self._allowed |= {name.casefold() for name in tip_authors(result)}

    def feed(self, text: str) -> str:
        """Gibt zurück, was sicher angezeigt werden kann; ein angefangener Hinweis wird zurückgehalten."""
        self._pending += text
        shown = ""
        while (start := self._pending.find(MARK)) >= 0:
            shown += self._pending[:start]
            rest = self._pending[start:]
            end = _END.search(rest, len(MARK))
            if not end:
                if len(rest) <= _MAX_HOLD:
                    self._pending = rest              # Hinweis noch nicht zu Ende – auf das nächste Stück warten
                    return shown
                end_pos = len(rest)
            else:
                end_pos = end.start()
            shown += self._judge(rest[:end_pos])
            self._pending = rest[end_pos:]
        shown += self._pending
        self._pending = ""
        return shown

    def flush(self) -> str:
        rest, self._pending = self._pending, ""
        return self._judge(rest) if rest.startswith(MARK) else rest

    def _judge(self, hint: str) -> str:
        if "tipp" not in hint.casefold():
            return hint                                # anderes 🤫, z.B. „🤫 Psst!“
        name = _NAME.search(hint)
        if name and name.group(1).strip().casefold() in self._allowed:
            return hint
        return ""
