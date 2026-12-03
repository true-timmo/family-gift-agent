"""Geburtstage – nur Tag und Monat, freiwillig. Die Familie kann fragen, wer wann Geburtstag hat."""
from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable
from zoneinfo import ZoneInfo

from ..domain.errors import DomainError, PermissionDeniedError
from ..domain.models import Actor, Person
from ..storage import PersonRepository
from .relations import PersonResolver

_BERLIN = ZoneInfo("Europe/Berlin")


def _today() -> date:
    return datetime.now(_BERLIN).date()


@dataclass(frozen=True)
class Birthday:
    person: Person
    month: int
    day: int
    in_days: int                 # 0 = heute

    @property
    def display(self) -> str:
        return f"{self.day:02d}.{self.month:02d}."


class BirthdayService:
    def __init__(self, persons: PersonRepository, resolver: PersonResolver, today: Callable[[], date] = _today):
        self._persons = persons
        self._resolver = resolver
        self._today = today

    def set(self, actor: Actor, person_name: str, day: int, month: int) -> Birthday:
        person = self._editable(actor, person_name)
        try:
            date(2000, month, day)           # Schaltjahr: der 29.02. ist erlaubt
        except ValueError:
            raise DomainError(f"Den {day}.{month}. gibt es nicht.") from None
        self._persons.set_birthday(person.id, f"{month:02d}-{day:02d}")
        return self._birthday(person, month, day)

    def remove(self, actor: Actor, person_name: str) -> Person:
        person = self._editable(actor, person_name)
        self._persons.set_birthday(person.id, None)
        return person

    def upcoming(self) -> list[Birthday]:
        """Alle bekannten Geburtstage, der nächste zuerst."""
        birthdays = [self._birthday(p, *map(int, md.split("-"))) for p, md in self._persons.birthdays()]
        return sorted(birthdays, key=lambda b: (b.in_days, b.person.name))

    def _editable(self, actor: Actor, person_name: str) -> Person:
        """Den eigenen Geburtstag – und den von Personen ohne eigenen Login (z.B. Kinder, Oma ohne Handy)."""
        person = self._resolver.resolve(actor.person, person_name)
        if person.id != actor.id and person.is_registered:
            raise PermissionDeniedError(f"Den Geburtstag trägt {person.name} selbst ein.")
        return person

    def _birthday(self, person: Person, month: int, day: int) -> Birthday:
        today = self._today()
        return Birthday(person, month, day, _days_until(today, month, day))


def _days_until(today: date, month: int, day: int) -> int:
    for year in range(today.year, today.year + 9):     # 29.02. kommt spätestens nach 8 Jahren wieder
        try:
            next_ = date(year, month, day)
        except ValueError:
            continue
        if next_ >= today:
            return (next_ - today).days
    raise AssertionError("unerreichbar")
