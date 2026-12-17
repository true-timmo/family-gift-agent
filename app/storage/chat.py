import json

from .database import Database, now


class ChatRepository:
    """Chatverlauf je Person – Rollen 'user' und 'assistant' im Format der Chat-API.

    Zu Antworten des Assistenten steht dabei, welche Änderungs-Tools wirklich liefen (actions). Das Modell bekommt
    sie im Verlauf wieder zu sehen – sonst lernt es aus alten Antworten, dass „Erledigt ✅“ ohne Tool genügt.
    """

    def __init__(self, db: Database):
        self._db = db

    def add(self, person_id: int, role: str, content: str, actions: list[dict] | None = None) -> None:
        self._db.execute("INSERT INTO chat_messages (person_id, role, content, created_at, actions) VALUES (?, ?, ?, ?, ?)",
                         (person_id, role, content, now(), json.dumps(actions, ensure_ascii=False) if actions else None))

    def recent(self, person_id: int, limit: int = 20) -> list[dict[str, str]]:
        """Für die Anzeige: nur Rolle und Text."""
        return [{"role": m["role"], "content": m["content"]} for m in self.context(person_id, limit)]

    def context(self, person_id: int, limit: int = 20) -> list[dict]:
        """Für das Modell: zusätzlich die ausgeführten Aktionen (Liste, ggf. leer)."""
        rows = self._db.all("SELECT role, content, actions FROM chat_messages WHERE person_id = ? ORDER BY id DESC LIMIT ?",
                            (person_id, limit))
        return [{"role": r["role"], "content": r["content"], "actions": json.loads(r["actions"]) if r["actions"] else []}
                for r in reversed(rows)]

    def clear(self, person_id: int) -> None:
        self._db.execute("DELETE FROM chat_messages WHERE person_id = ?", (person_id,))
