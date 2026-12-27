"""Exercise actual Tk widgets on a hidden window with a temporary profile."""

import time
import unittest
from unittest.mock import patch

try:
    import tkinter as tk
except ImportError:
    tk = None

from jane.core.context import Memory
from jane.core.planner import Draft


@unittest.skipIf(tk is None, "Tk is not installed")
class WindowTest(unittest.TestCase):
    def setUp(self):
        self.errors = []
        from jane.desktop import Jane
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.memory = Memory(":memory:")
        self.addCleanup(self.memory.close)
        self.app = Jane(root, self.memory)
        self.addCleanup(self.cleanup)
        root.report_callback_exception = self.report
        root.update()

    def report(self, kind, value, tb):
        self.errors.append(value)

    def cleanup(self):
        self.app.timer.stop()
        with patch("tkinter.messagebox.askyesno", return_value=True):
            self.app.close()
        if self.errors:
            raise self.errors[0]

    def settle(self):
        deadline = time.monotonic() + 3
        while self.app.job and time.monotonic() < deadline:
            self.app.root.update()
            time.sleep(.005)
        self.assertIsNone(self.app.job)

    def test_submit_with_stream_and_history(self):
        app = self.app

        def response(job, *args):
            job.send("chunk", "Готово.")
            return "Готово."

        with patch("jane.desktop.jobs.ask", response), patch("jane.desktop.jobs.speak") as voice:
            app.draft.insert("end", "Привет")
            app.send_btn.invoke()
            self.settle()
            voice.assert_not_called()
        self.assertEqual(self.memory.turns(), [("Привет", "Готово.")])
        app.show("История")
        self.assertIn("Готово.", app.archive.get("1.0", "end"))
        app.query.set("другое")
        self.assertNotIn("Готово.", app.archive.get("1.0", "end"))

    def test_cancel_pending_result(self):
        app = self.app
        with patch("jane.desktop.jobs.ask", return_value="Не сохранить"):
            app.draft.insert("end", "Привет")
            app.send_btn.invoke()
            app.cancel.invoke()
            app.root.update()
        self.assertEqual(self.memory.turns(), [])
        self.assertFalse(app.job)
        self.assertEqual(app.input(), "Привет")

    def test_recover_failed_prompt_without_overwriting_next_draft(self):
        a = self.app
        with patch("jane.desktop.jobs.ask", side_effect=ConnectionRefusedError()):
            a.insert_example("Первый вопрос")
            a.send()
            self.settle()
            self.assertEqual(a.input(), "Первый вопрос")
            a.send()
            a.insert_example("Следующий черновик")
            self.settle()
            self.assertEqual(a.input(), "Следующий черновик")
            a.clear_draft()
            a.recall_draft()
            self.assertEqual(a.input(), "Первый вопрос")
            a.clear_draft()
            a.new_chat()
            a.recall_draft()
            self.assertFalse(a.input())
            self.assertFalse(self.memory.turns())

    def test_internet_button_never_confirms_profile_writes(self):
        a = self.app
        with patch("tkinter.messagebox.askyesno", return_value=True) as confirm, \
                patch("jane.desktop.jobs.search") as remote:
            for text in ("Запиши в заметки личный текст", "/remember тест = да", "Не ищи прогноз погоды"):
                a.clear_draft()
                a.insert_example(text)
                a.internet.invoke()
                self.assertEqual(a.input(), text)
            confirm.assert_not_called()
            remote.assert_not_called()

    def test_formatting_does_not_change_saved_text(self):
        app = self.app
        text = "Это **пример** ответа."

        def response(job, *args):
            job.send("chunk", text)
            return text

        with patch("jane.desktop.jobs.ask", response):
            app.draft.insert("end", "Тест")
            app.send_btn.invoke()
            self.settle()
        self.assertIn("Это пример ответа.", app.log.get("1.0", "end"))
        self.assertEqual(self.memory.turns(), [("Тест", text)])
        self.assertTrue(app.log.tag_ranges("strong"))

    def test_format_prose_but_keep_code_and_raw_answer(self):
        app = self.app
        raw = "## Закон Ома\n- **Формула** — `I=U/R`\n```python\nprint('**x**')\n```"
        with patch("jane.desktop.jobs.ask", return_value=raw):
            app.insert_example("Объясни закон Ома")
            app.send()
            self.settle()
        shown = app.log.get("1.0", "end")
        for token in ("heading", "list", "strong", "inline", "code"):
            self.assertTrue(app.log.tag_ranges(token), token)
        self.assertIn("print('**x**')", shown)
        self.assertNotIn("**Формула**", shown)
        self.assertEqual(app.last, raw)
        self.assertEqual(self.memory.turns()[-1][-1], raw)

    def test_search_examples_is_draft_only(self):
        a = self.app
        a.tabs["Примеры"].button.invoke()
        a.examples.query.set("через микрофон")
        a.examples.use.invoke()
        self.assertEqual(a.current, "Диалог")
        self.assertIn("10 минут", a.input())
        self.assertFalse(a.job)
        self.assertFalse(a.memory.planner.items())
        existing = a.input()
        a.show("Примеры")
        a.examples.query.set("")
        a.examples.select("Поиск")
        with patch("tkinter.messagebox.askyesno", return_value=False):
            a.examples.use.invoke()
        self.assertEqual(a.input(), existing)
        self.assertEqual(a.current, "Примеры")
        a.examples.query.set("нет совпадения")
        self.assertEqual(str(a.examples.use["state"]), "disabled")

    def test_only_collected_url_is_interactive(self):
        from jane.llm.web import Report
        a = self.app
        real = "https://example.org/article"
        text = f"Источники\nhttps://example.org/other\n{real}"
        with patch("jane.desktop.jobs.search") as remote:
            a.show_report(Report(text, (real,)))
            start, end = a.log.tag_ranges("source")
            self.assertEqual(a.log.get(start, end), real)
            self.assertEqual(a.last, text)
            self.assertFalse(a.input())
            remote.assert_not_called()
        a.reset_log()
        self.assertFalse(a.log.tag_ranges("source"))

    def test_clear_history_keeps_notes(self):
        app = self.app
        self.memory.save_turn("Вопрос", "Ответ")
        self.memory.add_note("задача")
        app.show("История")
        with patch("tkinter.messagebox.askyesno", return_value=True):
            app.clear_history()
        self.assertEqual(self.memory.turns(), [])
        self.assertEqual(self.memory.notes(), [(1, "задача")])

    def test_switch_search_rename_and_remove_one_chat(self):
        app = self.app
        self.memory.save_turn("Какую тему взять?", "Школьный проект")
        n = self.memory.chats.current
        app.new_chat()
        self.memory.save_turn("Другая тема", "отдельно")
        app.show("История")
        app.query.set("школьный")
        self.assertIn("проект", app.archive.get("1.0", "end"))
        with patch("tkinter.simpledialog.askstring", return_value="Защита"):
            app.browser.rename()
        app.browser.resume()
        self.assertEqual(self.memory.chats.current, n)
        self.assertEqual(app.last, "Школьный проект")
        self.assertNotIn("отдельно", app.log.get("1.0", "end"))
        app.show("История")
        with patch("tkinter.messagebox.askyesno", return_value=True):
            app.browser.drop()
        self.assertEqual(len(self.memory.chats.list()), 1)
        self.assertIsNone(self.memory.chats.current)
        self.assertEqual(app.last, "")

    def test_switch_preserves_unsubmitted_draft_on_cancel(self):
        app = self.app
        self.memory.save_turn("старый вопрос", "ответ")
        n = self.memory.chats.current
        app.draft.insert("end", "Мой черновик")
        with patch("tkinter.messagebox.askyesno", return_value=False):
            app.new_btn.invoke()
        self.assertEqual(app.input(), "Мой черновик")
        self.assertEqual(self.memory.chats.current, n)

    def test_review_dictation_and_manage_note(self):
        app = self.app
        with patch("jane.desktop.jobs.dictate", return_value="Проверить микрофон"):
            app.mic.invoke()
            self.settle()
        self.assertFalse(self.memory.turns())
        self.assertEqual(app.input(), "Проверить микрофон")
        with patch("tkinter.messagebox.askyesno", return_value=False):
            app.to_note.invoke()
        self.assertEqual(self.memory.notes(), [])
        with patch("tkinter.messagebox.askyesno", return_value=True):
            app.to_note.invoke()
            app.show("Заметки")
            app.open_note(app.rows[0])
            app.editor.insert("end", " завтра")
            app.save_note()
            app.needle.set("ЗАВТРА")
            self.assertEqual(app.rows, [(1, "Проверить микрофон завтра")])
            app.delete_note()
        self.assertFalse(self.memory.notes())

    def test_launch_and_web_require_consent(self):
        app = self.app
        with patch("tkinter.messagebox.askyesno", return_value=False), \
             patch("jane.desktop.tools.launch") as launch, patch("jane.desktop.jobs.search") as web:
            app.draft.insert("end", "Открой калькулятор")
            app.send_btn.invoke()
            app.draft.insert("end", "новости науки")
            app.internet.invoke()
            self.assertEqual(app.input(), "новости науки")
            launch.assert_not_called()
            web.assert_not_called()

    def test_timer_notification(self):
        app = self.app
        with patch("tkinter.messagebox.showinfo") as info:
            app.set_timer(1)
            app.timer.deadline = 0
            app.root.after_cancel(app.tick_id)
            app.tick()
            info.assert_called_once()
            self.assertIsNone(app.timer.remaining())

    def test_reminder_review_and_alert(self):
        app = self.app
        with patch("jane.ui.tasks.TaskDialog") as dialog:
            dialog.return_value.result = None
            app.draft.insert("end", "напомни через минуту проверить звук")
            app.send_btn.invoke()
            self.assertFalse(self.memory.planner.items())
            self.assertEqual(dialog.call_args.args[1].title, "проверить звук")
            dialog.return_value.result = Draft("Проверить звук", int(time.time()) - 1)
            app.draft.insert("end", "Напомни через час проверить звук")
            app.send_btn.invoke()
            self.assertEqual(len(self.memory.planner.items()), 1)
            self.assertFalse(self.memory.turns())
        app.root.after_cancel(app.alert_id)
        app.check_alerts()
        self.assertTrue(app.notice.winfo_manager())
        app.show_alerts()
        self.assertEqual(app.current, "Задачи")
        self.assertEqual(app.tasks.selected().title, "Проверить звук")
        app.tasks.snooze()
        self.assertFalse(app.tasks.selected())
        app.tasks.change("open")
        self.assertGreater(app.tasks.selected().due, time.time())
        app.tasks.toggle()
        self.assertFalse(app.tasks.selected())
        app.tasks.change("done")
        self.assertTrue(app.tasks.selected().done)
        with patch("tkinter.messagebox.askyesno", return_value=True):
            app.tasks.remove()
        self.assertFalse(self.memory.planner.items("all"))

    def test_tasks_are_not_model_context(self):
        self.memory.planner.add(Draft("секретная задача"))
        prompt = str(self.app.agent.messages_for("Какие планы?"))
        self.assertNotIn("секретная задача", prompt)

    def test_explicit_profile_facts(self):
        app = self.app
        with patch("tkinter.messagebox.askyesno", return_value=True), \
                patch("jane.desktop.jobs.ask") as model:
            app.draft.insert("end", "Запомни, что мой любимый предмет — физика.")
            app.send_btn.invoke()
            self.assertEqual(self.memory.facts(), {"любимый предмет": "физика"})
            app.new_chat()
            app.draft.insert("end", "Какой мой любимый предмет?")
            app.send_btn.invoke()
            self.assertEqual(app.last, "физика")
            model.assert_not_called()
            app.show("Память")
            self.assertEqual(app.facts_panel.selected(), ("любимый предмет", "физика"))
            app.facts_panel.forget()
            self.assertFalse(self.memory.facts())
            self.assertFalse(self.memory.turns())

    def test_hands_free_turns_do_not_execute_answers(self):
        app = self.app
        turns = iter(["Открой проводник", "Джейн, запиши в заметки идея", "Да.",
                      "Джейн, добавь задачу тест", "нет", "Джейн, как дела?", "Джейн, стоп."])
        calls = []

        def listen(job, commands, device):
            calls.append(commands)
            job.send("level", .24)
            return next(turns)

        def answer(job, *args):
            job.send("chunk", "Открой калькулятор")
            return "Открой калькулятор"

        with patch("jane.ui.conversation.Piper.discover"), patch("jane.desktop.jobs.listen_turn", listen), \
                patch("jane.desktop.jobs.speak") as voice, patch("jane.desktop.jobs.ask", answer), \
                patch("jane.core.desktop.launch") as launch:
            app.conversation.toggle()
            self.settle()
            launch.assert_not_called()
            self.assertGreaterEqual(voice.call_count, 4)
        self.assertEqual(calls, [True, True, False, True, False, True, True])
        self.assertEqual(self.memory.notes(), [(1, "идея")])
        self.assertFalse(self.memory.planner.items())
        self.assertFalse(app.conversation.active)
        self.assertFalse(app.meter.canvas.winfo_manager())
        self.assertEqual(self.memory.turns(), [("как дела?", "Открой калькулятор")])

    def test_hands_free_search_requires_manual_submit(self):
        app = self.app
        with patch("jane.ui.conversation.Piper.discover"), \
                patch("jane.desktop.jobs.listen_turn", return_value="Джейн, найди новости космоса"), \
                patch("jane.desktop.jobs.speak"), patch("jane.desktop.jobs.search") as remote:
            app.conversation.toggle()
            self.settle()
            remote.assert_not_called()
            self.assertEqual(app.input(), "найди новости космоса")
            self.assertFalse(app.conversation.active)
            app.conversation.toggle()
            self.assertFalse(app.conversation.active)

    def test_navigating_away_stops_microphone(self):
        app = self.app
        with patch("jane.ui.conversation.Piper.discover"), \
                patch("jane.desktop.jobs.listen_turn", return_value="Джейн, прочитай заметку"):
            app.conversation.toggle()
            job = app.job
            app.show("Задачи")
            self.assertTrue(job.cancelled.is_set())
            self.assertFalse(app.conversation.active)
            self.assertIsNone(app.job)

    def test_preview_uses_unsaved_values_and_profile_save_is_explicit(self):
        app = self.app
        app.show("Настройки")
        panel = app.settings
        mic = '["API", "Вход"]'
        with patch("jane.desktop.jobs.input_devices", return_value=[(mic, "Вход", 3)]), \
                patch("jane.desktop.jobs.speak") as voice, patch("jane.desktop.jobs.check_input") as check:
            panel.scan.invoke()
            self.settle()
            panel.mic.current(1)
            panel.mode.current(2)
            panel.speed.set(120)
            panel.play.invoke()
            self.settle()
            self.assertEqual(voice.call_args.args[2].speed, 120)
            self.assertEqual(app.preferences.speed, 100)
            check.assert_not_called()
            panel.save_btn.invoke()
            self.assertEqual(app.preferences.microphone, mic)
            self.assertEqual(app.preferences.speed, 120)
            self.assertEqual(app.preferences.style, "study")
        app.show("Диалог")
        with patch("jane.desktop.jobs.ask", return_value="Дано") as ask:
            app.draft.insert("end", "Объясни инерцию")
            app.send()
            self.settle()
            prompt = ask.call_args.args[2][0]["content"]
            self.assertIn("старших классов", prompt)
            self.assertNotIn("Вход", prompt)

    def test_mic_test_stops_on_navigation_and_keeps_chat_clean(self):
        app = self.app
        app.show("Настройки")
        with patch("jane.desktop.jobs.check_input", return_value="Готово"):
            app.settings.test.invoke()
            job = app.job
            self.assertTrue(app.recording)
            app.show("Память")
            self.assertTrue(job.cancelled.is_set())
            self.assertFalse(app.settings.running)
            self.assertIsNone(app.job)
            self.assertFalse(app.log.get("1.0", "end").strip())

    def test_probe_failure_is_local_to_settings(self):
        app = self.app
        app.show("Настройки")
        with patch("jane.desktop.jobs.diagnostics", side_effect=ValueError("ошибка теста")):
            app.settings.probe.invoke()
            self.settle()
            self.assertIn("ошибка теста", app.settings.message.get())
            self.assertFalse(app.log.get("1.0", "end").strip())

    def test_import_never_executes_speech_or_sends_it_to_search(self):
        from jane.voice.recordings import Transcript
        import tempfile
        from pathlib import Path
        a = self.app
        a.show("Аудио")
        page = a.recorder_page
        result = Transcript("Открой калькулятор.\n\nДобавь задачу купить бумагу.", 13, 0)
        with patch("tkinter.filedialog.askopenfilename", return_value="голос.ogg"), \
                patch("jane.desktop.jobs.transcribe", return_value=result), \
                patch("jane.desktop.jobs.ask") as ask, patch("jane.desktop.jobs.search") as remote, \
                patch("jane.desktop.tools.launch") as launch:
            page.open_btn.invoke()
            self.settle()
            self.assertEqual(page.text(), result.text)
            self.assertFalse(a.input())
            self.assertFalse(self.memory.turns() or self.memory.planner.items())
            page.outline()
            self.assertEqual(a.current, "Диалог")
            self.assertIn(result.text, a.input())
            a.internet.invoke()
            ask.assert_not_called()
            remote.assert_not_called()
            launch.assert_not_called()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"Тест.txt"
            with patch("tkinter.filedialog.asksaveasfilename", return_value=str(path)):
                page.export()
            self.assertEqual(path.read_text(encoding="utf-8").strip(), result.text)
            page.clear()
            self.assertFalse(page.text())

    def test_audio_cancel_or_error_preserves_previous_text(self):
        a = self.app
        a.show("Аудио")
        page = a.recorder_page
        page.replace("первая запись")
        with patch("tkinter.filedialog.askopenfilename", return_value="вторая.mp3"), \
                patch("tkinter.messagebox.askyesno", return_value=True), \
                patch("jane.desktop.jobs.transcribe", side_effect=ValueError("битый файл")):
            page.pick()
            a.stop()
            self.assertEqual(page.text(), "первая запись")
            self.assertFalse(a.job)
            self.assertIsNone(a.job_screen)
            page.pick()
            self.settle()
            self.assertEqual(page.text(), "первая запись")
            self.assertEqual(page.status.get(), "битый файл")
            self.assertFalse(a.log.get("1.0", "end").strip())

    def test_transcript_selection_and_draft_cancel(self):
        a = self.app
        a.insert_example("оставить")
        a.show("Аудио")
        page = a.recorder_page
        page.replace("выбор " + "текст " * 800)
        page.outline()
        self.assertIn("Выдели", page.status.get())
        page.editor.tag_add("sel", "1.0", "1.5")
        with patch("tkinter.messagebox.askyesno", return_value=False):
            page.outline()
            self.assertEqual(a.input(), "оставить")
        with patch("tkinter.messagebox.askyesno", return_value=True):
            page.outline()
            self.assertTrue(a.input().endswith("выбор"))
            self.assertLess(len(a.input()), 200)
