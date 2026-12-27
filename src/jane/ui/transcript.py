"""Review a recording locally, outside the question and command input."""

from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

from jane import desktop_jobs as jobs
from jane.core.desktop import clock_text
from jane.core.phrases import TRANSCRIPT_INTRO
from jane.ui.style import DIM, PALE, PURPLE, WHITE, button, label, panel, textbox

FORMATS = ("*.wav", "*.ogg", "*.opus", "*.mp3", "*.m4a", "*.flac")


class RecordingPage:
    def __init__(self, app, page, head):
        self.app = app
        self.saved = ""
        self.status = tk.StringVar(value="Выбери запись, чтобы получить текст. Микрофон не включится.")
        self.open_btn = button(head, "Открыть файл", self.pick, PURPLE, WHITE)
        self.open_btn.pack(side="right")
        self.cancel = button(head, "Стоп", app.stop, PALE, PURPLE)
        label(page, "WAV, OGG, OPUS, MP3, M4A или FLAC   ·   до 5 минут и 64 МБ", 10, DIM).pack(anchor="w")
        label(page, "Jane распознаёт речь на компьютере. Проверь текст перед использованием.",
              10, DIM, wraplength=515, justify="left").pack(anchor="w", pady=(5, 15))
        info = label(page, "", 10, DIM, textvariable=self.status, justify="left")
        info.pack(side="bottom", fill="x", pady=(11, 0))
        info.bind("<Configure>", lambda e: info.configure(wraplength=max(80, e.width - 6)))
        actions = panel(page)
        actions.pack(side="bottom", fill="x", pady=(12, 0))
        self.buttons = []
        for title, action in (("Конспект в чате", self.outline), ("Копировать", self.copy),
                              ("Сохранить TXT", self.export), ("Очистить", self.clear)):
            control = button(actions, title, action, PALE if not self.buttons else WHITE,
                             PURPLE if not self.buttons else DIM, state="disabled")
            control.configure(padx=10)
            control.pack(side="left", padx=(0, 7))
            self.buttons.append(control)
        body = panel(page, WHITE)
        body.pack(fill="both", expand=True)
        self.editor = textbox(body, height=3, width=20, undo=True)
        bar = tk.Scrollbar(body, command=self.editor.yview)
        bar.pack(side="right", fill="y")
        self.editor.configure(yscrollcommand=bar.set)
        self.editor.pack(fill="both", expand=True)
        self.editor.bind("<<Modified>>", self.changed)
        self.editor.bind("<Control-s>", lambda e: self.export())

    def text(self):
        return self.editor.get("1.0", "end-1c").strip()

    def changed(self, _=None):
        self.editor.edit_modified(False)
        enabled = bool(self.text()) and self.app.job_screen is not self
        for control in self.buttons:
            control.configure(state="normal" if enabled else "disabled")

    def discard(self):
        return not self.text() or self.text() == self.saved or messagebox.askyesno(
            "Расшифровка", "Убрать несохранённый текст записи?", parent=self.app.root)

    def pick(self):
        if self.app.job:
            self.status.set("Дождись завершения текущего действия или нажми Esc.")
            return
        path = filedialog.askopenfilename(parent=self.app.root, title="Запись для расшифровки",
                                          filetypes=[("Аудиозаписи", FORMATS), ("Все файлы", "*")])
        if not path or not self.discard() or self.app.job:
            return
        self.status.set("Подготавливаю распознавание…")
        self.open_btn.pack_forget()
        self.cancel.pack(side="right")
        self.editor.configure(state="disabled")
        self.app.work(self.status.get(), jobs.transcribe, (path,), self.show, screen=self)
        self.changed()

    def end(self, text="Распознавание остановлено. Предыдущий текст сохранён в окне."):
        self.open_btn.pack(side="right")
        self.cancel.pack_forget()
        self.editor.configure(state="normal")
        self.changed()
        self.status.set(text)

    def replace(self, content):
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", content)
        self.editor.edit_reset()
        self.editor.yview_moveto(0)
        self.saved = ""
        self.changed()

    def show(self, result):
        self.replace(result.text)
        message = f"Длина записи {clock_text(result.seconds)}. Текст можно исправить и сохранить."
        if result.missed:
            message = f"Не удалось распознать фрагментов — {result.missed}. Пропуски отмечены в тексте."
        self.status.set(message)

    def clear(self):
        if self.discard():
            self.replace("")
            self.status.set("Текст очищен. Исходный файл остался на месте.")

    def selected(self):
        if self.editor.tag_ranges("sel"):
            return self.editor.get("sel.first", "sel.last").strip()
        return self.text()

    def copy(self):
        if text := self.selected():
            self.app.root.clipboard_clear()
            self.app.root.clipboard_append(text)
            self.status.set("Текст скопирован.")

    def export(self):
        text = self.text()
        if not text or self.app.job_screen is self:
            return
        path = filedialog.asksaveasfilename(parent=self.app.root, title="Сохранить текст",
                                           defaultextension=".txt", initialfile="Расшифровка.txt",
                                           filetypes=[("Текст UTF-8", "*.txt")])
        if path:
            if Path(path).suffix.lower() != ".txt":
                self.status.set("Для экспорта выбери файл с расширением .txt.")
                return
            try:
                Path(path).write_text(text + "\n", encoding="utf-8")
            except OSError:
                self.status.set("Не удалось записать файл. Выбери другую папку.")
                return
            self.saved = text
            self.status.set("Текст сохранён в файле TXT.")

    def outline(self):
        text = self.selected()
        if self.app.job or not text:
            return
        if len(TRANSCRIPT_INTRO) + len(text) > 4000:
            self.status.set(f"Выдели фрагмент до {4000-len(TRANSCRIPT_INTRO)} символов и повтори.")
            return
        if self.app.input() and not messagebox.askyesno(
                "Конспект", "Заменить черновик в диалоге текстом записи?", parent=self.app.root):
            return
        self.app.show("Диалог")
        self.app.clear_draft()
        self.app.insert_example(TRANSCRIPT_INTRO + text)
        self.app.status.set("Проверь цитату. Enter отправит её локальной модели и сохранит диалог в профиле.")
