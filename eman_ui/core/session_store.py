"""Per-session JSON chat storage with safe migration, atomic writes, and search."""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import shutil
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from core.chat_store import ChatMessage
from core.strings_en import tr_key

_LOGGER = logging.getLogger("eman.session_store")


def _now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.stem}_", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


@dataclass
class ChatSession:
    """Single conversation session persisted in chat_sessions/<id>.json."""

    id: str
    title: str
    created_at: str
    updated_at: str
    messages: list[ChatMessage] = field(default_factory=list)


class ChatSessionStore:
    """Manages up to 200 listed chat sessions in `chat_sessions/` with safe migration."""

    MAX_LISTED_SESSIONS = 200
    MAX_DISPLAY_MESSAGES = 200

    def __init__(
        self,
        sessions_dir: Path,
        legacy_history_path: Path | None = None,
    ) -> None:
        self._dir = Path(sessions_dir)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._legacy_path = Path(legacy_history_path) if legacy_history_path else None
        self._sessions: dict[str, ChatSession] = {}
        self._active_id: str = ""
        self._persisted_ids: set[str] = set()

        self._migrate_legacy_if_needed()
        self._load_all()
        if not self._sessions:
            self.new_session(activate=True)
        else:
            ordered = self.list_sessions()
            self._active_id = ordered[0].id if ordered else ""

    @property
    def active_session(self) -> ChatSession:
        sess = self._sessions.get(self._active_id)
        if sess is None:
            return self.new_session(activate=True)
        return sess

    @property
    def active_session_id(self) -> str:
        return self.active_session.id

    def new_session(self, activate: bool = True) -> ChatSession:
        """Create a new empty session (not written to disk until its first message)."""
        now = _now_iso()
        sid = uuid.uuid4().hex[:12]
        sess = ChatSession(id=sid, title="New chat", created_at=now, updated_at=now, messages=[])
        self._sessions[sid] = sess
        if activate:
            self._active_id = sid
        return sess

    def _migrate_legacy_if_needed(self) -> None:
        if self._legacy_path is None or not self._legacy_path.exists():
            return
        if any(self._dir.glob("*.json")):
            return
        bak_path = Path(f"{self._legacy_path}.bak")
        try:
            if not bak_path.exists():
                shutil.copy2(self._legacy_path, bak_path)
            raw = json.loads(self._legacy_path.read_text(encoding="utf-8"))
            if not isinstance(raw, list) or not raw:
                return
            msgs: list[ChatMessage] = []
            for item in raw[-self.MAX_DISPLAY_MESSAGES :]:
                if isinstance(item, dict) and "sender" in item and "text" in item:
                    msgs.append(
                        ChatMessage(
                            sender=str(item["sender"]),
                            text=str(item["text"]),
                            language=str(item.get("language", tr_key("lang.name.english"))),
                            is_online=bool(item.get("is_online", False)),
                            input_source=str(item.get("input_source", "typed")),
                        )
                    )
            if not msgs:
                return
            now = _now_iso()
            sid = uuid.uuid4().hex[:12]
            sess = ChatSession(
                id=sid,
                title=tr_key("chat.v3.previous_session"),
                created_at=now,
                updated_at=now,
                messages=msgs,
            )
            self._save_session(sess)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("Legacy chat migration skipped (%s)", exc)

    def _load_all(self) -> None:
        self._sessions.clear()
        self._persisted_ids.clear()
        for path in self._dir.glob("*.json"):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict) or "id" not in raw:
                    raise ValueError("Missing session id")
                msgs: list[ChatMessage] = []
                for item in raw.get("messages", []):
                    if isinstance(item, dict) and "sender" in item and "text" in item:
                        msgs.append(
                            ChatMessage(
                                sender=str(item["sender"]),
                                text=str(item["text"]),
                                language=str(item.get("language", tr_key("lang.name.english"))),
                                is_online=bool(item.get("is_online", False)),
                                input_source=str(item.get("input_source", "typed")),
                            )
                        )
                sid = str(raw["id"])
                sess = ChatSession(
                    id=sid,
                    title=str(raw.get("title") or "Untitled"),
                    created_at=str(raw.get("created_at") or _now_iso()),
                    updated_at=str(raw.get("updated_at") or _now_iso()),
                    messages=msgs,
                )
                self._sessions[sid] = sess
                self._persisted_ids.add(sid)
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning("Skipping corrupt session file %s: %s", path.name, exc)

    def _save_session(self, sess: ChatSession) -> None:
        payload = {
            "id": sess.id,
            "title": sess.title,
            "created_at": sess.created_at,
            "updated_at": sess.updated_at,
            "messages": [asdict(m) for m in sess.messages],
        }
        _atomic_write_json(self._dir / f"{sess.id}.json", payload)
        self._persisted_ids.add(sess.id)

    def list_sessions(self, limit: int = MAX_LISTED_SESSIONS) -> list[ChatSession]:
        """Return persisted sessions (plus active if populated) sorted newest-first."""
        items = [s for s in self._sessions.values() if s.id in self._persisted_ids or s.messages]
        items.sort(key=lambda s: s.updated_at, reverse=True)
        return items[: max(1, int(limit))]

    def search_sessions(self, query: str, limit: int = MAX_LISTED_SESSIONS) -> list[ChatSession]:
        """Case-insensitive substring search across session titles and messages."""
        q = query.strip().casefold()
        all_sessions = self.list_sessions(limit=limit)
        if not q:
            return all_sessions
        out: list[ChatSession] = []
        for sess in all_sessions:
            if q in sess.title.casefold() or any(q in m.text.casefold() for m in sess.messages):
                out.append(sess)
        return out

    def get_session(self, session_id: str) -> ChatSession | None:
        return self._sessions.get(session_id)

    def open_session(self, session_id: str) -> ChatSession | None:
        sess = self._sessions.get(session_id)
        if sess is None:
            return None
        self._active_id = sid = sess.id
        _ = sid
        return sess

    def append_message(
        self,
        sender: str,
        text: str,
        language: str,
        is_online: bool,
        *,
        input_source: str = "typed",
        session_id: str | None = None,
    ) -> ChatMessage:
        """Append a message to `session_id` (or active session) and persist atomically."""
        target_id = session_id or self.active_session_id
        sess = self._sessions.get(target_id)
        if sess is None:
            sess = self.new_session(activate=False)
            sess.id = target_id
            self._sessions[target_id] = sess

        msg = ChatMessage(
            sender=sender,
            text=text,
            language=language,
            is_online=is_online,
            input_source=input_source if input_source in {"typed", "voice"} else "typed",
        )
        if sender == "user" and (not sess.messages or sess.title == "New chat"):
            clean_title = " ".join(text.split()).strip()
            if clean_title:
                sess.title = (clean_title[:39] + "…") if len(clean_title) > 40 else clean_title
        sess.messages.append(msg)
        sess.updated_at = _now_iso()
        self._save_session(sess)
        return msg

    def rename_session(self, session_id: str, new_title: str) -> bool:
        clean = " ".join(new_title.split()).strip()
        sess = self._sessions.get(session_id)
        if not clean or sess is None:
            return False
        sess.title = clean[:80]
        sess.updated_at = _now_iso()
        if sess.id in self._persisted_ids or sess.messages:
            self._save_session(sess)
        return True

    def delete_session(self, session_id: str) -> bool:
        sess = self._sessions.pop(session_id, None)
        self._persisted_ids.discard(session_id)
        path = self._dir / f"{session_id}.json"
        try:
            if path.exists():
                path.unlink()
        except OSError as exc:
            _LOGGER.warning("Could not delete session %s: %s", session_id, exc)
            return False
        if self._active_id == session_id:
            remaining = self.list_sessions()
            if remaining:
                self._active_id = remaining[0].id
            else:
                self.new_session(activate=True)
        return sess is not None

    def recent_context(self, limit: int = 10, session_id: str | None = None) -> list[dict[str, str]]:
        """Return only the active (or specified) session's last `limit` unique messages."""
        sess = self._sessions.get(session_id or self.active_session_id)
        if sess is None:
            return []
        ctx: list[dict[str, str]] = []
        for msg in sess.messages[-limit:]:
            role = "user" if msg.sender == "user" else "model"
            text = msg.text.strip()
            if not text:
                continue
            if ctx and ctx[-1]["role"] == role and ctx[-1]["text"] == text:
                continue
            ctx.append({"role": role, "text": text})
        return ctx
