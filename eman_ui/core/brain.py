"""Abstract BrainBackend interface for Eman text/voice AI providers."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class BrainBackend(QObject):
    """Abstract interface that any AI backend (Gemini, local LLM, mock) implements."""

    reply_ready = Signal(str)
    error_occurred = Signal(str)
    first_chunk = Signal()
    chunk_received = Signal(str)
    retry_occurred = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)

    def has_api_key(self) -> bool:
        """Return True if the backend is configured and ready to answer."""
        return True

    def generate_reply(self, messages: list[dict[str, str]], language: str) -> None:
        """Asynchronously generate a reply for the given conversation context."""
        raise NotImplementedError
