"""In-process Eman Console (log viewer + slash-command prompt; never an OS shell)."""

from __future__ import annotations

import datetime as dt
import logging
import os
import re
import threading
from collections import deque
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, QTimer, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.strings_en import LANGUAGES, tr_key
from theme.theme import Colors, hud_font

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None  # type: ignore[assignment]

_SECRET_PATTERN = re.compile(r"\b(?:sk[-_][A-Za-z0-9_-]{8,}|AIza[0-9A-Za-z_-]{10,})\b")

CONSOLE_COMMANDS: tuple[str, ...] = (
    "/help",
    "/status",
    "/mode",
    "/lang",
    "/new",
    "/history",
    "/clear",
    "/log",
    "/export",
    "/notes",
    "/version",
    "/volume",
    "/open",
)


def mask_secrets(text: str) -> str:
    """Mask environment API keys and generic key-like patterns before display/copy/export."""
    out = str(text or "")
    for env_name in ("GEMINI_API_KEY", "ELEVENLABS_API_KEY"):
        val = os.getenv(env_name, "").strip()
        if val and val in out:
            out = out.replace(val, "[REDACTED]")
    return _SECRET_PATTERN.sub("[REDACTED]", out)


class _ConsoleLogHandler(logging.Handler):
    """Thread-safe ring-buffered handler forwarding in-process log records to EmanConsole."""

    def __init__(self, max_lines: int = 1000) -> None:
        super().__init__(level=logging.INFO)
        self._lock = threading.Lock()
        self._records: deque[tuple[str, str]] = deque(maxlen=max_lines)
        self._pending: list[tuple[str, str]] = []
        self.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = mask_secrets(self.format(record))
        except Exception:  # noqa: BLE001
            return
        cat = "errors" if record.levelno >= logging.WARNING else (
            "actions" if ("route:" in msg or "action" in record.name or "[WA]" in msg) else "info"
        )
        with self._lock:
            self._records.append((cat, msg))
            self._pending.append((cat, msg))

    def drain_pending(self) -> list[tuple[str, str]]:
        with self._lock:
            if not self._pending:
                return []
            batch = list(self._pending)
            self._pending.clear()
            return batch

    def snapshot(self, limit: int = 1000) -> list[tuple[str, str]]:
        with self._lock:
            return list(self._records)[-limit:]


class EmanConsole(QWidget):
    """Read-only masked log stream + slash-command prompt replacing VOICE body when toggled."""

    new_chat_requested = Signal()
    history_requested = Signal()
    notes_requested = Signal()
    mode_requested = Signal(str)
    language_requested = Signal(str)
    action_requested = Signal(str)

    def __init__(
        self,
        base_dir: Path | None = None,
        status_provider: Callable[[], dict[str, str]] | None = None,
        export_provider: Callable[[], tuple[str, list[dict[str, str]]]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._base_dir = base_dir or Path.cwd()
        self._status_provider = status_provider
        self._export_provider = export_provider
        self._filter = "all"
        self._lines: deque[tuple[str, str]] = deque(maxlen=1000)
        self._cmd_history: deque[str] = deque(maxlen=50)
        self._cmd_idx = 0

        self._log_handler = _ConsoleLogHandler(max_lines=1000)
        logging.getLogger("").addHandler(self._log_handler)

        self._batch_timer = QTimer(self)
        self._batch_timer.setInterval(100)
        self._batch_timer.timeout.connect(self._flush_logs)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # Filter & tool bar
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self._filter_btns: dict[str, QPushButton] = {}
        for key, label in (
            ("all", tr_key("chat.v3.filter_all")),
            ("actions", tr_key("chat.v3.filter_actions")),
            ("errors", tr_key("chat.v3.filter_errors")),
        ):
            btn = QPushButton(label, self)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(24)
            btn.setFont(hud_font(11))
            btn.clicked.connect(lambda _c=False, k=key: self.set_filter(k))
            self._filter_btns[key] = btn
            bar.addWidget(btn)
        bar.addStretch(1)

        self._copy_btn = QPushButton(tr_key("chat.v3.copy_log"), self)
        self._copy_btn.setFixedHeight(24)
        self._copy_btn.setFont(hud_font(11))
        self._copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_btn.setStyleSheet(self._chip_style(False))
        self._copy_btn.clicked.connect(self._copy_view)
        bar.addWidget(self._copy_btn)

        self._clear_btn = QPushButton(tr_key("chat.v3.clear_log"), self)
        self._clear_btn.setFixedHeight(24)
        self._clear_btn.setFont(hud_font(11))
        self._clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_btn.setStyleSheet(self._chip_style(False))
        self._clear_btn.clicked.connect(self.clear_view)
        bar.addWidget(self._clear_btn)
        root.addLayout(bar)

        # Read-only log output
        self._output = QPlainTextEdit(self)
        self._output.setReadOnly(True)
        self._output.setFont(hud_font(12))
        self._output.setStyleSheet(
            f"QPlainTextEdit {{ background: {Colors.CHAT_OUTSIDE}; color: {Colors.TEXT}; "
            f"border: 1px solid {Colors.BORDER_DIM}; border-radius: 8px; padding: 8px; }}"
        )
        root.addWidget(self._output, stretch=1)

        # Slash-command prompt
        cmd_row = QWidget(self)
        cmd_row.setFixedHeight(36)
        cmd_row.setStyleSheet(
            f"background: {Colors.CHAT_INPUT_BG}; border: 1px solid {Colors.CHAT_INPUT_BORDER}; border-radius: 8px;"
        )
        cmd_layout = QHBoxLayout(cmd_row)
        cmd_layout.setContentsMargins(10, 0, 10, 0)
        cmd_layout.setSpacing(6)
        prompt_lbl = QLabel(tr_key("chat.v3.console_prompt"), cmd_row)
        prompt_lbl.setFont(hud_font(12))
        prompt_lbl.setStyleSheet(f"color: {Colors.CYAN}; border: none; background: transparent;")
        cmd_layout.addWidget(prompt_lbl)

        self._cmd_input = QLineEdit(cmd_row)
        self._cmd_input.setFont(hud_font(12))
        self._cmd_input.setPlaceholderText(tr_key("chat.v3.console_placeholder"))
        self._cmd_input.setStyleSheet(
            f"QLineEdit {{ color: {Colors.TEXT}; background: transparent; border: none; }}"
        )
        self._cmd_input.returnPressed.connect(self._on_submit)
        self._cmd_input.installEventFilter(self)
        cmd_layout.addWidget(self._cmd_input, stretch=1)
        root.addWidget(cmd_row)

        self.set_filter("all")

    def _chip_style(self, active: bool) -> str:
        border = Colors.CYAN if active else Colors.BORDER_DIM
        color = Colors.CYAN if active else Colors.MUTED
        bg = "rgba(0, 225, 238, 0.14)" if active else "transparent"
        return (
            f"QPushButton {{ color: {color}; background: {bg}; border: 1px solid {border}; "
            f"border-radius: 6px; padding: 0 8px; }}"
            f"QPushButton:hover {{ color: {Colors.TEXT}; border-color: {Colors.CYAN}; }}"
        )

    def set_filter(self, key: str) -> None:
        self._filter = key if key in self._filter_btns else "all"
        for k, btn in self._filter_btns.items():
            btn.setStyleSheet(self._chip_style(k == self._filter))
        self._rerender()

    def showEvent(self, event: object) -> None:  # noqa: N802
        self._flush_logs()
        self._batch_timer.start()
        self._cmd_input.setFocus()
        super().showEvent(event)

    def hideEvent(self, event: object) -> None:  # noqa: N802
        self._batch_timer.stop()
        super().hideEvent(event)

    def shutdown(self) -> None:
        self._batch_timer.stop()
        logging.getLogger("").removeHandler(self._log_handler)

    def append_line(self, line: str, category: str = "info") -> None:
        masked = mask_secrets(line)
        self._lines.append((category, masked))
        if self._filter == "all" or self._filter == category:
            self._output.appendPlainText(masked)

    def _flush_logs(self) -> None:
        batch = self._log_handler.drain_pending()
        if not batch:
            return
        for cat, msg in batch:
            self._lines.append((cat, msg))
            if self._filter == "all" or self._filter == cat:
                self._output.appendPlainText(msg)

    def _rerender(self) -> None:
        visible = [
            msg for cat, msg in self._lines if self._filter == "all" or self._filter == cat
        ]
        self._output.setPlainText("\n".join(visible))

    def clear_view(self) -> None:
        self._lines.clear()
        self._output.clear()

    def _copy_view(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(mask_secrets(self._output.toPlainText()))

    def eventFilter(self, watched: object, event: object) -> bool:  # noqa: N802
        if watched is self._cmd_input and event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if event.key() == Qt.Key.Key_Up and self._cmd_history:
                self._cmd_idx = max(0, self._cmd_idx - 1)
                self._cmd_input.setText(list(self._cmd_history)[self._cmd_idx])
                return True
            if event.key() == Qt.Key.Key_Down and self._cmd_history:
                self._cmd_idx = min(len(self._cmd_history), self._cmd_idx + 1)
                self._cmd_input.setText("" if self._cmd_idx == len(self._cmd_history) else list(self._cmd_history)[self._cmd_idx])
                return True
            if event.key() == Qt.Key.Key_Tab:
                prefix = self._cmd_input.text().strip().lower()
                matches = [c for c in CONSOLE_COMMANDS if c.startswith(prefix)]
                if matches:
                    self._cmd_input.setText(matches[0] + " ")
                return True
        return super().eventFilter(watched, event)

    def _on_submit(self) -> None:
        raw = self._cmd_input.text().strip()
        if not raw:
            return
        self._cmd_history.append(raw)
        self._cmd_idx = len(self._cmd_history)
        self._cmd_input.clear()
        self.append_line(f"eman:~$ {raw}", "info")
        self.execute_command(raw)

    def execute_command(self, raw: str) -> str:
        """Execute a built-in slash command safely without touching the OS shell or brain."""
        parts = raw.strip().split()
        cmd = parts[0].lower() if parts else ""
        arg = " ".join(parts[1:]).strip()

        if cmd == "/help":
            reply = (
                "Eman Console (NOT a Windows shell). Available commands:\n"
                "/help, /status, /mode auto|online|offline, /lang <name>, /new, /history, "
                "/clear, /log <n>, /export, /notes, /version, /volume up|down|mute, /open <app>"
            )
        elif cmd == "/version":
            reply = "Eman AI Desktop Assistant (Chat Panel v3)"
        elif cmd == "/clear":
            self.clear_view()
            return ""
        elif cmd == "/new":
            self.new_chat_requested.emit()
            reply = "Started a new chat session."
        elif cmd == "/history":
            self.history_requested.emit()
            reply = "Opened chat history."
        elif cmd == "/notes":
            self.notes_requested.emit()
            reply = "Switched to NOTES tab."
        elif cmd == "/status":
            info = self._status_provider() if self._status_provider else {}
            cpu = f"{psutil.cpu_percent(interval=None):.0f}%" if psutil is not None else "not measured"
            ram = f"{psutil.virtual_memory().percent:.0f}%" if psutil is not None else "not measured"
            reply = (
                f"mode={info.get('mode', 'unknown')} | lang={info.get('language', 'en')} | "
                f"state={info.get('state', 'ready')} | model={info.get('model', 'unknown')} | "
                f"voice={info.get('voice', 'off')} | CPU={cpu} | RAM={ram}"
            )
        elif cmd == "/mode" and arg.lower() in {"auto", "online", "offline"}:
            self.mode_requested.emit(arg.lower())
            reply = f"Mode switched to {arg.lower()}."
        elif cmd == "/lang" and arg:
            low_arg = arg.lower()
            matched = next(
                (opt.code for opt in LANGUAGES if opt.code.lower() == low_arg or low_arg in opt.native_label.lower()),
                "",
            )
            if not matched:
                reply = f"Unknown language '{arg}'. Options: {', '.join(o.code for o in LANGUAGES)}"
            else:
                self.language_requested.emit(matched)
                reply = f"Language switched to {matched}."
        elif cmd == "/log":
            try:
                n = max(1, min(200, int(arg or "20")))
            except ValueError:
                n = 20
            tail = [msg for _cat, msg in self._log_handler.snapshot(limit=n)]
            reply = "\n".join(tail) if tail else "(no log records yet)"
        elif cmd == "/export":
            reply = self._export_active_chat()
        elif cmd == "/volume" and arg.lower() in {"up", "down", "mute"}:
            phrase = {"up": "volume up", "down": "volume down", "mute": "mute"}[arg.lower()]
            self.action_requested.emit(phrase)
            reply = f"Routed action: {phrase}"
        elif cmd == "/open" and arg:
            phrase = f"open {arg}"
            self.action_requested.emit(phrase)
            reply = f"Routed action: {phrase}"
        else:
            reply = "Unknown command. Type /help."

        for ln in reply.splitlines():
            self.append_line(ln, "info")
        return reply

    def _export_active_chat(self) -> str:
        if self._export_provider is None:
            return "Export unavailable."
        title, msgs = self._export_provider()
        safe_title = re.sub(r"[^A-Za-z0-9_-]+", "_", title).strip("_") or "chat"
        date_str = dt.date.today().isoformat()
        exports_dir = self._base_dir / "exports"
        exports_dir.mkdir(parents=True, exist_ok=True)
        out_path = exports_dir / f"{safe_title}-{date_str}.md"
        lines = [f"# {mask_secrets(title)} ({date_str})", ""]
        for m in msgs:
            lines.append(f"**{m.get('sender', 'eman')}:** {mask_secrets(str(m.get('text', '')))}")
            lines.append("")
        out_path.write_text("\n".join(lines), encoding="utf-8")
        return f"Exported chat to {out_path}"
