"""Profile preferences. The mic stays closed until an explicit test or capture."""

import json
import tkinter as tk
from tkinter import ttk

from jane import desktop_jobs as jobs
from jane.core.preferences import Preferences, STYLES
from jane.ui.conversation import Meter
from jane.ui.style import WHITE, PALE, PURPLE, BORDER, DIM, button, font, label, panel


class Settings:
    def __init__(self, app, page, head):
        self.app, self.running = app, False
        self.message = tk.StringVar(value="Выбери параметры и нажми «Сохранить».")
        self.save_btn = button(head, "Сохранить", self.save, PURPLE, WHITE)
        self.save_btn.pack(side="right")
        button(head, "Сбросить", self.reset, PALE, PURPLE).pack(side="right", padx=8)
        row = panel(page)
        row.pack(side="bottom", fill="x", pady=(8, 0))
        self.cancel = button(row, "Стоп", app.stop, PALE, PURPLE)
        self.meter = Meter(row)
        msg = label(row, "", 10, DIM, textvariable=self.message, justify="left")
        msg.pack(side="left", fill="x", expand=True)
        msg.bind("<Configure>", lambda e: msg.configure(wraplength=max(80, e.width - 6)))
        card = panel(page, WHITE, highlightbackground=BORDER, highlightthickness=1)
        card.pack(side="top", fill="x")
        card.columnconfigure(1, weight=1)
        self.mode = ttk.Combobox(card, state="readonly", font=font(11), width=15,
                                 values=[v[0] for v in STYLES.values()])
        self.mic = ttk.Combobox(card, state="readonly", font=font(10), width=22)
        self.devices = [("", "По умолчанию")]
        self.scan = button(card, "Обновить список", self.scan_devices, PALE, PURPLE)
        for i, (title, field) in enumerate((("Ответы Jane", self.mode), ("Микрофон", self.mic))):
            label(card, title, 10, bold=True).grid(row=i, column=0, sticky="w", padx=16, pady=14)
            field.grid(row=i, column=1, columnspan=2 if i == 0 else 1, sticky="ew", padx=(0, 15))
        self.scan.grid(row=1, column=2, sticky="e", padx=(0, 15))
        self.pause, self.speed, self.volume = [tk.IntVar() for _ in range(3)]
        self.scales = []
        for i, (name, var, low, high, step, unit) in enumerate((
                ("Конец фразы", self.pause, 600, 2400, 50, " мс"),
                ("Скорость речи", self.speed, 75, 140, 5, " %"),
                ("Громкость Jane", self.volume, 10, 100, 5, " %")), 2):
            label(card, name, 10, bold=True).grid(row=i, column=0, sticky="w", padx=16, pady=13)
            field = tk.Scale(card, orient="horizontal", from_=low, to=high, resolution=step,
                             variable=var, length=120, width=9, sliderlength=18, bd=0, bg=PURPLE,
                             troughcolor=PALE, activebackground=PURPLE, highlightthickness=0, showvalue=False)
            field.grid(row=i, column=1, sticky="ew", pady=6)
            self.scales.append(field)
            value = label(card, "", 10, PURPLE, True)
            value.grid(row=i, column=2, padx=16, sticky="e")
            var.trace_add("write", lambda *_, w=value, v=var, u=unit: w.configure(text=str(v.get()) + u))
        label(card, "После такой паузы Jane закончит запись. Проверка звука длится 3 секунды.",
              10, DIM, wraplength=500, justify="left").grid(row=5, column=0, columnspan=3,
                                                            sticky="w", padx=16, pady=(7, 12))
        actions = panel(page)
        actions.pack(fill="x", pady=(12, 0))
        self.test = button(actions, "Проверить микрофон", self.check, PALE, PURPLE)
        self.test.pack(side="left")
        self.play = button(actions, "Послушать голос", self.preview, PALE, PURPLE)
        self.play.pack(side="left", padx=8)
        self.probe = button(actions, "Диагностика", self.diagnostics)
        self.probe.pack(side="left")
        self.set_values(app.preferences)

    def set_values(self, options):
        self.mode.current(list(STYLES).index(options.style))
        self.pause.set(options.pause_ms)
        self.speed.set(options.speed)
        self.volume.set(options.volume)
        self.choose(options.microphone)

    def choose(self, identity):
        ids = [row[0] for row in self.devices]
        if identity not in ids:
            host, name = json.loads(identity)
            display = f"{name} · {host}"
            self.devices.append((identity, display + " (сохранён)"))
        self.mic.configure(values=[row[1] for row in self.devices])
        self.mic.current([row[0] for row in self.devices].index(identity))

    def options(self):
        if min(self.mode.current(), self.mic.current()) < 0:
            raise ValueError("Выбери режим и микрофон.")
        return Preferences(style=list(STYLES)[self.mode.current()],
                           microphone=self.devices[self.mic.current()][0], pause_ms=self.pause.get(),
                           speed=self.speed.get(), volume=self.volume.get())

    def save(self):
        options = self.options()
        options.save(self.app.memory)
        self.app.preferences = options
        self.message.set("Настройки действуют до закрытия окна." if str(self.app.memory.path) == ":memory:"
                         else "Настройки сохранены для этого профиля.")

    def reset(self):
        self.set_values(Preferences())
        self.message.set("Показаны исходные значения. Нажми «Сохранить», чтобы применить.")

    def run(self, title, function, args=(), finish=None):
        if self.app.job:
            self.message.set("Дождись завершения текущего действия или нажми Esc.")
            return
        self.running = True
        self.message.set(title)
        self.cancel.pack(side="right")
        self.app.work(title, function, args, finish or self.message.set, screen=self)

    def end(self, text="Проверка остановлена."):
        self.running = False
        self.meter.hide()
        self.cancel.pack_forget()
        self.message.set(text)

    def scan_devices(self):
        def show(devices):
            current = self.options().microphone
            self.devices = [("", "По умолчанию")] + [(k, v) for k, v, _ in devices]
            found = any(k == current for k, _ in self.devices)
            self.choose(current)
            if not found:
                self.message.set("Выбранный микрофон не найден. Подключи его или выбери другой.")
            else:
                self.message.set(f"Доступно устройств ввода — {len(devices)}. Запись не включалась.")
        self.run("Ищу устройства ввода…", jobs.input_devices, finish=show)

    def check(self):
        self.run("Скажи несколько слов. Jane проверяет уровень звука…", jobs.check_input, (self.options(),))

    def preview(self):
        self.run("Проигрываю пример…", jobs.speak, ("Привет! Я Джейн. Так звучит мой голос.", self.options()),
                 lambda _: self.message.set("Если голос подходит, нажми «Сохранить»."))

    def diagnostics(self):
        self.run("Проверяю локальные модели…", jobs.diagnostics, (self.app.model,))
