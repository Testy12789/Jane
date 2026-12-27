"""Slow operations execute off Tk's thread. Events carry no widget references."""

import asyncio
from dataclasses import dataclass, field
from queue import SimpleQueue
from threading import Event, Lock, Thread

from jane.llm import web
from jane.llm.manager import local_chat
from jane.voice.tts import Piper

# Cancellation can race with a model load, a pending read or a final audio block.
_audio = Lock()


@dataclass
class Job:
    events: SimpleQueue = field(default_factory=SimpleQueue)
    cancelled: Event = field(default_factory=Event)

    def send(self, kind, value):
        if not self.cancelled.is_set():
            self.events.put((kind, value))

    def start(self, work, *args):
        def run():
            try:
                self.send("done", work(self, *args))
            except Exception as exc:
                self.send("error", failure(exc))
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
    return asyncio.run(web.answer(request, model))


def speak(job, text):
    with _audio:
        if not job.cancelled.is_set():
            Piper.discover().say(text, cancelled=job.cancelled)


def dictate(job, device=None):
    with _audio:
        if not job.cancelled.is_set():
            return _record(job, device=device)


def listen_turn(job, commands, device=None):
    with _audio:
        if not job.cancelled.is_set():
            return _record(job, commands=commands, continuous=True, device=device)


def _record(job, *, commands=False, continuous=False, device=None):
    from jane.llm.chat import voice_engine
    from jane.voice.speech import level, listen
    recorder, default, stt = voice_engine()
    device = default if device is None else device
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
