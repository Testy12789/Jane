"""Whisper operates on one complete utterance; reuse weights across turns."""

import os
from pathlib import Path
import re
import sys

import ctranslate2
from faster_whisper import WhisperModel

COMMAND_WORDS = ("Джейн. Открой калькулятор или проводник. Заметки, задачи, напоминания. "
                 "Засеки время. Поставь таймер. Отмени таймер. Напомни через минуту. Посчитай. Стоп.")


def clean_text(text):
    text = " ".join(text.split())
    # A saturated mic can produce a long run of a single letter or word.
    if not any(ch.isalnum() for ch in text) or re.search(
        r"([^\W\d_])\1{5,}|\b(\w+)(?:[\s,.!?-]+\2\b){5,}", text, re.I
    ):
        return ""
    text = re.sub(r"\s+([,.!?;:])", r"\1", text)
    if "а" <= text[0] <= "я" or text[0] == "ё":
        text = text[0].upper() + text[1:]
    return text


def add_cuda_paths():
    if sys.platform != "win32":
        return
    root = Path(ctranslate2.__file__).parent.parent / "nvidia"
    paths = os.environ.get("PATH", "").split(os.pathsep)
    for package in ("cublas", "cudnn", "cuda_nvrtc"):
        folder = root / package / "bin"
        if folder.is_dir() and str(folder) not in paths:
            paths.insert(0, str(folder))
    os.environ["PATH"] = os.pathsep.join(paths)


class STT:
    def __init__(self, lang="ru", model="small", device="auto", beam_size=5):
        self.lang = lang
        self.name = model
        self.beam_size = beam_size
        self.model = None
        self.auto = device == "auto"
        if self.auto:
            device = "cuda" if ctranslate2.get_cuda_device_count() else "cpu"
        self.device = device
        if device == "cuda":
            add_cuda_paths()

    def _decode(self, audio, commands):
        if self.model is None:
            precision = "int8_float16" if self.device == "cuda" else "int8"
            self.model = WhisperModel(self.name, device=self.device, compute_type=precision)
        segments, _ = self.model.transcribe(
            audio, language=self.lang, beam_size=self.beam_size, temperature=0.0,
            vad_filter=False, condition_on_previous_text=False,
            hotwords=COMMAND_WORDS if commands and self.lang == "ru" else None,
        )
        return clean_text(" ".join(part.text for part in segments))

    def transcribe(self, audio, *, commands=False):
        if not len(audio):
            return ""
        try:
            return self._decode(audio, commands)
        except (RuntimeError, ValueError, OSError) as exc:
            if not self.auto or self.device != "cuda":
                raise
            message = str(exc).lower()
            if not any(token in message for token in
                       ("cuda", "cublas", "cudnn", "out of memory", "int8_float16", "nvidia")):
                raise
            print(f"Не удалось использовать GPU ({exc}). Перехожу на CPU.", file=sys.stderr)
        self.model = None
        self.device = "cpu"
        return self._decode(audio, commands)
