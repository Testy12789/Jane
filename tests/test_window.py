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

    def test_clear_history_keeps_notes(self):
        app = self.app
        self.memory.save_turn("Вопрос", "Ответ")
        self.memory.add_note("задача")
        app.show("История")
        with patch("tkinter.messagebox.askyesno", return_value=True):
            app.clear_history()
        self.assertEqual(self.memory.turns(), [])
        self.assertEqual(self.memory.notes(), [(1, "задача")])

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
