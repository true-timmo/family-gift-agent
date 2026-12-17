"""Werkzeuge, die das Sprachmodell aufrufen darf.

Jedes Tool bekommt die angemeldete Person (Actor) vom Server – nie aus dem Chat.
Das Modell kann also nicht „als jemand anderes“ handeln.
"""
import json
from datetime import datetime
from abc import ABC, abstractmethod
from typing import ClassVar, Iterable

from ..domain.errors import DomainError
from ..domain.models import Actor, Reservation
from ..domain.values import person_name
from ..services import (AdminContact, ApiKeyService, BirthdayService, FamilyService, QuestionService, RelationService,
                        WishListByMail, WishService)
from . import presenter

_WISH_ID = {"wunsch_id": {"type": "integer"}}
_PERSON = {"person": {"type": "string",
                       "description": "Name der Person – oder wie die fragende Person sie nennt (z.B. 'Mama', 'Oma')"}}
_RELATION = {
    "person": {"type": "string", "description": "Um wen es geht (Name; bei 'ich' der eigene Name)"},
    "beziehung": {"type": "string", "description": "z.B. Mutter, Vater, Schwester, Bruder, Tochter, Sohn, Partnerin, "
                                                  "Oma, Opa, Tante, Onkel, Cousine, Cousin, Schwiegermutter, Schwager"},
    "von": {"type": "string", "description": "Zu wem die Beziehung besteht (Name; bei 'meine …' der eigene Name)"},
}
_WISH_FIELDS = {
    "titel": {"type": "string", "description": "Kurzer Name des Geschenks"},
    "beschreibung": {"type": "string", "description": "Alles für den richtigen Kauf, als kurze Stichworte: Größe, "
                                                     "Farbe, Ausgabe/Auflage, Sprache, Modell, Variante, Menge"},
    "shop": {"type": "string", "description": "Wo es das zu kaufen gibt (Geschäft oder Online-Shop)"},
    "link": {"type": "string", "description": "Direkter Link zum Produkt"},
    "preis": {"type": "string", "description": "Ungefährer Preis, z.B. '39 €'"},
}


class Tool(ABC):
    name: ClassVar[str]
    description: ClassVar[str]
    parameters: ClassVar[dict[str, dict]] = {}
    required: ClassVar[tuple[str, ...]] = ()
    changes: ClassVar[bool] = True      # False = schlägt nur nach; ändert nichts

    def schema(self) -> dict:
        """Beschreibung im OpenAI-Format (OpenRouter ist dazu kompatibel)."""
        return {"type": "function", "function": {
            "name": self.name,
            "description": self.description,
            "parameters": {"type": "object", "properties": self.parameters, "required": list(self.required)},
        }}

    @abstractmethod
    def run(self, actor: Actor, args: dict) -> dict:
        """Führt das Tool aus. Darf DomainError, KeyError, TypeError und ValueError werfen."""


class WishTool(Tool, ABC):
    def __init__(self, wishes: WishService):
        self._wishes = wishes

    @staticmethod
    def _wish_id(args: dict) -> int:
        return int(args["wunsch_id"])


class ListPersons(Tool):
    name = "personen_auflisten"
    changes = False
    description = "Listet alle Familienmitglieder mit Status: registriert, eingeladen oder offen."

    def __init__(self, family: FamilyService):
        self._family = family

    def run(self, actor: Actor, args: dict) -> dict:
        return {"personen": [{"name": m.name, "status": str(m.status)} for m in self._family.members()]}


class AddPerson(Tool):
    name = "person_anlegen"
    description = ("Legt ein Familienmitglied OHNE eigenen Login an, z.B. ein Kind ohne E-Mail-Adresse – danach kann "
                   "man Wünsche für es eintragen. Vorher kurz nachfragen, ob die Person wirklich neu ist (Tippfehler?). "
                   "Wer eine E-Mail-Adresse hat, lädt der Admin besser per Mail ein.")
    parameters = {"name": {"type": "string", "description": "Vorname, so wie ihn alle in der Familie kennen"}}
    required = ("name",)

    def __init__(self, family: FamilyService):
        self._family = family

    def run(self, actor: Actor, args: dict) -> dict:
        return {"angelegt": self._family.add_without_login(person_name(args["name"])).name}


class AddWish(WishTool):
    name = "wunsch_hinzufuegen"
    description = "Trägt einen Geschenkwunsch ein. Für eigene Wünsche den eigenen Namen als 'person' verwenden."
    parameters = {"person": {"type": "string", "description": "Wer sich das wünscht: Name wie in der Personenliste "
                                                              "oder Verwandtschaftswort wie 'Mama'"},
                  **_WISH_FIELDS}
    required = ("person", "titel")

    def run(self, actor: Actor, args: dict) -> dict:
        wish = self._wishes.add(actor, args["person"], presenter.details_from_args(args))
        return {"id": wish.id, "fuer": wish.person_name, "titel": wish.title}


class AddTip(WishTool):
    name = "geheimtipp_eintragen"
    description = ("Merkt sich einen Wunsch, den eine ANDERE Person nebenbei erwähnt hat („PERSON_4 hätte gern …“, "
                   "„hab heute erfahren, dass …“). Die Person selbst sieht ihn NIE – alle anderen sehen ihn mit "
                   "„geheimtipp_von“ und können nachfragen. Alle Details (Ort, Datum, Größe …) in die beschreibung.")
    parameters = {"person": {"type": "string", "description": "Für wen der Wunsch ist: Name oder Verwandtschaftswort"},
                  **_WISH_FIELDS}
    required = ("person", "titel")

    def run(self, actor: Actor, args: dict) -> dict:
        wish = self._wishes.add_tip(actor, args["person"], presenter.details_from_args(args))
        return {"id": wish.id, "fuer": wish.person_name, "titel": wish.title, "geheimtipp": True}


class BoughtMyself(WishTool):
    name = "selbst_besorgt"
    description = ("Die fragende Person hat sich etwas inzwischen SELBST gekauft/besorgt. Entfernt den passenden "
                   "eigenen Wunsch (wunsch_id, falls er auf der eigenen Liste steht) und still auch Geheimtipps, die "
                   "andere dafür eingetragen haben; wer reserviert hatte, bekommt eine Mail. Die Antwort verrät "
                   "absichtlich nicht, ob es Geheimtipps gab.")
    parameters = {"was": {"type": "string", "description": "Was besorgt wurde, mit den wichtigsten Stichworten "
                                                          "(z.B. 'Konzertkarten Backstreet Boys Düsseldorf')"},
                  "wunsch_id": {"type": "integer", "description": "Nur falls es ein Wunsch auf der eigenen Liste ist"}}
    required = ("was",)

    def run(self, actor: Actor, args: dict) -> dict:
        wish_id = args.get("wunsch_id")
        done = self._wishes.bought_myself(actor, str(args["was"]), int(wish_id) if wish_id is not None else None)
        return {"von_deiner_liste_entfernt": [w.title for w in done],
                "hinweis": "Erledigt. Falls jemand das für dich vorgemerkt hatte, weiß er jetzt Bescheid."}


class ShowWishes(WishTool):
    name = "wuensche_anzeigen"
    changes = False
    description = "Zeigt die Wunschliste einer Person mit Status (offen / von dir reserviert / besorgt <Name>)."
    parameters = _PERSON
    required = ("person",)

    def run(self, actor: Actor, args: dict) -> dict:
        return presenter.wish_list(self._wishes.list_for(actor, args["person"]))


class MailWishList(Tool):
    name = "wunschliste_mailen"
    description = ("Schickt der fragenden Person die Wunschliste einer Person als Tabelle per E-Mail – immer an die "
                   "eigene Adresse. Inhalt wie bei wuensche_anzeigen (bei der eigenen Liste ohne Reservierungen).")
    parameters = _PERSON
    required = ("person",)

    def __init__(self, list_mail: WishListByMail):
        self._list_mail = list_mail

    def run(self, actor: Actor, args: dict) -> dict:
        person, email, count = self._list_mail.send(actor, args["person"])
        return {"liste_von": person, "verschickt_an": email, "wuensche": count}


class Reserve(WishTool):
    name = "reservieren"
    description = ("Markiert, dass die anfragende Person dieses Geschenk besorgt. Andere sehen es dann als "
                   "„besorgt <Name>“ und können es nicht mehr reservieren.")
    parameters = _WISH_ID
    required = ("wunsch_id",)

    def run(self, actor: Actor, args: dict) -> dict:
        return presenter.wish(self._wishes.reserve(actor, self._wish_id(args)), status=str(Reservation.MINE))


class Unreserve(WishTool):
    name = "reservierung_aufheben"
    description = "Gibt ein reserviertes Geschenk wieder frei, z.B. wenn man es doch nicht besorgt."
    parameters = _WISH_ID
    required = ("wunsch_id",)

    def run(self, actor: Actor, args: dict) -> dict:
        return presenter.wish(self._wishes.unreserve(actor, self._wish_id(args)), status=str(Reservation.OPEN))


class MyReservations(WishTool):
    name = "meine_reservierungen"
    changes = False
    description = "Listet alle Geschenke, die die anfragende Person besorgen will."

    def run(self, actor: Actor, args: dict) -> dict:
        return {"reservierungen": [presenter.reservation(w) for w in self._wishes.reservations(actor)]}


class EditWish(WishTool):
    name = "wunsch_bearbeiten"
    description = "Ändert Angaben eines Wunsches (nur eigene oder selbst eingetragene)."
    parameters = {**_WISH_ID, **_WISH_FIELDS}
    required = ("wunsch_id",)

    def run(self, actor: Actor, args: dict) -> dict:
        wish = self._wishes.update(actor, self._wish_id(args), presenter.details_from_args(args))
        return presenter.wish(wish)


class RemoveWish(WishTool):
    name = "wunsch_entfernen"
    description = "Entfernt einen Wunsch (nur eigene oder selbst eingetragene), z.B. wenn er sich erledigt hat."
    parameters = _WISH_ID
    required = ("wunsch_id",)

    def run(self, actor: Actor, args: dict) -> dict:
        wish = self._wishes.remove(actor, self._wish_id(args))
        return {"id": wish.id, "titel": wish.title, "entfernt": True}   # bewusst ohne „wer hatte reserviert“


class RelationTool(Tool, ABC):
    parameters = _RELATION
    required = ("person", "beziehung", "von")

    def __init__(self, relations: RelationService):
        self._relations = relations


class AddRelation(RelationTool):
    name = "verwandtschaft_eintragen"
    description = ("Speichert, wie zwei Familienmitglieder verwandt sind: „<person> ist <beziehung> von <von>“. "
                   "Beispiel: „PERSON_2 ist meine Schwester“ (PERSON_1 schreibt) → person=PERSON_2, "
                   "beziehung=Schwester, von=PERSON_1. Weitere Beziehungen leitet die App selbst ab.")

    def run(self, actor: Actor, args: dict) -> dict:
        change = self._relations.add(actor, args["person"], args["beziehung"], args["von"])
        return {"gespeichert": change.statement, "war_schon_bekannt": change.known_before,
                "daraus_folgt": change.derived}


class RemoveRelation(RelationTool):
    name = "verwandtschaft_entfernen"
    description = "Entfernt eine falsch eingetragene Verwandtschaft („<person> ist <beziehung> von <von>“)."

    def run(self, actor: Actor, args: dict) -> dict:
        return {"entfernt": self._relations.remove(actor, args["person"], args["beziehung"], args["von"])}


class ShowRelatives(RelationTool):
    name = "verwandtschaft_anzeigen"
    changes = False
    description = "Zeigt alle bekannten Verwandten einer Person und wie sie zu ihr stehen."
    parameters = _PERSON
    required = ("person",)

    def run(self, actor: Actor, args: dict) -> dict:
        person = self._relations.resolve(actor, args["person"])
        return {"person": person.name, "verwandte": [{"name": r.person.name, "beziehung": " / ".join(r.names)}
                                                     for r in self._relations.relatives(person)]}


class ContactAdmin(Tool):
    name = "admin_kontaktieren"
    description = ("Schickt dem Admin eine Nachricht per E-Mail, z.B. „Bitte lade meine Cousine ein (MAIL_1)“ oder ein "
                   "Problem. Vorher den Text kurz zeigen und bestätigen lassen.")
    parameters = {"nachricht": {"type": "string", "description": "Die Nachricht, in der Ich-Form der fragenden Person"}}
    required = ("nachricht",)

    def __init__(self, contact: AdminContact):
        self._contact = contact

    def run(self, actor: Actor, args: dict) -> dict:
        return {"gesendet_an": self._contact.send(actor, str(args["nachricht"]))}


class AboutMe(RelationTool):
    name = "ueber_mich"
    changes = False
    description = "Zeigt, in wessen Namen gehandelt wird (angemeldete Person), ob sie Admin ist und ihre Verwandten."
    parameters = {}
    required = ()

    def run(self, actor: Actor, args: dict) -> dict:
        return {"name": actor.name, "admin": actor.is_admin,
                "verwandte": [{"name": r.person.name, "beziehung": " / ".join(r.names)}
                              for r in self._relations.relatives(actor.person)]}


class ApiKeyTool(Tool, ABC):
    parameters = {}
    required = ()

    def __init__(self, keys: ApiKeyService):
        self._keys = keys


class RequestApiKey(ApiKeyTool):
    name = "ki_zugang_anfordern"
    description = ("NUR wenn die Person ausdrücklich danach fragt (API-Schlüssel, MCP, eigene KI wie Claude/ChatGPT "
                   "anbinden): schickt ihr per E-Mail einen persönlichen Zugang, gültig 3 Monate. Der Schlüssel "
                   "erscheint nie im Chat. Nicht von dir aus anbieten.")

    def run(self, actor: Actor, args: dict) -> dict:
        sent = self._keys.issue(actor)
        return {"verschickt_an": sent.email,
                "gueltig_bis": datetime.fromtimestamp(sent.expires_at).strftime("%d.%m.%Y")}


class RevokeApiKeys(ApiKeyTool):
    name = "ki_zugang_sperren"
    description = "Sperrt sofort alle KI-Zugänge (API-Schlüssel) der Person, z.B. wenn ein Schlüssel in falsche Hände kam."

    def run(self, actor: Actor, args: dict) -> dict:
        return {"gesperrt": self._keys.revoke_all(actor.person)}


class BirthdayTool(Tool, ABC):
    def __init__(self, birthdays: BirthdayService):
        self._birthdays = birthdays


class SetBirthday(BirthdayTool):
    name = "geburtstag_eintragen"
    description = ("Speichert einen Geburtstag – nur Tag und Monat, nie das Jahr. Für den eigenen Geburtstag den "
                   "eigenen Namen; andere tragen ihren selbst ein (außer Personen ohne eigenen Login, z.B. Kinder). "
                   "Mit loeschen=true wird er wieder entfernt.")
    parameters = {"person": {"type": "string", "description": "Wessen Geburtstag (bei 'mein' der eigene Name)"},
                  "tag": {"type": "integer", "description": "Tag, 1–31"},
                  "monat": {"type": "integer", "description": "Monat, 1–12"},
                  "loeschen": {"type": "boolean", "description": "true = Geburtstag entfernen"}}
    required = ("person",)

    def run(self, actor: Actor, args: dict) -> dict:
        if args.get("loeschen"):
            return {"geburtstag_entfernt": self._birthdays.remove(actor, args["person"]).name}
        if args.get("tag") is None or args.get("monat") is None:
            raise ValueError("'tag' und 'monat'")
        b = self._birthdays.set(actor, args["person"], int(args["tag"]), int(args["monat"]))
        return {"person": b.person.name, "geburtstag": b.display, "in_tagen": b.in_days}


class ShowBirthdays(BirthdayTool):
    name = "geburtstage_anzeigen"
    changes = False
    description = ("Zeigt, wer wann Geburtstag hat (Tag und Monat), der nächste zuerst, mit „in_tagen“ (0 = heute). "
                   "Wer fehlt, hat seinen Geburtstag nicht verraten.")

    def run(self, actor: Actor, args: dict) -> dict:
        return {"geburtstage": [{"name": b.person.name, "geburtstag": b.display, "in_tagen": b.in_days}
                                for b in self._birthdays.upcoming()]}


class QuestionTool(Tool, ABC):
    def __init__(self, questions: QuestionService):
        self._questions = questions


class AskQuestion(QuestionTool):
    name = "rueckfrage_stellen"
    description = ("Schickt der Person, die sich etwas wünscht, eine Rückfrage zu diesem Wunsch – z.B. nach Größe, "
                   "Farbe oder Variante, wenn das zum Kauf fehlt (bei Kindern ohne eigenen Login an die Eltern). "
                   "Sie sieht die Frage einmalig, sobald sie das nächste Mal die App oder ihre eigene KI nutzt; die "
                   "Antwort kommt genauso zurück und der Wunsch wird ergänzt. Vorher den Wunsch per wuensche_anzeigen "
                   "nachsehen.")
    parameters = {**_WISH_ID, "frage": {"type": "string", "description": "Die Frage, kurz und in Ich-Form"}}
    required = ("wunsch_id", "frage")

    def run(self, actor: Actor, args: dict) -> dict:
        sent = self._questions.ask(actor, WishTool._wish_id(args), str(args["frage"]))
        return {"gesendet_an": [p.name for p in sent.recipients], "wunsch": sent.wish.title,
                "hinweis": "Die Frage wird einmalig angezeigt, sobald die Person das nächste Mal die App oder ihre "
                           "eigene KI nutzt. Die Antwort kommt genauso zurück, der Wunsch wird ergänzt."}


class AnswerQuestion(QuestionTool):
    name = "rueckfrage_beantworten"
    description = ("Beantwortet eine Rückfrage zu einem eigenen Wunsch (bei Kindern ohne Login: als Elternteil). "
                   "Die Antwort geht an die fragende Person und der Wunsch wird ergänzt: Gib dazu die passend "
                   "ergänzten Felder mit (z.B. die bisherige beschreibung plus die neue Angabe) – ohne Felder wird "
                   "die Antwort an die Beschreibung angehängt.")
    parameters = {**_WISH_ID,
                  "an": {"type": "string", "description": "Wer gefragt hat (Name aus der Rückfrage)"},
                  "antwort": {"type": "string", "description": "Die Antwort, kurz"},
                  **_WISH_FIELDS}
    required = ("wunsch_id", "an", "antwort")

    def run(self, actor: Actor, args: dict) -> dict:
        wish = self._questions.answer(actor, WishTool._wish_id(args), str(args["an"]), str(args["antwort"]),
                                      presenter.details_from_args(args))
        return {"beantwortet": True, "wunsch": presenter.wish(wish)}


class ToolRegistry:
    def __init__(self, tools: Iterable[Tool]):
        self._tools = {tool.name: tool for tool in tools}

    @classmethod
    def standard(cls, wishes: WishService, family: FamilyService, relations: RelationService,
                 contact: AdminContact, api_keys: ApiKeyService, questions: QuestionService,
                 list_mail: WishListByMail, birthdays: BirthdayService) -> "ToolRegistry":
        return cls([ListPersons(family), AddPerson(family), AddWish(wishes), AddTip(wishes), BoughtMyself(wishes), ShowWishes(wishes), Reserve(wishes), Unreserve(wishes),
                    MyReservations(wishes), EditWish(wishes), RemoveWish(wishes), MailWishList(list_mail),
                    AskQuestion(questions), AnswerQuestion(questions), SetBirthday(birthdays), ShowBirthdays(birthdays),
                    AddRelation(relations), RemoveRelation(relations), ShowRelatives(relations),
                    ContactAdmin(contact), AboutMe(relations), RequestApiKey(api_keys), RevokeApiKeys(api_keys)])

    def without(self, *names: str) -> "ToolRegistry":
        return ToolRegistry(tool for name, tool in self._tools.items() if name not in names)

    def __iter__(self):
        return iter(self._tools.values())

    def schemas(self) -> list[dict]:
        return [tool.schema() for tool in self._tools.values()]

    def changes(self, name: str) -> bool:
        """Ändert dieses Tool etwas (Wunsch, Reservierung, Mail …)? Unbekannte Tools zählen als ändernd."""
        tool = self._tools.get(name)
        return tool.changes if tool else True

    def execute(self, actor: Actor, name: str, raw_args: str) -> dict:
        """Gibt immer ein JSON-fähiges Ergebnis zurück – Fehler als {"fehler": …}, damit das Modell sie erklärt."""
        tool = self._tools.get(name)
        if not tool:
            return {"fehler": f"Unbekanntes Tool '{name}'."}
        try:
            args = json.loads(raw_args or "{}")
        except ValueError:
            args = None
        if not isinstance(args, dict):
            return {"fehler": "Ungültige Argumente (kein JSON-Objekt)."}
        if missing := [key for key in tool.required if args.get(key) is None]:
            return {"fehler": f"Fehlende oder ungültige Angabe: {missing[0]!r}"}
        try:
            return tool.run(actor, args)
        except DomainError as e:
            return {"fehler": str(e)}
        except (KeyError, TypeError, ValueError) as e:
            return {"fehler": f"Fehlende oder ungültige Angabe: {e}"}
