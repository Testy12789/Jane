"""Local TTS. Piper receives plain text on stdin. User audio stays in memory."""

from dataclasses import dataclass
import json
from math import gcd
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from jane.core.units import spoken_conversion

VOICE = "ru_RU-irina-medium.onnx"


def data_dir():
    env = "LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME"
    return Path(os.getenv(env) or Path.home() / ".local/share") / "Jane"


def spoken_text(text, limit=440):
    """Keep links, code blocks and long bibliographies on screen only."""
    if converted := spoken_conversion(text):
        text = converted
    summary, _, sources = text.partition("\nИсточники · проверено")
    if summary.startswith("Показываю найденные материалы") and sources:
        titles = re.findall(r"^\[\d+\] (.+?) · ", sources, re.MULTILINE)
        summary = ". ".join(titles[:3]) or summary
    summary = re.sub(r"\x60{3}.*?(?:\x60{3}|$)", " Код на экране. ", summary, flags=re.S)
    summary = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", summary)
    summary = re.sub(r"(?:https?://|www\.)\S+|\[\d+\]", "", summary, flags=re.I)
    if re.fullmatch(r"[^=\n]+[=≈]\s*[-\d,]+…?", summary):
        for symbol, word in (("×", "умножить на"), ("÷", "разделить на"),
                             ("+", "плюс"), ("-", "минус"), ("^", "в степени"),
                             ("=", "равно"), ("≈", "приблизительно равно")):
            summary = summary.replace(symbol, " " + word + " ")
    summary = re.sub(r"[\x60*_#<>|~\[\]]", " ", summary)
    summary = re.sub(r"\bJane\b", "Джейн", summary, flags=re.I)
    summary = re.sub(r"\bИИ\b", "искусственный интеллект", summary)
    summary = re.sub(r"\s+([.,!?;:])", r"\1", summary)
    summary = " ".join(summary.split())
    if not any(ch.isalnum() for ch in summary):
        return "Ответ на экране."
    if len(summary) > limit:
        prefix = summary[:limit]
        stop = max(prefix.rfind(c) for c in ".!?")
        prefix = prefix[:stop+1] if stop > limit // 2 else prefix.rsplit(" ", 1)[0] + "."
        return prefix + " Продолжение на экране."
    return summary


class OutputError(RuntimeError):
    pass


@dataclass(frozen=True)
class Piper:
    executable: Path
    model: Path
    rate: int

    @classmethod
    def discover(cls):
        base = data_dir()
        local = base / "piper" / ("Scripts/piper.exe" if os.name == "nt" else "bin/piper")
        binary = os.getenv("JANE_PIPER") or (local if local.is_file() else shutil.which("piper"))
        model = Path(os.getenv("JANE_VOICE") or base / "voices" / VOICE).expanduser()
        if not binary or not model.is_file():
            raise OutputError("Для озвучивания установите Piper и русский голос по инструкции в README.md.")
        try:
            config = json.loads(Path(str(model) + ".json").read_text(encoding="utf-8"))
            rate = int(config["audio"]["sample_rate"])
            if not 8000 <= rate <= 96000:
                raise ValueError
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise OutputError("Проверьте файл настроек голоса .onnx.json.") from exc
        return cls(Path(binary), model, rate)

    def synthesize(self, text, *, speed=100):
        """Return mono signed 16-bit little-endian PCM without playing it."""
        if type(speed) is not int or not 75 <= speed <= 140:
            raise ValueError("Скорость речи должна быть от 75 до 140 процентов.")
        try:
            result = subprocess.run(
                [str(self.executable), "-m", str(self.model), "--output-raw",
                 "--sentence-silence", "0.16", "--length-scale", f"{100/speed:.5f}"],
                input=(spoken_text(text) + "\n").encode("utf-8"),
                env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
                capture_output=True, check=True, timeout=45,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise OutputError("Не удалось запустить синтез. Проверьте Piper и модель голоса.") from exc
        if not result.stdout or len(result.stdout) % 2:
            raise OutputError("Синтезатор не вернул звуковые данные.")
        return result.stdout

    def say(self, text, *, cancelled=None, speed=100, volume=75):
        import numpy as np
        import sounddevice as sd
        from scipy.signal import resample_poly

        if type(volume) is not int or not 10 <= volume <= 100:
            raise ValueError("Громкость должна быть от 10 до 100 процентов.")
        if cancelled is not None and cancelled.is_set():
            return
        pcm = self.synthesize(text, speed=speed)
        if cancelled is not None and cancelled.is_set():
            return
        try:
            rate = int(sd.query_devices(kind="output")["default_samplerate"])
            samples = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768
            if rate != self.rate:
                factor = gcd(rate, self.rate)
                samples = resample_poly(samples, rate // factor, self.rate // factor)
            # Finish playback before the next microphone stream is opened.
            with sd.OutputStream(channels=1, samplerate=rate, dtype="float32") as output:
                samples = np.clip(samples * (volume / 100), -1, 1)
                step = len(samples) if cancelled is None else rate // 10
                for start in range(0, len(samples), step):
                    if cancelled is not None and cancelled.is_set():
                        output.abort()
                        return
                    output.write(samples[start:start+step])
            time.sleep(0.18)
        except (OSError, ValueError, sd.PortAudioError) as exc:
            raise OutputError("Устройство воспроизведения недоступно.") from exc


class Speaker:
    def __init__(self, enabled=False):
        self.enabled = enabled
        self.last = ""

    def speak(self, text, *, force=False):
        self.last = text
        if self.enabled or force:
            try:
                Piper.discover().say(text)
                return True
            except (OutputError, ImportError, OSError) as exc:
                self.enabled = False
                print(f"Озвучивание выключено. {exc}", file=sys.stderr)
        return False
