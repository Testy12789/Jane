"""Conversation list, searchable preview and explicit switching between contexts."""

import tkinter as tk
from datetime import datetime
from tkinter import messagebox, simpledialog

from jane.core.context import normalize
from jane.ui.style import DIM, INK, PALE, PURPLE, WHITE, button, font, insert_answer, label, panel, textbox


class Archive:
    def __init__(self, app, page, header):
        self.app = app
        self.store = app.memory.chats
        self.rows = []
        self.query = tk.StringVar()
        button(header, "+  Новый", app.new_chat, PURPLE, WHITE).pack(side="right")
        button(header, "Очистить всё", app.clear_history, WHITE, "#a83246").pack(side="right", padx=8)
        label(page, "Поиск по названию или тексту разговора", 10, DIM).pack(anchor="w", pady=(0, 7))
        self.search = tk.Entry(page, font=font(), textvariable=self.query, bd=0, fg=INK, bg=WHITE)
        self.search.pack(fill="x", ipady=8, pady=(0, 14))
        controls = panel(page)
        controls.pack(side="bottom", fill="x", pady=(14, 0))
        self.open_btn = button(controls, "Продолжить", self.resume, PURPLE, WHITE)
        self.open_btn.pack(side="right")
        self.drop_btn = button(controls, "Удалить", self.drop, WHITE, "#a83246")
        self.drop_btn.pack(side="left")
        self.rename_btn = button(controls, "Переименовать", self.rename)
        self.rename_btn.pack(side="left", padx=8)
        body = panel(page)
        body.pack(fill="both", expand=True)
        lhs = panel(body, WHITE, width=202)
        lhs.pack(side="left", fill="y", padx=(0, 10))
        lhs.pack_propagate(False)
        self.label = label(lhs, "Разговоры", 10, DIM, True)
        self.label.pack(anchor="w", padx=10, pady=10)
        scrollbar = tk.Scrollbar(lhs)
        scrollbar.pack(side="right", fill="y")
        self.listbox = tk.Listbox(lhs, borderwidth=0, highlightthickness=0, activestyle="none",
                                 bg=WHITE, fg=INK, font=font(11), selectbackground=PALE,
                                 selectforeground=PURPLE, exportselection=False,
                                 yscrollcommand=scrollbar.set)
        self.listbox.pack(fill="both", expand=True)
        scrollbar.configure(command=self.listbox.yview)
        rhs = panel(body, WHITE)
        rhs.pack(fill="both", expand=True)
        self.caption = label(rhs, "", 11, INK, True, justify="left", wraplength=300)
        self.caption.pack(fill="x", padx=12, pady=(10, 0))
        self.caption.bind("<Configure>", lambda e: self.caption.configure(wraplength=max(180, e.width - 6)))
        self.details = label(rhs, "", 10, DIM)
        self.details.pack(fill="x", padx=12, pady=(2, 4))
        self.preview = textbox(rhs, width=20, height=3)
        scroll = tk.Scrollbar(rhs, command=self.preview.yview)
        scroll.pack(side="right", fill="y")
        self.preview.configure(yscrollcommand=scroll.set)
        self.preview.pack(fill="both", expand=True)
        self.preview.tag_configure("role", foreground=PURPLE, font=font(10, True))
        self.preview.tag_configure("match", background="#fff2bf")
        self.listbox.bind("<<ListboxSelect>>", lambda _: self.display())
        self.listbox.bind("<Double-Button-1>", lambda _: self.resume())
        self.listbox.bind("<Return>", lambda _: self.resume())
        self.query.trace_add("write", lambda *_: self.refresh())
        self.search.bind("<Return>", lambda _: self.resume())

    def selected(self):
        indices = self.listbox.curselection()
        return self.rows[indices[0]] if indices and indices[0] < len(self.rows) else None

    def refresh(self, focus=None):
        self.rows = self.store.list(self.query.get())
        self.listbox.delete(0, "end")
        self.label.configure(text=f"Разговоры  ·  {len(self.rows)}")
        selected = 0
        for index, row in enumerate(self.rows):
            marker = "● " if row.number == self.store.current else "    "
            self.listbox.insert("end", marker + row.title)
            if row.number == focus:
                selected = index
        if self.rows:
            self.listbox.selection_set(selected)
            self.listbox.activate(selected)
            self.listbox.see(selected)
        self.display()

    def display(self):
        row = self.selected()
        for control in (self.open_btn, self.drop_btn, self.rename_btn):
            control.configure(state="normal" if row else "disabled")
        box = self.preview
        box.configure(state="normal")
        box.delete("1.0", "end")
        self.caption.configure(text=row.title if row else "")
        self.details.configure(text="")
        if not row:
            box.insert("end", "Совпадений нет." if self.query.get() else "История пока пуста.")
        else:
            date = datetime.fromtimestamp(row.updated).strftime("%d.%m.%Y  ·  %H:%M") if row.updated else ""
            self.details.configure(text=f"{date}    Вопросов  ·  {row.size}")
            needle = normalize(self.query.get())
            first = None
            for question, answer in self.store.pairs(row.number):
                for role, message in (("Вы", question), ("Jane", answer)):
                    box.insert("end", role + "\n", "role")
                    start = box.index("end-1c")
                    if role == "Jane":
                        insert_answer(box, message)
                    else:
                        box.insert("end", message, ())
                    if needle and needle in normalize(message):
                        box.tag_add("match", start, "end-1c")
                        first = first or start
                    box.insert("end", "\n\n", ())
            box.yview(first or "end")
        box.configure(state="disabled")

    def resume(self):
        if row := self.selected():
            self.app.switch_chat(row.number)

    def rename(self):
        row = self.selected()
        if row:
            name = simpledialog.askstring("Название", "Новое название разговора", initialvalue=row.title,
                                          parent=self.app.root)
            if name is not None:
                self.store.rename(row.number, name)
                self.refresh(row.number)

    def drop(self):
        row = self.selected()
        if not row or self.app.job:
            if row:
                raise ValueError("Сначала заверши текущую операцию.")
            return
        if messagebox.askyesno("Удалить разговор?", f"«{row.title}»\n\nДругие разговоры и факты останутся.",
                               parent=self.app.root):
            reset = row.number == self.store.current
            self.store.remove(row.number)
            if reset:
                self.app.reset_log()
            self.refresh()
