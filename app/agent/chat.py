"""Gesprächslogik: schickt den Chat an OpenRouter, führt Tool-Aufrufe aus, streamt die Antwort."""
import json
import logging
from dataclasses import dataclass, field
from typing import AsyncIterator, Callable

from openai import AsyncOpenAI

from ..config import LlmSettings
from ..domain.models import Actor
from ..services import QuestionService
from ..storage import ChatRepository
from . import presenter
from .claims import claims_change
from .images import ChatImage
from .privacy import Pseudonymizer
from .prompts import SystemPrompt
from .tips import TipGuard
from .tools import ToolRegistry

log = logging.getLogger("uvicorn.error")

PHOTO_MARK = "📷"                 # steht im Verlauf statt des Fotos – gespeichert wird nur der Text
PHOTO_ONLY = "(Foto ohne Text)"

Event = dict   # {"type": "notice" | "text" | "tool" | "model" | "reset" | "error" | "done", …} – so geht es per SSE an die Oberfläche


@dataclass
class _ToolCall:
    id: str = ""
    name: str = ""
    arguments: str = ""

    def as_request(self) -> dict:
        return {"id": self.id, "type": "function", "function": {"name": self.name, "arguments": self.arguments}}

    def result_message(self, result: dict, privacy: Pseudonymizer) -> dict:
        return {"role": "tool", "tool_call_id": self.id,
                "content": privacy.mask(json.dumps(result, ensure_ascii=False))}


@dataclass
class _Turn:
    """Ergebnis einer Antwort: Text, ausgeführte Änderungs-Tools, Abbruch."""
    answer: str = ""
    failed: bool = False
    actions: list[dict] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return any("fehler" not in a for a in self.actions)


@dataclass
class _Round:
    """Eine Antwort des Modells – Text und Tool-Aufrufe kommen stückweise im Stream."""
    content: str = ""
    model: str | None = None
    finish: str | None = None
    calls: dict[int, _ToolCall] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not self.content.strip() and not self.calls

    def absorb(self, chunk) -> str:
        """Übernimmt ein Stück aus dem Stream und gibt den neuen Text zurück."""
        self.model = chunk.model or self.model
        if not chunk.choices:
            return ""
        self.finish = chunk.choices[0].finish_reason or self.finish
        delta = chunk.choices[0].delta
        for tc in delta.tool_calls or []:
            call = self.calls.setdefault(tc.index, _ToolCall())
            call.id = tc.id or call.id
            if tc.function:
                call.name += tc.function.name or ""
                call.arguments += tc.function.arguments or ""
        self.content += delta.content or ""
        return delta.content or ""

    def assistant_message(self) -> dict:
        return {"role": "assistant", "content": self.content or None,
                "tool_calls": [call.as_request() for call in self.calls.values()]}


class ChatAgent:
    MAX_TOOL_ROUNDS = 8
    MAX_TOKENS = 6000         # Nachdenken + Antwort; bezahlt wird nur, was wirklich anfällt
    REASONING_TOKENS = 2000   # Obergrenze fürs Nachdenken – sonst bleibt manchmal nichts für die Antwort übrig
    NO_ANSWER = "Darauf habe ich gerade keine Antwort gefunden. Magst du die Frage etwas anders oder kürzer stellen?"
    # Geht ans Modell, wenn es eine Änderung bestätigt, ohne ein Tool dafür aufgerufen zu haben
    CHECK = ("[Prüfung durch die App] Deine letzte Antwort klingt, als wäre etwas eingetragen, geändert, gelöscht oder "
             "reserviert worden – dafür wurde in dieser Antwort aber kein Tool erfolgreich aufgerufen, es ist also NICHTS "
             "gespeichert. War eine Änderung gewünscht, führe sie jetzt mit dem passenden Tool aus und sag danach kurz, "
             "was erledigt ist. War nichts zu ändern (z.B. weil du nur etwas angezeigt oder erklärt hast), antworte nur: OK")

    def __init__(self, client: AsyncOpenAI, settings: LlmSettings, tools: ToolRegistry, history: ChatRepository,
                 system_prompt: SystemPrompt, privacy: Callable[[], Pseudonymizer],
                 questions: QuestionService | None = None):
        self._client = client
        self._settings = settings
        self._tools = tools
        self._history = history
        self._system_prompt = system_prompt
        self._privacy = privacy      # je Nachricht neu – kennt alle aktuellen Familiennamen
        self._questions = questions

    @staticmethod
    def client_for(settings: LlmSettings) -> AsyncOpenAI:
        return AsyncOpenAI(
            base_url=settings.base_url,
            api_key=settings.api_key or "fehlt",   # ohne Key startet die App trotzdem; der Chat meldet dann einen Fehler
            max_retries=3,                          # wiederholt u.a. bei 429 (überlastete Free-Modelle)
            timeout=90,
        )

    def deliver(self, actor: Actor) -> list[str]:
        """Stellt Rückfragen und Antworten darauf als Nachrichten des Assistenten in den Chatverlauf.
        Danach sind sie aus der Warteschlange weg (über MCP kommen sie dann nicht nochmal)."""
        if not self._questions:
            return []
        notices = [presenter.notice(m, actor.name) for m in self._questions.take(actor)]
        for notice in notices:
            self._history.add(actor.id, "assistant", notice)
        return notices

    async def reply(self, actor: Actor, text: str, image: ChatImage | None = None) -> AsyncIterator[Event]:
        """Verarbeitet eine Nachricht (optional mit Foto) und liefert Ereignisse: notice / text / tool / model /
        reset / error / done. Rückfragen, die seit dem Öffnen der App kamen, stehen vorneweg (notice).

        Ans Modell geht aller Text pseudonymisiert (siehe privacy.py); Nutzer und Verlauf sehen Klartext.
        Ein Foto geht unverändert ans Modell, wird aber nirgends gespeichert.
        """
        for notice in self.deliver(actor):
            yield {"type": "notice", "text": notice}
        privacy = self._privacy()
        system = f"{self._system_prompt.for_actor(actor)}\n\n{privacy.instructions}"
        content: str | list[dict] = privacy.mask(text)
        if image:
            content = [{"type": "text", "text": f"{PHOTO_MARK} {content or PHOTO_ONLY}"}, image.content_part()]
        messages = [{"role": "system", "content": privacy.mask(system)},
                    *self._history_messages(self._history.context(actor.id), privacy),
                    {"role": "user", "content": content}]
        self._history.add(actor.id, "user", f"{PHOTO_MARK} {text}".strip() if image else text)
        model, fallbacks = self._models(with_image=image is not None)
        tips = TipGuard()            # „🤫 Tipp von …“ nur, wenn ein Tool-Ergebnis den Geheimtipp wirklich enthält

        turn = _Turn()
        async for event in self._run(actor, messages, privacy, model, fallbacks, tips, turn):
            yield event

        # Bestätigt die Antwort eine Änderung, ohne dass ein Tool etwas geändert hat? Dann nachhaken.
        if not turn.failed and not turn.changed and claims_change(turn.answer):
            messages += [{"role": "assistant", "content": privacy.mask(turn.answer)},
                         {"role": "user", "content": self.CHECK}]
            check = _Turn()
            events = [e async for e in self._run(actor, messages, privacy, model, fallbacks, tips, check)]
            if check.failed or (not check.changed and check.answer.strip().strip(".!").upper() in ("", "OK")):
                log.info("Nachprüfung (%s): nichts zu ändern", model)
            else:
                log.info("Nachprüfung (%s): Antwort ersetzt, Änderung ausgeführt: %s", model, check.changed)
                yield {"type": "reset"}
                for event in events:
                    yield event
                turn = _Turn(answer=check.answer, failed=False, actions=turn.actions + check.actions)

        if turn.answer.strip():
            self._history.add(actor.id, "assistant", turn.answer.strip(), turn.actions)
        elif not turn.failed:
            yield {"type": "error", "text": self.NO_ANSWER}
        yield {"type": "done"}

    async def _run(self, actor: Actor, messages: list[dict], privacy: Pseudonymizer, model: str,
                   fallbacks: tuple[str, ...], tips: TipGuard, turn: "_Turn") -> AsyncIterator[Event]:
        """Fragt das Modell, führt Tool-Aufrufe aus und fragt erneut – bis es antwortet. Ergebnis landet in `turn`."""
        for number in range(self.MAX_TOOL_ROUNDS + 1):
            # Letzte Runde ohne Tools: wer bis hierhin nur nachgeschlagen hat, muss jetzt antworten
            may_use_tools = number < self.MAX_TOOL_ROUNDS
            for think in (True, False):     # leer zurück (z.B. nur nachgedacht)? Einmal ohne Nachdenken wiederholen
                round_, unmasker = _Round(), privacy.stream()
                try:
                    async for delta in self._stream(messages, round_, model, fallbacks, may_use_tools, think):
                        if shown := tips.feed(unmasker.feed(delta)):
                            turn.answer += shown
                            yield {"type": "text", "text": shown}
                except Exception as e:  # Netzwerk, Überlastung aller Modelle, ungültige Antwort …
                    log.warning("Sprachmodell nicht erreichbar (%s): %s", type(e).__name__, str(e)[:300])
                    yield {"type": "error", "text": f"Der Assistent ist gerade nicht erreichbar ({type(e).__name__}). "
                                                    "Bitte gleich nochmal versuchen."}
                    turn.failed = True
                    return
                if rest := tips.feed(unmasker.flush()) + tips.flush():
                    turn.answer += rest
                    yield {"type": "text", "text": rest}
                if not round_.empty:
                    break
                log.info("Leere Antwort von %s (finish=%s, Runde %d, nachdenken=%s)",
                         round_.model, round_.finish, number + 1, think)
            if round_.model:
                yield {"type": "model", "model": round_.model}
            if not round_.calls:
                return

            messages.append(round_.assistant_message())
            for call in round_.calls.values():
                arguments = privacy.unmask(call.arguments)
                result = self._tools.execute(actor, call.name, arguments)
                error = result.get("fehler") if isinstance(result, dict) else None
                log.info("Tool %s: %s", call.name, "Fehler" if error else "ok")
                if self._tools.changes(call.name):
                    turn.actions.append({"tool": call.name, "argumente": arguments, **({"fehler": error} if error else {})})
                tips.allow(result)
                yield {"type": "tool", "name": call.name}
                messages.append(call.result_message(result, privacy))
            if round_.content:
                turn.answer += "\n\n"
                yield {"type": "text", "text": "\n\n"}

    @staticmethod
    def _history_messages(history: list[dict], privacy: Pseudonymizer) -> list[dict]:
        """Verlauf fürs Modell. Zu Antworten mit Aktionen stehen die Tool-Aufrufe davor – so wie sie damals liefen."""
        messages = []
        for i, m in enumerate(history):
            if m["role"] == "assistant" and m["actions"]:
                calls = [{"id": f"verlauf_{i}_{n}", "type": "function",
                          "function": {"name": a["tool"], "arguments": privacy.mask(a["argumente"])}}
                         for n, a in enumerate(m["actions"])]
                messages.append({"role": "assistant", "content": None, "tool_calls": calls})
                messages += [{"role": "tool", "tool_call_id": call["id"],
                              "content": privacy.mask(json.dumps({"fehler": a["fehler"]} if "fehler" in a else {"ok": True},
                                                                 ensure_ascii=False))}
                             for call, a in zip(calls, m["actions"])]
            messages.append({"role": m["role"], "content": privacy.mask(m["content"])})
        return messages

    def _models(self, with_image: bool) -> tuple[str, tuple[str, ...]]:
        """Hauptmodell und Ausweichmodelle – mit Foto die VISION_MODELS, falls eingestellt."""
        if with_image and self._settings.vision_models:
            return self._settings.vision_models[0], self._settings.vision_models[1:]
        return self._settings.model, self._settings.fallback_models

    @classmethod
    def _routing(cls, model: str, fallbacks: tuple[str, ...], think: bool = True) -> dict:
        """OpenRouter-Optionen: nur Anbieter, die Anfragen weder speichern noch zum Training nutzen;
        bei Überlastung oder Wegfall eines Modells automatisch auf die Ausweichmodelle.
        Nachdenken (Reasoning) ist begrenzt; Modelle ohne Reasoning ignorieren das."""
        routing: dict = {"provider": {"data_collection": "deny"},
                         "reasoning": {"max_tokens": cls.REASONING_TOKENS} if think else {"enabled": False}}
        if fallbacks:
            routing["models"] = [model, *fallbacks]
        return routing

    async def _stream(self, messages: list[dict], round_: _Round, model: str, fallbacks: tuple[str, ...],
                      may_use_tools: bool = True, think: bool = True) -> AsyncIterator[str]:
        stream = await self._client.chat.completions.create(
            model=model,
            messages=messages,
            tools=self._tools.schemas(),
            tool_choice="auto" if may_use_tools else "none",
            stream=True,
            max_tokens=self.MAX_TOKENS,
            extra_body=self._routing(model, fallbacks, think),
        )
        async for chunk in stream:
            if delta := round_.absorb(chunk):
                yield delta
