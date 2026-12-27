"""Sidebar with scalable line icons drawn by Tk. No icon fonts or external assets."""

from math import cos, sin, tau
import tkinter as tk

from jane.ui.style import MINT, NAV, NAV_ON, WHITE, button, panel

TEXT = "#c8d1eb"
HOVER = "#242f4d"


def draw_icon(c, name):
    def line(*points):
        c.create_line(*points, width=1.6, joinstyle="round", capstyle="round")

    def ring(x, y, radius):
        c.create_oval(x-radius, y-radius, x+radius, y+radius, width=1.5)

    if name == "Диалог":
        line(4, 4, 18, 4, 18, 15, 10, 15, 5, 19, 5, 15, 3, 15, 3, 4, 5, 4)
        line(7, 8, 14, 8)
        line(7, 11, 12, 11)
    elif name == "Задачи":
        line(18, 11, 18, 18, 4, 18, 4, 4, 13, 4)
        line(8, 10, 11, 13, 19, 4)
    elif name == "Заметки":
        line(4, 3, 17, 3, 17, 13, 12, 18, 4, 18, 4, 3)
        line(12, 18, 12, 13, 17, 13)
        line(7, 7, 14, 7)
        line(7, 10, 11, 10)
    elif name == "Память":
        line(5, 3, 16, 3, 16, 18, 10.5, 14, 5, 18, 5, 3)
    elif name == "Аудио":
        for i, size in enumerate((2, 5, 9, 4, 6)):
            line(2+i*4, 10-size, 2+i*4, 10+size)
    elif name == "История":
        c.create_arc(3, 3, 18, 18, start=195, extent=303, style="arc", width=1.5)
        line(2, 4, 2, 9, 7, 9)
        line(10, 6, 10, 11, 14, 13)
    elif name == "Примеры":
        ring(10, 10, 8)
        line(7, 8, 7, 7, 9, 6, 12, 6, 13, 8, 13, 9, 10, 11, 10, 12)
        line(10, 15, 10, 15.4)
    elif name == "Настройки":
        ring(10, 10, 3)
        ring(10, 10, 7)
        for i in range(8):
            x, y = cos(i*tau/8), sin(i*tau/8)
            line(10+7*x, 10+7*y, 10+9*x, 10+9*y)


class Tab:
    def __init__(self, parent, title, action):
        self.base = panel(parent, NAV)
        self.base.pack(fill="x", padx=12, pady=1)
        self.line = panel(self.base, NAV, width=3)
        self.line.pack(side="left", fill="y")
        self.icon = tk.Canvas(self.base, bg=NAV, highlightthickness=0, width=21, height=21,
                              cursor="hand2")
        self.icon.pack(side="left", padx=(11, 0))
        draw_icon(self.icon, title)
        self.button = button(self.base, title, action, NAV, TEXT, anchor="w")
        self.button.configure(pady=4, padx=10, activeforeground=WHITE)
        self.button.pack(side="left", fill="x", expand=True)
        for w in (self.base, self.icon, self.line):
            w.bind("<Button-1>", lambda e: self.button.invoke())
        self.base.bind("<Enter>", lambda e: self.paint(True))
        self.base.bind("<Leave>", lambda e: self.paint(False))
        self.button.bind("<FocusIn>", lambda e: self.paint(True))
        self.button.bind("<FocusOut>", lambda e: self.paint(False))
        self.select(False)

    def select(self, active):
        self.active = active
        self.paint(False)

    def paint(self, hover):
        bg = NAV_ON if self.active else HOVER if hover else NAV
        self.base.configure(bg=bg)
        self.icon.configure(bg=bg)
        self.line.configure(bg=MINT if self.active else bg)
        self.button.configure(bg=bg, fg=WHITE if self.active or hover else TEXT,
                              activebackground=NAV_ON if self.active else HOVER)
        for item in self.icon.find_all():
            field = "fill" if self.icon.type(item) == "line" else "outline"
            self.icon.itemconfigure(item, **{field: MINT if self.active else TEXT})
