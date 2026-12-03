"""Rückfragen zu Wünschen: einmalig zugestellt in der App oder über die eigene KI (MCP), Antwort ergänzt den Wunsch."""
import pytest

from app.agent import presenter

from app.web import create_app
from fastapi.testclient import TestClient
from tests.conftest import Family
from tests.test_mcp import McpClient, issue_key


@pytest.fixture
def fam(tmp_path):
    return Family(tmp_path / "fragen.db", cookie_secure=False)


def ask(fam, who, wish_id, question="Welche Farbe?"):
    return fam.call(who, "rueckfrage_stellen", wunsch_id=wish_id, frage=question)


def answer(fam, who, wish_id, to, text, **fields):
    return fam.call(who, "rueckfrage_beantworten", wunsch_id=wish_id, an=to, antwort=text, **fields)


def inbox(fam, who):
    return [m.text for m in fam.c.questions.take(fam.actor(who))]


def test_frage_und_antwort_je_einmal(fam):
    w = fam.add_wish("Mama", "Mama", "Tennistasche", beschreibung="für 2 Schläger")
    r = ask(fam, "Papa", w, "  Welche   Farbe hättest du gern? ")
    assert r["gesendet_an"] == ["Mama"]

    [question] = fam.c.questions.take(fam.actor("Mama"))
    assert (question.sender_name, question.wish_id, question.text) == ("Papa", w, "Welche Farbe hättest du gern?")
    assert inbox(fam, "Mama") == []                                           # nur einmal, dann gelöscht

    assert answer(fam, "Mama", w, "Papa", "Dunkelblau")["beantwortet"]
    assert fam.call("Lena", "wuensche_anzeigen", person="Mama")["wuensche"][0]["beschreibung"] == \
        "für 2 Schläger; Dunkelblau"                                          # Wunsch für alle ergänzt
    assert inbox(fam, "Papa") == ["Dunkelblau"] and inbox(fam, "Papa") == []
    assert fam.db.scalar("SELECT COUNT(*) FROM messages") == 0                # kein Verlauf


def test_antwort_mit_eigenen_feldern(fam):
    w = fam.add_wish("Mama", "Mama", "Tennistasche", beschreibung="für 2 Schläger")
    answer(fam, "Mama", w, "Lena", "Blau, Rucksack-Form", beschreibung="für 2 Schläger, Rucksack, blau")
    assert fam.call("Lena", "wuensche_anzeigen", person="Mama")["wuensche"][0]["beschreibung"] == \
        "für 2 Schläger, Rucksack, blau"


def test_regeln(fam):
    own = fam.add_wish("Papa", "Papa", "Pfanne")
    assert "eigener Wunsch" in ask(fam, "Papa", own)["fehler"]
    tip = fam.call("Lena", "geheimtipp_eintragen", person="Mama", titel="Konzertkarten")["id"]
    assert "Frag lieber Lena" in ask(fam, "Papa", tip)["fehler"]             # würde den Tipp verraten
    assert "gibt es nicht" in ask(fam, "Mama", tip)["fehler"]
    assert "leer" in ask(fam, "Mama", own, "  ")["fehler"]
    assert "zu lang" in ask(fam, "Mama", own, "x" * 501)["fehler"]
    assert "beantwortet, wer sich das wünscht" in answer(fam, "Lena", own, "Mama", "Gusseisen")["fehler"]
    assert "keine Antwort" in answer(fam, "Papa", own, "Oma", "Gusseisen")["fehler"]   # Oma ohne Login
    fam.call("Papa", "wunsch_entfernen", wunsch_id=own)
    assert "entfernt" in ask(fam, "Mama", own)["fehler"]


def test_ohne_login_an_die_eltern(fam):
    fam.c.family.add_without_login("Paul")
    for parent, term in (("Mama", "Mutter"), ("Papa", "Vater")):
        fam.c.relations.add(fam.actor(parent), parent, term, "Paul")
    w = fam.add_wish("Mama", "Paul", "Fußball")
    tip = fam.call("Lena", "geheimtipp_eintragen", person="Paul", titel="Trikot")["id"]
    assert "fehler" in answer(fam, "Mama", tip, "Lena", "Größe 128")            # Tipps bleiben, wie sie sind
    assert ask(fam, "Lena", w)["gesendet_an"] == ["Mama", "Papa"]
    assert ask(fam, "Papa", w)["gesendet_an"] == ["Mama"]                    # nicht an sich selbst
    assert "keinen eigenen Zugang" in ask(fam, "Lena", fam.add_wish("Lena", "Oma", "Schal"))["fehler"]

    assert inbox(fam, "Papa") == ["Welche Farbe?"]
    answer(fam, "Papa", w, "Lena", "Größe 4")
    [reply] = fam.c.questions.take(fam.actor("Lena"))
    assert (reply.sender_name, reply.wish_person_name, reply.text) == ("Papa", "Paul", "Größe 4")
    assert "zu „Fußball“ (Wunsch von Paul) beantwortet" in presenter.message(reply, "Lena")["text"]


def test_frage_zu_entferntem_wunsch_verfaellt(fam):
    w = fam.add_wish("Mama", "Mama", "Tennistasche")
    ask(fam, "Papa", w)
    fam.call("Mama", "wunsch_entfernen", wunsch_id=w)
    assert inbox(fam, "Mama") == []


def test_person_entfernen_loescht_nachrichten(fam):
    w = fam.add_wish("Lena", "Lena", "Rad")
    ask(fam, "Papa", w)
    ask(fam, "Lena", fam.add_wish("Mama", "Mama", "Buch"))
    fam.c.removals.remove(fam.person("Mama"), "Lena")
    assert fam.db.scalar("SELECT COUNT(*) FROM messages") == 0


def test_zustellung_per_mcp_bei_beliebigem_tool(fam):
    w = fam.add_wish("Mama", "Mama", "Tennistasche")
    with TestClient(create_app(fam.c)) as http:
        mama = McpClient(http, issue_key(fam, "Mama"))
        papa = McpClient(http, issue_key(fam, "Papa"))
        assert papa.call("rueckfrage_stellen", wunsch_id=w, frage="Welche Größe?")["gesendet_an"] == ["Mama"]

        [note] = mama.call("ueber_mich")["nachrichten"]
        assert note["text"] == "Papa möchte zu „Tennistasche“ wissen: Welche Größe?"
        assert note["art"] == "rückfrage" and "an=Papa" in note["antworten_mit"]
        assert "nachrichten" not in mama.call("ueber_mich")                     # einmalig

        mama.call("rueckfrage_beantworten", wunsch_id=w, an="Papa", antwort="Groß")
        r = papa.rpc("tools/call", {"name": "reservieren", "arguments": {"wunsch_id": 999}}).json()["result"]
        assert r["isError"]                                                    # auch an Fehlern
        assert r["structuredContent"]["nachrichten"][0]["text"] == \
            "Mama hat deine Rückfrage zu „Tennistasche“ beantwortet: „Groß“. Der Wunsch ist ergänzt."


def test_zustellung_beim_oeffnen_der_app(fam):
    w = fam.add_wish("Mama", "Mama", "Tennistasche")
    ask(fam, "Papa", w, "Welche Größe?")
    with TestClient(create_app(fam.c)) as http:
        http.cookies.set("geschenke_session", fam.c.sessions.start(fam.person("Mama")))
        [note] = http.get("/api/me").json()["verlauf"]
        assert note["role"] == "assistant" and "📬 Papa möchte zu „Tennistasche“ wissen: Welche Größe?" in note["content"]
        assert len(http.get("/api/me").json()["verlauf"]) == 1               # steht im Verlauf, kommt nicht doppelt
        mama = McpClient(http, issue_key(fam, "Mama"))
        assert "nachrichten" not in mama.call("ueber_mich")                   # schon in der App zugestellt


def test_zustellung_bei_offener_app_vor_der_nachricht(fam):
    from tests.test_agent import FakeLlm, agent_for, chunk, run
    w = fam.add_wish("Mama", "Mama", "Tennistasche")
    answer(fam, "Mama", w, "Papa", "Schwarz")
    llm = FakeLlm([chunk("Gern!")])
    events = run(agent_for(fam, llm), fam.actor("Papa"), "Danke")

    assert events[0]["type"] == "notice" and "Mama hat deine Rückfrage" in events[0]["text"]
    history = fam.c.chat_history.recent(fam.ids["Papa"])
    assert [m["role"] for m in history] == ["assistant", "user", "assistant"]
    sent = llm.requests[0]["messages"]
    assert sent[-2]["role"] == "assistant" and "📬" in sent[-2]["content"]     # das Modell kennt die Nachricht
    assert "Mama" not in sent[-2]["content"]                                  # … pseudonymisiert
