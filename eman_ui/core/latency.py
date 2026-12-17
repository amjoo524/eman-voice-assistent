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
        duration = lambda key: int((self.stages[key] - self.started) * 1000) if key in self.stages else -1
        line = (
            f"latency: input={self.source} stt={duration('stt_done') - duration('stt_start') if 'stt_done' in self.stages and 'stt_start' in self.stages else -1}ms "
            f"voice_eos={duration('voice_eos')}ms stt_start={duration('stt_start')}ms stt_done={duration('stt_done')}ms "
            f"brain_first={duration('brain_first')}ms brain_total={duration('brain_done') - duration('brain_sent') if 'brain_done' in self.stages and 'brain_sent' in self.stages else -1}ms "
            f"reply_rendered={duration('reply_rendered')}ms "
            f"tts_first={duration('tts_first') - duration('tts_sent') if 'tts_first' in self.stages and 'tts_sent' in self.stages else -1}ms "
            f"total={duration('done')}ms backend={self.backend} model={self.model} mode={self.mode} retries={self.retries}+sdk_logged_in_log timeouts={self.timeouts} "
            f"resources_start[{self.start_resources}] resources_end[{self._resources()}]"
        )
        self._logger.info(line)
        return line
