"""Independent local conversations inside one profile. No copies of prompts in titles."""

from dataclasses import dataclass
import re
import time


@dataclass(frozen=True)
class Conversation:
    number: int
    title: str
    size: int
    updated: int | None


class History:
    def __init__(self, db, profile, limit):
        self.db = db
        self.profile = profile
        self.limit = limit
        # Older versions wrote rows without a conversation. Adopt them as one
        # conversation per profile without replacing any questions or answers.
        with db:
            db.execute("BEGIN IMMEDIATE")
            if "conversation" not in {c[1] for c in db.execute("PRAGMA table_info(turns)")}:
                db.execute("ALTER TABLE turns ADD COLUMN conversation INTEGER NOT NULL DEFAULT 0")
            db.execute("""CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT, profile TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '', updated INTEGER
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS by_conversation ON turns(profile,conversation,id)")
            if db.execute("SELECT 1 FROM turns WHERE profile=? AND conversation=0 LIMIT 1",
                          (profile,)).fetchone():
                old = db.execute("INSERT INTO conversations(profile) VALUES (?)", (profile,)).lastrowid
                db.execute("UPDATE turns SET conversation=? WHERE profile=? AND conversation=0",
                           (old, profile))
        row = db.execute("SELECT conversation FROM turns WHERE profile=? ORDER BY id DESC LIMIT 1",
                         (profile,)).fetchone()
        self.current = row[0] if row else None

    def new(self):
        # Create a database row only when the model finishes its first reply.
        self.current = None

    def _check(self, number):
        exists = self.db.execute("SELECT 1 FROM conversations WHERE profile=? AND id=?",
                                 (self.profile, number)).fetchone()
        if not exists:
            raise ValueError("Разговор не найден. Обнови историю или начни новый диалог.")

    def select(self, number):
        self._check(number)
        self.current = number

    def rename(self, number, title):
        title = " ".join(title.split())
        if not 1 <= len(title) <= 70:
            raise ValueError("Укажи название длиной до 70 символов.")
        with self.db:
            self._check(number)
            self.db.execute("UPDATE conversations SET title=? WHERE profile=? AND id=?",
                            (title, self.profile, number))

    def remove(self, number):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._check(number)
            self.db.execute("DELETE FROM turns WHERE profile=? AND conversation=?",
                            (self.profile, number))
            self.db.execute("DELETE FROM conversations WHERE profile=? AND id=?",
                            (self.profile, number))
        if self.current == number:
            self.new()

    def append(self, question, answer):
        number = self.current
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if number is None:
                number = self.db.execute("INSERT INTO conversations(profile) VALUES (?)",
                                         (self.profile,)).lastrowid
            else:
                self._check(number)
            self.db.execute("INSERT INTO turns(profile,question,answer,conversation) VALUES (?,?,?,?)",
                            (self.profile, question, answer, number))
            self.db.execute("UPDATE conversations SET updated=? WHERE profile=? AND id=?",
                            (int(time.time()), self.profile, number))
            self.db.execute("""
                DELETE FROM turns WHERE profile=? AND id NOT IN
                (SELECT id FROM turns WHERE profile=? ORDER BY id DESC LIMIT ?)
            """, (self.profile, self.profile, self.limit))
            self.db.execute("""
                DELETE FROM conversations WHERE profile=? AND NOT EXISTS (
                    SELECT 1 FROM turns WHERE profile=? AND conversation=conversations.id)
            """, (self.profile, self.profile))
        self.current = number

    def pairs(self, number, limit=-1):
        if number is None:
            return []
        rows = self.db.execute("""
            SELECT question,answer FROM turns WHERE profile=? AND conversation=?
            ORDER BY id DESC LIMIT ?
        """, (self.profile, number, limit)).fetchall()
        return rows[::-1]

    def list(self, query=""):
        from jane.core.context import normalize
        needle = normalize(query)
        records = self.db.execute("""
            SELECT c.id,c.title,c.updated,t.question,t.answer
            FROM turns t JOIN conversations c ON c.id=t.conversation AND c.profile=t.profile
            WHERE t.profile=? ORDER BY t.id DESC
        """, (self.profile,))
        groups = {}
        for number, name, updated, q, a in records:
            group = groups.setdefault(number, [name, updated, 0, False, ""])
            group[2] += 1
            if not group[3] and (not needle or any(needle in normalize(x) for x in (name, q, a))):
                group[3] = True
            group[4] = " ".join(q.split())[:70]
        return [Conversation(n, name or first, count, updated)
                for n, (name, updated, count, matched, first) in groups.items() if matched]


ORDINALS = {word: i for i, word in enumerate(
    "первое второе третье четвертое пятое шестое седьмое восьмое девятое десятое".split(), 1
)}
PREVIOUS = re.compile(
    r"(?:(?:назови|повтори|какое|скажи|выведи) )?"
    r"(?P<pos>[а-я]+|[0-9]{1,4}(?:-е)?) слово "
    r"(?:из |в )?(?:моем |моего |твоем |твоего )?"
    r"(?:предыдущем|последнем|предыдущего|последнего) "
    r"(?P<source>сообщения|сообщении|ответе|ответа|вопросе|вопроса)"
    r"(?:[.?!, ]+только (?:это )?слово)?"
)


def recall(memory, text):
    """Literal recall uses the active conversation only. No fallback to other chats."""
    text = " ".join(text.casefold().replace("ё", "е").split()).strip(" .?!")
    match = PREVIOUS.fullmatch(text)
    user = {"что я только что спросил", "что я только что спросила", "повтори мой вопрос",
            "повтори мой последний вопрос", "повтори мое последнее сообщение", "какой был мой последний вопрос"}
    assistant = {"повтори свой ответ", "повтори свой последний ответ", "повтори последний ответ"}
    if not match and text not in user | assistant:
        return None
    if match:
        pos = match["pos"]
        if pos not in ORDINALS and pos != "последнее" and not pos.removesuffix("-е").isdecimal():
            return None
        index = 1 if match["source"].startswith("ответ") or " тво" in text else 0
    else:
        index = int(text in assistant)
    pairs = memory.turns(1)
    if not pairs:
        return "В этом диалоге ещё нет сообщений модели."
    message = pairs[0][index]
    if not match:
        return message
    words = re.findall(r"[\w]+(?:[-’'][\w]+)*", message)
    number = ORDINALS.get(pos) if pos in ORDINALS else (
        len(words) if pos == "последнее" else int(pos.removesuffix("-е")))
    return words[number-1] if 1 <= number <= len(words) else "В этом сообщении нет слова с таким номером."
