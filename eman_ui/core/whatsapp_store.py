"""SQLite-backed storage for WhatsApp reminders, schedules, and privacy-safe execution history."""

from __future__ import annotations

import datetime as dt
import re
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

VALID_STATUSES = frozenset({"pending", "running", "completed", "failed", "cancelled", "unverified", "paused"})


@dataclass(frozen=True)
class WhatsAppReminder:
    id: int
    recipient: str
    note: str
    due_at: str
    status: str
    created_at: str
    updated_at: str
    fired_at: str


@dataclass(frozen=True)
class WhatsAppSchedule:
    id: int
    recipient: str
    message: str
    send_at: str
    status: str
    attempts: int
    last_error: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class WhatsAppHistoryItem:
    id: int
    action_type: str
    recipient: str
    status: str
    duration_ms: int
    detail: str
    created_at: str


def parse_reminder_datetime(
    text: str, now: dt.datetime | None = None
) -> tuple[dt.datetime | None, bool, str]:
    """Parse natural English/Roman-Urdu date/time expressions into a timezone-aware datetime.

    Returns (due_dt, is_ambiguous, reason).
    """
    ref = now or dt.datetime.now().astimezone()
    if ref.tzinfo is None:
        ref = ref.astimezone()
    low = " ".join((text or "").lower().split())
    if not low:
        return None, True, "Time ya date specify nahi ki gayi."

    # 1. Relative minutes/hours: "in 10 minutes", "10 minute baad"
    m_rel = re.search(r"\b(?:in\s+)?(\d{1,3})\s*(minute|minutes|min|mins|hour|hours|hr|hrs)\b", low)
    if m_rel:
        qty = int(m_rel.group(1))
        unit = m_rel.group(2)
        delta = dt.timedelta(hours=qty) if unit.startswith(("h",)) else dt.timedelta(minutes=qty)
        return (ref + delta).replace(second=0, microsecond=0), False, ""

    # 2. Explicit clock time: "at 6 PM", "6:30 pm", "18:00"
    m_time = re.search(r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?\b", low)
    has_tomorrow = any(tok in low for tok in ("tomorrow", "kal"))
    has_today = any(tok in low for tok in ("today", "aaj"))

    hour = 9
    minute = 0
    explicit_time = False
    ambiguous_ampm = False
    if m_time:
        raw_h = int(m_time.group(1))
        raw_m = int(m_time.group(2) or 0)
        ampm = (m_time.group(3) or "").replace(".", "")
        if 0 <= raw_h <= 23 and 0 <= raw_m <= 59:
            explicit_time = True
            if ampm == "pm" and raw_h < 12:
                hour = raw_h + 12
            elif ampm == "am" and raw_h == 12:
                hour = 0
            elif not ampm and 1 <= raw_h <= 12 and ":" not in m_time.group(0):
                # e.g., "at 6" without AM/PM when both could be plausible
                hour = raw_h
                ambiguous_ampm = True
            else:
                hour = raw_h
            minute = raw_m

    if not explicit_time and not has_tomorrow and not has_today:
        return None, True, "Exact time ya date clear nahi hai."

    target_date = ref.date() + dt.timedelta(days=1) if has_tomorrow else ref.date()
    due = dt.datetime(
        target_date.year,
        target_date.month,
        target_date.day,
        hour,
        minute,
        0,
        tzinfo=ref.tzinfo,
    )
    if not has_tomorrow and not has_today and explicit_time and due <= ref:
        # e.g. "at 6 PM" when it's already 7 PM -> roll to tomorrow unless ambiguous
        due = due + dt.timedelta(days=1)

    if ambiguous_ampm:
        return due, True, f"Kya aap {due.strftime('%I:%M %p')} ya {((due.hour + 12) % 24):02d}:{minute:02d} chahte hain?"
    if (has_tomorrow or has_today) and not explicit_time:
        return due, True, f"Kis waqt? (Default {due.strftime('%I:%M %p')} rakha ja sakta hai.)"
    return due, False, ""


class WhatsAppStore:
    """Thread-safe SQLite store for WhatsApp reminders, schedules, and audit history."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS whatsapp_reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    recipient TEXT NOT NULL,
                    note TEXT NOT NULL,
                    due_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    fired_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS whatsapp_schedules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    recipient TEXT NOT NULL,
                    message TEXT NOT NULL,
                    send_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS whatsapp_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    action_type TEXT NOT NULL,
                    recipient TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    detail TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )
            self._conn.commit()

    @staticmethod
    def _now_iso(now: dt.datetime | None = None) -> str:
        ref = now or dt.datetime.now().astimezone()
        if ref.tzinfo is None:
            ref = ref.astimezone()
        return ref.isoformat(timespec="seconds")

    @staticmethod
    def _to_reminder(row: sqlite3.Row) -> WhatsAppReminder:
        return WhatsAppReminder(
            id=int(row["id"]),
            recipient=str(row["recipient"]),
            note=str(row["note"]),
            due_at=str(row["due_at"]),
            status=str(row["status"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            fired_at=str(row["fired_at"]),
        )

    @staticmethod
    def _to_schedule(row: sqlite3.Row) -> WhatsAppSchedule:
        return WhatsAppSchedule(
            id=int(row["id"]),
            recipient=str(row["recipient"]),
            message=str(row["message"]),
            send_at=str(row["send_at"]),
            status=str(row["status"]),
            attempts=int(row["attempts"]),
            last_error=str(row["last_error"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _to_history(row: sqlite3.Row) -> WhatsAppHistoryItem:
        return WhatsAppHistoryItem(
            id=int(row["id"]),
            action_type=str(row["action_type"]),
            recipient=str(row["recipient"]),
            status=str(row["status"]),
            duration_ms=int(row["duration_ms"]),
            detail=str(row["detail"]),
            created_at=str(row["created_at"]),
        )

    # ------------------------------------------------------------------
    # Reminders
    # ------------------------------------------------------------------

    def add_reminder(self, recipient: str, note: str, due_at: dt.datetime) -> WhatsAppReminder:
        now = self._now_iso()
        due_iso = self._now_iso(due_at)
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO whatsapp_reminders (recipient, note, due_at, status, created_at, updated_at)
                VALUES (?, ?, ?, 'pending', ?, ?)
                """,
                (recipient.strip(), note.strip(), due_iso, now, now),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM whatsapp_reminders WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
        return self._to_reminder(row)

    def list_reminders(self, status: str | None = None, limit: int = 50) -> list[WhatsAppReminder]:
        sql = "SELECT * FROM whatsapp_reminders"
        params: list[object] = []
        if status:
            sql += " WHERE status = ?"
            params.append(status)
        sql += " ORDER BY due_at ASC, id ASC LIMIT ?"
        params.append(max(1, int(limit)))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._to_reminder(r) for r in rows]

    def cancel_reminder(self, reminder_id: int | None = None) -> WhatsAppReminder | None:
        """Cancel a specific reminder or the most recently created pending reminder."""
        now = self._now_iso()
        with self._lock:
            if reminder_id is None:
                row = self._conn.execute(
                    "SELECT * FROM whatsapp_reminders WHERE status = 'pending' ORDER BY id DESC LIMIT 1"
                ).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT * FROM whatsapp_reminders WHERE id = ?", (reminder_id,)
                ).fetchone()
            if row is None:
                return None
            rid = int(row["id"])
            self._conn.execute(
                "UPDATE whatsapp_reminders SET status = 'cancelled', updated_at = ? WHERE id = ?",
                (now, rid),
            )
            self._conn.commit()
            updated = self._conn.execute("SELECT * FROM whatsapp_reminders WHERE id = ?", (rid,)).fetchone()
        return self._to_reminder(updated)

    def claim_due_reminders(self, now: dt.datetime | None = None) -> list[WhatsAppReminder]:
        """Atomically mark due pending reminders as completed so they never fire twice."""
        ref = now or dt.datetime.now().astimezone()
        if ref.tzinfo is None:
            ref = ref.astimezone()
        now_iso = self._now_iso(ref)
        claimed: list[WhatsAppReminder] = []
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM whatsapp_reminders WHERE status = 'pending' ORDER BY due_at ASC"
            ).fetchall()
            for row in rows:
                try:
                    due = dt.datetime.fromisoformat(str(row["due_at"]))
                    if due.tzinfo is None:
                        due = due.astimezone()
                except ValueError:
                    continue
                if due <= ref:
                    rid = int(row["id"])
                    cur = self._conn.execute(
                        """
                        UPDATE whatsapp_reminders
                        SET status = 'completed', fired_at = ?, updated_at = ?
                        WHERE id = ? AND status = 'pending'
                        """,
                        (now_iso, now_iso, rid),
                    )
                    if cur.rowcount == 1:
                        updated = self._conn.execute(
                            "SELECT * FROM whatsapp_reminders WHERE id = ?", (rid,)
                        ).fetchone()
                        claimed.append(self._to_reminder(updated))
            self._conn.commit()
        return claimed

    # ------------------------------------------------------------------
    # Scheduled Messages
    # ------------------------------------------------------------------

    def add_schedule(self, recipient: str, message: str, send_at: dt.datetime) -> WhatsAppSchedule:
        now = self._now_iso()
        send_iso = self._now_iso(send_at)
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO whatsapp_schedules (recipient, message, send_at, status, created_at, updated_at)
                VALUES (?, ?, ?, 'pending', ?, ?)
                """,
                (recipient.strip(), message.strip(), send_iso, now, now),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM whatsapp_schedules WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
        return self._to_schedule(row)

    def list_schedules(self, status: str | None = None, limit: int = 50) -> list[WhatsAppSchedule]:
        sql = "SELECT * FROM whatsapp_schedules"
        params: list[object] = []
        if status:
            sql += " WHERE status = ?"
            params.append(status)
        sql += " ORDER BY send_at ASC, id ASC LIMIT ?"
        params.append(max(1, int(limit)))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._to_schedule(r) for r in rows]

    def update_schedule_status(self, schedule_id: int, status: str, last_error: str = "") -> bool:
        safe = status if status in VALID_STATUSES else "failed"
        now = self._now_iso()
        with self._lock:
            cur = self._conn.execute(
                "UPDATE whatsapp_schedules SET status = ?, last_error = ?, updated_at = ? WHERE id = ?",
                (safe, last_error[:240], now, schedule_id),
            )
            self._conn.commit()
        return cur.rowcount > 0

    def claim_due_schedules(self, now: dt.datetime | None = None) -> list[WhatsAppSchedule]:
        """Atomically transition due pending schedules to 'running' (never re-claims running/unverified)."""
        ref = now or dt.datetime.now().astimezone()
        if ref.tzinfo is None:
            ref = ref.astimezone()
        now_iso = self._now_iso(ref)
        claimed: list[WhatsAppSchedule] = []
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM whatsapp_schedules WHERE status = 'pending' ORDER BY send_at ASC"
            ).fetchall()
            for row in rows:
                try:
                    send_dt = dt.datetime.fromisoformat(str(row["send_at"]))
                    if send_dt.tzinfo is None:
                        send_dt = send_dt.astimezone()
                except ValueError:
                    continue
                if send_dt <= ref:
                    sid = int(row["id"])
                    cur = self._conn.execute(
                        """
                        UPDATE whatsapp_schedules
                        SET status = 'running', attempts = attempts + 1, updated_at = ?
                        WHERE id = ? AND status = 'pending'
                        """,
                        (now_iso, sid),
                    )
                    if cur.rowcount == 1:
                        updated = self._conn.execute(
                            "SELECT * FROM whatsapp_schedules WHERE id = ?", (sid,)
                        ).fetchone()
                        claimed.append(self._to_schedule(updated))
            self._conn.commit()
        return claimed

    # ------------------------------------------------------------------
    # Privacy-conscious execution history (no message bodies stored)
    # ------------------------------------------------------------------

    def log_history(
        self,
        action_type: str,
        status: str,
        recipient: str = "",
        duration_ms: int = 0,
        detail: str = "",
    ) -> WhatsAppHistoryItem:
        safe = status if status in VALID_STATUSES else "failed"
        now = self._now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO whatsapp_history (action_type, recipient, status, duration_ms, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (action_type[:64], recipient[:80], safe, max(0, int(duration_ms)), detail[:200], now),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM whatsapp_history WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
        return self._to_history(row)

    def list_history(self, limit: int = 30) -> list[WhatsAppHistoryItem]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM whatsapp_history ORDER BY id DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        return [self._to_history(r) for r in rows]

    def __enter__(self) -> WhatsAppStore:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None  # type: ignore[assignment]
