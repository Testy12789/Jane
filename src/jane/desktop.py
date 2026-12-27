"""Jane desktop for Windows and Linux. All Tk and SQLite access stays on this thread."""

import argparse
from contextlib import closing
from queue import Empty
import sqlite3
import tkinter as tk
from tkinter import messagebox

from jane import desktop_jobs as jobs
from jane.core import desktop as tools
from jane.core import facts
from jane.core.context import Memory, normalize
from jane.core.history import recall
from jane.core.preferences import Preferences
from jane.core.planner import stamp, task_action
from jane.core.russian import human_duration
from jane.llm import chat, web
from jane.llm.manager import LLManager
from jane.core.phrases import NOTE, READ, addressed, key

from jane.ui.style import (
    NAV, NAV_ON, PAPER, WHITE, INK, DIM, PURPLE, PALE, MINT, BORDER,
    font, panel, label, button, textbox, insert_answer, wave,
)
from jane.ui.tasks import TaskBoard
from jane.ui.conversation import Conversation, Meter
from jane.ui.history import Archive
from jane.ui.memory import FactsPanel
from jane.ui.settings import Settings
from jane.ui.navigation import Tab
from jane.ui.examples import Examples
from jane.ui.transcript import RecordingPage


DESKTOP_PROMPT = (
    " Ты работаешь в приложении Jane на компьютере. Микрофон включается кнопкой «Диктовка». "
    "Речь распознаёт Whisper, ответы даёт локальная модель через Ollama. "
    "Приложение может читать ответы вслух через Piper, вести заметки, задачи, напоминания, ставить таймер "
    "и открывать калькулятор или файловый менеджер с подтверждением. "
    "Доступ к интернету нужен только для веб-поиска и первоначальной загрузки моделей. "
    "Для поиска предложи пользователю нажать «Искать в сети». "
    "Ты отвечаешь текстом и не управляешь компьютером напрямую."
)


class Jane:
    def __init__(self, root, memory, startup=None):
        self.root, self.memory, self.startup = root, memory, startup
        self.model = chat.default_model()
        self.agent = LLManager(self.model, chat.PROMPT + DESKTOP_PROMPT, memory=memory)
        self.job = self.poll_id = self.current = self.job_screen = None
        self.recording = False
        self.preferences = Preferences.load(memory)
        self.last = ""
        self.previous_input = self.restore_on_error = ""
        self.timer = tools.Timer()
        self.status = tk.StringVar(value="Enter — отправить     ·     Shift + Enter — новая строка     ·     F1 — примеры")
        self.voice = tk.BooleanVar(value=False)
        self.pages, self.tabs = {}, {}
        root.title("Jane   •   " + memory.profile)
        icon = tk.PhotoImage(width=48, height=48)
        icon.put(NAV, to=(0, 0, 48, 48))
        for i, size in enumerate((5, 12, 8, 18, 12, 6, 10)):
            icon.put(MINT, to=(4+i*6, 24-size, 8+i*6, 24+size))
        root.iconphoto(True, icon)
        root.geometry(f"{min(1000, root.winfo_screenwidth()-40)}x{min(700, root.winfo_screenheight()-90)}")
        root.minsize(820, 590)
        root.configure(bg=PAPER)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.report_callback_exception = self.report
        side = panel(root, NAV, width=205)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        brand = panel(side, NAV)
        brand.pack(fill="x", padx=19, pady=(13, 12))
        wave(brand).pack(side="left")
        nameplate = panel(brand, NAV)
        nameplate.pack(side="left", padx=8)
        label(nameplate, "Jane", 19, WHITE, True).pack(anchor="w")
        model = self.model.partition("/")[2]
        display = "Qwen 3.5   ·   4B" if model == "qwen3.5:4b" else model[:15]
        label(nameplate, display, 9, "#adbcdf").pack(anchor="w")
        self.conversation = Conversation(self, side)
        self.content = panel(root)
        self.content.pack(side="left", fill="both", expand=True)
        self.notice = panel(self.content, "#ffefd2")
        button(self.notice, "Скрыть", self.notice.pack_forget, "#ffefd2").pack(side="right")
        button(self.notice, "Задачи", self.show_alerts, "#ffefd2").pack(side="right")
        self.alert_text = label(self.notice, "", 10, "#743d08", True)
        self.alert_text.pack(side="left", padx=12)
        self.alert_text.bind("<Configure>", lambda e: self.alert_text.configure(wraplength=max(100, e.width - 6)))
        pages = ("Диалог", "Задачи", "Заметки", "Аудио", "Память", "История", "Примеры", "Настройки")
        for i, name in enumerate(pages, 1):
            self.pages[name] = panel(self.content)
            self.tabs[name] = Tab(side, name, lambda n=name: self.show(n))
            root.bind(f"<Alt-Key-{i}>", lambda e, n=name: self.show(n))
        label(side, "ИНСТРУМЕНТЫ", 9, "#a0adcf", True).pack(fill="x", padx=26, pady=(10, 4))
        for title, phrase in (("Калькулятор", "Открой калькулятор"),
                              ("Мои файлы", "Открой проводник")):
            tool = button(side, title, lambda p=phrase: self.action(p), NAV, WHITE, anchor="w")
            tool.configure(pady=4)
            tool.pack(fill="x", padx=13)
        private = str(memory.path) == ":memory:"
        short = memory.profile if len(memory.profile) < 12 else memory.profile[:9] + "…"
        label(side, "Временный сеанс" if private else "Профиль  ·  " + short,
              10, "#bfcae8").pack(side="bottom", fill="x", padx=23, pady=11)
        self.timer_btn = button(side, "Таймер", self.timer_dialog, NAV_ON, MINT)
        self.timer_btn.pack(fill="x", padx=15, pady=(5, 8))
        side.bind("<Configure>", self.fit_sidebar)
        self.build_chat()
        self.tasks = TaskBoard(self.pages["Задачи"], self.heading("Задачи"), memory.planner)
        self.facts_panel = FactsPanel(self, self.pages["Память"], self.heading("Память"))
        self.build_notes()
        self.build_history()
        self.recorder_page = RecordingPage(self, self.pages["Аудио"], self.heading("Аудио"))
        self.examples = Examples(self, self.pages["Примеры"], self.heading("Примеры"))
        self.settings = Settings(self, self.pages["Настройки"], self.heading("Настройки"))
        self.show("Диалог")
        if self.memory.chats.current is not None:
            self.status.set("Продолжается последний диалог. Для другой темы нажми «+ Новый».")
        root.bind("<Control-n>", lambda e: self.new_chat())
        root.bind("<F1>", lambda e: self.show("Примеры"))
        root.bind("<Control-Return>", self.shortcut)
        root.bind("<Escape>", lambda e: self.stop())
        self.tick()
        self.alert_id = self.root.after(500, self.check_alerts)

    def fit_sidebar(self, event):
        padding = 2 if event.height < 630 else 4 if event.height < 675 else 6
        for tab in self.tabs.values():
            tab.button.configure(pady=padding)

    def show_alerts(self):
        self.notice.pack_forget()
        self.show("Задачи")
        self.tasks.change("late")

    def check_alerts(self):
        try:
            due = self.memory.planner.alerts()
            if due:
                title = " ".join(due[0].title.split())
                extra = f"  (+{len(due)-1})" if len(due) > 1 else ""
                self.alert_text.configure(text="Пора!   " + (title[:40] + "…" if len(title) > 42 else title) + extra)
                self.notice.pack(side="top", fill="x", before=self.pages[self.current])
                if self.current == "Задачи":
                    self.tasks.refresh()
        except sqlite3.OperationalError:
            self.status.set("База временно недоступна. Повторю проверку напоминаний.")
        finally:
            self.alert_id = self.root.after(1000, self.check_alerts)

    def report(self, kind, exc, tb):
        if self.conversation.active:
            self.stop()
        msg = str(exc) if isinstance(exc, (ValueError, sqlite3.Error)) else jobs.failure(exc)
        messagebox.showerror("Jane", msg, parent=self.root)

    def show(self, name):
        if self.current == name:
            return
        if self.recording or self.conversation.active or self.job_screen is self.settings:
            self.stop()
        if self.current:
            self.pages[self.current].pack_forget()
            self.tabs[self.current].select(False)
        self.current = name
        self.pages[name].pack(fill="both", expand=True, padx=26, pady=20)
        self.tabs[name].select(True)
        if name == "Диалог":
            self.draft.focus_set()
        elif name == "Заметки":
            self.load_notes()
        elif name == "Задачи":
            self.tasks.refresh()
        elif name == "Память":
            self.facts_panel.refresh()
        elif name == "История":
            self.history()
        elif name == "Примеры":
            self.examples.search.focus_set()

    def heading(self, name):
        head = panel(self.pages[name])
        head.pack(fill="x", pady=(0, 17))
        label(head, name, 19, bold=True).pack(side="left")
        return head

    def build_chat(self):
        page = self.pages["Диалог"]
        head = self.heading("Диалог")
        self.new_btn = button(head, "+ Новый", self.new_chat, PALE, PURPLE)
        self.new_btn.pack(side="left", padx=12)
        tk.Checkbutton(head, text="Читать вслух", variable=self.voice, bg=PAPER,
                       activebackground=PAPER, fg=INK, font=font(10), cursor="hand2"
                       ).pack(side="right")
        self.repeat = button(head, "Озвучить", self.replay, PALE, PURPLE, state="disabled")
        self.repeat.pack(side="right", padx=10)
        self.copy = button(head, "Копировать", self.copy_last, WHITE, INK, state="disabled")
        self.copy.pack(side="right")
        bottom = panel(page)
        bottom.pack(side="bottom", fill="x", pady=(12, 0))
        self.cancel = button(bottom, "Стоп", self.stop, PALE, PURPLE)
        self.meter = Meter(bottom)
        self.status_line = label(bottom, "", 10, DIM, textvariable=self.status, justify="left")
        self.status_line.pack(side="left", fill="x", expand=True)
        self.status_line.bind("<Configure>", lambda e: self.status_line.configure(wraplength=max(90, e.width - 6)))
        box = panel(page, WHITE, highlightbackground=BORDER, highlightcolor="#948bed", highlightthickness=2)
        box.pack(side="bottom", fill="x", pady=(14, 0))
        self.draft = textbox(box, height=3, undo=True)
        self.draft.pack(fill="x")
        self.hint = label(self.draft, "Сообщение для Jane…", 11, "#7b849e")
        self.hint.place(x=16, y=10)
        self.hint.bind("<Button-1>", lambda e: self.draft.focus_set())
        self.draft.bind("<<Modified>>", self.draft_changed)
        self.draft.bind("<Return>", self.enter)
        self.draft.bind("<Control-Up>", self.recall_draft)
        bar = panel(box, WHITE)
        bar.pack(fill="x", padx=10, pady=(0, 10))
        self.send_btn = button(bar, "Отправить", self.send, PURPLE, WHITE)
        self.send_btn.pack(side="right")
        self.mic = button(bar, "Диктовка", self.dictate, PALE, PURPLE)
        self.mic.pack(side="left")
        self.internet = button(bar, "Искать в сети", lambda: self.send(True))
        self.internet.pack(side="left", padx=4)
        self.to_note = button(bar, "В заметки", self.save_draft)
        self.to_note.pack(side="left")
        self.stage = panel(page, WHITE, highlightbackground=BORDER, highlightthickness=1)
        self.stage.pack(fill="both", expand=True)
        self.intro = panel(self.stage, WHITE)
        self.intro.place(relx=.5, rely=.5, anchor="center")
        self.mark = wave(self.intro, 2, PURPLE)
        self.mark.pack()
        self.greeting = label(self.intro, "Чем помочь?", 21, bold=True)
        self.greeting.pack(pady=(6, 4))
        label(self.intro, "Задай вопрос или начни разговор клавишей F2.", 11, DIM).pack()
        samples = panel(self.intro, WHITE)
        samples.pack(pady=(17, 0))
        for title, phrase in (("Посчитать", "Сколько будет 15% от 800?"),
                              ("Задача", "Добавь задачу подготовить слайды"),
                              ("Запомнить", "Запомни, что мой любимый предмет — физика")):
            button(samples, title, lambda p=phrase: self.offer_example(p),
                   PALE, PURPLE).pack(side="left", padx=4)
        more = button(self.intro, "Все примеры   →", lambda: self.show("Примеры"), WHITE, PURPLE)
        more.configure(pady=4)
        more.pack(pady=(5, 0))
        self.stage.bind("<Configure>", self.fit_intro)
        self.log = textbox(self.stage, state="disabled", width=24, height=3)
        self.log.tag_configure("Вы", foreground=DIM, font=font(10, True), spacing1=9, spacing3=2,
                               background="#f3f5fa", lmargin1=9, lmargin2=9)
        self.log.tag_configure("question", background="#f3f5fa", spacing3=8,
                               lmargin1=9, lmargin2=9, rmargin=6)
        self.log.tag_configure("Jane", foreground=PURPLE, font=font(10, True), spacing1=13, spacing3=4)
        self.log.tag_configure("Система", foreground="#99501b", font=font(10, True), spacing1=10)
        self.log.tag_configure("source", foreground=PURPLE, underline=True)
        self.log.tag_bind("source", "<ButtonRelease-1>", self.inspect_source)
        self.log.tag_bind("source", "<Enter>", lambda e: self.log.configure(cursor="hand2"))
        self.log.tag_bind("source", "<Leave>", lambda e: self.log.configure(cursor="xterm"))
        self.scroll = tk.Scrollbar(self.stage, command=self.log.yview)
        self.log.configure(yscrollcommand=self.scroll.set)

    def fit_intro(self, event):
        if event.height < 284:
            self.mark.pack_forget()
        elif not self.mark.winfo_manager():
            self.mark.pack(before=self.greeting)

    def draft_changed(self, event):
        if self.draft.get("1.0", "end-1c"):
            self.hint.place_forget()
        else:
            self.hint.place(x=16, y=10)
        self.draft.edit_modified(False)

    def write(self, text, role=None):
        if not self.log.winfo_manager():
            self.intro.place_forget()
            self.scroll.pack(side="right", fill="y")
            self.log.pack(fill="both", expand=True)
        follow = self.log.yview()[1] > .98 or role == "Вы"
        self.log.configure(state="normal")
        if role:
            self.log.insert("end", role + "\n", role)
        self.log.insert("end", text, "question" if role == "Вы" else ())
        self.log.configure(state="disabled")
        if follow:
            self.log.see("end")

    def insert_example(self, text):
        if not self.input():
            self.draft.insert("1.0", text)
        self.draft.focus_set()

    def offer_example(self, text, *, source=False):
        if self.job:
            return
        title = "Чтение страницы" if source else "Пример"
        if self.input() and not messagebox.askyesno(
                title, "Заменить текущий черновик новым текстом?", parent=self.root):
            return
        self.show("Диалог")
        self.clear_draft()
        self.insert_example(text)
        self.status.set("Можно дописать вопрос. Для чтения страницы нажми Enter и подтверди запрос." if source
                        else "Измени пример и нажми Enter. Для возврата к примерам нажми F1.")

    def input(self):
        return self.draft.get("1.0", "end-1c").strip()

    def clear_draft(self):
        self.draft.delete("1.0", "end")
        self.draft.edit_reset()

    def recall_draft(self, event=None):
        if self.previous_input and not self.conversation.active and not self.input():
            self.insert_example(self.previous_input)
            self.draft.see("end")
            return "break"

    def recover(self):
        if self.restore_on_error and not self.input():
            self.draft.insert("1.0", self.restore_on_error)
            self.status.set("Запрос вернулся в черновик. Его можно исправить.")
            if self.current == "Диалог":
                self.draft.focus_set()
        self.restore_on_error = ""

    def enter(self, event):
        if event.state & 1:
            return None
        self.send()
        return "break"

    def shortcut(self, event):
        if event.widget is self.draft:
            return "break"
        if self.current == "Заметки":
            self.save_note()
        else:
            self.send()
        return "break"

    def answer(self, text, streamed=False):
        if not streamed:
            self.write(text, "Jane")
        self.write("\n\n")
        self.last = text
        self.copy.configure(state="normal")
        self.repeat.configure(state="normal")
        if self.conversation.active:
            self.conversation.speak(text)
        elif self.voice.get():
            self.replay()

    def show_report(self, report):
        self.write("", "Jane")
        for index, line in enumerate(report.text.splitlines()):
            if index:
                self.write("\n")
            start = self.log.index("end-1c")
            self.write(line)
            if line in report.urls:
                self.log.tag_add("source", start, "end-1c")
        self.answer(report.text, streamed=True)
        if report.urls and not self.job:
            self.status.set("Нажми на ссылку, чтобы подготовить запрос на чтение страницы.")

    def inspect_source(self, event):
        if self.job or self.log.tag_ranges("sel"):
            return
        location = f"@{event.x},{event.y}"
        if "source" not in self.log.tag_names(location):
            return
        start, end = self.log.tag_prevrange("source", location + "+1c")
        link = self.log.get(start, end)
        request = web.route("/read " + link)
        self.offer_example("/read " + request.url + " ", source=True)

    def copy_last(self):
        if self.last:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.last)
            self.status.set("Ответ скопирован.")

    def replay(self):
        if self.last and not self.job:
            self.work("Читаю вслух…", jobs.speak, (self.last, self.preferences), lambda _: None)

    def action(self, text, action=None):
        if self.conversation.active or self.recording:
            self.stop()
        action = action or tools.local_action(text)
        if not action:
            return None
        kind, value = action
        if kind == "launch":
            if messagebox.askyesno("Jane", f"Открыть приложение «{value}»?", parent=self.root):
                tools.launch(value)
                return "Запрошен запуск приложения «" + value + "»."
            return "Запуск отменён."
        if kind == "timer":
            return self.set_timer(value)
        if kind == "timer_status":
            seconds = self.timer.remaining()
            return "Таймер не запущен." if seconds is None else "Осталось " + tools.clock_text(seconds) + "."
        if kind == "calc":
            return value.answer()
        if kind == "convert":
            return value.answer(explain=self.preferences.style == "study")
        if kind == "list_tasks":
            return self.memory.planner.summary(value)
        if kind in {"add_task", "remind"}:
            item = self.tasks.create(value)
            if item is None:
                return "Задача не сохранена."
            return "Задача добавлена." if item.due is None else f"Напомню {stamp(item.due, seconds=True)}, если окно открыто."
        if kind == "stop":
            self.timer.stop()
            return "Таймер выключен."
        return value

    def send(self, online=False):
        text = self.input()
        if self.job or not text or self.current != "Диалог":
            return
        if len(text) > 4000:
            raise ValueError("Сократите сообщение до 4000 символов.")
        cmd = text.partition(" ")[0].lower()
        if online or cmd in web.WEB_COMMANDS:
            try:
                request = web.route(text, button=True)
            except web.WebError as exc:
                self.status.set(str(exc))
                return
            if not messagebox.askyesno("Поиск в интернете",
                    f"Отправить в интернет?\n\n{request.target()}", parent=self.root):
                return
            self.clear_draft()
            self.write(text + "\n", "Вы")
            self.work("Проверяю источники…", jobs.search, (self.model, request), self.show_report,
                      recover=text)
            return
        line = addressed(text) or text
        match = NOTE.match(line)
        if match or cmd == "/note":
            body = line[match.end():] if match else text.partition(" ")[2]
            self.save_draft(body.strip())
            return
        if key(line) in READ:
            latest = self.memory.notes(1)
            reply = latest[0][1] if latest else "Заметок пока нет."
        elif task := task_action(line):
            reply = self.action(line, task)
        elif fact := facts.parse(line):
            reply = self.facts_panel.apply(fact)
            if fact.kind in {"set", "forget"} and reply != "Отменено.":
                self.clear_draft()
                self.write(reply + "\n", "Система")
                return
            if fact.kind in {"set", "forget"}:
                self.status.set(reply)
                return
            if fact.kind == "list":
                self.clear_draft()
                self.show("Память")
                return
        elif cmd == "/notes":
            reply = chat.commands(self.memory, text)
        elif cmd.startswith("/") and cmd not in {"/calc", "/convert"}:
            raise ValueError("В окне доступны /calc, /convert, /get, /remember, /memory, /note, /notes, /search, /news и /read.")
        else:
            reply = self.action(text)
        self.clear_draft()
        self.write(text + "\n", "Вы")
        if reply is not None:
            self.answer(reply)
            return
        self.ask(text)

    def ask(self, text):
        previous = recall(self.memory, text)
        if previous is not None:
            self.answer(previous)
            return
        messages = self.agent.messages_for(text)
        if not self.conversation.active:
            self.previous_input = text
        if instruction := self.preferences.instruction(spoken=self.conversation.active):
            messages[0]["content"] += "\n" + instruction
        self.write("", "Jane")
        start = self.log.index("end-1c")

        def finish(result):
            follow = self.log.yview()[1] > .98
            self.log.configure(state="normal")
            self.log.delete(start, "end-1c")
            insert_answer(self.log, result)
            self.log.configure(state="disabled")
            if follow:
                self.log.see("end")
            self.memory.save_turn(text, result)
            self.answer(result, streamed=True)
            if self.current == "История":
                self.history()

        self.work("Жду ответа локальной модели…", jobs.ask,
                  (self.model, messages, self.startup), finish,
                  recover="" if self.conversation.active else text)

    def dictate(self):
        if self.job:
            return

        def insert(text):
            self.draft.insert("end-1c", (" " if self.input() else "") + text)
            self.draft.see("end")
            self.status.set("Проверьте текст перед отправкой или сохранением.")
            self.draft.focus_set()

        self.work("Подготовка микрофона…", jobs.dictate, (self.preferences,), insert)

    def work(self, status, function, args, finish, *, recover="", screen=None):
        self.job_screen = screen
        self.restore_on_error = recover
        self.new_btn.configure(state="disabled")
        self.status.set(status)
        self.job = jobs.Job()
        self.finish = finish
        self.recording = function in (jobs.dictate, jobs.listen_turn, jobs.check_input)
        if not self.conversation.active:
            self.conversation.button.configure(state="disabled")
        for widget in (self.mic, self.internet, self.send_btn, self.repeat, self.to_note):
            widget.configure(state="disabled")
        self.copy.configure(state="disabled")
        self.cancel.pack(side="right")
        self.job.start(function, *args)
        self.poll_id = self.root.after(35, self.poll)

    def idle(self):
        screen, self.job_screen = self.job_screen, None
        self.new_btn.configure(state="normal")
        self.job = None
        self.recording = False
        self.meter.hide()
        self.conversation.button.configure(state="normal")
        self.cancel.pack_forget()
        for widget in (self.mic, self.internet, self.send_btn, self.to_note):
            widget.configure(state="normal")
        self.repeat.configure(state="normal" if self.last else "disabled")
        self.copy.configure(state="normal" if self.last else "disabled")
        self.status.set("Готова к работе")
        return screen

    def stop(self):
        self.conversation.end()
        if self.job:
            self.job.cancelled.set()
            self.root.after_cancel(self.poll_id)
            screen = self.idle()
            if screen is not None:
                screen.end()
                return
            self.write("\n")
            self.write("Остановлено.\n", "Система")
            self.recover()

    def poll(self):
        for _ in range(100):
            try:
                kind, value = self.job.events.get_nowait()
            except Empty:
                break
            if kind == "status":
                self.status.set(value)
                if self.job_screen is self.recorder_page:
                    self.recorder_page.status.set(value)
            elif kind == "level":
                (self.settings.meter if self.settings.running else self.meter).show(value)
            elif kind == "chunk":
                self.status.set("Печатаю ответ…")
                self.write(value)
            else:
                screen = self.idle()
                if screen is not None:
                    screen.end(value if kind == "error" else "")
                    if kind == "done":
                        self.finish(value)
                    return
                if kind == "error":
                    self.conversation.end("Голосовой режим выключен.")
                    self.write("\n")
                    self.write(value + "\n", "Система")
                    self.recover()
                else:
                    self.restore_on_error = ""
                    self.finish(value)
                return
        self.poll_id = self.root.after(35, self.poll)

    def build_notes(self):
        page = self.pages["Заметки"]
        head = self.heading("Заметки")
        button(head, "+  Новая", lambda: self.open_note(None), PURPLE, WHITE).pack(side="right")
        label(page, "Поиск по тексту", 10, DIM).pack(anchor="w", pady=(0, 5))
        self.needle = tk.StringVar()
        search = tk.Entry(page, textvariable=self.needle, font=font(), bd=0, fg=INK, bg=WHITE)
        search.pack(fill="x", ipady=8, pady=(0, 14))
        self.needle.trace_add("write", lambda *_: self.load_notes())
        footer = panel(page)
        footer.pack(side="bottom", fill="x", pady=(12, 0))
        button(footer, "Сохранить", self.save_note, PURPLE, WHITE).pack(side="right")
        self.drop = button(footer, "Удалить", self.delete_note, WHITE, "#a83246")
        self.drop.pack(side="right", padx=12)
        self.count = label(footer, "0 / 500", 10, DIM)
        self.count.pack(side="left")
        self.listbox = tk.Listbox(page, font=font(), fg=INK, bg=WHITE, bd=0,
                                  highlightthickness=0, selectbackground=PURPLE,
                                  activestyle="none", exportselection=False, height=6)
        self.listbox.pack(fill="both", expand=True)
        self.listbox.bind("<<ListboxSelect>>", self.pick)
        self.title = label(page, "Новая заметка", 11, bold=True)
        self.title.pack(anchor="w", pady=(15, 8))
        self.editor = textbox(page, height=6, undo=True)
        self.editor.pack(fill="both", expand=True)
        self.editor.bind("<<Modified>>", self.note_count)
        self.note_id = None
        self.original = ""
        self.drop.configure(state="disabled")

    def note_count(self, event):
        n = len(self.body())
        self.count.configure(text=f"{n} / 500", fg=DIM if n <= 500 else "#a83246")
        self.editor.edit_modified(False)

    def body(self):
        return self.editor.get("1.0", "end-1c").strip()

    def save_draft(self, body=None):
        if self.job:
            return
        text = self.input() if body is None else body
        if not text or len(text) > 500:
            raise ValueError("Для заметки нужно от 1 до 500 символов.")
        if messagebox.askyesno("Сохранить заметку?", text, parent=self.root):
            number = self.memory.add_note(text)
            self.clear_draft()
            self.status.set(f"Заметка №{number} сохранена.")
            self.write(f"Заметка №{number} сохранена.\n", "Система")

    def load_notes(self):
        query = normalize(self.needle.get())
        self.rows = [(i, s) for i, s in self.memory.notes(-1) if query in normalize(s)]
        self.listbox.delete(0, "end")
        for index, (number, text) in enumerate(self.rows):
            self.listbox.insert("end", f"  {number}    " + " ".join(text.split())[:95])
            if number == self.note_id:
                self.listbox.selection_set(index)
                self.listbox.see(index)
        if not self.rows:
            self.listbox.insert("end", "  Ничего не найдено" if query else "  Здесь появятся заметки")

    def pick(self, event):
        indices = self.listbox.curselection()
        if indices and self.rows:
            self.open_note(self.rows[indices[0]])

    def discard(self):
        return self.body() == self.original or messagebox.askyesno(
            "Заметки", "Отбросить несохранённые изменения?", parent=self.root)

    def open_note(self, row, force=False):
        if not force and not self.discard():
            self.load_notes()
            return
        self.note_id, self.original = row or (None, "")
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", self.original)
        self.editor.edit_reset()
        self.title.configure(text=f"Заметка №{self.note_id}" if row else "Новая заметка")
        self.drop.configure(state="normal" if row else "disabled")
        self.load_notes()
        self.editor.focus_set()

    def save_note(self):
        text = self.body()
        if self.note_id is None:
            number = self.memory.add_note(text)
        else:
            number = self.note_id
            self.memory.edit_note(number, self.original, text)
        self.needle.set("")
        self.open_note((number, text), force=True)

    def delete_note(self):
        if self.note_id and messagebox.askyesno(
                "Заметки", f"Удалить заметку №{self.note_id} вместе с правками?", parent=self.root):
            if not self.memory.delete_note(self.note_id, original=self.original):
                raise ValueError("Запись изменилась в другом окне. Откройте её заново.")
            self.open_note(None, force=True)

    def build_history(self):
        self.browser = Archive(self, self.pages["История"], self.heading("История"))
        self.query, self.archive = self.browser.query, self.browser.preview

    def history(self):
        self.browser.refresh(self.memory.chats.current)

    def reset_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.log.pack_forget()
        self.scroll.pack_forget()
        self.intro.place(relx=.5, rely=.5, anchor="center")
        self.last = ""
        self.previous_input = self.restore_on_error = ""
        self.copy.configure(state="disabled")
        self.repeat.configure(state="disabled")

    def new_chat(self):
        self.switch_chat(None)

    def switch_chat(self, number):
        if self.job:
            raise ValueError("Сначала заверши текущую операцию в диалоге.")
        if self.input() and not messagebox.askyesno(
                "Смена разговора", "Убрать неотправленный текст из поля ввода?", parent=self.root):
            return
        if number is None:
            self.memory.chats.new()
        else:
            self.memory.chats.select(number)
        self.clear_draft()
        self.reset_log()
        self.show("Диалог")
        if number is None:
            self.status.set("Новый диалог. Общие факты профиля сохранены.")
        else:
            for question, answer in self.memory.turns(30):
                self.write(question + "\n", "Вы")
                self.write("", "Jane")
                self.log.configure(state="normal")
                insert_answer(self.log, answer + "\n\n")
                self.log.configure(state="disabled")
                self.last = answer
            self.log.see("end")
            self.repeat.configure(state="normal" if self.last else "disabled")
            self.copy.configure(state="normal" if self.last else "disabled")
            self.status.set("Разговор открыт. Показаны последние 30 вопросов и ответов.")
        self.draft.focus_set()

    def clear_history(self):
        if self.job:
            raise ValueError("Сначала завершите текущую операцию в диалоге.")
        if messagebox.askyesno("История", "Удалить все диалоги профиля? Заметки, задачи и факты сохранятся.",
                               parent=self.root):
            self.memory.clear()
            self.history()
            self.reset_log()

    def timer_dialog(self):
        from tkinter.simpledialog import askinteger
        if self.conversation.active or self.recording:
            self.stop()
        if self.timer.remaining() is not None:
            if messagebox.askyesno("Таймер", "Остановить таймер?", parent=self.root):
                self.timer.stop()
        else:
            value = askinteger("Таймер", "Сколько минут засечь?", minvalue=1, maxvalue=1440,
                               initialvalue=5, parent=self.root)
            if value:
                self.set_timer(value * 60)

    def set_timer(self, seconds):
        if self.timer.remaining() is not None and not messagebox.askyesno(
                "Таймер", "Заменить работающий таймер?", parent=self.root):
            return "Оставила прежний таймер."
        self.timer.start(seconds)
        return "Таймер запущен на " + human_duration(seconds) + "."

    def tick(self):
        left = self.timer.remaining()
        if left == 0:
            self.timer.stop()
            self.timer_btn.configure(text="Таймер")
            messagebox.showinfo("Jane", "Время вышло!", parent=self.root)
        else:
            self.timer_btn.configure(text="Таймер" if left is None else "Стоп   " + tools.clock_text(left))
        self.tick_id = self.root.after(250, self.tick)

    def close(self):
        if self.recording or self.conversation.active:
            self.stop()
        if not self.discard() or not self.recorder_page.discard():
            return
        if self.timer.remaining() and not messagebox.askyesno(
                "Jane", "При выходе таймер остановится. Закрыть окно?", parent=self.root):
            return
        if self.job:
            self.job.cancelled.set()
            self.root.after_cancel(self.poll_id)
        self.root.after_cancel(self.tick_id)
        self.root.after_cancel(self.alert_id)
        self.root.destroy()


def main(startup=None):
    parser = argparse.ArgumentParser(description="Окно Jane")
    parser.add_argument("--private", action="store_true")
    parser.add_argument("--profile", default="default")
    args = parser.parse_args()
    root = tk.Tk()
    try:
        with closing(Memory(":memory:" if args.private else None, args.profile)) as memory:
            Jane(root, memory, startup)
            root.mainloop()
    except (ValueError, sqlite3.Error, OSError) as exc:
        messagebox.showerror("Jane", str(exc), parent=root)
        root.destroy()


if __name__ == "__main__":
    main()
