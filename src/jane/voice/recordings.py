"""Offline decoding and segmentation of a single, deliberately chosen voice recording."""

from dataclasses import dataclass
from pathlib import Path

import av
import numpy as np

from jane.core.cancellation import checkpoint
from jane.voice.speech import InputFilter, level
from jane.voice.vad import RATE

FORMATS = {".wav": "wav", ".ogg": "ogg", ".opus": "ogg", ".mp3": "mp3", ".m4a": "mov", ".flac": "flac"}
MAX_BYTES = 64 * 1024 * 1024
MAX_SAMPLES = 300 * RATE
MAX_SEGMENT = 23 * RATE
PAD = RATE // 4
TOO_LONG = "Длина записи больше 5 минут. Выбери более короткий фрагмент."


@dataclass(frozen=True)
class Transcript:
    text: str
    seconds: int
    missed: int


def _decode(file, fmt):
    resample = av.AudioResampler(format="fltp", rate=RATE)
    pieces = []
    size = 0

    def append(frame):
        nonlocal size
        for part in resample.resample(frame):
            size += part.samples
            if size > MAX_SAMPLES:
                raise ValueError(TOO_LONG)
            # Use the same channel average as WAV input. A float stereo downmix
            # with a centre gain of 1/sqrt(2) can amplify identical channels.
            pieces.append(part.to_ndarray().mean(axis=0, dtype=np.float32))

    # File object + explicit demuxer. No playlist autodetection, protocols or
    # external references. Discard metadata and ignore cover artwork.
    with av.open(file, mode="r", format=fmt, options={"protocol_whitelist": "none"}) as source:
        if not source.streams.audio:
            raise ValueError("В файле нет звуковой дорожки.")
        stream = source.streams.audio[0]
        if stream.duration and stream.time_base and stream.duration * stream.time_base > 301:
            raise ValueError(TOO_LONG)
        for frame in source.decode(stream):
            checkpoint()
            if frame.sample_rate < 4000 or frame.sample_rate > 192000 or len(frame.layout.channels) > 8:
                raise ValueError("Необычный формат звука. Подойдёт запись в WAV или MP3.")
            append(frame)
        append(None)
    if not size:
        raise ValueError("Пустая аудиозапись.")
    return InputFilter(RATE).apply(np.concatenate(pieces))


def decode(path):
    path = Path(path)
    fmt = FORMATS.get(path.suffix.lower())
    if not fmt:
        raise ValueError("Подойдут WAV, OGG, OPUS, MP3, M4A и FLAC.")
    try:
        if not path.is_file():
            raise ValueError("Выбери обычный звуковой файл.")
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("Размер записи больше 64 МБ.")
        checkpoint()
        with path.open("rb") as file:
            return _decode(file, fmt)
    except (av.error.FFmpegError, OSError, EOFError) as exc:
        raise ValueError("Не удалось прочитать запись. Проверь файл и его формат.") from exc


def _quiet_cut(samples, start, end):
    """Split unbroken speech at a low-energy interval, at least 2 s from the tail."""
    stop = min(end - RATE * 2, start + MAX_SEGMENT)
    size = RATE // 25
    offset = stop - 4 * RATE
    frames = samples[offset:stop].reshape(-1, size)
    power = np.mean(np.square(frames), axis=1)
    return offset + int(np.argmin(power)) * size + size // 2


def ranges(samples, spans):
    """Join nearby intervals. Pad gaps only, never duplicate spoken samples."""
    groups = []
    for span in spans:
        left, right = int(span["start"]), int(span["end"])
        if groups and left - groups[-1][1] <= RATE * 2 and right - groups[-1][0] <= MAX_SEGMENT:
            groups[-1][1] = right
        else:
            groups.append([left, right])
    for i, (start, end) in enumerate(groups):
        before = (groups[i-1][1] + start) // 2 if i else 0
        after = (end + groups[i+1][0]) // 2 if i+1 < len(groups) else len(samples)
        left = max(before, start - PAD)
        end = min(after, end + PAD)
        while end - left > MAX_SEGMENT + 2 * PAD:
            cut = _quiet_cut(samples, left, end)
            yield left, cut
            left = cut
        yield left, end


def transcribe_file(path, detect, stt, progress=lambda _: None):
    progress("Читаю аудиофайл…")
    samples = decode(path)
    checkpoint()
    progress("Ищу фрагменты речи…")
    sections = list(ranges(samples, detect(samples)))
    if not sections:
        raise ValueError("В записи не обнаружена речь.")
    lines = []
    missed = 0
    for i, (start, end) in enumerate(sections, 1):
        checkpoint()
        progress(f"Распознаю фрагмент {i} из {len(sections)}…")
        phrase = stt.transcribe(level(samples[start:end]), commands=False)
        if not phrase:
            missed += 1
        lines.append(phrase or "[Не удалось распознать фрагмент]")
    checkpoint()
    if missed == len(lines):
        raise ValueError("Речь не удалось распознать. Попробуй более чёткую запись.")
    return Transcript("\n\n".join(lines), round(len(samples)/RATE), missed)
