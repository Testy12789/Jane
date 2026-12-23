"""Speech endpoints in samples, never rounded to tenths of a second."""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from faster_whisper.vad import VadOptions, get_speech_timestamps

RATE = 16000
BLOCK = 2560  # 160 ms, five Silero frames


def detector(config):
    options = VadOptions(speech_pad_ms=0, **config)

    def detect(audio):
        # Keep the original samples intact even if the VAD uses writable views.
        return get_speech_timestamps(audio.copy(), vad_options=options)

    return detect


def trim(audio, detect, padding):
    """Retain internal pauses so Whisper can use the whole sentence."""
    speech = detect(audio)
    if not speech:
        return np.empty(0, dtype=np.float32)
    return audio[max(0, speech[0]["start"] - padding):speech[-1]["end"] + padding]


@dataclass
class Recorder:
    detect: Callable[[np.ndarray], list[dict]]
    wait_seconds: float
    pause_seconds: float
    max_seconds: float
    padding_seconds: float
    reason: str = ""

    def __post_init__(self):
        if not (0 < self.wait_seconds <= 60 and 0 < self.max_seconds <= 30
                and 0 < self.pause_seconds < self.max_seconds
                and 0 <= self.padding_seconds <= self.pause_seconds):
            raise ValueError("Проверьте интервалы записи в config.yaml")

    def capture(self, blocks):
        """Check only a recent window while listening. Bound both wait and speech."""
        wait = round(RATE * self.wait_seconds)
        limit = round(RATE * self.max_seconds)
        pause = round(RATE * self.pause_seconds)
        pad = round(RATE * self.padding_seconds)
        buf = np.empty(wait + limit + BLOCK, dtype=np.float32)
        first = None
        last = n = 0
        self.reason = "end"
        for block in blocks:
            if not 0 < len(block) <= BLOCK:
                raise ValueError("Недопустимый размер звукового блока")
            buf[n:n + len(block)] = block
            n += len(block)
            offset = max(0, n - 15 * BLOCK)
            spans = self.detect(buf[offset:n])
            if spans:
                if first is None:
                    first = offset + spans[0]["start"]
                last = max(last, offset + spans[-1]["end"])
            if first is None:
                if n >= wait:
                    self.reason = "timeout"
                    break
            elif n - last >= pause:
                self.reason = "pause"
                break
            elif n - first >= limit:
                self.reason = "limit"
                break
        if first is None:
            return buf[:0]
        return buf[max(0, first - pad):min(n, last + pad, first + limit)].copy()
