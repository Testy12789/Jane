"""Slow operations execute off Tk's thread. Events carry no widget references."""

import asyncio
from dataclasses import dataclass, field, replace
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
from queue import SimpleQueue
from threading import Lock, Thread

from jane.core.cancellation import Cancellation, Cancelled, current
from jane.core.preferences import Preferences
from jane.llm import web
from jane.llm.manager import local_chat
from jane.voice.tts import Piper

# Cancellation can race with a model load, a pending read or a final audio block.
_audio = Lock()


@dataclass
class Job:
    events: SimpleQueue = field(default_factory=SimpleQueue)
    cancelled: Cancellation = field(default_factory=Cancellation)

    def send(self, kind, value):
        if not self.cancelled.is_set():
            self.events.put((kind, value))

    def start(self, work, *args):
        def run():
            token = current.set(self.cancelled)
            try:
                if not self.cancelled.is_set():
                    self.send("done", work(self, *args))
            except Cancelled:
                pass
            except Exception as exc:
                self.send("error", failure(exc))
            finally:
                current.reset(token)
        Thread(target=run, daemon=True).start()


def failure(exc):
    if isinstance(exc, ConnectionRefusedError):
        return "Ollama недоступна. Запустите её и повторите вопрос."
    if isinstance(exc, TimeoutError):
        return "Время ожидания истекло. Попробуйте ещё раз."
    if isinstance(exc, (ValueError, RuntimeError)):
        return str(exc)[:240]
    if isinstance(exc, ImportError):
        return "Не хватает зависимостей. Проверьте установку по README."
    if type(exc).__name__ == "PortAudioError":
        return "Не удалось открыть аудиоустройство. Проверьте микрофон и разрешения."
    return f"Не удалось выполнить действие ({type(exc).__name__})."


def ask(job, model, messages, startup):
    if startup:
        startup()
    if not job.cancelled.is_set():
        return local_chat(model, messages, emit=lambda s: job.send("chunk", s),
                          cancelled=job.cancelled)


def search(job, model, request):
    return asyncio.run(web.report(request, model))


def speak(job, text, options=Preferences()):
    with _audio:
        if not job.cancelled.is_set():
            Piper.discover().say(text, cancelled=job.cancelled,
                                 speed=options.speed, volume=options.volume)


def input_devices(job):
    from jane.voice.devices import inputs
    with _audio:
        if not job.cancelled.is_set():
            return inputs()


def check_input(job, options):
    from jane.voice.devices import check_signal, resolve
    with _audio:
        if not job.cancelled.is_set():
            device = resolve(options.microphone)
            if not job.cancelled.is_set():
                return check_signal(device, job.cancelled, lambda peak: job.send("level", peak))


def diagnostics(job, model):
    """Local file and Ollama inventory only. Never load a model or capture sound."""
    client = HTTPConnection("127.0.0.1", 11434, timeout=3)
    name = model.partition("/")[2]
    try:
        client.request("GET", "/api/tags")
        response = client.getresponse()
        if response.status != 200:
            raise ValueError
        data = json.loads(response.read(1024 * 1024))
        names = {item.get("name") for item in data["models"]}
        status = "установлена" if {name, name + ":latest"} & names else "не найдена"
    except (HTTPException, OSError, TypeError, KeyError, AttributeError, ValueError):
        status = "нет связи с Ollama"
    finally:
        client.close()
    try:
        piper = Piper.discover()
        voice = "установлен" if piper.executable.is_file() else "не найден"
    except (OSError, RuntimeError):
        voice = "проверь установку"
    path = os.getenv("JANE_MODEL", "")
    if path and Path(path).is_absolute():
        stt = "файлы найдены" if all((Path(path)/f).is_file() for f in ("model.bin", "config.json")) else "нет модели"
    else:
        stt = "проверка при диктовке"
    return f"{name} — {status}. Whisper — {stt}. Piper — {voice}."


def dictate(job, device=None):
    with _audio:
        if not job.cancelled.is_set():
            return _record(job, device=device)


def transcribe(job, path):
    from jane.llm.chat import voice_engine
    from jane.voice.recordings import transcribe_file
    with _audio:
        if not job.cancelled.is_set():
            recorder, _, stt = voice_engine()
            return transcribe_file(path, recorder.detect, stt, lambda text: job.send("status", text))


def listen_turn(job, commands, device=None):
    with _audio:
        if not job.cancelled.is_set():
            return _record(job, commands=commands, continuous=True, device=device)


def _record(job, *, commands=False, continuous=False, device=None):
    from jane.llm.chat import voice_engine
    from jane.voice.speech import level, listen
    recorder, default, stt = voice_engine()
    if isinstance(device, Preferences):
        from jane.voice.devices import resolve
        recorder = replace(recorder, pause_seconds=device.pause_ms / 1000)
        device = resolve(device.microphone, default)
    elif device is None:
        device = default
    if job.cancelled.is_set():
        return
    prompt = "Говорите, начиная с «Джейн»…" if commands else "Говорите…"
    audio = listen(recorder, device, ready=lambda: job.send("status", prompt),
                   cancelled=job.cancelled, meter=lambda peak: job.send("level", peak))
    if job.cancelled.is_set():
        return
    if recorder.reason == "limit":
        raise ValueError("Слишком длинная фраза. Попробуйте короче.")
    job.send("level", 0.0)
    job.send("status", "Распознаю речь…")
    result = stt.transcribe(level(audio), commands=commands)
    if not result and not continuous:
        raise ValueError("Не расслышала. Нажмите «Диктовка» и повторите.")
    return result
