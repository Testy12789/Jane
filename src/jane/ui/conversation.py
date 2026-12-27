"""Foreground dialogue adapter. Capture, inference and playback never overlap."""

import time
import tkinter as tk

from jane import desktop_jobs as jobs
from jane.core import facts
from jane.core.russian import human_duration
from jane.ui.style import MINT, NAV_ON, PURPLE, WHITE, button
from jane.voice.session import Session
from jane.voice.tts import Piper

STOP_COLOR = "#ab374c"


class Meter:
    def __init__(self, bar):
        self.canvas = tk.Canvas(bar, width=69, height=20, bg=bar["bg"], highlightthickness=0)
        self.bars = [self.canvas.create_rectangle(1+i*7, 3, 5+i*7, 18, width=0, fill="#ccd2e3")
                     for i in range(10)]

    def show(self, peak):
        if not self.canvas.winfo_manager():
            self.canvas.pack(side="right", padx=8)
        # Square-root scale keeps quiet speech visible.
        for i, block in enumerate(self.bars):
            color = ("#bd3850" if i >= 9 else "#148076" if i >= 6 else PURPLE)
            self.canvas.itemconfigure(block, fill=color if i < 10*peak**.5 else "#ccd2e3")

    def hide(self):
        self.canvas.pack_forget()


class Conversation:
    def __init__(self, app, side):
        self.app = app
        self.session = None
        self.old_value = None
        self.button = button(side, "Говорить с Jane", self.toggle, NAV_ON, MINT)
        self.button.pack(fill="x", padx=15, pady=(0, 10))
        app.root.bind("<Unmap>", self._unmap, add="+")
        app.root.bind("<F2>", lambda e: self.toggle())

    def _unmap(self, event):
        if event.widget is self.app.root and (self.active or self.app.recording):
            self.app.stop()

    @property
    def active(self):
        return self.session is not None

    def toggle(self):
        a = self.app
        if self.active:
            a.stop()
            return
        if a.job:
            return
        a.show("Диалог")
        if a.input():
            a.status.set("Сначала отправь или убери текст из поля ввода.")
            return
        try:
            Piper.discover()
        except RuntimeError as exc:
            a.write(str(exc) + "\n", "Система")
            return
        self.session = Session()
        a.draft.configure(state="disabled")
        self.button.configure(text="Завершить разговор", bg=STOP_COLOR, fg=WHITE,
                              activebackground=STOP_COLOR)
        a.write("Начни с «Джейн». Для выхода скажи «Джейн, стоп» или нажми Esc.\n", "Система")
        self.listen()

    def end(self, reason=None):
        if not self.active:
            return
        self.session = None
        self.button.configure(text="Говорить с Jane", bg=NAV_ON, fg=MINT, activebackground="#415075")
        self.app.draft.configure(state="normal")
        if reason:
            self.app.status.set(reason)

    def listen(self, _=None):
        if not self.active:
            return
        a = self.app
        if a.current != "Диалог" or a.root.state() == "iconic":
            self.end("Микрофон выключен.")
            return
        waiting = self.session.waiting_for_name
        a.work("Подготовка микрофона…", jobs.listen_turn, (waiting, a.preferences), self.process)

    def speak(self, text):
        self.app.work("Читаю вслух…", jobs.speak, (text, self.app.preferences), self.listen)

    def process(self, transcript):
        if not self.active:
            return
        a = self.app
        step = self.session.advance(transcript)
        if step.heard:
            a.write(step.heard + "\n", "Вы")
        kind, value = step.kind, step.value
        if kind == "end":
            self.end(value)
        elif kind == "listen":
            self.listen()
        elif kind == "review":
            self.end("Микрофон выключен. Проверь текст в поле ввода.")
            a.insert_example(step.heard)
            a.write(value + "\n", "Jane")
            a.work("Читаю вслух…", jobs.speak, (value, a.preferences), lambda _: None)
        elif kind == "ask":
            a.ask(value)
        elif kind == "say":
            if self.session.pending or self.session.follow:
                if self.session.pending and self.session.pending.kind == "timer" and a.timer.remaining():
                    value = "Это заменит текущий таймер. " + value
                if self.session.pending and self.session.pending.kind == "fact":
                    self.old_value = a.memory.facts().get(self.session.pending.value.name)
                    if self.old_value is not None:
                        value = "Это заменит предыдущую запись. " + value
                a.write(value + "\n", "Jane")
                self.speak(value)
            else:
                a.answer(value)
        elif kind == "repeat":
            self.speak(a.last or "Ещё нет ответа для повтора.")
        elif kind == "note":
            a.memory.add_note(value)
            a.answer("Заметка сохранена.")
        elif kind == "fact":
            a.memory.remember(value.name, value.value, expected=self.old_value)
            self.old_value = None
            a.answer("Запомнила.")
        elif kind == "lookup":
            answer = facts.lookup(a.memory, value)
            if answer is None:
                a.ask(step.heard)
            else:
                a.answer(answer)
        elif kind == "last_note":
            notes = a.memory.notes(1)
            a.answer("Последняя заметка. " + notes[0][1] if notes else "Заметок пока нет.")
        elif kind == "task":
            if value.due is not None and value.due <= time.time():
                a.answer("Это время уже прошло. Задача не сохранена.")
            else:
                a.memory.planner.add(value)
                a.answer("Задача сохранена.")
        elif kind == "list_tasks":
            a.answer(a.memory.planner.summary(value))
        elif kind == "timer":
            a.timer.start(value)
            a.answer("Таймер запущен на " + human_duration(value) + ".")
        elif kind == "timer_status":
            seconds = a.timer.remaining()
            a.answer("Таймер не запущен." if seconds is None else "Ещё " + human_duration(seconds, accusative=False) + ".")
        elif kind == "stop":
            a.timer.stop()
            a.answer("Таймер остановлен.")
        else:
            self.end("Неизвестная команда. Микрофон выключен.")
