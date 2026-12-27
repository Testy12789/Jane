"""Local, profile-scoped memory. Only explicit user commands write facts."""

import os
from pathlib import Path
import re
import sqlite3
from jane.core.history import History
from jane.core.planner import Planner
from jane.core.facts import validate
from jane.core.phrases import normalize

MAX_TURNS = 250
RECENT = 6
MAX_FACTS = 24
ANY_VALUE = object()


def default_path():
    root = os.getenv("LOCALAPPDATA") if os.name == "nt" else os.getenv("XDG_DATA_HOME")
    return (Path(root) if root else Path.home() / ".local/share") / "Jane" / "memory.sqlite3"


class Memory:
    def __init__(self, path=None, profile="default"):
        self.profile = normalize(profile)
        if not re.fullmatch(r"[\w-]{1,48}", self.profile):
            raise ValueError("Имя профиля: до 48 букв, цифр, дефисов или подчёркиваний.")
        self.path = path if path is not None else default_path()
        if str(self.path) != ":memory:":
            path = Path(self.path)
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            path.touch(mode=0o600, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=5)
        self.db.executescript("""
            PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS preferences (
                profile TEXT PRIMARY KEY, data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS facts (
                profile TEXT NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL,
                PRIMARY KEY(profile, name)
            );
            CREATE TABLE IF NOT EXISTS turns (
                id INTEGER PRIMARY KEY, profile TEXT NOT NULL,
                question TEXT NOT NULL, answer TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS by_profile ON turns(profile, id);
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT, profile TEXT NOT NULL, body TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS notes_by_profile ON notes(profile, id);
        """)
        self.planner = Planner(self.db, self.profile)
        self.chats = History(self.db, self.profile, MAX_TURNS)

    def close(self):
        self.db.close()

    def facts(self):
        return dict(self.db.execute(
            "SELECT name,value FROM facts WHERE profile=? ORDER BY name", (self.profile,)
        ))

    def remember(self, name, value, *, expected=ANY_VALUE):
        name, value = validate(name, value)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            facts = self.facts()
            if expected is not ANY_VALUE and facts.get(name) != expected:
                raise ValueError("Факт изменился. Обнови память и проверь значение.")
            if name not in facts and len(facts) >= MAX_FACTS:
                raise ValueError("Память заполнена. Удалите запись командой /forget.")
            self.db.execute("""
                INSERT INTO facts VALUES (?, ?, ?)
                ON CONFLICT(profile,name) DO UPDATE SET value=excluded.value
            """, (self.profile, name, value))

    def forget(self, name, *, expected=ANY_VALUE):
        with self.db:
            if expected is not ANY_VALUE:
                self.db.execute("BEGIN IMMEDIATE")
                if self.facts().get(normalize(name)) != expected:
                    raise ValueError("Факт изменился. Обнови память и проверь значение.")
            return self.db.execute("DELETE FROM facts WHERE profile=? AND name=?",
                                   (self.profile, normalize(name))).rowcount > 0

    def add_note(self, body):
        body = body.strip()
        if not body or len(body) > 500:
            raise ValueError("Введите от 1 до 500 символов для заметки.")
        with self.db:
            return self.db.execute("INSERT INTO notes(profile,body) VALUES (?,?)",
                                   (self.profile, body)).lastrowid

    def notes(self, limit=10):
        return self.db.execute(
            "SELECT id,body FROM notes WHERE profile=? ORDER BY id DESC LIMIT ?",
            (self.profile, limit)
        ).fetchall()

    def edit_note(self, number, original, body):
        body = body.strip()
        if not body or len(body) > 500:
            raise ValueError("Введите от 1 до 500 символов для заметки.")
        with self.db:
            changed = self.db.execute(
                "UPDATE notes SET body=? WHERE profile=? AND id=? AND body=?",
                (body, self.profile, number, original)
            ).rowcount
            if not changed:
                raise ValueError("Заметка изменилась в другом окне. Откройте её заново.")

    def delete_note(self, number, *, original=None):
        with self.db:
            return bool(self.db.execute(
                "DELETE FROM notes WHERE profile=? AND id=? AND (? IS NULL OR body=?)",
                (self.profile, number, original, original)
            ).rowcount)

    def save_turn(self, question, answer):
        self.chats.append(question, answer)

    def turns(self, limit=RECENT):
        return self.chats.pairs(self.chats.current, limit)

    def search(self, query):
        needle = normalize(query)
        if not needle:
            raise ValueError("После /find напишите слово или фразу.")
        rows = self.db.execute("SELECT question,answer FROM turns WHERE profile=? ORDER BY id",
                               (self.profile,))
        return [pair for pair in rows
                if any(needle in normalize(text) for text in pair)][-5:]

    def related(self, query):
        """Find up to two older user messages by shared, uncommon words."""
        ignored = {"когда", "какой", "какая", "какие", "почему", "напомни", "расскажи",
                   "пожалуйста", "помнишь", "сегодня", "нужно", "можешь", "только"}

        def tokens(text):
            words = set(re.findall(r"\w{5,}", normalize(text))) - ignored
            # Match common case endings in Russian («кабинета» and «кабинете»).
            return {re.sub(r"(?<=[а-я])(?:ами|ями|ах|ях|ом|ем|ой|ей|ов|ев|а|я|е|у|ю|ы|и)$", "", w)
                    if len(w) >= 6 else w for w in words}

        terms = tokens(query)
        if not terms:
            return []
        archive = self.turns(MAX_TURNS)[:-RECENT]
        matches = [tokens(q) & terms for q, _ in archive]
        ranked = []
        for i, common in enumerate(matches):
            if common:
                score = sum(1 / sum(t in m for m in matches) for t in common)
                ranked.append((score, i))
        return [archive[i][0][:400] for _, i in sorted(ranked, reverse=True)[:2]]

    def clear(self, *, include_facts=False):
        with self.db:
            self.db.execute("DELETE FROM turns WHERE profile=?", (self.profile,))
            self.db.execute("DELETE FROM conversations WHERE profile=?", (self.profile,))
            if include_facts:
                self.db.execute("DELETE FROM preferences WHERE profile=?", (self.profile,))
                self.db.execute("DELETE FROM tasks WHERE profile=?", (self.profile,))
                self.db.execute("DELETE FROM notes WHERE profile=?", (self.profile,))
                self.db.execute("DELETE FROM facts WHERE profile=?", (self.profile,))
        self.chats.new()
