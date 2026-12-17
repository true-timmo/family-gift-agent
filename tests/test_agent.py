"""Gesprächsschleife mit einem simulierten Sprachmodell (ohne Netzwerk)."""
import asyncio
import json
from types import SimpleNamespace as NS

from app.agent import ChatAgent, SystemPrompt
from app.agent.privacy import Pseudonymizer
from app.config import LlmSettings


def chunk(content=None, tool_calls=None, model="test/model"):
    return NS(model=model, choices=[NS(delta=NS(content=content, tool_calls=tool_calls), finish_reason=None)])


def tool_call(name, args, index=0, id="call-1"):
    return NS(index=index, id=id, function=NS(name=name, arguments=json.dumps(args)))


class FakeLlm:
    """Liefert je Aufruf die nächste vorbereitete Antwort und merkt sich die gesendeten Nachrichten."""

    def __init__(self, *rounds):
        self.rounds = list(rounds)
        self.requests = []
        self.chat = NS(completions=NS(create=self.create))

    async def create(self, **kwargs):
        self.requests.append(kwargs)
        chunks = self.rounds.pop(0)

        async def stream():
            for c in chunks:
                yield c
        return stream()


def run(agent, actor, text):
    async def collect():
        return [e async for e in agent.reply(actor, text)]
    return asyncio.run(collect())


def agent_for(fam, llm, fallback=()):
    settings = LlmSettings(model="test/model", fallback_models=fallback)
    return ChatAgent(llm, settings, fam.c.tools, fam.c.chat_history, SystemPrompt(fam.c.family, fam.c.relations, fam.c.admins),
                     privacy=lambda: Pseudonymizer(fam.c.family.persons()), questions=fam.c.questions)


def test_tool_aufruf_und_antwort(fam):
    llm = FakeLlm(
        [chunk(tool_calls=[tool_call("wunsch_hinzufuegen", {"person": "Papa", "titel": "Pfanne"})])],
        [chunk("Ist "), chunk("notiert!")],
    )
    events = run(agent_for(fam, llm), fam.actor("Papa"), "Ich wünsche mir eine Pfanne")

    assert {"type": "tool", "name": "wunsch_hinzufuegen"} in events
    assert "".join(e["text"] for e in events if e["type"] == "text") == "Ist notiert!"
    assert events[-1] == {"type": "done"}
    assert fam.titles("Mama", "Papa") == ["Pfanne"]
    # Das Tool-Ergebnis geht in der zweiten Runde ans Modell zurück
    assert llm.requests[1]["messages"][-1]["role"] == "tool"
    assert fam.c.chat_history.recent(fam.ids["Papa"]) == [
        {"role": "user", "content": "Ich wünsche mir eine Pfanne"},
        {"role": "assistant", "content": "Ist notiert!"}]


def test_system_prompt_und_ausweichmodelle(fam):
    llm = FakeLlm([chunk("Hallo")])
    run(agent_for(fam, llm, fallback=("b/model",)), fam.actor("Mama", admin=True), "Hi")
    request = llm.requests[0]
    assert request["extra_body"] == {"provider": {"data_collection": "deny"}, "models": ["test/model", "b/model"],
                                     "reasoning": {"max_tokens": ChatAgent.REASONING_TOKENS}}
    assert request["tool_choice"] == "auto"
    system = request["messages"][0]["content"]
    assert f"Du sprichst gerade mit: PERSON_{fam.ids['Mama']}" in system and "ist Admin" in system
    assert "Wunsch | Details | Shop | Preis" in system and "Größe, Farbe" in system


def test_fehler_des_modells(fam):
    class Broken(FakeLlm):
        async def create(self, **kwargs):
            raise ConnectionError
    events = run(agent_for(fam, Broken()), fam.actor("Lena"), "Hallo?")
    assert events[0]["type"] == "error" and "ConnectionError" in events[0]["text"]
    assert events[-1] == {"type": "done"}


JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def photo():
    from app.agent.images import ChatImage
    return ChatImage("image/jpeg", JPEG)


def run_with_photo(agent, actor, text, image):
    async def collect():
        return [e async for e in agent.reply(actor, text, image)]
    return asyncio.run(collect())


def test_foto_geht_ans_modell_aber_nicht_in_den_verlauf(fam):
    llm = FakeLlm([chunk("Eine Kaffeemühle von Zassenhaus.")], [chunk("Hallo")])
    agent = agent_for(fam, llm, fallback=("b/model",))
    run_with_photo(agent, fam.actor("Mama"), "Das hätte ich gern", photo())

    content = llm.requests[0]["messages"][-1]["content"]
    assert content[0] == {"type": "text", "text": "📷 Das hätte ich gern"}
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,/9j/")
    assert fam.c.chat_history.recent(fam.ids["Mama"])[0] == {"role": "user", "content": "📷 Das hätte ich gern"}

    # In der nächsten Nachricht kommt nur noch der Text aus dem Verlauf, kein Foto
    run(agent, fam.actor("Mama"), "Danke")
    assert all(isinstance(m["content"], str) for m in llm.requests[1]["messages"])


def test_foto_ohne_text(fam):
    llm = FakeLlm([chunk("Was davon?")])
    run_with_photo(agent_for(fam, llm), fam.actor("Mama"), "", photo())
    assert llm.requests[0]["messages"][-1]["content"][0]["text"] == "📷 (Foto ohne Text)"
    assert fam.c.chat_history.recent(fam.ids["Mama"])[0]["content"] == "📷"


def test_eigene_modelle_fuer_fotos(fam):
    llm = FakeLlm([chunk("Ok")], [chunk("Ok")])
    settings = LlmSettings(model="text/model", fallback_models=("b/model",), vision_models=("seh/model", "seh/b"))
    agent = ChatAgent(llm, settings, fam.c.tools, fam.c.chat_history,
                      SystemPrompt(fam.c.family, fam.c.relations, fam.c.admins),
                      privacy=lambda: Pseudonymizer(fam.c.family.persons()))
    run_with_photo(agent, fam.actor("Mama"), "Hier", photo())
    run(agent, fam.actor("Mama"), "Ohne Foto")
    assert llm.requests[0]["model"] == "seh/model"
    assert llm.requests[0]["extra_body"]["models"] == ["seh/model", "seh/b"]
    assert llm.requests[1]["model"] == "text/model"


def test_leere_antwort_wird_ohne_nachdenken_wiederholt(fam):
    llm = FakeLlm([chunk("")], [chunk("Da bin ich.")])     # 1. Versuch: nur nachgedacht, kein Text
    events = run(agent_for(fam, llm), fam.actor("Mama"), "Hallo")
    assert "".join(e["text"] for e in events if e["type"] == "text") == "Da bin ich."
    assert [r["extra_body"]["reasoning"] for r in llm.requests] == [
        {"max_tokens": ChatAgent.REASONING_TOKENS}, {"enabled": False}]


def test_bleibt_es_leer_kommt_ein_hinweis(fam):
    llm = FakeLlm([chunk("")], [chunk("")])
    events = run(agent_for(fam, llm), fam.actor("Mama"), "Hallo")
    assert {"type": "error", "text": ChatAgent.NO_ANSWER} in events and events[-1] == {"type": "done"}
    assert fam.c.chat_history.recent(fam.ids["Mama"]) == [{"role": "user", "content": "Hallo"}]


def test_nach_den_tool_runden_muss_es_antworten(fam):
    lookup = [chunk(tool_calls=[tool_call("personen_auflisten", {})])]
    llm = FakeLlm(*[lookup] * ChatAgent.MAX_TOOL_ROUNDS, [chunk("Hier die Übersicht.")])
    events = run(agent_for(fam, llm), fam.actor("Mama"), "Was wünschen sich alle?")
    assert "".join(e["text"] for e in events if e["type"] == "text") == "Hier die Übersicht."
    assert [r["tool_choice"] for r in llm.requests] == ["auto"] * ChatAgent.MAX_TOOL_ROUNDS + ["none"]


def test_erfundene_geheimtipps_werden_entfernt(fam):
    """Kleine Modelle hängen „🤫 Tipp von …“ gern an eigene Wünsche – das darf nie durchkommen."""
    fam.add_wish("Papa", "Papa", "Pfanne")
    fam.call("Mama", "geheimtipp_eintragen", person="Lena", titel="Schal")
    fam.add_wish("Lena", "Lena", "Buch")
    llm = FakeLlm(
        [chunk(tool_calls=[tool_call("wuensche_anzeigen", {"person": "Papa"})])],
        [chunk("| **Pfanne** 🤫 Tipp "), chunk("von Mama | – |")],
        [chunk(tool_calls=[tool_call("wuensche_anzeigen", {"person": "Lena"})])],
        [chunk("| **Schal** 🤫 Tipp von Mama | – |\n| **Buch** 🤫 Tipp von Oma | – |")],
    )
    agent = agent_for(fam, llm)
    events = run(agent, fam.actor("Papa"), "Meine Wünsche")
    assert "".join(e["text"] for e in events if e["type"] == "text") == "| **Pfanne** | – |"
    assert "Tipp" not in fam.c.chat_history.recent(fam.ids["Papa"])[-1]["content"]

    events = run(agent, fam.actor("Papa"), "Und Lena?")
    assert "".join(e["text"] for e in events if e["type"] == "text") == \
        "| **Schal** 🤫 Tipp von Mama | – |\n| **Buch** | – |"


def texts(events):
    return "".join(e["text"] for e in events if e["type"] == "text")


def test_behauptete_aenderung_ohne_tool_wird_nachgeholt(fam):
    """„Ich habe … eingetragen“ ohne Tool-Aufruf: Die App hakt nach, das Modell trägt ein, die Antwort wird ersetzt."""
    llm = FakeLlm(
        [chunk("Ich habe die Pfanne eingetragen. ✅")],
        [chunk(tool_calls=[tool_call("wunsch_hinzufuegen", {"person": "Papa", "titel": "Pfanne"})])],
        [chunk("Jetzt ist die Pfanne wirklich auf deiner Liste.")],
    )
    events = run(agent_for(fam, llm), fam.actor("Papa"), "Ich wünsche mir eine Pfanne")

    assert fam.titles("Mama", "Papa") == ["Pfanne"]
    reset = events.index({"type": "reset"})
    assert texts(events[reset:]) == "Jetzt ist die Pfanne wirklich auf deiner Liste."
    assert any("[Prüfung durch die App]" in str(m["content"]) for m in llm.requests[1]["messages"])
    assert fam.c.chat_history.recent(fam.ids["Papa"])[-1]["content"] == "Jetzt ist die Pfanne wirklich auf deiner Liste."


def test_nachpruefung_ohne_aenderungsbedarf_laesst_antwort_stehen(fam):
    llm = FakeLlm([chunk("Die Wünsche sind gespeichert und sicher.")], [chunk("OK")])
    events = run(agent_for(fam, llm), fam.actor("Papa"), "Ist alles sicher gespeichert?")

    assert {"type": "reset"} not in events
    assert texts(events) == "Die Wünsche sind gespeichert und sicher."
    assert len(llm.requests) == 2


def test_keine_nachpruefung_wenn_wirklich_geaendert(fam):
    llm = FakeLlm(
        [chunk(tool_calls=[tool_call("wunsch_hinzufuegen", {"person": "Papa", "titel": "Pfanne"})])],
        [chunk("Ich habe die Pfanne eingetragen.")],
    )
    run(agent_for(fam, llm), fam.actor("Papa"), "Ich wünsche mir eine Pfanne")
    assert len(llm.requests) == 2


def test_aktionen_stehen_im_verlauf_fuers_modell(fam):
    """Das Modell sieht beim nächsten Mal, welche Tools damals wirklich liefen – nicht nur den Text."""
    llm = FakeLlm(
        [chunk(tool_calls=[tool_call("wuensche_anzeigen", {"person": "Papa"}, id="a"),
                           tool_call("wunsch_hinzufuegen", {"person": "Papa", "titel": "Pfanne"}, index=1, id="b")])],
        [chunk("Ich habe die Pfanne eingetragen.")],
        [chunk("Gern!")],
    )
    agent = agent_for(fam, llm)
    run(agent, fam.actor("Papa"), "Ich wünsche mir eine Pfanne")
    run(agent, fam.actor("Papa"), "Danke")

    history = llm.requests[2]["messages"][1:-1]
    assert [m["role"] for m in history] == ["user", "assistant", "tool", "assistant"]
    call = history[1]["tool_calls"][0]["function"]
    assert call["name"] == "wunsch_hinzufuegen"           # nur Änderungen, kein Nachschlagen
    assert "Papa" not in call["arguments"] and "Pfanne" in call["arguments"]   # Namen auch hier pseudonymisiert
    assert history[2]["content"] == '{"ok": true}'
    assert history[3]["content"] == "Ich habe die Pfanne eingetragen."
    # Die Oberfläche sieht davon nichts
    assert fam.c.chat_history.recent(fam.ids["Papa"])[:2] == [
        {"role": "user", "content": "Ich wünsche mir eine Pfanne"},
        {"role": "assistant", "content": "Ich habe die Pfanne eingetragen."}]
