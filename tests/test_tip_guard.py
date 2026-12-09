"""Erfundene „🤫 Tipp von …“-Hinweise werden aus der Antwort entfernt, echte bleiben."""
from app.agent.tips import TipGuard, tip_authors


def stream(guard, *pieces):
    return "".join(guard.feed(p) for p in pieces) + guard.flush()


def test_ohne_geheimtipp_im_tool_ergebnis_fliegt_der_hinweis_raus():
    guard = TipGuard()
    guard.allow({"person": "Timmo", "eigene_liste": True, "wuensche": [{"id": 1, "titel": "Album"}]})
    assert stream(guard, "| **Album** 🤫 Tipp von Katharina | Album der Band |") == "| **Album** | Album der Band |"


def test_echter_geheimtipp_bleibt_erfundener_nicht():
    guard = TipGuard()
    guard.allow({"wuensche": [{"titel": "Schal", "geheimtipp_von": "Uli"}, {"titel": "Buch"}]})
    text = stream(guard, "Schal 🤫 Ti", "pp von U", "li | rot |\nBuch 🤫 Tipp von Felicitas | – |")
    assert text == "Schal 🤫 Tipp von Uli | rot |\nBuch | – |"


def test_hinweis_am_ende_und_mit_zeilenumbruch():
    guard = TipGuard()
    assert stream(guard, "Ein Schal 🤫 Tipp von Uli") == "Ein Schal "
    assert stream(guard, "Ein Schal 🤫 Tipp von Uli<br>rot") == "Ein Schal <br>rot"


def test_anderes_emoji_bleibt():
    assert stream(TipGuard(), "Pssst 🤫, nicht verraten!") == "Pssst 🤫, nicht verraten!"


def test_kein_endloses_zurueckhalten():
    guard = TipGuard()
    long = "🤫 " + "x" * 100
    assert guard.feed(long) == long


def test_namen_aus_verschachtelten_ergebnissen():
    assert tip_authors({"a": [{"geheimtipp_von": "Uli"}, {"b": {"geheimtipp_von": "Lena"}}], "c": 3}) == {"Uli", "Lena"}
