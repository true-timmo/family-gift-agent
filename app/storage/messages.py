from ..domain.models import Message, MessageKind
from .database import Database, now


class MessageRepository:
    def __init__(self, db: Database):
        self._db = db

    def add(self, recipient_id: int, sender_id: int, wish_id: int, kind: MessageKind, text: str) -> None:
        self._db.execute("INSERT INTO messages (recipient_id, sender_id, wish_id, kind, text, created_at) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (recipient_id, sender_id, wish_id, str(kind), text, now()))

    def take_for(self, recipient_id: int) -> list[Message]:
        """Alle Nachrichten an eine Person, älteste zuerst – und gleich gelöscht (im Aufrufer: Transaktion)."""
        rows = self._db.all(
            """SELECT m.kind, m.text, m.wish_id, s.name AS sender_name, w.title, w.deleted_at, p.name AS person_name
               FROM messages m JOIN persons s ON s.id = m.sender_id JOIN wishes w ON w.id = m.wish_id
               JOIN persons p ON p.id = w.person_id
               WHERE m.recipient_id = ? ORDER BY m.id""", (recipient_id,))
        self._db.execute("DELETE FROM messages WHERE recipient_id = ?", (recipient_id,))
        return [Message(MessageKind(r["kind"]), r["sender_name"], r["wish_id"], r["title"], r["person_name"],
                        r["text"], wish_deleted=r["deleted_at"] is not None) for r in rows]

    def delete_all_for(self, person_id: int) -> None:
        """Beim Entfernen einer Person: alles von ihr, an sie und zu ihren Wünschen."""
        self._db.execute("""DELETE FROM messages WHERE recipient_id = ? OR sender_id = ?
                            OR wish_id IN (SELECT id FROM wishes WHERE person_id = ?)""",
                         (person_id, person_id, person_id))
