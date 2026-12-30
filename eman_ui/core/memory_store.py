"""SQLite-backed persistent memory store for user-approved facts, preferences, and notes."""

from __future__ import annotations

import datetime as dt
import re
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

_TOKEN_RE = re.compile(r"[\w\u0600-\u06FF\u0900-\u097F]{2,}", re.UNICODE)


@dataclass(frozen=True)
class MemoryItem:
    """Single persisted user-approved memory or structured note."""

    id: int
    kind: str  # "fact" | "preference" | "note" | "task"
    content: str
    tags: str
    created_at: str
    updated_at: str


class MemoryStore:
    """Thread-safe SQLite store for memories with relevance-based retrieval."""

    VALID_KINDS = frozenset({"fact", "preference", "note", "task"})

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL DEFAULT 'note',
                    content TEXT NOT NULL,
                    tags TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            self._conn.commit()

    @staticmethod
    def _now_iso() -> str:
        return dt.datetime.now().astimezone().isoformat(timespec="seconds")

    @staticmethod
    def _row_to_item(row: sqlite3.Row) -> MemoryItem:
        return MemoryItem(
            id=int(row["id"]),
            kind=str(row["kind"]),
            content=str(row["content"]),
            tags=str(row["tags"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def add_memory(self, content: str, kind: str = "note", tags: str = "") -> MemoryItem:
        clean = " ".join(content.split()).strip()
        if not clean:
            raise ValueError("Memory content cannot be empty.")
        safe_kind = kind if kind in self.VALID_KINDS else "note"
        now = self._now_iso()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO memories (kind, content, tags, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (safe_kind, clean, tags.strip(), now, now),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM memories WHERE id = ?", (cur.lastrowid,)).fetchone()
        return self._row_to_item(row)

    def list_memories(self, kind: str | None = None, query: str = "", limit: int = 200) -> list[MemoryItem]:
        sql = "SELECT * FROM memories"
        clauses: list[str] = []
        params: list[object] = []
        if kind and kind in self.VALID_KINDS:
            clauses.append("kind = ?")
            params.append(kind)
        q = query.strip()
        if q:
            clauses.append("(content LIKE ? OR tags LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like])
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(max(1, int(limit)))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_item(r) for r in rows]

    def update_memory(self, memory_id: int, content: str, kind: str | None = None) -> bool:
        clean = " ".join(content.split()).strip()
        if not clean:
            return False
        now = self._now_iso()
        with self._lock:
            if kind and kind in self.VALID_KINDS:
                cur = self._conn.execute(
                    "UPDATE memories SET content = ?, kind = ?, updated_at = ? WHERE id = ?",
                    (clean, kind, now, memory_id),
                )
            else:
                cur = self._conn.execute(
                    "UPDATE memories SET content = ?, updated_at = ? WHERE id = ?",
                    (clean, now, memory_id),
                )
            self._conn.commit()
            return cur.rowcount > 0

    def delete_memory(self, memory_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def clear_all(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM memories")
            self._conn.commit()

    def retrieve_relevant(self, query: str, limit: int = 5) -> list[MemoryItem]:
        """Return only the most relevant memories for `query` instead of dumping all stored data."""
        tokens = {t.casefold() for t in _TOKEN_RE.findall(query) if len(t) >= 3}
        if not tokens:
            return []
        all_items = self.list_memories(limit=500)
        scored: list[tuple[int, int, MemoryItem]] = []
        for item in all_items:
            haystack = f"{item.content} {item.tags} {item.kind}".casefold()
            item_tokens = set(_TOKEN_RE.findall(haystack))
            overlap = len(tokens & item_tokens)
            substring_hits = sum(1 for tok in tokens if tok in haystack)
            score = overlap * 2 + substring_hits
            if score > 0:
                scored.append((score, item.id, item))
        scored.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
        return [entry[2] for entry in scored[: max(1, limit)]]

    def __enter__(self) -> MemoryStore:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None  # type: ignore[assignment]
