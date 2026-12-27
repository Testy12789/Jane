"""Task list and editable reminder preview. No operating-system scheduler."""

import time
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from jane.core.planner import Draft, parse_when, stamp
from jane.ui.style import DIM, INK, PALE, PAPER, PURPLE, WHITE, button, font, label, panel, textbox

FILTERS = {
    "open": "В работе", "today": "Сегодня", "tomorrow": "Завтра",
    "late": "Срок прошёл", "done": "Готово",
}
RED = "#ad364b"


class TaskDialog(simpledialog.Dialog):
    def __init__(self, parent, draft, title):
        self.initial = draft
        super().__init__(parent, title)

    def body(self, master):
        master.configure(bg=PAPER, padx=14, pady=10)
        label(master, "Что нужно сделать?", 12, bold=True).pack(anchor="w", pady=6)
        self.title_box = textbox(master, width=48, height=3)
        self.title_box.pack(fill="x")
        self.title_box.insert("1.0", self.initial.title)
        self.title_box.bind("<Shift-Return>", self.newline)
        label(master, "Когда напомнить", 11, bold=True).pack(anchor="w", pady=(16, 5))
        self.when = tk.StringVar(value=self.existing())
        self.entry = tk.Entry(master, textvariable=self.when, font=font(), bd=0, bg=WHITE, fg=INK)
        self.entry.pack(fill="x", ipady=8)
        row = panel(master)
        row.pack(anchor="w", pady=8)
        for text, value in (("Через 10 мин", "через 10 минут"), ("Через час", "через час"),
                            ("Завтра в 9", "завтра в 09:00"), ("Без срока", "")):
            button(row, text, lambda v=value: self.when.set(v), PALE, PURPLE).pack(side="left", padx=(0, 5))
        label(master, "Можно указать дату и время, например 25.05.2028 14:30.", 10, DIM).pack(anchor="w")
        label(master, "Уведомления появляются только в открытом окне Jane.", 10, DIM).pack(anchor="w")
        self.error = label(master, "", 10, RED, wraplength=480, justify="left")
        self.error.pack(fill="x", pady=(6, 0))
        return self.title_box

    def newline(self, event):
        self.title_box.insert("insert", "\n")
        return "break"

    def existing(self):
        return stamp(self.initial.due, seconds=True) if self.initial.due is not None else ""

    def buttonbox(self):
        row = panel(self, self["bg"])
        row.pack(fill="x", padx=12, pady=(0, 10))
        button(row, "Сохранить", self.ok, PURPLE, WHITE).pack(side="right")
        button(row, "Отмена", self.cancel).pack(side="right", padx=10)
        self.bind("<Escape>", self.cancel)
        self.entry.bind("<Return>", self.ok)
        self.title_box.bind("<Return>", self.ok)

    def validate(self):
        try:
            title = self.title_box.get("1.0", "end-1c").strip()
            when = self.when.get().strip()
            if when == self.existing():
                due = self.initial.due
            elif when:
                due, extra = parse_when(when)
                if extra:
                    raise ValueError("В поле времени оставь только дату или интервал.")
            else:
                due = None
            self.result = Draft(title, due).checked()
            return True
        except ValueError as exc:
            self.error.configure(text=str(exc))
            return False


class TaskBoard:
    def __init__(self, parent, header, planner):
        self.parent, self.planner = parent, planner
        self.scope = "open"
        self.rows, self.filters = {}, {}
        button(header, "+  Задача", self.create, PURPLE, WHITE).pack(side="right")
        button(header, "Обновить", self.refresh).pack(side="right", padx=8)
        bar = panel(parent)
        bar.pack(fill="x", pady=(0, 12))
        for scope, text in FILTERS.items():
            btn = button(bar, text, lambda s=scope: self.change(s))
            btn.pack(side="left", padx=(0, 6))
            self.filters[scope] = btn
        self.footer = label(parent, "", 10, DIM)
        self.footer.pack(fill="x", side="bottom", pady=(8, 0))
        controls = panel(parent)
        controls.pack(side="bottom", fill="x", pady=(10, 0))
        self.toggle_btn = button(controls, "Выполнено", self.toggle, PURPLE, WHITE)
        self.toggle_btn.pack(side="left")
        self.edit_btn = button(controls, "Изменить", self.edit)
        self.edit_btn.pack(side="left", padx=8)
        self.snooze_btn = button(controls, "На 10 мин позже", self.snooze)
        self.snooze_btn.pack(side="left")
        self.remove_btn = button(controls, "Удалить", self.remove, WHITE, RED)
        self.remove_btn.pack(side="right")
        self.preview = label(parent, "", 11, INK, justify="left", wraplength=555, height=3)
        self.preview.pack(side="bottom", fill="x", pady=(10, 0))
        self.preview.bind("<Configure>", lambda e: self.preview.configure(wraplength=max(200, e.width - 6)))
        body = panel(parent, WHITE)
        body.pack(fill="both", expand=True)
        style = ttk.Style(parent)
        style.configure("Tasks.Treeview", background=WHITE, fieldbackground=WHITE,
                        foreground=INK, font=font(), rowheight=36, borderwidth=0)
        style.map("Tasks.Treeview", background=[("selected", PALE)], foreground=[("selected", PURPLE)])
        style.configure("Tasks.Treeview.Heading", font=font(10, True))
        self.tree = ttk.Treeview(body, columns=("title", "due"), show="headings", selectmode="browse",
                                 style="Tasks.Treeview", height=5)
        self.tree.column("title", width=290, minwidth=140)
        self.tree.column("due", width=180, minwidth=165, stretch=False)
        self.tree.heading("title", text="Задача", anchor="w")
        self.tree.heading("due", text="Напоминание", anchor="w")
        self.tree.tag_configure("late", foreground=RED)
        self.tree.tag_configure("done", foreground=DIM)
        scrollbar = tk.Scrollbar(body, command=self.tree.yview)
        scrollbar.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.select())
        self.tree.bind("<Double-Button-1>", lambda e: self.edit() if self.tree.identify_row(e.y) else None)
        self.tree.bind("<Return>", lambda _: self.edit())
        self.empty = label(body, "", 11, DIM)
        self.empty.configure(bg=WHITE)

    def selected(self):
        ids = self.tree.selection()
        return self.rows.get(ids[0]) if ids else None

    def select(self):
        row = self.selected()
        for widget in (self.toggle_btn, self.edit_btn, self.remove_btn):
            widget.configure(state="normal" if row else "disabled")
        self.toggle_btn.configure(text="Вернуть" if row and row.done else "Выполнено")
        self.snooze_btn.configure(state="normal" if row and not row.done else "disabled")
        preview = " ".join(row.title.split()) if row else "Выбери задачу или создай новую."
        self.preview.configure(text=preview)

    def change(self, scope):
        self.scope = scope
        self.refresh()

    def refresh(self, focus=None):
        current = self.selected()
        if focus is None and current:
            focus = current.number
        for scope, btn in self.filters.items():
            btn.configure(bg=PALE if self.scope == scope else WHITE, fg=PURPLE if self.scope == scope else INK)
        rows = self.planner.items(self.scope)
        self.rows = {str(item.number): item for item in rows}
        self.tree.delete(*self.tree.get_children())
        now = time.time()
        for idx, item in self.rows.items():
            tag = "done" if item.done else "late" if item.due and item.due <= now else ""
            self.tree.insert("", "end", iid=idx, tags=(tag,),
                             values=(" ".join(item.title.split()), stamp(item.due)))
        if rows:
            self.empty.place_forget()
            idx = str(focus) if str(focus) in self.rows else str(rows[0].number)
            self.tree.selection_set(idx)
            self.tree.focus(idx)
            self.tree.see(idx)
        else:
            self.empty.configure(text="Пока нет задач в этом списке.")
            self.empty.place(relx=.5, rely=.5, anchor="center")
        self.footer.configure(text=f"В списке  ·  {len(rows)}     •     Уведомления работают, пока окно Jane открыто.")
        self.select()

    def create(self, draft=None):
        result = TaskDialog(self.parent.winfo_toplevel(), draft or Draft(""), "Новая задача").result
        if result is None:
            return None
        number = self.planner.add(result)
        self.scope = "open"
        self.refresh(number)
        return result

    def edit(self):
        item = self.selected()
        if item:
            result = TaskDialog(self.parent, Draft(item.title, item.due), "Изменить задачу").result
            if result:
                self.planner.edit(item, result)
                self.refresh(item.number)

    def toggle(self):
        if item := self.selected():
            self.planner.toggle(item)
            self.refresh()

    def snooze(self):
        if (item := self.selected()) and not item.done:
            at = max(int(time.time()), item.due or 0) + 600
            self.planner.edit(item, Draft(item.title, at))
            self.refresh(item.number)

    def remove(self):
        if (item := self.selected()) and messagebox.askyesno(
                "Удалить задачу?", item.title, parent=self.parent):
            self.planner.remove(item)
            self.refresh()
