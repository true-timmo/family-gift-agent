"""SQLite-Verbindung, Schema und Transaktionen."""
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Iterator

DAY = 86400

SCHEMA = """
CREATE TABLE IF NOT EXISTS persons (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE COLLATE NOCASE,   -- zugleich der Login-Name
    email       TEXT,                                  -- NULL = kein eigener Login (z.B. Kinder)
    created_at  INTEGER NOT NULL
);

-- Einmal-Codes für die Anmeldung. Mehrere je Name dürfen gleichzeitig gelten (jeder 10 Minuten) –
-- so funktioniert jede Mail, egal welche zuerst ankommt. Nach der Anmeldung werden alle gelöscht.
CREATE TABLE IF NOT EXISTS login_codes (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL COLLATE NOCASE,
    email       TEXT NOT NULL,
    code_hash   TEXT NOT NULL,
    link_hash   TEXT,                                  -- Knopf „Jetzt anmelden“ in derselben Mail
    expires_at  INTEGER NOT NULL,
    attempts    INTEGER NOT NULL DEFAULT 0,
    register    INTEGER NOT NULL DEFAULT 0            -- 1 = legt nach Bestätigung Person/Mail an
);
CREATE INDEX IF NOT EXISTS login_codes_name ON login_codes (name);

-- Einladungen per Mail: einmal verwendbar, befristet. Name und Mail legt der Einladende fest.
-- Pro Person gibt es höchstens eine offene Einladung.
CREATE TABLE IF NOT EXISTS invites (
    token_hash  TEXT PRIMARY KEY,
    person_id   INTEGER NOT NULL REFERENCES persons(id),
    email       TEXT NOT NULL,
    invited_by  INTEGER NOT NULL REFERENCES persons(id),
    created_at  INTEGER NOT NULL,
    expires_at  INTEGER NOT NULL,
    used_at     INTEGER
);

-- Versandprotokoll für das Mail-Limit
CREATE TABLE IF NOT EXISTS otp_sends (
    name        TEXT NOT NULL COLLATE NOCASE,
    sent_at     INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS wishes (
    id           INTEGER PRIMARY KEY,
    person_id    INTEGER NOT NULL REFERENCES persons(id),  -- wer sich das wünscht
    title        TEXT NOT NULL,
    description  TEXT,
    shop         TEXT,
    url          TEXT,
    price        TEXT,
    created_by   INTEGER NOT NULL REFERENCES persons(id),
    created_at   INTEGER NOT NULL,
    reserved_by  INTEGER REFERENCES persons(id),           -- wer es besorgt
    reserved_at  INTEGER,
    deleted_at   INTEGER                                    -- vom Wünschenden entfernt
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    person_id   INTEGER NOT NULL REFERENCES persons(id),
    expires_at  INTEGER NOT NULL
);

-- Verwandtschaft: person ist <kind> von relative (siehe domain/kinship.py). Nur gespeicherte Angaben,
-- alles Weitere wird abgeleitet.
CREATE TABLE IF NOT EXISTS relations (
    person_id    INTEGER NOT NULL REFERENCES persons(id),
    relative_id  INTEGER NOT NULL REFERENCES persons(id),
    kind         TEXT NOT NULL,
    created_by   INTEGER REFERENCES persons(id),
    created_at   INTEGER NOT NULL,
    PRIMARY KEY (person_id, relative_id, kind)
);

-- Persönliche API-Schlüssel für eigene KI-Assistenten (MCP). Gespeichert wird nur der Hash.
CREATE TABLE IF NOT EXISTS api_keys (
    token_hash    TEXT PRIMARY KEY,
    person_id     INTEGER NOT NULL REFERENCES persons(id),
    created_at    INTEGER NOT NULL,
    expires_at    INTEGER NOT NULL,
    last_used_at  INTEGER,
    revoked_at    INTEGER
);

-- Passkeys (Face ID & Co.): je Gerät ein öffentlicher Schlüssel; der geheime bleibt auf dem Gerät
CREATE TABLE IF NOT EXISTS passkeys (
    credential_id  TEXT PRIMARY KEY,                     -- base64url
    person_id      INTEGER NOT NULL REFERENCES persons(id),
    public_key     BLOB NOT NULL,
    sign_count     INTEGER NOT NULL DEFAULT 0,
    device         TEXT,                                  -- z.B. „iPhone“ (nur zur Anzeige)
    created_at     INTEGER NOT NULL,
    last_used_at   INTEGER
);

CREATE TABLE IF NOT EXISTS passkey_challenges (
    challenge   TEXT PRIMARY KEY,                         -- base64url
    purpose     TEXT NOT NULL,                            -- 'register' | 'login'
    person_id   INTEGER,                                  -- register: wer; login: erwartete Person oder NULL
    expires_at  INTEGER NOT NULL
);

-- Einmal-Nachrichten (Rückfragen zu Wünschen und Antworten darauf): werden beim nächsten Zugriff der
-- Empfängerin in der App oder über ihre eigene KI (MCP) angezeigt und dabei gelöscht – einen Verlauf gibt es bewusst nicht.
CREATE TABLE IF NOT EXISTS messages (
    id            INTEGER PRIMARY KEY,
    recipient_id  INTEGER NOT NULL REFERENCES persons(id),
    sender_id     INTEGER NOT NULL REFERENCES persons(id),
    wish_id       INTEGER NOT NULL REFERENCES wishes(id),
    kind          TEXT NOT NULL,                          -- 'rueckfrage' | 'antwort'
    text          TEXT NOT NULL,
    created_at    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_recipient ON messages (recipient_id);

CREATE TABLE IF NOT EXISTS chat_messages (
    id          INTEGER PRIMARY KEY,
    person_id   INTEGER NOT NULL REFERENCES persons(id),
    role        TEXT NOT NULL,          -- 'user' | 'assistant'
    content     TEXT NOT NULL,
    created_at  INTEGER NOT NULL
);
"""


def now() -> int:
    return int(time.time())


class Database:
    """Eine SQLite-Verbindung im Autocommit-Modus; mehrere Schritte bündelt `transaction()`."""

    def __init__(self, path: str):
        self._conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.executescript(SCHEMA)
        self._migrate()
        self._depth = 0

    # Spalten, die nach dem ersten Start dazukamen: (Tabelle, Spalte, Definition)
    _ADDED_COLUMNS = (
        ("persons", "gender", "TEXT"),                          # "w" / "m" / NULL
        ("wishes", "secret", "INTEGER NOT NULL DEFAULT 0"),    # 1 = Geheimtipp, die Person selbst sieht ihn nie
        ("api_keys", "reminded_at", "INTEGER"),                 # Erinnerung vor Ablauf verschickt
        ("persons", "last_seen_at", "INTEGER"),                 # zuletzt in der App oder per KI-Zugang aktiv
        ("persons", "nudged_at", "INTEGER"),                    # letzte „Schau mal wieder vorbei“-Mail
        ("persons", "birthday", "TEXT"),                        # Geburtstag als „MM-TT“, bewusst ohne Jahr
        ("chat_messages", "actions", "TEXT"),                   # JSON: Änderungs-Tools, die zu dieser Antwort liefen
    )
    # Füllt neue Spalten in bestehenden Datenbanken sinnvoll vor
    _BACKFILL = {
        # Wer schon da ist, gilt ab jetzt als gesehen – sonst bekämen beim ersten Start alle eine Erinnerung
        ("persons", "last_seen_at"): "UPDATE persons SET last_seen_at = CAST(strftime('%s','now') AS INTEGER)",
    }

    # Tabellen, die abgelöst wurden (Inhalt nur kurzlebig, darf weg)
    _DROPPED_TABLES = ("otp_codes",)                            # → login_codes (mehrere Codes je Name)

    def _migrate(self) -> None:
        """Ergänzt Spalten, die es in älteren Datenbanken noch nicht gibt, und räumt abgelöste Tabellen weg."""
        for table in self._DROPPED_TABLES:
            self._conn.execute(f"DROP TABLE IF EXISTS {table}")
        for table, column, definition in self._ADDED_COLUMNS:
            columns = {row["name"] for row in self._conn.execute(f"PRAGMA table_info({table})")}
            if column not in columns:
                self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                if backfill := self._BACKFILL.get((table, column)):
                    self._conn.execute(backfill)
        # Früher blieben Reservierungen an entfernten Wünschen hängen – die Mail ging damals schon raus
        self._conn.execute("UPDATE wishes SET reserved_by = NULL, reserved_at = NULL "
                           "WHERE deleted_at IS NOT NULL AND reserved_by IS NOT NULL")

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        return self._conn.execute(sql, params)

    def one(self, sql: str, params: tuple = ()) -> sqlite3.Row | None:
        return self._conn.execute(sql, params).fetchone()

    def all(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        return self._conn.execute(sql, params).fetchall()

    def scalar(self, sql: str, params: tuple = ()) -> Any:
        return self._conn.execute(sql, params).fetchone()[0]

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Alles oder nichts. BEGIN IMMEDIATE sperrt sofort – so kann niemand dazwischen reservieren.

        Verschachtelte Aufrufe laufen in der äußeren Transaktion mit.
        """
        if self._depth:
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
            return
        self._conn.execute("BEGIN IMMEDIATE")
        self._depth = 1
        try:
            yield
            self._conn.execute("COMMIT")
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        finally:
            self._depth = 0
