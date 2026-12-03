import sqlite3
from dataclasses import dataclass

from ..domain.errors import NotFoundError
from ..domain.models import FamilyMember, MemberStatus, Person
from .database import Database, now


def person_from_row(row: sqlite3.Row | None) -> Person | None:
    return Person(row["id"], row["name"], row["email"], row["gender"]) if row else None


@dataclass(frozen=True)
class AbsentPerson:
    person: Person
    last_seen_at: int


class PersonRepository:
    """Namen sind eindeutig, Groß-/Kleinschreibung zählt dabei nicht (COLLATE NOCASE)."""

    def __init__(self, db: Database):
        self._db = db

    def add(self, name: str, email: str | None = None) -> int:
        return self._db.execute("INSERT INTO persons (name, email, created_at) VALUES (?, ?, ?)",
                                (name.strip(), email, now())).lastrowid

    def by_id(self, person_id: int) -> Person | None:
        return person_from_row(self._db.one("SELECT * FROM persons WHERE id = ?", (person_id,)))

    def by_name(self, name: str) -> Person | None:
        return person_from_row(self._db.one("SELECT * FROM persons WHERE name = ?", (name.strip(),)))

    def by_email(self, email: str) -> Person | None:
        return person_from_row(self._db.one("SELECT * FROM persons WHERE lower(email) = lower(?)", (email.strip(),)))

    def require(self, name: str) -> Person:
        """Wie by_name, aber mit einer Fehlermeldung, die dem Modell beim Korrigieren hilft."""
        if person := self.by_name(name):
            return person
        known = ", ".join(p.name for p in self.all())
        raise NotFoundError(f"Ich kenne niemanden namens '{name}'. Bekannt sind: {known}.")

    def all(self) -> list[Person]:
        return [person_from_row(r) for r in self._db.all("SELECT * FROM persons ORDER BY name")]

    def members(self) -> list[FamilyMember]:
        """Alle Personen mit Status registriert / eingeladen / offen."""
        rows = self._db.all(
            """SELECT p.id, p.name, p.email IS NOT NULL AS registered,
                      EXISTS(SELECT 1 FROM invites i WHERE i.person_id = p.id AND i.used_at IS NULL
                             AND i.expires_at > ?) AS invited
               FROM persons p ORDER BY p.name""", (now(),))
        return [FamilyMember(r["id"], r["name"],
                             MemberStatus.REGISTERED if r["registered"]
                             else MemberStatus.INVITED if r["invited"] else MemberStatus.OPEN)
                for r in rows]

    def set_email(self, person_id: int, email: str | None) -> None:
        self._db.execute("UPDATE persons SET email = ? WHERE id = ?", (email, person_id))

    def set_gender(self, person_id: int, gender: str) -> None:
        self._db.execute("UPDATE persons SET gender = ? WHERE id = ?", (gender, person_id))

    def set_birthday(self, person_id: int, month_day: str | None) -> None:
        """Geburtstag als „MM-TT“ (ohne Jahr); None löscht ihn."""
        self._db.execute("UPDATE persons SET birthday = ? WHERE id = ?", (month_day, person_id))

    def birthdays(self) -> list[tuple[Person, str]]:
        """Alle bekannten Geburtstage: [(Person, „MM-TT“)]."""
        return [(person_from_row(r), r["birthday"])
                for r in self._db.all("SELECT * FROM persons WHERE birthday IS NOT NULL ORDER BY birthday, name")]

    def mark_seen(self, person_id: int, at: int, unless_since: int) -> None:
        """Merkt sich den Besuch – schreibt aber nur, wenn der letzte vor `unless_since` lag."""
        self._db.execute("UPDATE persons SET last_seen_at = ? WHERE id = ? AND COALESCE(last_seen_at, 0) < ?",
                         (at, person_id, unless_since))

    def absent(self, since: int) -> list[AbsentPerson]:
        """Personen mit Login, die seit `since` nicht da waren und seitdem auch keine Erinnerung bekamen."""
        rows = self._db.all(
            """SELECT *, COALESCE(last_seen_at, created_at) AS seen FROM persons
               WHERE email IS NOT NULL AND COALESCE(last_seen_at, created_at) <= ?
                 AND COALESCE(nudged_at, 0) <= ? ORDER BY name""", (since, since))
        return [AbsentPerson(person_from_row(r), r["seen"]) for r in rows]

    def mark_nudged(self, person_id: int, at: int) -> None:
        self._db.execute("UPDATE persons SET nudged_at = ? WHERE id = ?", (at, person_id))

    def delete(self, person_id: int) -> None:
        self._db.execute("DELETE FROM persons WHERE id = ?", (person_id,))
