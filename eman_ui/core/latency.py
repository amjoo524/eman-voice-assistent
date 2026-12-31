"""Small per-message stage timer and resource sampler for latency diagnosis."""

from __future__ import annotations

import logging
import os
import time

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None


class MessageLatency:
    def __init__(self, source: str, mode: str, backend: str, model: str) -> None:
        self.started = time.monotonic()
        self.source, self.mode, self.backend, self.model = source, mode, backend, model
        self.stages: dict[str, float] = {"input": self.started}
        self.retries = 0
        self.wake_detect_ms: int | None = None
        self.timeouts = "connect=10s/read=45s(configurable)"
        self.start_resources = self._resources()
        self._logger = logging.getLogger("eman.gemini_backend")

    @staticmethod
    def _resources() -> str:
        if psutil is None:
            return "ram=not_measured cpu=not_measured"
        try:
            proc = psutil.Process(os.getpid())
            return f"ram_free={psutil.virtual_memory().available / 1024**2:.0f}MB cpu={proc.cpu_percent(interval=None):.1f}%"
        except (OSError, psutil.Error):
            return "ram=not_measured cpu=not_measured"

    def mark(self, stage: str) -> None:
        self.stages.setdefault(stage, time.monotonic())

    def summary(self) -> str:
        self.mark("done")
        def elapsed(key: str) -> str:
            if key not in self.stages:
                return "n/a"
            return str(int((self.stages[key] - self.started) * 1000))

        def span(start: str, end: str) -> str:
            if start not in self.stages or end not in self.stages:
                return "n/a"
            return str(int((self.stages[end] - self.stages[start]) * 1000))

        wake_str = f"{self.wake_detect_ms}ms" if self.wake_detect_ms is not None else "n/a"
        line = (
            f"latency: input={self.source} wake_detect={wake_str} "
            f"stt_record={span('stt_record_start', 'voice_eos')}ms "
            f"stt_transcribe={span('stt_start', 'stt_done')}ms "
            f"brain_first={span('brain_sent', 'brain_first')}ms "
            f"brain_total={span('brain_sent', 'brain_done')}ms "
            f"tts_first={span('tts_sent', 'tts_first')}ms "
            f"tts_play={span('tts_first', 'tts_done')}ms "
            f"tts_total={span('tts_sent', 'tts_done')}ms "
            f"reply={elapsed('reply_rendered')}ms total={elapsed('done')}ms "
            f"backend={self.backend} model={self.model} mode={self.mode} retries_app={self.retries} "
            f"retries_sdk=see_log timeouts={self.timeouts} start[{self.start_resources}] end[{self._resources()}]"
        )
        self._logger.info(line)
        return line
