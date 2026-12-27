"""Profile-scoped tasks and reminders. Only application windows deliver alerts."""

from dataclasses import dataclass
from datetime import datetime, timedelta
import re
import time

from jane.core.russian import duration_prefix, read_number

MAX_TITLE = 280
TIME_HINT = "Укажи время, например «через 15 минут», «завтра в 09:30» или «25.05.2028 14:00»."
RELATIVE = {"сегодня": 0, "завтра": 1, "послезавтра": 2}
DATE = r"(?:сегодня|завтра|послезавтра|\d{1,2}\.\d{1,2}\.\d{4})"
DATE_PREFIX = re.compile(rf"^(?P<date>{DATE})(?:,?\s+|$)", re.I)
CLOCK = re.compile(
    r"(?P<h>[0-9]{1,2})(?:(?:[:.])(?P<m>[0-9]{2})(?::(?P<s>[0-9]{2}))?"
    r"|\s+час(?:а|ов)?(?:\s+(?P<mins>[0-9]{1,2})\s+минут[ы]?)?)?(?![\w:]|[.]\d)", re.I
)
TASK = re.compile(r"^(?:(?:создай|добавь|запиши)(?: новую)? задачу|добавь в задачи|/task)(?=\s|[:,]|$)", re.I)
REMIND = re.compile(
    rf"^(?:напомни(?: мне)?[,\s]+(?=через\b|в\b|{DATE})|"
    r"(?:поставь напоминание|создай напоминание|/remind)(?: на)?\b)", re.I
)
SEPARATORS = " ,:;—–"
LISTS = {
    "мои задачи": "open", "список задач": "open", "задачи": "open", "/tasks": "open",
    "что у меня на сегодня": "today", "планы на сегодня": "today", "задачи на сегодня": "today",
    "что у меня на завтра": "tomorrow", "задачи на завтра": "tomorrow", "планы на завтра": "tomorrow",
    "напоминания": "scheduled", "мои напоминания": "scheduled", "просроченные задачи": "late",
}


@dataclass(frozen=True)
class Draft:
    title: str
    due: int | None = None

    def checked(self):
        title = self.title.strip()
        if not title or len(title) > MAX_TITLE or "\x00" in title:
            raise ValueError(f"Длина задачи должна быть от 1 до {MAX_TITLE} символов.")
        if self.due is not None and (not isinstance(self.due, int) or not 1 <= self.due < 253402300800):
            raise ValueError(TIME_HINT)
        return Draft(title, self.due)


@dataclass(frozen=True)
class Task:
    number: int
    title: str
    due: int | None
    done: bool
    version: int


def stamp(due, *, seconds=False):
    if due is None:
        return "Без срока"
    return datetime.fromtimestamp(due).strftime("%d.%m.%Y %H:%M:%S" if seconds else "%d.%m.%Y %H:%M")


def _delay(rest, now):
    # Keep offsets into the original text so the title keeps its case and punctuation.
    tokens = list(re.finditer(r"\d+(?:[.,]\d+)?|[а-яёa-z]+|[^\s,]+", rest, flags=re.I))
    words = [match[0].lower().replace("ё", "е") for match in tokens]
    try:
        seconds, end = duration_prefix(words)
    except ValueError as exc:
        raise ValueError(TIME_HINT) from exc
    if seconds > 366 * 86400:
        raise ValueError("Для напоминания больше чем через год укажи календарную дату.")
    tail = rest[tokens[end-1].end():].lstrip(SEPARATORS)
    if re.match(r"^(?:или|и)\s+\d|^[+–-]\d|^(?:секунд[уы]?|минут[уы]?|час(?:а|ов)?)\b", tail, re.I):
        raise ValueError("Укажи один срок для напоминания.")
    return int(now.timestamp()) + seconds, tail


def _clock(rest):
    match = CLOCK.match(rest)
    if match:
        hours = int(match["h"])
        minutes = int(match["m"] or match["mins"] or 0)
        seconds = int(match["s"] or 0)
        tail = rest[match.end():]
    else:
        tokens = rest.lower().split()
        number, end = read_number(tokens)
        if number is None or number.denominator != 1:
            raise ValueError(TIME_HINT)
        hours, minutes, seconds = int(number), 0, 0
        if end < len(tokens) and tokens[end].rstrip(".,") in {"час", "часа", "часов"}:
            end += 1
        tail = " ".join(rest.split()[end:])
    tail = tail.lstrip(SEPARATORS)
    period = re.match(r"(утра|вечера|дня|ночи)\b", tail, re.I)
    if period:
        if not 1 <= hours <= 12:
            raise ValueError(TIME_HINT)
        part = period[1].casefold()
        hours = hours % 12 + (12 if part in {"дня", "вечера"} else 0)
        tail = tail[period.end():].lstrip(SEPARATORS)
    if not (0 <= hours < 24 and 0 <= minutes < 60 and 0 <= seconds < 60):
        raise ValueError(TIME_HINT)
    return hours, minutes, seconds, tail


def parse_when(text, now=None):
    """Return local wall-time as a Unix timestamp, plus the optional reminder body."""
    now = now or datetime.now()
    rest = " ".join(text.split()).lstrip(SEPARATORS)
    if rest.casefold().startswith("через "):
        return _delay(rest[6:], now)
    when = now
    day = DATE_PREFIX.match(rest)
    if day:
        date = day["date"].casefold()
        if date in RELATIVE:
            when = now + timedelta(days=RELATIVE[date])
        else:
            try:
                when = datetime.strptime(date, "%d.%m.%Y")
            except ValueError as exc:
                raise ValueError("Проверь календарную дату.") from exc
        rest = rest[day.end():]
    rest = re.sub(r"^в\s+", "", rest, flags=re.I)
    h, m, s, tail = _clock(rest)
    when = when.replace(hour=h, minute=m, second=s, microsecond=0)
    if when <= now:
        if day:
            raise ValueError("Это время уже прошло. Укажи более поздний срок.")
        when += timedelta(days=1)
    try:
        due = int(when.timestamp())
        if datetime.fromtimestamp(due) != when:
            raise ValueError
    except (ValueError, OverflowError, OSError) as exc:
        raise ValueError("Уточни местное время и дату.") from exc
    return due, tail


def task_action(line, now=None):
    """Recognize only explicit requests. General «напомни тема» remains a fact lookup."""
    line = " ".join(line.split())
    query = re.sub(r"^(?:покажи|прочитай|открой|перечисли|назови) ", "",
                   line.lower().strip(" .?!…"))
    if query in LISTS:
        return "list_tasks", LISTS[query]
    if match := TASK.match(line):
        return "add_task", Draft(line[match.end():].strip(SEPARATORS)).checked()
    if match := REMIND.match(line):
        when, title = parse_when(line[match.end():], now)
        if not title:
            raise ValueError("Что напомнить? Пример — «Напомни через 5 минут проверить звук».")
        return "remind", Draft(title, when).checked()
    return None


class Planner:
    def __init__(self, db, profile):
        self.db = db
        self.profile = profile
        db.executescript("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT, profile TEXT NOT NULL, title TEXT NOT NULL,
                due INTEGER, done INTEGER NOT NULL DEFAULT 0, alerted INTEGER NOT NULL DEFAULT 0,
                version INTEGER NOT NULL DEFAULT 1
            );
            CREATE INDEX IF NOT EXISTS task_due ON tasks(profile,done,alerted,due);
        """)

    def add(self, draft):
        item = draft.checked()
        with self.db:
            return self.db.execute("INSERT INTO tasks(profile,title,due) VALUES (?,?,?)",
                                   (self.profile, item.title, item.due)).lastrowid

    def _change(self, task, sql, args=()):
        with self.db:
            count = self.db.execute(sql + " WHERE profile=? AND id=? AND version=?",
                                    (*args, self.profile, task.number, task.version)).rowcount
            if count != 1:
                raise ValueError("Задача уже изменена или удалена. Обнови список.")

    def edit(self, task, draft):
        item = draft.checked()
        self._change(task, """UPDATE tasks SET title=?, due=?, version=version+1,
                     alerted=CASE WHEN due IS ? THEN alerted ELSE 0 END""",
                     (item.title, item.due, item.due))

    def toggle(self, task):
        self._change(task, "UPDATE tasks SET done=1-done, version=version+1")

    def remove(self, task):
        self._change(task, "DELETE FROM tasks")

    def items(self, scope="open", now=None):
        now = now or datetime.now()
        params = [self.profile]
        sql = "SELECT id,title,due,done,version FROM tasks WHERE profile=?"
        if scope != "all":
            sql += " AND done=?"
            params.append(int(scope == "done"))
        if scope in {"today", "tomorrow"}:
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            if scope == "tomorrow":
                start += timedelta(days=1)
            sql += " AND due >= ? AND due < ?"
            params.extend((int(start.timestamp()), int((start + timedelta(days=1)).timestamp())))
        elif scope == "late":
            sql += " AND due <= ?"
            params.append(int(now.timestamp()))
        elif scope == "scheduled":
            sql += " AND due IS NOT NULL"
        elif scope not in {"open", "done", "all"}:
            raise ValueError("Неизвестный фильтр задач.")
        sql += " ORDER BY done, due IS NULL, due, id"
        return [Task(n, t, due, bool(done), v) for n, t, due, done, v in self.db.execute(sql, params)]

    def alerts(self, at=None):
        """One transaction claims due notifications for one profile across app windows."""
        at = int(time.time()) if at is None else at
        args = (self.profile, at)
        where = "profile=? AND done=0 AND alerted=0 AND due <= ?"
        if not self.db.execute("SELECT 1 FROM tasks WHERE " + where + " LIMIT 1", args).fetchone():
            return []
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            rows = self.db.execute("SELECT id,title,due,done,version FROM tasks WHERE " + where
                                   + " ORDER BY due,id", args).fetchall()
            self.db.execute("UPDATE tasks SET alerted=1 WHERE " + where, args)
        return [Task(n, title, due, bool(done), version) for n, title, due, done, version in rows]

    def summary(self, scope="open", *, limit=5):
        rows = self.items(scope)
        if not rows:
            return "На сегодня задач нет." if scope == "today" else "По этому запросу задач нет."
        lines = []
        for item in rows[:limit]:
            date = stamp(item.due) + " · " if item.due else ""
            lines.append(f"{date}{item.title}")
        if len(rows) > limit:
            lines.append(f"Остальные задачи ({len(rows)-limit}) — в окне Jane.")
        return "\n".join(lines)
