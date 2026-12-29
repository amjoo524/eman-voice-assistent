"""Background WhatsApp Desktop UI automation controller with confirmation & verification."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Protocol

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None  # type: ignore[assignment]

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


def _build_whatsapp_logger(log_path: Path | None = None) -> logging.Logger:
    logger = logging.getLogger("eman.whatsapp")
    logger.setLevel(logging.INFO)
    if log_path is not None:
        target = str(log_path.resolve())
        already_attached = False
        for handler in list(logger.handlers):
            if getattr(handler, "_eman_wa_owned", False):
                if getattr(handler, "baseFilename", "") == target:
                    already_attached = True
                else:
                    logger.removeHandler(handler)
                    handler.close()
        if not already_attached:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                handler = logging.FileHandler(log_path, encoding="utf-8")
                handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] [WA] %(message)s"))
                handler._eman_wa_owned = True  # type: ignore[attr-defined]
                logger.addHandler(handler)
            except OSError:
                pass
    return logger


def _close_whatsapp_log_handlers() -> None:
    logger = logging.getLogger("eman.whatsapp")
    for handler in list(logger.handlers):
        if getattr(handler, "_eman_wa_owned", False):
            logger.removeHandler(handler)
            handler.close()


def _is_whatsapp_process_running() -> bool:
    if psutil is None:
        return False
    try:
        for proc in psutil.process_iter(["name"]):
            pname = str(proc.info.get("name") or "").lower()
            if pname in {"whatsapp.exe", "whatsappdesktop.exe"} or "whatsapp" in pname:
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


@contextmanager
def _com_apartment() -> Iterator[None]:
    """Initialize COM on worker threads before pywinauto/UIA calls."""
    co_uninit = None
    try:
        import comtypes  # type: ignore

        comtypes.CoInitialize()
        co_uninit = comtypes.CoUninitialize
    except Exception:  # noqa: BLE001
        try:
            import pythoncom  # type: ignore

            pythoncom.CoInitialize()
            co_uninit = pythoncom.CoUninitialize
        except Exception:  # noqa: BLE001
            pass
    try:
        yield
    finally:
        if co_uninit is not None:
            try:
                co_uninit()
            except Exception:  # noqa: BLE001
                pass


class WhatsAppAutomationError(RuntimeError):
    """Raised when WhatsApp Desktop cannot be reached or verified safely."""


class WhatsAppBackend(Protocol):
    """Accessible UI automation interface for WhatsApp Desktop."""

    def ensure_ready(self) -> None:
        """Ensure WhatsApp Desktop is installed, open, and logged in."""

    def find_matching_chats(self, recipient: str) -> list[str]:
        """Search for `recipient` and return matching chat titles."""

    def open_chat_and_stage_message(self, contact_name: str, message: str) -> str:
        """Open `contact_name`, verify chat header, type `message` into compose box, and read it back."""

    def send_staged_message(self, expected_contact: str, expected_message: str) -> None:
        """Verify staged chat & compose text, send it, and verify compose box cleared."""

    def clear_staged_message(self) -> None:
        """Clear any unsent draft from the compose box."""


def summarize_whatsapp_messages(items: list[dict[str, Any]]) -> str:
    """Build a concise, factual summary of retrieved WhatsApp messages without inventing details."""
    if not items:
        return "Koi accessible WhatsApp messages nahi mile."

    questions: list[str] = []
    commitments: list[str] = []
    highlights: list[str] = []
    time_re = re.compile(
        r"\b(?:\d{1,2}:\d{2}|\d{1,2}\s*(?:am|pm)|tomorrow|today|kal|aaj|monday|tuesday|wednesday|thursday|friday|saturday|sunday|meeting|call|deadline)\b",
        re.IGNORECASE,
    )

    for item in items[:15]:
        chat = str(item.get("chat") or item.get("sender") or "Unknown").strip()
        sender = str(item.get("sender") or "").strip()
        text = " ".join(str(item.get("text") or item.get("preview") or "").split())
        if not text:
            continue
        who = f"{chat} ({sender})" if sender and sender.lower() != chat.lower() else chat
        highlights.append(f"- {who}: {text[:160]}")
        if "?" in text:
            questions.append(f"- {who}: {text[:140]}")
        if time_re.search(text):
            commitments.append(f"- {who}: {text[:140]}")

    if not highlights:
        return "Messages ka readable text UI se extract nahi ho saka."

    parts = [f"Summary ({len(highlights)} messages):"]
    parts.extend(highlights[:6])
    if questions:
        parts.append("Questions:")
        parts.extend(questions[:3])
    if commitments:
        parts.append("Dates / Commitments / Follow-ups:")
        parts.extend(commitments[:3])
    return "\n".join(parts)


class PyWinAutoWhatsAppBackend:
    """Windows UIA automation backend using pywinauto (no fixed screen coordinates)."""

    WINDOW_TITLE_RE = r".*[Ww]hats[Aa]pp.*"
    _EXCLUDED_WINDOW_TOKENS = (
        "google chrome",
        "microsoft edge",
        "microsoft\u200b edge",
        "mozilla firefox",
        "visual studio code",
        "eman ai",
        "brave",
        "opera",
    )

    @classmethod
    def _window_title(cls, w: Any) -> str:
        return cls._safe_name(w) or cls._safe_text(w)

    @classmethod
    def _find_whatsapp_hwnds(cls) -> list[tuple[int, int, int, str, bool]]:
        """Fast Win32 EnumWindows lookup (<5ms) returning sorted (rank, len, hwnd, title, iconic)."""
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            own_pid = os.getpid()
            results: list[tuple[int, int, int, str, bool]] = []

            @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            def _enum_cb(hwnd: int, _lparam: int) -> bool:
                pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == own_pid:
                    return True
                is_iconic = bool(user32.IsIconic(hwnd))
                if not is_iconic and not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                if not is_iconic:
                    rect = wintypes.RECT()
                    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                        if (rect.right - rect.left) < 200 or (rect.bottom - rect.top) < 200:
                            return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value.strip()
                low = title.lower()
                if "whatsapp" not in low:
                    return True
                if any(tok in low for tok in cls._EXCLUDED_WINDOW_TOKENS):
                    return True
                rank = 0 if low == "whatsapp" else (1 if low.endswith("whatsapp") else 2)
                results.append((rank, len(title), int(hwnd), title, is_iconic))
                return True

            user32.EnumWindows(_enum_cb, 0)
            results.sort(key=lambda item: (item[0], item[1]))
            return results
        except Exception as exc:  # noqa: BLE001
            logging.getLogger("eman.whatsapp").warning("EnumWindows failed: %s", type(exc).__name__)
            return []

    @classmethod
    def _pick_desktop_window(cls, desktop: Any = None) -> tuple[Any | None, list[str]]:
        _ = desktop
        logger = logging.getLogger("eman.whatsapp")
        # Use Win32 EnumWindows + handle connect only; never call desktop.windows(visible_only=False)
        # which can block on unrelated or hung windows across the desktop.
        hwnds = cls._find_whatsapp_hwnds()
        seen_titles = [title for _, _, _, title, _ in hwnds]
        if hwnds:
            best_rank, _, best_hwnd, best_title, best_iconic = hwnds[0]
            try:
                from pywinauto import Application  # type: ignore

                win = Application(backend="uia").connect(handle=best_hwnd).window(handle=best_hwnd)
                logger.info(
                    "window_detect hit=win32 hwnd=%s title=%r rank=%d iconic=%s",
                    best_hwnd, best_title, best_rank, best_iconic,
                )
                return win, seen_titles
            except Exception:  # noqa: BLE001
                logger.exception("window_detect win32 connect failed hwnd=%s", best_hwnd)
        return None, seen_titles

    def _connect_window(self, cancel_event: threading.Event | None = None) -> Any:
        logger = logging.getLogger("eman.whatsapp")
        t0 = time.monotonic()
        try:
            import pywinauto  # noqa: F401
        except ImportError as exc:
            raise WhatsAppAutomationError(
                "WhatsApp automation requires 'pywinauto'. Install it with: pip install pywinauto"
            ) from exc

        win, seen = self._pick_desktop_window()
        launched = False
        retries = 0
        proc_running = _is_whatsapp_process_running()
        if win is None:
            # Even if a background/UWP WhatsApp process exists with no window,
            # activating whatsapp: brings up the existing app without duplicating it.
            try:
                os.startfile("whatsapp:")  # type: ignore[attr-defined]
                launched = True
                logger.info("window_detect activated whatsapp: proc_running=%s", proc_running)
            except OSError as exc:
                raise WhatsAppAutomationError(
                    "WhatsApp Desktop installed nahi mila ya launch nahi ho saka."
                ) from exc

            deadline = time.monotonic() + 12.0
            while time.monotonic() < deadline:
                if cancel_event is not None and cancel_event.is_set():
                    raise WhatsAppAutomationError("WhatsApp operation cancelled.")
                retries += 1
                time.sleep(0.5)
                win, seen = self._pick_desktop_window()
                if win is not None:
                    break

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        if win is None:
            logger.warning(
                "stage=window_detect elapsed_ms=%d launched=%s proc_running=%s retries=%d timeout=True seen=%s",
                elapsed_ms, launched, proc_running, retries, seen[:4],
            )
            seen_note = f" (dekhne ko mili windows: {', '.join(seen[:4])})" if seen else ""
            raise WhatsAppAutomationError(
                "WhatsApp Desktop window nahi mili."
                + seen_note
                + " Pehle WhatsApp Desktop app khol kar login karein."
            )

        logger.info(
            "stage=window_detect elapsed_ms=%d launched=%s proc_running=%s retries=%d timeout=False",
            elapsed_ms, launched, proc_running, retries,
        )
        try:
            if getattr(win, "is_minimized", None) and win.is_minimized():
                win.restore()
            win.set_focus()
        except Exception:  # noqa: BLE001
            pass
        return win

    @staticmethod
    def _safe_name(el: Any) -> str:
        try:
            return str(getattr(el.element_info, "name", "") or "").strip()
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def _safe_text(el: Any) -> str:
        try:
            return str(el.window_text() or "").strip()
        except Exception:  # noqa: BLE001
            return ""

    @classmethod
    def _safe_descendants(cls, win: Any, control_type: str, depth: int | None = None) -> list[Any]:
        _ = depth
        type_ids = {
            "Button": 50000,
            "Edit": 50004,
            "ListItem": 50007,
            "List": 50008,
            "Text": 50020,
            "DataItem": 50029,
            "Document": 50030,
        }
        tid = type_ids.get(control_type)
        if tid is not None:
            fast = cls._iter_fast_uia(win, tid, max_items=80)
            if fast:
                return fast
        try:
            return list(win.descendants(control_type=control_type))
        except Exception:  # noqa: BLE001
            return []

    @classmethod
    def _clear_and_type(cls, edit: Any, text: str) -> None:
        edit.set_focus()
        time.sleep(0.15)
        try:
            edit.set_edit_text("")
        except Exception:  # noqa: BLE001
            pass
        # Always select-all + backspace because WhatsApp WebView2/React drafts
        # can ignore set_edit_text("") silently.
        edit.type_keys("^a{BACKSPACE}")
        time.sleep(0.08)
        remaining = cls._safe_text(edit).lower()
        if remaining and not any(ph in remaining for ph in ("type a message", "search", "ask meta")):
            edit.type_keys("^a{DELETE}")
            time.sleep(0.08)
        if text:
            edit.type_keys(text, with_spaces=True)

    @classmethod
    def _is_search_edit(cls, edit: Any) -> bool:
        low = (cls._safe_text(edit) + " " + cls._safe_name(edit)).lower()
        return any(tok in low for tok in ("search", "talaash", "filter"))

    @classmethod
    def _same_element(cls, a: Any, b: Any) -> bool:
        if a is None or b is None:
            return False
        try:
            if a == b:
                return True
        except Exception:  # noqa: BLE001
            pass
        try:
            ra = getattr(a.element_info, "runtime_id", None)
            rb = getattr(b.element_info, "runtime_id", None)
            return bool(ra and rb and tuple(ra) == tuple(rb))
        except Exception:  # noqa: BLE001
            return False

    @classmethod
    def _find_search_box(cls, win: Any) -> Any:
        edits = cls._safe_descendants(win, "Edit")
        if not edits:
            return None
        for edit in edits:
            auto_id = ""
            try:
                auto_id = str(getattr(edit.element_info, "automation_id", "") or "").lower()
            except Exception:  # noqa: BLE001
                pass
            low = (cls._safe_text(edit) + " " + cls._safe_name(edit) + " " + auto_id).lower()
            if any(tok in low for tok in ("search", "chat", "talaash", "filter")):
                return edit
        # Fallback: when the search box already contains a previous query (e.g. "Hammad Raza"),
        # its accessible text changes to that query. The top-left Edit in WhatsApp is the search box.
        def _pos_key(el: Any) -> tuple[int, int]:
            try:
                r = el.rectangle()
                return (int(r.top), int(r.left))
            except Exception:  # noqa: BLE001
                return (99999, 99999)

        ordered = sorted(edits, key=_pos_key)
        return ordered[0]

    @classmethod
    def _find_compose_box(cls, win: Any, search_box: Any = None) -> Any:
        # Check both Edit and Document controls (WebView2 WhatsApp often exposes
        # the contenteditable compose area as Edit or Document).
        all_candidates: list[Any] = []
        for ctype in ("Edit", "Document"):
            for el in cls._safe_descendants(win, ctype):
                if cls._same_element(el, search_box) or cls._is_search_edit(el):
                    continue
                all_candidates.append(el)
        for el in all_candidates:
            name = cls._safe_name(el).lower()
            if any(tok in name for tok in ("type a message", "type message", "message", "write")):
                return el
        # Prefer Edit over Document when falling back by position.
        edit_candidates = [
            el for el in cls._safe_descendants(win, "Edit")
            if not cls._same_element(el, search_box) and not cls._is_search_edit(el)
        ]
        if edit_candidates:
            return edit_candidates[-1]
        return None

    def __init__(self) -> None:
        self._win: Any = None
        self._search_box: Any = None
        self._compose_box: Any = None
        self._contact_elements: dict[str, Any] = {}

    def _get_window(self, force_refresh: bool = False) -> Any:
        if not force_refresh and self._win is not None:
            try:
                _ = self._win.handle
                return self._win
            except Exception:  # noqa: BLE001
                self._win = None
        self._win = self._connect_window()
        return self._win

    def ensure_ready(self) -> None:
        win = self._get_window(force_refresh=True)
        self._contact_elements.clear()
        self._compose_box = None

        # When WhatsApp Desktop cold-starts, the window handle appears before the
        # chat list / search box finishes loading. Wait patiently up to ~18s.
        deadline = time.monotonic() + 18.0
        while True:
            self._search_box = self._find_search_box(win)
            if self._search_box is not None:
                return
            if time.monotonic() >= deadline:
                break
            time.sleep(1.0)
            win = self._get_window(force_refresh=True)

        for text_el in self._safe_descendants(win, "Text", depth=12):
            val = self._safe_text(text_el).lower()
            if "link with phone number" in val or "scan the qr" in val or "log in to whatsapp" in val:
                raise WhatsAppAutomationError("WhatsApp logged in nahi hai. Pehle QR code scan karke login karein.")
        edits_seen = [self._safe_name(e) or self._safe_text(e) or "(unnamed)" for e in self._safe_descendants(win, "Edit")[:5]]
        raise WhatsAppAutomationError(
            f"WhatsApp chat list ready nahi hai (Edits seen: {', '.join(edits_seen) or 'none'}). "
            "Login ya load check karein."
        )

    @staticmethod
    def _clean_contact_title(raw_title: str) -> str:
        """Strip WhatsApp chat-row timestamp, date, call status, and preview suffix."""
        first_line = raw_title.splitlines()[0].strip() if raw_title else ""
        if not first_line:
            return ""
        cleaned = re.sub(
            r"\s+(?:"
            r"\d{1,2}:\d{2}(?:\s*[ap]\.?m\.?)?"
            r"|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
            r"|\d{4}[/-]\d{1,2}[/-]\d{1,2}"
            r"|yesterday|today"
            r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday"
            r"|missed\s+(?:voice|video)\s+call"
            r")\b.*$",
            "",
            first_line,
            flags=re.IGNORECASE,
        ).strip(" ,.-")
        return cleaned or first_line

    @classmethod
    def _find_sidebar_lists(cls, win: Any, search_box: Any) -> list[Any]:
        """Walk up from search_box to find the local sidebar container (avoids scanning chat messages)."""
        node = search_box
        for _ in range(5):
            try:
                parent = node.parent()
            except Exception:  # noqa: BLE001
                break
            if parent is None:
                break
            try:
                lists = list(parent.children(control_type="List"))
            except Exception:  # noqa: BLE001
                lists = []
            if lists:
                return lists
            # Also check 1 level inside sibling panes
            try:
                children = list(parent.children())
            except Exception:  # noqa: BLE001
                children = []
            if len(children) >= 2:
                found: list[Any] = []
                for ch in children[:6]:
                    try:
                        found.extend(ch.children(control_type="List"))
                    except Exception:  # noqa: BLE001
                        pass
                if found:
                    return found
            node = parent
        return [win]

    @classmethod
    def _iter_fast_uia(cls, root: Any, control_type_id: int, max_items: int = 40) -> list[Any]:
        """Single-COM-call UIA FindAll (100x faster than pywinauto.descendants)."""
        try:
            from pywinauto.uia_defines import IUIA  # type: ignore
            from pywinauto.uia_element_info import UIAElementInfo  # type: ignore
            from pywinauto.controls.uiawrapper import UIAWrapper  # type: ignore

            iuia = IUIA()
            cond = iuia.iuia.CreatePropertyCondition(30003, control_type_id)  # UIA_ControlTypePropertyId
            arr = root.element_info.element.FindAll(4, cond)  # TreeScope_Subtree = 4
            out: list[Any] = []
            count = min(arr.Length, max_items) if arr is not None else 0
            for i in range(count):
                try:
                    info = UIAElementInfo(arr.GetElement(i))
                    out.append(UIAWrapper(info))
                except Exception:  # noqa: BLE001
                    continue
            return out
        except Exception:  # noqa: BLE001
            return []

    @staticmethod
    def _is_truncated_label(text: str) -> bool:
        stripped = text.strip()
        return stripped.endswith("...") or stripped.endswith("…")

    @classmethod
    def _extract_row_details(cls, item: Any) -> tuple[str, bool, str]:
        """Return (clean_name, is_truncated, phone_if_visible) from a sidebar row."""
        raw = cls._safe_name(item) or cls._safe_text(item)
        child_texts: list[str] = []
        if not raw:
            for t in cls._iter_fast_uia(item, 50020, max_items=6):
                txt = cls._safe_name(t) or cls._safe_text(t)
                if txt:
                    child_texts.append(txt)
            raw = " ".join(child_texts)
        else:
            # Check child Text elements briefly for any visible phone number
            for t in cls._iter_fast_uia(item, 50020, max_items=4):
                txt = cls._safe_name(t) or cls._safe_text(t)
                if txt:
                    child_texts.append(txt)

        clean = cls._clean_contact_title(raw)
        is_trunc = cls._is_truncated_label(clean) or cls._is_truncated_label(raw.splitlines()[0] if raw else "")
        phone = ""
        combined = " ".join([raw, *child_texts])
        m_phone = re.search(r"(?:\+\d{1,3}[\s-]?)?\b0?\d{3}[\s-]?\d{7}\b|\+\d[\d\s-]{7,15}", combined)
        if m_phone:
            phone = m_phone.group(0).strip()
        return clean, is_trunc, phone

    @staticmethod
    def _fold_contact_text(text: str) -> str:
        """Normalize styled/fullwidth Unicode fonts (e.g., Ｑａｉｍ -> qaim) via NFKC."""
        return unicodedata.normalize("NFKC", text or "").strip().casefold()

    @classmethod
    def _matches_recipient_label(cls, clean_name: str, is_truncated: bool, recipient: str) -> bool:
        """Match full names, styled/fullwidth Unicode fonts, spaced letters, and truncated labels."""
        c_low = cls._fold_contact_text(clean_name)
        q_low = cls._fold_contact_text(recipient)
        if not c_low or not q_low:
            return False
        if q_low in c_low:
            return True
        c_compact = re.sub(r"[\s.…]+", "", c_low)
        q_compact = re.sub(r"[\s.…]+", "", q_low)
        if q_compact and q_compact in c_compact:
            return True
        q_tokens = [t for t in q_low.split() if len(t) >= 2]
        if q_tokens and all(tok in c_low for tok in q_tokens):
            return True
        if is_truncated:
            prefix = c_low.rstrip(".… ").strip()
            prefix_compact = re.sub(r"[\s.…]+", "", prefix)
            if len(prefix) >= 3 and (q_low.startswith(prefix) or (q_tokens and q_tokens[0] in prefix.split())):
                return True
            if len(prefix_compact) >= 3 and q_compact.startswith(prefix_compact):
                return True
        return False

    @classmethod
    def _row_identity_key(cls, item: Any, phone: str, fallback_idx: int, clean_name: str) -> str:
        """Deduplicate using phone number or UIA contact/row ID; never merge by similar name alone."""
        if phone:
            digits = re.sub(r"\D", "", phone)
            if digits:
                return f"phone:{digits}"
        try:
            auto_id = str(getattr(item.element_info, "automation_id", "") or "").strip()
            if auto_id:
                return f"aid:{auto_id}"
        except Exception:  # noqa: BLE001
            pass
        # Walk up at most 2 levels to check if nested inside a ListItem/DataItem row
        node = item
        for _ in range(3):
            try:
                ctype = str(getattr(node.element_info, "control_type", "") or "")
                rid = getattr(node.element_info, "runtime_id", None)
                if ctype in {"ListItem", "DataItem"} and rid:
                    return f"rid:{tuple(rid)}"
                node = node.parent()
                if node is None:
                    break
            except Exception:  # noqa: BLE001
                break
        try:
            rid = getattr(item.element_info, "runtime_id", None)
            if rid:
                return f"rid:{tuple(rid)}"
        except Exception:  # noqa: BLE001
            pass
        return f"row:{fallback_idx}:{clean_name.lower()}"

    @staticmethod
    def _build_search_variants(recipient: str) -> list[str]:
        """Return deduplicated search fallbacks: original, lowercase, title-case, and spaced letters."""
        base = " ".join((recipient or "").split())
        if not base:
            return []
        spaced = " ".join(" ".join(word) for word in base.split())
        candidates = [base, base.lower(), base.title(), spaced]
        variants: list[str] = []
        seen: set[str] = set()
        for cand in candidates:
            if cand and cand not in seen:
                seen.add(cand)
                variants.append(cand)
        return variants

    def _scan_sidebar_once(
        self,
        win: Any,
        roots: list[Any],
        recipient: str,
        matches: list[str],
        seen_ids: set[str],
    ) -> int:
        skip_names = {"search", "chats", "contacts", "messages", "new chat", "close", "clear", "back", "settings", "status"}
        scanned_rows = 0
        for root in roots:
            for type_id, type_name in ((50007, "ListItem"), (50029, "DataItem"), (50000, "Button")):
                items = self._iter_fast_uia(root, type_id, max_items=40)
                if not items and root is not win:
                    try:
                        items = list(root.children(control_type=type_name))[:40]
                    except Exception:  # noqa: BLE001
                        items = []
                for item in items:
                    scanned_rows += 1
                    contact, is_trunc, phone = self._extract_row_details(item)
                    c_low = contact.lower()
                    if not contact or c_low in skip_names or c_low.startswith("search "):
                        continue
                    if self._matches_recipient_label(contact, is_trunc, recipient):
                        row_id = self._row_identity_key(item, phone, scanned_rows, contact)
                        if row_id in seen_ids:
                            continue
                        seen_ids.add(row_id)
                        display = f"{contact} ({phone})" if phone and phone not in contact else contact
                        if display in self._contact_elements:
                            display = f"{display} #{len(matches) + 1}"
                        matches.append(display)
                        self._contact_elements[display] = item
                        self._contact_truncated[display] = is_trunc
                if matches:
                    return scanned_rows
        return scanned_rows

    def find_matching_chats(self, recipient: str) -> list[str]:
        logger = logging.getLogger("eman.whatsapp")
        t_start = time.monotonic()
        win = self._get_window()
        search_box = self._search_box or self._find_search_box(win)
        if search_box is None:
            raise WhatsAppAutomationError("WhatsApp search box nahi mila.")
        self._search_box = search_box

        matches: list[str] = []
        seen_ids: set[str] = set()
        self._contact_elements.clear()
        self._contact_truncated: dict[str, bool] = {}

        roots = self._find_sidebar_lists(win, search_box)
        scanned_rows = 0
        variants = self._build_search_variants(recipient)
        for v_idx, query in enumerate(variants):
            self._clear_and_type(search_box, query)
            # Initial variant gets up to 2 short waits; fallback variants get 1 wait each
            max_attempts = 2 if v_idx == 0 else 1
            for attempt in range(max_attempts):
                time.sleep(0.6)
                scanned_rows += self._scan_sidebar_once(win, roots, recipient, matches, seen_ids)
                if matches:
                    break
                logger.info("contact_search variant=%d attempt=%d no_matches_yet scanned_rows=%d", v_idx + 1, attempt + 1, scanned_rows)
            if matches:
                break

        logger.info(
            "contact_search_diag elapsed_ms=%d scanned_rows=%d matched_count=%d any_truncated=%s",
            int((time.monotonic() - t_start) * 1000),
            scanned_rows,
            len(matches),
            any(self._contact_truncated.values()),
        )
        return matches

    @classmethod
    def _verify_opened_chat_header(cls, win: Any, expected_recipient: str) -> str | None:
        """Read chat header text elements when a truncated row was opened; return matched header or None."""
        q_fold = cls._fold_contact_text(expected_recipient)
        q_compact = re.sub(r"[\s.…]+", "", q_fold)
        q_tokens = [t for t in q_fold.split() if len(t) >= 2]
        if not q_compact:
            return None
        header_texts: list[str] = []
        for ctype in ("Heading", "Text", "Button"):
            tid = {"Heading": 50033, "Text": 50020, "Button": 50000}.get(ctype, 50020)
            for el in cls._iter_fast_uia(win, tid, max_items=18):
                txt = cls._safe_name(el) or cls._safe_text(el)
                if txt and len(txt) <= 80:
                    header_texts.append(txt)
        for txt in header_texts:
            low = cls._fold_contact_text(txt)
            low_compact = re.sub(r"[\s.…]+", "", low)
            if q_compact in low_compact or (q_tokens and all(tok in low for tok in q_tokens)):
                return txt
        return None

    def open_chat_and_stage_message(
        self, contact_name: str, message: str, expected_recipient: str = ""
    ) -> str:
        win = self._get_window()
        chosen_item = self._contact_elements.get(contact_name)
        was_truncated = getattr(self, "_contact_truncated", {}).get(
            contact_name, self._is_truncated_label(contact_name)
        )
        if chosen_item is None:
            target_low = contact_name.strip().lower()
            for control_type in ("ListItem", "DataItem", "Button"):
                for item in self._safe_descendants(win, control_type):
                    title = self._safe_name(item) or self._safe_text(item)
                    first_line = title.splitlines()[0].strip() if title else ""
                    if first_line and (first_line.lower() == target_low or target_low in first_line.lower()):
                        chosen_item = item
                        break
                if chosen_item is not None:
                    break
        if chosen_item is None:
            raise WhatsAppAutomationError(f"Contact '{contact_name}' chat list mein select nahi ho saka.")

        try:
            win.set_focus()
        except Exception:  # noqa: BLE001
            pass
        try:
            chosen_item.invoke()
        except Exception:  # noqa: BLE001
            try:
                chosen_item.click_input()
            except Exception:  # noqa: BLE001
                chosen_item.set_focus()
                chosen_item.type_keys("{ENTER}")

        compose = None
        for delay in (0.6, 0.8, 1.0):
            time.sleep(delay)
            compose = self._find_compose_box(win, search_box=self._search_box)
            if compose is not None:
                break
        if compose is None:
            edit_names = [
                f"{self._safe_name(e) or '(unnamed)'}"
                for e in self._safe_descendants(win, "Edit")[:5]
            ]
            raise WhatsAppAutomationError(
                f"Contact '{contact_name}' ka chat compose box nahi mila (Edits seen: {', '.join(edit_names) or 'none'}). "
                "Safety ke liye message type nahi kiya."
            )

        if was_truncated and expected_recipient:
            verified_header = self._verify_opened_chat_header(win, expected_recipient)
            if verified_header is None:
                raise WhatsAppAutomationError(
                    f"Truncated contact '{contact_name}' kholne par full header '{expected_recipient}' verify nahi ho saka. "
                    "Safety ke liye message type nahi kiya."
                )

        self._compose_box = compose
        self._clear_and_type(compose, message)
        time.sleep(0.15)
        staged = self._safe_text(compose)
        return staged or message

    def send_staged_message(self, expected_contact: str, expected_message: str) -> None:
        _ = expected_contact
        compose = self._compose_box
        if compose is not None:
            try:
                _ = compose.handle
            except Exception:  # noqa: BLE001
                compose = None
        if compose is None:
            win = self._get_window()
            compose = self._find_compose_box(win, search_box=self._search_box)
        if compose is None:
            raise WhatsAppAutomationError("Compose box nahi mila; message send nahi hua.")
        current = self._safe_text(compose)
        if expected_message.strip() and current and expected_message.strip() not in current:
            raise WhatsAppAutomationError("Compose box ka text badal gaya; safety ke liye send rok diya.")

        compose.set_focus()
        compose.type_keys("{ENTER}")
        time.sleep(0.6)

        after = self._safe_text(compose)
        if after and expected_message.strip() in after:
            raise WhatsAppAutomationError("Message compose box se send hone ki tasdeeq nahi ho saki.")

    def open_chat_only(self, contact_name: str, expected_recipient: str = "") -> str:
        """Open a verified chat without typing or sending any message."""
        win = self._get_window()
        chosen_item = self._contact_elements.get(contact_name)
        was_truncated = getattr(self, "_contact_truncated", {}).get(
            contact_name, self._is_truncated_label(contact_name)
        )
        if chosen_item is None:
            raise WhatsAppAutomationError(f"Contact '{contact_name}' chat list mein nahi mila.")
        try:
            win.set_focus()
        except Exception:  # noqa: BLE001
            pass
        try:
            chosen_item.invoke()
        except Exception:  # noqa: BLE001
            try:
                chosen_item.click_input()
            except Exception:  # noqa: BLE001
                chosen_item.set_focus()
                chosen_item.type_keys("{ENTER}")
        time.sleep(0.6)
        if was_truncated and expected_recipient:
            verified = self._verify_opened_chat_header(win, expected_recipient)
            if verified is None:
                raise WhatsAppAutomationError(
                    f"Truncated contact '{contact_name}' kholne par '{expected_recipient}' verify nahi ho saka."
                )
            return verified
        return contact_name

    def get_unread_chats(self, limit: int = 10) -> list[dict[str, Any]]:
        """Read unread chat rows from the sidebar without clicking or marking them read."""
        win = self._get_window()
        search_box = self._search_box or self._find_search_box(win)
        roots = self._find_sidebar_lists(win, search_box) if search_box is not None else [win]
        unread: list[dict[str, Any]] = []
        seen: set[str] = set()
        for root in roots:
            for tid in (50007, 50029):
                for item in self._iter_fast_uia(root, tid, max_items=40):
                    raw = self._safe_name(item) or self._safe_text(item)
                    if not raw or "unread" not in raw.lower():
                        continue
                    clean, _trunc, phone = self._extract_row_details(item)
                    if not clean or clean.lower() in seen:
                        continue
                    seen.add(clean.lower())
                    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
                    preview = lines[-1] if len(lines) > 1 else raw
                    unread.append(
                        {
                            "chat": clean,
                            "phone": phone,
                            "preview": preview[:180],
                            "unread": True,
                        }
                    )
                    if len(unread) >= limit:
                        return unread
        return unread

    def read_chat_messages(self, contact_name: str, query: str = "", limit: int = 10) -> dict[str, Any]:
        """Open `contact_name` and extract accessible recent messages (optionally filtered by `query`)."""
        self.open_chat_only(contact_name, expected_recipient=contact_name)
        win = self._get_window()
        search_box = self._search_box or self._find_search_box(win)
        sidebar_roots = self._find_sidebar_lists(win, search_box) if search_box is not None else []
        messages: list[dict[str, str]] = []
        q_low = query.strip().lower()

        for lst in self._safe_descendants(win, "List"):
            if any(self._same_element(lst, sr) for sr in sidebar_roots):
                continue
            for item in self._iter_fast_uia(lst, 50007, max_items=35):
                raw = self._safe_name(item) or self._safe_text(item)
                if not raw:
                    texts = [
                        self._safe_name(t) or self._safe_text(t)
                        for t in self._iter_fast_uia(item, 50020, max_items=6)
                    ]
                    raw = " ".join(t for t in texts if t)
                clean_msg = " ".join(raw.split()).strip()
                if not clean_msg:
                    continue
                if q_low and q_low not in clean_msg.lower():
                    continue
                messages.append({"chat": contact_name, "sender": contact_name, "text": clean_msg[:240]})

        if not messages:
            reason = (
                f"'{query}' se milta koi message accessible UI mein nahi mila."
                if q_low
                else "Is chat ke messages accessible UI se read nahi ho sake."
            )
            return {"contact": contact_name, "messages": [], "inaccessible_reason": reason}
        return {"contact": contact_name, "messages": messages[-limit:], "inaccessible_reason": ""}

    def stage_file_attachment(self, contact_name: str, file_path: str, expected_recipient: str = "") -> str:
        """Validate file readability, open chat, and locate WhatsApp Desktop's attach control."""
        p = Path(file_path)
        if not p.is_file() or not os.access(p, os.R_OK):
            raise WhatsAppAutomationError(f"File '{p.name}' maujood nahi hai ya readable nahi hai.")
        self.open_chat_only(contact_name, expected_recipient=expected_recipient or contact_name)
        win = self._get_window()
        attach_btn = None
        for btn in self._safe_descendants(win, "Button"):
            name = (self._safe_name(btn) + " " + self._safe_text(btn)).lower()
            if any(tok in name for tok in ("attach", "add file", "paperclip", "clip")):
                attach_btn = btn
                break
        if attach_btn is None:
            raise WhatsAppAutomationError(
                f"Chat '{contact_name}' khol di hai, lekin WhatsApp Desktop ka Attach button UIA se nahi mila. "
                f"Aap file '{p.name}' ko chat mein drag-and-drop karke bhej sakte hain."
            )
        return str(p)

    def send_staged_file(self, contact_name: str, file_path: str) -> None:
        """Attempt to attach and send a validated file via WhatsApp Desktop UIA."""
        p = Path(file_path)
        if not p.is_file():
            raise WhatsAppAutomationError(f"File '{p.name}' nahi mili.")
        win = self._get_window()
        attach_btn = None
        for btn in self._safe_descendants(win, "Button"):
            name = (self._safe_name(btn) + " " + self._safe_text(btn)).lower()
            if any(tok in name for tok in ("attach", "add file", "paperclip", "clip")):
                attach_btn = btn
                break
        if attach_btn is None:
            raise WhatsAppAutomationError("Attach button nahi mila; file send nahi hui.")
        try:
            attach_btn.invoke()
        except Exception:  # noqa: BLE001
            attach_btn.click_input()
        time.sleep(0.5)
        raise WhatsAppAutomationError(
            f"Attach menu khul gaya hai. Safety ke liye '{p.name}' ko file picker se confirm karke send karein."
        )

    def clear_staged_message(self) -> None:
        # Never launch WhatsApp just to clear a cancelled draft.
        if self._win is None and self._compose_box is None:
            return
        try:
            compose = self._compose_box
            if compose is None and self._win is not None:
                compose = self._find_compose_box(self._win, search_box=self._search_box)
            if compose is not None:
                try:
                    compose.set_edit_text("")
                except Exception:  # noqa: BLE001
                    compose.set_focus()
                    compose.type_keys("^a{BACKSPACE}")
        except Exception:  # noqa: BLE001
            pass


@dataclass
class StagedWhatsAppMessage:
    contact: str
    message: str


class _TaskSignals(QObject):
    status_changed = Signal(str)
    ready_to_confirm = Signal(str, str)  # contact, message
    ambiguous_contacts = Signal(str, list, str)  # query, matches, message
    message_sent = Signal(str, str)  # contact, message
    chat_opened = Signal(str)  # contact
    unread_fetched = Signal(list, str)  # items, summary
    messages_read = Signal(str, list, str, bool)  # contact, items, summary, read_aloud
    file_ready_to_confirm = Signal(str, str)  # contact, file_path
    failed = Signal(str)


class _BackgroundTask(QRunnable):
    def __init__(self, fn) -> None:
        super().__init__()
        self._fn = fn
        self.signals = _TaskSignals()

    def run(self) -> None:
        with _com_apartment():
            self._fn(self.signals)


class WhatsAppController(QObject):
    """Non-blocking WhatsApp messaging orchestrator using ConfirmOverlay verification."""

    status_changed = Signal(str)
    ready_to_confirm = Signal(str, str)  # contact, message
    ambiguous_contacts = Signal(str, list, str)  # recipient_query, matches, message
    message_sent = Signal(str, str)  # contact, message
    chat_opened = Signal(str)
    unread_fetched = Signal(list, str)
    messages_read = Signal(str, list, str, bool)
    file_ready_to_confirm = Signal(str, str)
    cancelled = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        backend: WhatsAppBackend | None = None,
        log_path: Path | None = None,
        store: Any = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._logger = _build_whatsapp_logger(log_path)
        self._backend: WhatsAppBackend = backend or PyWinAutoWhatsAppBackend()
        self._store = store
        self._lock = threading.Lock()
        self._staged: StagedWhatsAppMessage | None = None
        self._staged_file: tuple[str, str] | None = None
        self._last_send_uncertain = False
        self._busy = False
        self._cancel_event = threading.Event()
        self._worker_thread: threading.Thread | None = None
        self._active_signals: list[_TaskSignals] = []

    def _record_history(
        self, action_type: str, status: str, recipient: str = "", duration_ms: int = 0, detail: str = ""
    ) -> None:
        if self._store is not None and hasattr(self._store, "log_history"):
            try:
                self._store.log_history(action_type, status, recipient=recipient, duration_ms=duration_ms, detail=detail)
            except Exception:  # noqa: BLE001
                pass

    @property
    def staged(self) -> StagedWhatsAppMessage | None:
        return self._staged

    @property
    def is_busy(self) -> bool:
        return self._busy

    def _launch_task(self, fn) -> None:
        self._cancel_event.clear()
        sig = _TaskSignals(self)
        self._active_signals.append(sig)

        def _cleanup() -> None:
            if sig in self._active_signals:
                self._active_signals.remove(sig)
            self._busy = False

        sig.status_changed.connect(self.status_changed.emit)
        sig.ready_to_confirm.connect(lambda c, m: (_cleanup(), self.ready_to_confirm.emit(c, m)))
        sig.ambiguous_contacts.connect(
            lambda q, matches, m: (_cleanup(), self.ambiguous_contacts.emit(q, matches, m))
        )
        sig.message_sent.connect(lambda c, m: (_cleanup(), self.message_sent.emit(c, m)))
        sig.chat_opened.connect(lambda c: (_cleanup(), self.chat_opened.emit(c)))
        sig.unread_fetched.connect(lambda items, summ: (_cleanup(), self.unread_fetched.emit(items, summ)))
        sig.messages_read.connect(
            lambda c, items, summ, aloud: (_cleanup(), self.messages_read.emit(c, items, summ, aloud))
        )
        sig.file_ready_to_confirm.connect(
            lambda c, path: (_cleanup(), self.file_ready_to_confirm.emit(c, path))
        )
        sig.failed.connect(lambda err: (_cleanup(), self.failed.emit(err)))

        def _runner() -> None:
            with _com_apartment():
                fn(sig)

        # Dedicated daemon thread so UIA never starves QThreadPool.globalInstance()
        self._worker_thread = threading.Thread(target=_runner, daemon=True)
        self._worker_thread.start()

    def prepare_message(self, recipient: str, message: str, async_mode: bool = True) -> None:
        """Find contact, verify uniqueness, stage message in compose box, and request confirmation."""
        clean_recipient = recipient.strip()
        clean_message = message.strip()
        if not clean_recipient:
            self.failed.emit("Recipient ka naam batayein.")
            return
        if not clean_message:
            self.failed.emit(f"{clean_recipient} ko kya message bhejna hai?")
            return
        if self._busy:
            self.failed.emit("Ek WhatsApp task pehle se chal raha hai.")
            return

        self._busy = True

        def _work(sig: _TaskSignals) -> None:
            t_all = time.monotonic()
            try:
                sig.status_changed.emit("1/4 WhatsApp Desktop khol kar check kar raha hoon...")
                t_step = time.monotonic()
                self._backend.ensure_ready()
                self._logger.info("stage=ensure_ready elapsed_ms=%d", int((time.monotonic() - t_step) * 1000))

                sig.status_changed.emit(f"2/4 Contact '{clean_recipient}' search kar raha hoon...")
                t_step = time.monotonic()
                matches = self._backend.find_matching_chats(clean_recipient)
                self._logger.info(
                    "stage=contact_search elapsed_ms=%d matches=%d",
                    int((time.monotonic() - t_step) * 1000),
                    len(matches),
                )
                if not matches:
                    sig.failed.emit(f"Contact '{clean_recipient}' WhatsApp par nahi mila.")
                    return

                sig.status_changed.emit(f"3/4 Contact '{clean_recipient}' verify kar raha hoon...")
                exact = [m for m in matches if m.lower() == clean_recipient.lower()]
                if len(exact) == 1:
                    chosen = exact[0]
                elif len(matches) == 1:
                    chosen = matches[0]
                else:
                    self._logger.info("stage=contact_verify ambiguous_count=%d", len(matches))
                    sig.ambiguous_contacts.emit(clean_recipient, matches[:5], clean_message)
                    return

                sig.status_changed.emit(f"4/4 '{chosen}' ki chat khol kar message type kar raha hoon...")
                t_step = time.monotonic()
                try:
                    verified_text = self._backend.open_chat_and_stage_message(
                        chosen, clean_message, expected_recipient=clean_recipient
                    )
                except TypeError:
                    verified_text = self._backend.open_chat_and_stage_message(chosen, clean_message)
                self._logger.info(
                    "stage=message_compose elapsed_ms=%d total_prepare_ms=%d",
                    int((time.monotonic() - t_step) * 1000),
                    int((time.monotonic() - t_all) * 1000),
                )
                with self._lock:
                    self._staged = StagedWhatsAppMessage(contact=chosen, message=verified_text)
                sig.ready_to_confirm.emit(chosen, verified_text)
            except WhatsAppAutomationError as exc:
                self._logger.warning(
                    "stage=prepare_error elapsed_ms=%d err=%s",
                    int((time.monotonic() - t_all) * 1000),
                    str(exc),
                )
                sig.failed.emit(str(exc))
            except Exception as exc:  # noqa: BLE001
                self._logger.exception(
                    "stage=prepare_exception elapsed_ms=%d exc=%s",
                    int((time.monotonic() - t_all) * 1000),
                    type(exc).__name__,
                )
                sig.failed.emit(f"WhatsApp automation error: {exc}")

        if async_mode:
            self._launch_task(_work)
        else:
            sig = _TaskSignals()
            sig.ready_to_confirm.connect(self.ready_to_confirm.emit)
            sig.ambiguous_contacts.connect(self.ambiguous_contacts.emit)
            sig.failed.connect(self.failed.emit)
            try:
                _work(sig)
            finally:
                self._busy = False

    def select_ambiguous_candidate(
        self,
        chosen_display: str,
        message: str,
        expected_recipient: str = "",
        async_mode: bool = True,
    ) -> None:
        """Open an already-found ambiguous result directly without re-searching by its display label."""
        clean_message = message.strip()
        if not chosen_display.strip() or not clean_message:
            self.failed.emit("Selected contact ya message empty hai.")
            return
        if self._busy:
            self.failed.emit("Ek WhatsApp task pehle se chal raha hai.")
            return

        self._busy = True

        def _work(sig: _TaskSignals) -> None:
            t_all = time.monotonic()
            try:
                sig.status_changed.emit(f"4/4 '{chosen_display}' ki chat khol kar message type kar raha hoon...")
                t_step = time.monotonic()
                try:
                    verified_text = self._backend.open_chat_and_stage_message(
                        chosen_display,
                        clean_message,
                        expected_recipient=expected_recipient or chosen_display,
                    )
                except TypeError:
                    verified_text = self._backend.open_chat_and_stage_message(chosen_display, clean_message)
                self._logger.info(
                    "stage=select_ambiguous_compose elapsed_ms=%d",
                    int((time.monotonic() - t_step) * 1000),
                )
                with self._lock:
                    self._staged = StagedWhatsAppMessage(contact=chosen_display, message=verified_text)
                sig.ready_to_confirm.emit(chosen_display, verified_text)
            except WhatsAppAutomationError as exc:
                self._logger.warning(
                    "stage=select_ambiguous_error elapsed_ms=%d err=%s",
                    int((time.monotonic() - t_all) * 1000),
                    str(exc),
                )
                sig.failed.emit(str(exc))
            except Exception as exc:  # noqa: BLE001
                self._logger.exception(
                    "stage=select_ambiguous_exception elapsed_ms=%d exc=%s",
                    int((time.monotonic() - t_all) * 1000),
                    type(exc).__name__,
                )
                sig.failed.emit(f"WhatsApp automation error: {exc}")

        if async_mode:
            self._launch_task(_work)
        else:
            sig = _TaskSignals()
            sig.ready_to_confirm.connect(self.ready_to_confirm.emit)
            sig.failed.connect(self.failed.emit)
            try:
                _work(sig)
            finally:
                self._busy = False

    def confirm_send(self, async_mode: bool = True) -> None:
        """Send the staged message only after explicit user confirmation."""
        with self._lock:
            staged = self._staged
        if staged is None:
            self.failed.emit("Koi staged WhatsApp message maujood nahi hai.")
            return
        if self._last_send_uncertain:
            self.failed.emit(
                "Pichle send ka result unverified tha. Duplicate send se bachne ke liye pehle WhatsApp check karein."
            )
            return
        if self._busy:
            self.failed.emit("WhatsApp send pehle se chal raha hai.")
            return

        self._busy = True

        def _work(sig: _TaskSignals) -> None:
            t_send = time.monotonic()
            try:
                self._backend.send_staged_message(staged.contact, staged.message)
                elapsed = int((time.monotonic() - t_send) * 1000)
                self._logger.info("stage=confirm_send_and_verify elapsed_ms=%d ok=True", elapsed)
                self._record_history("send_message", "completed", recipient=staged.contact, duration_ms=elapsed)
                with self._lock:
                    self._staged = None
                    self._last_send_uncertain = False
                sig.message_sent.emit(staged.contact, staged.message)
            except WhatsAppAutomationError as exc:
                elapsed = int((time.monotonic() - t_send) * 1000)
                err_msg = str(exc)
                is_unverified = "tasdeeq" in err_msg.lower() or "verify" in err_msg.lower()
                with self._lock:
                    self._last_send_uncertain = is_unverified
                    if is_unverified:
                        self._staged = None
                self._logger.warning("stage=confirm_send_and_verify elapsed_ms=%d ok=False err=%s", elapsed, err_msg)
                self._record_history(
                    "send_message",
                    "unverified" if is_unverified else "failed",
                    recipient=staged.contact,
                    duration_ms=elapsed,
                    detail=err_msg,
                )
                sig.failed.emit(err_msg)
            except Exception as exc:  # noqa: BLE001
                elapsed = int((time.monotonic() - t_send) * 1000)
                self._logger.error(
                    "stage=confirm_send_and_verify elapsed_ms=%d ok=False exc=%s",
                    elapsed,
                    type(exc).__name__,
                )
                self._record_history("send_message", "failed", recipient=staged.contact, duration_ms=elapsed, detail=type(exc).__name__)
                sig.failed.emit(f"WhatsApp send failed: {exc}")

        if async_mode:
            self._launch_task(_work)
        else:
            sig = _TaskSignals()
            sig.message_sent.connect(self.message_sent.emit)
            sig.failed.connect(self.failed.emit)
            try:
                _work(sig)
            finally:
                self._busy = False

    def open_chat(self, recipient: str, async_mode: bool = True) -> None:
        """Open a verified contact or group chat without staging a message."""
        clean_recipient = recipient.strip()
        if not clean_recipient:
            self.failed.emit("Kis contact ya group ki chat kholni hai?")
            return
        if self._busy:
            self.failed.emit("Ek WhatsApp task pehle se chal raha hai.")
            return
        self._busy = True

        def _work(sig: _TaskSignals) -> None:
            t0 = time.monotonic()
            try:
                sig.status_changed.emit(f"WhatsApp par '{clean_recipient}' search kar raha hoon...")
                self._backend.ensure_ready()
                matches = self._backend.find_matching_chats(clean_recipient)
                if not matches:
                    self._record_history("open_chat", "failed", recipient=clean_recipient)
                    sig.failed.emit(f"Contact ya group '{clean_recipient}' WhatsApp par nahi mila.")
                    return
                exact = [m for m in matches if m.lower() == clean_recipient.lower()]
                if len(exact) == 1:
                    chosen = exact[0]
                elif len(matches) == 1:
                    chosen = matches[0]
                else:
                    sig.ambiguous_contacts.emit(clean_recipient, matches[:5], "")
                    return
                opened = self._backend.open_chat_only(chosen, expected_recipient=clean_recipient)
                elapsed = int((time.monotonic() - t0) * 1000)
                self._record_history("open_chat", "completed", recipient=opened, duration_ms=elapsed)
                sig.chat_opened.emit(opened)
            except Exception as exc:  # noqa: BLE001
                elapsed = int((time.monotonic() - t0) * 1000)
                self._record_history("open_chat", "failed", recipient=clean_recipient, duration_ms=elapsed, detail=str(exc))
                sig.failed.emit(str(exc))

        if async_mode:
            self._launch_task(_work)
        else:
            sig = _TaskSignals()
            sig.chat_opened.connect(self.chat_opened.emit)
            sig.ambiguous_contacts.connect(self.ambiguous_contacts.emit)
            sig.failed.connect(self.failed.emit)
            try:
                _work(sig)
            finally:
                self._busy = False

    def fetch_unread_messages(self, summarize: bool = False, async_mode: bool = True) -> None:
        """Fetch unread WhatsApp chats without marking them read."""
        if self._busy:
            self.failed.emit("Ek WhatsApp task pehle se chal raha hai.")
            return
        self._busy = True

        def _work(sig: _TaskSignals) -> None:
            t0 = time.monotonic()
            try:
                sig.status_changed.emit("Unread WhatsApp messages check kar raha hoon...")
                self._backend.ensure_ready()
                items = self._backend.get_unread_chats(limit=10)
                elapsed = int((time.monotonic() - t0) * 1000)
                if not items:
                    summary = "Koi unread WhatsApp message nahi mila."
                elif summarize:
                    summary = summarize_whatsapp_messages(items)
                else:
                    lines = [
                        f"{i}. {it['chat']}: {it.get('preview', '')[:100]}"
                        for i, it in enumerate(items, 1)
                    ]
                    summary = "Unread WhatsApp chats:\n" + "\n".join(lines)
                self._record_history("unread_check", "completed", duration_ms=elapsed, detail=f"count={len(items)}")
                sig.unread_fetched.emit(items, summary)
            except Exception as exc:  # noqa: BLE001
                elapsed = int((time.monotonic() - t0) * 1000)
                self._record_history("unread_check", "failed", duration_ms=elapsed, detail=str(exc))
                sig.failed.emit(str(exc))

        if async_mode:
            self._launch_task(_work)
        else:
            sig = _TaskSignals()
            sig.unread_fetched.connect(self.unread_fetched.emit)
            sig.failed.connect(self.failed.emit)
            try:
                _work(sig)
            finally:
                self._busy = False

    def read_chat_messages(
        self,
        recipient: str,
        query: str = "",
        summarize: bool = False,
        read_aloud: bool = False,
        async_mode: bool = True,
    ) -> None:
        """Read or search recent accessible messages in a specific contact/group chat."""
        clean_recipient = recipient.strip()
        if not clean_recipient:
            self.failed.emit("Kis chat ke messages parhne hain?")
            return
        if self._busy:
            self.failed.emit("Ek WhatsApp task pehle se chal raha hai.")
            return
        self._busy = True

        def _work(sig: _TaskSignals) -> None:
            t0 = time.monotonic()
            try:
                sig.status_changed.emit(f"'{clean_recipient}' ke messages read kar raha hoon...")
                self._backend.ensure_ready()
                matches = self._backend.find_matching_chats(clean_recipient)
                if not matches:
                    self._record_history("read_messages", "failed", recipient=clean_recipient)
                    sig.failed.emit(f"Contact ya group '{clean_recipient}' nahi mila.")
                    return
                chosen = matches[0]
                data = self._backend.read_chat_messages(chosen, query=query, limit=10)
                msgs = list(data.get("messages") or [])
                reason = str(data.get("inaccessible_reason") or "")
                elapsed = int((time.monotonic() - t0) * 1000)
                if not msgs:
                    summary = reason or f"'{chosen}' ke messages UI se read nahi ho sake."
                    self._record_history("read_messages", "unverified", recipient=chosen, duration_ms=elapsed, detail=reason)
                elif summarize:
                    summary = summarize_whatsapp_messages(msgs)
                    self._record_history("read_messages", "completed", recipient=chosen, duration_ms=elapsed, detail=f"count={len(msgs)}")
                else:
                    latest = msgs[-1]
                    summary = f"{chosen} ka latest message: {latest.get('text', '')}"
                    self._record_history("read_messages", "completed", recipient=chosen, duration_ms=elapsed, detail=f"count={len(msgs)}")
                sig.messages_read.emit(chosen, msgs, summary, read_aloud)
            except Exception as exc:  # noqa: BLE001
                elapsed = int((time.monotonic() - t0) * 1000)
                self._record_history("read_messages", "failed", recipient=clean_recipient, duration_ms=elapsed, detail=str(exc))
                sig.failed.emit(str(exc))

        if async_mode:
            self._launch_task(_work)
        else:
            sig = _TaskSignals()
            sig.messages_read.connect(self.messages_read.emit)
            sig.failed.connect(self.failed.emit)
            try:
                _work(sig)
            finally:
                self._busy = False

    def prepare_file_send(self, recipient: str, file_path: str, async_mode: bool = True) -> None:
        """Validate file existence/readability, resolve chat, and stage file confirmation."""
        clean_recipient = recipient.strip()
        p = Path(file_path.strip()) if file_path.strip() else None
        if not clean_recipient:
            self.failed.emit("Kis contact ya group ko file bhejni hai?")
            return
        if p is None or not p.is_file() or not os.access(p, os.R_OK):
            self.failed.emit("Selected file maujood nahi hai ya readable nahi hai.")
            return
        if self._busy:
            self.failed.emit("Ek WhatsApp task pehle se chal raha hai.")
            return
        self._busy = True

        def _work(sig: _TaskSignals) -> None:
            t0 = time.monotonic()
            try:
                sig.status_changed.emit(f"'{clean_recipient}' ke liye file '{p.name}' tayyar kar raha hoon...")
                self._backend.ensure_ready()
                matches = self._backend.find_matching_chats(clean_recipient)
                if not matches:
                    self._record_history("file_share", "failed", recipient=clean_recipient)
                    sig.failed.emit(f"Contact ya group '{clean_recipient}' nahi mila.")
                    return
                chosen = matches[0]
                verified_path = self._backend.stage_file_attachment(chosen, str(p), expected_recipient=clean_recipient)
                elapsed = int((time.monotonic() - t0) * 1000)
                with self._lock:
                    self._staged_file = (chosen, verified_path)
                self._record_history("file_share", "pending", recipient=chosen, duration_ms=elapsed, detail=p.name)
                sig.file_ready_to_confirm.emit(chosen, verified_path)
            except Exception as exc:  # noqa: BLE001
                elapsed = int((time.monotonic() - t0) * 1000)
                self._record_history("file_share", "failed", recipient=clean_recipient, duration_ms=elapsed, detail=str(exc))
                sig.failed.emit(str(exc))

        if async_mode:
            self._launch_task(_work)
        else:
            sig = _TaskSignals()
            sig.file_ready_to_confirm.connect(self.file_ready_to_confirm.emit)
            sig.failed.connect(self.failed.emit)
            try:
                _work(sig)
            finally:
                self._busy = False

    def confirm_file_send(self, async_mode: bool = True) -> None:
        """Execute staged file send after user confirmation."""
        with self._lock:
            staged_file = self._staged_file
            self._staged_file = None
        if staged_file is None:
            self.failed.emit("Koi staged file maujood nahi hai.")
            return
        if self._busy:
            self.failed.emit("Ek WhatsApp task pehle se chal raha hai.")
            return
        self._busy = True
        contact, path = staged_file

        def _work(sig: _TaskSignals) -> None:
            t0 = time.monotonic()
            try:
                self._backend.send_staged_file(contact, path)
                elapsed = int((time.monotonic() - t0) * 1000)
                self._record_history("file_share", "completed", recipient=contact, duration_ms=elapsed, detail=Path(path).name)
                sig.message_sent.emit(contact, f"File: {Path(path).name}")
            except Exception as exc:  # noqa: BLE001
                elapsed = int((time.monotonic() - t0) * 1000)
                self._record_history("file_share", "unverified", recipient=contact, duration_ms=elapsed, detail=str(exc))
                sig.failed.emit(str(exc))

        if async_mode:
            self._launch_task(_work)
        else:
            sig = _TaskSignals()
            sig.message_sent.connect(self.message_sent.emit)
            sig.failed.connect(self.failed.emit)
            try:
                _work(sig)
            finally:
                self._busy = False

    def cancel_pending(self) -> None:
        """Cancel any staged WhatsApp draft before sending."""
        self._cancel_event.set()
        with self._lock:
            had_staged = self._staged is not None or self._staged_file is not None
            self._staged = None
            self._staged_file = None
            self._last_send_uncertain = False
        if had_staged:
            self._backend.clear_staged_message()
        self._logger.info("stage=cancel had_staged=%s", had_staged)
        self._record_history("cancel", "cancelled")
        self.cancelled.emit("WhatsApp message cancel kar diya.")

    def shutdown(self) -> None:
        self._cancel_event.set()
        with self._lock:
            self._staged = None
            self._staged_file = None
        self._active_signals.clear()
        self._busy = False
        _close_whatsapp_log_handlers()
