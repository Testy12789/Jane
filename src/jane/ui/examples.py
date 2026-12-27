"""Discoverable example commands, inserted only as editable drafts."""

import tkinter as tk

from jane.core.phrases import normalize
from jane.ui.style import DIM, INK, PALE, PURPLE, WHITE, button, font, label, panel

EXAMPLES = {
    "Учёба": (
        "Сколько будет пятнадцать процентов от 800?",
        "Вычисли (12 + 8) / 5",
        "Переведи 72 км/ч в м/с",
        "Сколько кубических сантиметров в двух литрах?",
        "Переведи 20 градусов Цельсия в градусы Фаренгейта",
        "Объясни закон Ома на примере фонарика",
        "Сравни последовательное и параллельное соединение",
        "Составь три вопроса по теме «Импульс тела»",
        "Проверь решение и объясни ошибку. 4 × 6 − 3 = 12",
    ),
    "Планы": (
        "Добавь задачу подготовить слайды",
        "Напомни через 10 минут проверить микрофон",
        "Напомни завтра в 09:30 взять зарядку",
        "Планы на завтра",
        "Покажи мои задачи",
        "Какой послезавтра день недели?",
        "Засеки две минуты и тридцать секунд",
        "Сколько осталось на таймере?",
        "Отмени таймер",
    ),
    "Память": (
        "Запомни, что мой любимый предмет — физика",
        "Какой мой любимый предмет?",
        "Запомни, что проект называется Маяк",
        "Как называется мой проект?",
        "Запиши в заметки взять мультиметр и провода",
        "Прочитай последнюю заметку",
        "Повтори мой последний вопрос",
    ),
    "Поиск": (
        "/search официальный сайт олимпиад по физике",
        "/news космические исследования",
        "/read https://www.python.org/ Что такое Python?",
    ),
}
KEYS = "F2 — разговор    ·    Esc — стоп    ·    Ctrl + N — новый диалог"


class Examples:
    def __init__(self, app, page, header):
        self.app = app
        self.topic = "Все"
        self.filters = {}
        self.rows = []
        self.query = tk.StringVar()
        label(header, "Вставь пример и измени его под себя.", 10, DIM).pack(side="right")
        label(page, "Поиск по тексту команды", 10, DIM).pack(anchor="w", pady=(0, 6))
        self.search = tk.Entry(page, textvariable=self.query, font=font(), bg=WHITE, fg=INK,
                               bd=0, insertbackground=PURPLE)
        self.search.pack(fill="x", ipady=8)
        self.search.bind("<Return>", lambda e: self.choose())
        self.search.bind("<Down>", self.focus_list)
        row = panel(page)
        row.pack(fill="x", pady=12)
        for title in ("Все", *EXAMPLES):
            tab = button(row, title, lambda name=title: self.select(name))
            tab.configure(padx=11, pady=5)
            tab.pack(side="left", padx=(0, 5))
            self.filters[title] = tab
        self.count = label(row, "", 10, DIM)
        self.count.pack(side="right")
        bottom = panel(page)
        bottom.pack(side="bottom", fill="x", pady=(12, 0))
        self.use = button(bottom, "Вставить в чат", self.choose, PURPLE, WHITE)
        self.use.pack(side="right")
        label(bottom, "Команда запустится только после отправки.", 10, DIM).pack(side="left")
        label(page, KEYS, 10, DIM).pack(side="bottom", anchor="w", pady=(12, 0))
        middle = panel(page, WHITE)
        middle.pack(fill="both", expand=True)
        scroll = tk.Scrollbar(middle)
        scroll.pack(side="right", fill="y")
        self.listbox = tk.Listbox(middle, height=3, relief="flat", borderwidth=0,
                                  highlightthickness=0, font=font(11), fg=INK, bg=WHITE,
                                  exportselection=False, activestyle="none", selectbackground=PALE,
                                  selectforeground=PURPLE, yscrollcommand=scroll.set)
        self.listbox.pack(fill="both", expand=True, padx=10, pady=10)
        scroll.configure(command=self.listbox.yview)
        self.listbox.bind("<Return>", lambda e: self.choose())
        self.listbox.bind("<Double-Button-1>", lambda e: self.choose())
        self.query.trace_add("write", lambda *_: self.refresh())
        self.select(self.topic)

    def focus_list(self, _):
        if self.rows:
            self.listbox.focus_set()
        return "break"

    def select(self, topic):
        self.topic = topic
        for title, widget in self.filters.items():
            widget.configure(bg=PALE if title == topic else WHITE, fg=PURPLE if title == topic else INK)
        self.refresh()

    def refresh(self):
        terms = normalize(self.query.get()).split()
        self.rows = [phrase for title, phrases in EXAMPLES.items() if self.topic in ("Все", title)
                     for phrase in phrases if all(t in normalize(phrase) for t in terms)]
        self.count.configure(text=str(len(self.rows)))
        self.listbox.delete(0, "end")
        self.use.configure(state="normal" if self.rows else "disabled")
        if self.rows:
            self.listbox.insert("end", *self.rows)
            self.listbox.selection_set(0)
            self.listbox.activate(0)
            self.listbox.see(0)
        else:
            self.listbox.insert("end", "Нет совпадений. Попробуй другое слово.")

    def choose(self):
        sel = self.listbox.curselection()
        if not sel or sel[0] >= len(self.rows) or self.app.job:
            return
        self.app.offer_example(self.rows[sel[0]])
