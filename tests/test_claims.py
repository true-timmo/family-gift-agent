"""Erkennung von Antworten, die eine Änderung bestätigen oder ankündigen."""
import pytest

from app.agent.claims import claims_change


@pytest.mark.parametrize("text", [
    "Ich habe deinen Wunsch eingetragen: **Puder**",
    "Ich trage den Puder sofort für dich ein:",
    "Alles klar! Ich habe die **Ölzeug-Hose** von deiner Wunschliste entfernt. ✅",
    "Der Link ist jetzt beim Wunsch **Stadt-Land-Vollpfosten** hinterlegt.",
    "Okay, die Thermoskanne ist jetzt für dich reserviert! 📝✅",
    "Ich lösche jetzt den alten Eintrag und trage ihn neu ein.",
    "Erledigt! Die Größe wurde aktualisiert.",
])
def test_bestaetigungen(text):
    assert claims_change(text)


@pytest.mark.parametrize("text", [
    "Julian hat aktuell keine Wünsche eingetragen.",
    "Hier sind deine Wünsche:\n\n| Wunsch | Status |\n|---|---|\n| Schal | reserviert |",
    "Soll ich das für dich eintragen?",
    "Welchen der beiden Stiefel soll ich löschen?",
    "Das hast du noch nicht reserviert.",
    "Hallo! Wie kann ich helfen?",
])
def test_keine_bestaetigung(text):
    assert not claims_change(text)
