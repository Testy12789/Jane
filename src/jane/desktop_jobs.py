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


def dictate(job):
    with _audio:
        if not job.cancelled.is_set():
            return _record(job)


def _record(job):
    from jane.llm.chat import voice_engine
    from jane.voice.speech import level, listen
    recorder, device, stt = voice_engine()
    if job.cancelled.is_set():
        return
    audio = listen(recorder, device, ready=lambda: job.send("status", "Говорите…"),
                   cancelled=job.cancelled)
    if job.cancelled.is_set():
        return
    if recorder.reason == "limit":
        raise ValueError("Слишком длинная фраза. Попробуйте короче.")
    job.send("status", "Распознаю речь…")
    result = stt.transcribe(level(audio))
    if not result:
        raise ValueError("Не расслышала. Нажмите «Диктовка» и повторите.")
    return result
