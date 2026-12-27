"""A view of the exact profile facts included in Jane's local model context."""

from tkinter import messagebox, simpledialog, ttk
import tkinter as tk

from jane.core import facts
from jane.core.context import MAX_FACTS
from jane.ui.style import DIM, INK, PALE, PURPLE, WHITE, button, font, label, panel


class FactsPanel:
    def __init__(self, app, page, header):
        self.app, self.memory = app, app.memory
        self.entries = {}
        button(header, "+  Факт", self.create, PURPLE, WHITE).pack(side="right")
        button(header, "Обновить", self.refresh).pack(side="right", padx=8)
        label(page, "Эти записи доступны локальной модели во всех разговорах профиля.",
              10, DIM).pack(fill="x", pady=(0, 10))
        self.info = label(page, "", 10, DIM)
        self.info.pack(side="bottom", fill="x", pady=(12, 0))
        buttonrow = panel(page)
        buttonrow.pack(side="bottom", fill="x", pady=(14, 0))
        self.edit_btn = button(buttonrow, "Изменить значение", self.edit, PURPLE, WHITE)
        self.edit_btn.pack(side="left")
        self.drop_btn = button(buttonrow, "Забыть", self.forget, WHITE, "#a83246")
        self.drop_btn.pack(side="right")
        self.value = label(page, "", 11, INK, wraplength=540, height=3, justify="left")
        self.value.pack(side="bottom", fill="x", pady=(14, 0))
        self.value.bind("<Configure>", lambda e: self.value.configure(wraplength=max(180, e.width - 6)))
        body = panel(page, WHITE)
        body.pack(fill="both", expand=True)
        style = ttk.Style(page)
        style.configure("Facts.Treeview", background=WHITE, fieldbackground=WHITE,
                        foreground=INK, font=font(), rowheight=36, borderwidth=0)
        style.map("Facts.Treeview", background=[("selected", PALE)], foreground=[("selected", PURPLE)])
        self.tree = ttk.Treeview(body, columns=("name", "value"), show="headings", selectmode="browse",
                                 style="Facts.Treeview", height=5)
        self.tree.heading("name", text="Факт", anchor="w")
        self.tree.heading("value", text="Значение", anchor="w")
        self.tree.column("name", width=185, stretch=False)
        self.tree.column("value", width=270)
        scroll = tk.Scrollbar(body, command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.select())
        self.tree.bind("<Double-Button-1>", lambda e: self.edit() if self.tree.identify_row(e.y) else None)
        self.tree.bind("<Return>", lambda _: self.edit())
        self.empty = label(body, "В памяти пока нет фактов.", 11, DIM)

    def selected(self):
        ids = self.tree.selection()
        return self.entries.get(ids[0]) if ids else None

    def select(self):
        row = self.selected()
        self.edit_btn.configure(state="normal" if row else "disabled")
        self.drop_btn.configure(state="normal" if row else "disabled")
        self.value.configure(text=row[1] if row else "Пример в чате — «Запомни, что мой любимый предмет — физика».")

    def refresh(self, name=None):
        items = sorted(self.memory.facts().items())
        self.entries = {str(n): pair for n, pair in enumerate(items)}
        self.tree.delete(*self.tree.get_children())
        focus = "0"
        for idx, pair in self.entries.items():
            self.tree.insert("", "end", iid=idx, values=pair)
            if pair[0] == name:
                focus = idx
        self.info.configure(text=f"Занято  {len(items)} из {MAX_FACTS}     •     Не сохраняй пароли и ключи.")
        if items:
            self.empty.place_forget()
            self.tree.selection_set(focus)
            self.tree.see(focus)
        else:
            self.empty.place(relx=.5, rely=.5, anchor="center")
        self.select()

    def create(self):
        name = simpledialog.askstring("Новый факт", "Название, например «любимый предмет»",
                                      parent=self.app.root)
        if name is None:
            return
        value = simpledialog.askstring("Новый факт", "Что запомнить?", parent=self.app.root)
        if value is not None:
            name, value = facts.validate(name, value)
            self.apply(facts.Fact("set", name, value))

    def edit(self):
        if row := self.selected():
            name, old = row
            value = simpledialog.askstring("Изменить факт", name, initialvalue=old, parent=self.app.root)
            if value is not None:
                self.memory.remember(name, value, expected=old)
                self.refresh(name)

    def forget(self):
        if row := self.selected():
            self.apply(facts.Fact("forget", row[0]), selection=row)

    def apply(self, fact, selection=None):
        if fact.kind in {"get", "list"}:
            return facts.lookup(self.memory, fact)
        name = fact.name
        old = selection[1] if selection else self.memory.facts().get(name)
        if fact.kind == "forget":
            if old is None:
                return "Такой записи нет."
            if not messagebox.askyesno("Забыть факт?", f"Удалить «{name}» из памяти профиля?\n"
                                       "Старые диалоги останутся в истории.", parent=self.app.root):
                return "Отменено."
            self.memory.forget(name, expected=old)
            reply = "Факт удалён. История сохранена."
        else:
            title = "Заменить значение?" if old is not None else "Запомнить факт?"
            preview = f"{name} = {fact.value}"
            if old is not None:
                preview = f"Было — {old}\n\n" + preview
            if not messagebox.askyesno(title, preview, parent=self.app.root):
                return "Отменено."
            self.memory.remember(name, fact.value, expected=old)
            reply = f"Факт «{name}» сохранён."
        self.refresh(name)
        return reply
