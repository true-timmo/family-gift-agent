"""Rückfragen zu Wünschen: „Welche Farbe soll die Tennistasche haben?“

Die Frage geht an die Person, die sich das wünscht (bei Kindern ohne Login an die Eltern), und wird ihr beim
nächsten Zugriff über die eigene KI (MCP) einmal angezeigt. Die Antwort ergänzt den Wunsch und geht genauso
einmalig an die fragende Person zurück. Nachrichten werden beim Zustellen gelöscht – es gibt keinen Verlauf.
"""
from dataclasses import dataclass

from ..domain.errors import ConflictError, DomainError, NotFoundError, PermissionDeniedError
from ..domain.models import Actor, Message, MessageKind, Person, Wish, WishDetails
from ..storage import ApiKeyRepository, Database, MessageRepository, PersonRepository, WishRepository
from .relations import Guardianship, PersonResolver


@dataclass(frozen=True)
class SentQuestion:
    wish: Wish
    recipients: list[Person]
    without_ai: list[Person]      # haben gerade keinen gültigen KI-Zugang – die Frage wartet, bis sie einen nutzen


class QuestionService:
    MAX_LENGTH = 500

    def __init__(self, db: Database, persons: PersonRepository, wishes: WishRepository, messages: MessageRepository,
                 resolver: PersonResolver, guardians: Guardianship, api_keys: ApiKeyRepository):
        self._db = db
        self._persons = persons
        self._wishes = wishes
        self._messages = messages
        self._resolver = resolver
        self._guardians = guardians
        self._api_keys = api_keys

    def ask(self, actor: Actor, wish_id: int, question: str) -> SentQuestion:
        text = self._text(question, "Frage")
        wish = self._visible(actor, wish_id)
        if wish.person_id == actor.id:
            raise DomainError("Das ist dein eigener Wunsch – ergänze ihn einfach direkt.")
        if wish.secret:
            raise DomainError("Das ist ein Geheimtipp – eine Rückfrage würde ihn verraten."
                              + ("" if wish.created_by == actor.id else f" Frag lieber {wish.creator_name}."))
        recipients = self._recipients(wish, actor)
        with self._db.transaction():
            for person in recipients:
                self._messages.add(person.id, actor.id, wish.id, MessageKind.QUESTION, text)
        return SentQuestion(wish, recipients, [p for p in recipients if not self._api_keys.count_valid(p.id)])

    def answer(self, actor: Actor, wish_id: int, to: str, answer: str, details: WishDetails) -> Wish:
        """Ergänzt den Wunsch (mit den übergebenen Angaben, sonst wird die Antwort an die Beschreibung
        angehängt) und schickt die Antwort an `to`."""
        text = self._text(answer, "Antwort")
        wish = self._visible(actor, wish_id)
        if wish.secret or (wish.person_id != actor.id and not self._guardians.is_guardian(actor.id, wish.person_id)):
            raise PermissionDeniedError("Rückfragen beantwortet, wer sich das wünscht – bei Kindern die Eltern.")
        recipient = self._resolver.resolve(actor.person, to)
        if recipient.id == actor.id or not recipient.is_registered:
            raise DomainError(f"An {recipient.name} kann keine Antwort gehen.")
        if not details.given():
            current = wish.details.description
            details = WishDetails(description=f"{current}; {text}" if current else text)
        with self._db.transaction():
            self._wishes.update(wish.id, details)
            self._messages.add(recipient.id, actor.id, wish.id, MessageKind.ANSWER, text)
        return self._wishes.require(wish.id)

    def take(self, actor: Actor) -> list[Message]:
        """Holt alle Nachrichten an die Person ab – danach sind sie weg. Fragen zu inzwischen entfernten
        Wünschen haben sich erledigt."""
        with self._db.transaction():
            messages = self._messages.take_for(actor.id)
        return [m for m in messages if not (m.kind == MessageKind.QUESTION and m.wish_deleted)]

    def _visible(self, actor: Actor, wish_id: int) -> Wish:
        wish = self._wishes.require(wish_id)
        if wish.hidden_from(actor):
            raise NotFoundError(f"Wunsch Nr. {wish_id} gibt es nicht.")
        if wish.is_deleted:
            raise ConflictError("Dieser Wunsch wurde entfernt.")
        return wish

    def _recipients(self, wish: Wish, actor: Actor) -> list[Person]:
        person = self._persons.by_id(wish.person_id)
        if person.is_registered:
            return [person]
        if guardians := [p for p in self._guardians.guardians_of(person.id) if p.id != actor.id]:
            return guardians
        raise DomainError(f"{person.name} hat keinen eigenen Zugang, und es ist niemand eingetragen, der die Liste "
                          "verwaltet (z.B. die Eltern) – da hilft nur direkt nachfragen.")

    def _text(self, value: str, what: str) -> str:
        text = " ".join(str(value).split())
        if not text:
            raise DomainError(f"Die {what} ist leer.")
        if len(text) > self.MAX_LENGTH:
            raise DomainError(f"Die {what} ist zu lang (höchstens {self.MAX_LENGTH} Zeichen).")
        return text
