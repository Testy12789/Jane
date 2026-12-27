"""Interactive Jane. Memory commands are local and do not require a model."""

import argparse
import asyncio
from contextlib import closing
from functools import lru_cache
import os
from pathlib import Path
import sqlite3
import yaml

from jane.core.context import Memory, normalize
from jane.core import facts
from jane.core.history import recall
from jane.core.desktop import local_action
from jane.core.planner import stamp, task_action
from jane.llm.manager import LLManager
from jane.llm import web
from jane.voice.dialogue import talk
from jane.voice.tts import OutputError, Piper, Speaker

PROMPT = (
    "Ты Jane, персональный голосовой помощник. Отвечай на все части последнего вопроса. "
    "Указания о формате предыдущих ответов не переносятся на новый вопрос. Отвечай на русском языке "
    "и на ты. Говори о себе в женском роде. Если данных нет, уточни вопрос. Не выдумывай факты и не утверждай, "
    "что выполнила команду или что-то сохранила. Память меняет только пользователь."
)
HELP = """Запомни тема = голосовой помощник   или /remember тема = голосовой помощник
Напомни тема   или /get тема          показать значение
/memory         все закреплённые факты
/forget тема    удалить факт, оставив диалоги
/new            начать отдельный диалог, сохранив предыдущий
/chats          номера и названия диалогов
/open номер     продолжить диалог по номеру
/history        последние шесть вопросов и ответов этого диалога
/find текст     найти до пяти диалогов в архиве
/clear          удалить диалоги, оставив факты
/erase          удалить всю память текущего профиля с подтверждением
/voice          продиктовать вопрос
/calc пример    вычислить выражение, например /calc (12 + 8) / 5
/convert 72 км/ч в м/с    перевести величину в другие единицы
/talk           разговор с обращением «Джейн» до «Джейн, стоп»
/tts on|off     читать ответы чата вслух или выключить звук
/repeat         прочитать последний ответ чата ещё раз
/note текст     сохранить заметку локально
/notes          десять последних заметок с номерами
/task текст     добавить задачу после проверки
/remind через 5 минут проверить звук    напоминание в окне Jane
/tasks          активные задачи
/delnote номер  удалить одну заметку с подтверждением
/dictate тема   продиктовать значение для ключа
/search запрос  поиск в интернете без записи в историю
/news тема      заголовки с датами и ссылками
/read URL       прочитать HTTPS-страницу, после адреса можно задать вопрос
/web ask        предложить поиск с подтверждением (по умолчанию)
/web auto       автоматически искать по фразам о свежих данных
/web off        отключить интернет до следующего переключения
/local вопрос   ответить без веб-поиска
/bye            выход"""


def commands(memory, line):
    """Return None for a normal question. Never execute commands in model replies."""
    action, _, arg = line.strip().partition(" ")
    action = normalize(action)
    arg = arg.strip()
    if action == "/new":
        memory.chats.new()
        return "Начат новый диалог. Общие факты профиля сохранены."
    if action == "/chats":
        return "\n".join(f"№{c.number} · {c.title}" for c in memory.chats.list()) or "Диалогов пока нет."
    if action == "/open":
        if not arg.isdecimal() or len(arg) > 18:
            raise ValueError("Укажи номер из /chats.")
        memory.chats.select(int(arg))
        return f"Диалог №{arg} открыт. /history покажет последние сообщения."
    if task := task_action(line):
        kind, value = task
        if kind == "list_tasks":
            return memory.planner.summary(value)
        if input(f"{stamp(value.due, seconds=True)} · {value.title}\nСохранить задачу? [да/нет] ").strip().casefold() != "да":
            return "Отменено."
        number = memory.planner.add(value)
        return f"Задача №{number} сохранена. Напоминания показываются в окне Jane."
    if action == "/note":
        return f"Заметка №{memory.add_note(arg)} сохранена."
    if action == "/notes":
        return "\n".join(f"№{i}. {body}" for i, body in memory.notes()) or "Заметок пока нет."
    if action == "/delnote":
        if not arg.isdecimal() or len(arg) > 18:
            return "Укажите номер заметки из /notes."
        if input(f"Удалить заметку №{arg}? [да/нет] ").strip().casefold() != "да":
            return "Отменено."
        return "Удалено." if memory.delete_note(int(arg)) else "Такой заметки нет."
    if fact := facts.parse(line):
        if fact.kind == "set":
            old = memory.facts().get(fact.name)
            if not fact.explicit and input(f"Сохранить «{fact.name} = {fact.value}»? [да/нет] ").strip().casefold() != "да":
                return "Отменено."
            memory.remember(fact.name, fact.value, expected=old)
            return f"Сохранено: {fact.name} = {fact.value}"
        if fact.kind == "forget":
            if action != "/forget" and input(f"Забыть «{fact.name}»? [да/нет] ").strip().casefold() != "да":
                return "Отменено."
            return "Факт удалён. История сохранена." if memory.forget(fact.name) else "Такой записи нет."
        return facts.lookup(memory, fact)
    if action in ("/find", "/history"):
        pairs = memory.search(arg) if action == "/find" else memory.turns()
        return "\n".join(f"Вы: {q}\nJane: {a}" for q, a in pairs) or "Диалогов нет."
    if action == "/clear":
        memory.clear()
        return "История профиля удалена. Закреплённые факты сохранены."
    if action == "/erase":
        if input("Удалить задачи, факты, заметки, диалоги и настройки профиля? Введите УДАЛИТЬ: ") == "УДАЛИТЬ":
            memory.clear(include_facts=True)
            return "Память профиля очищена."
        return "Отменено."
    if action.startswith("/"):
        return HELP
    return None


@lru_cache(maxsize=1)
def voice_engine():
    from jane.voice.vad import Recorder, detector
    from jane.voice.stt import STT
    path = Path(__file__).parents[1] / "voice" / "config.yaml"
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    mic = cfg["audio"].pop("device", None)
    if os.getenv("JANE_MODEL"):
        cfg["stt"]["model"] = os.environ["JANE_MODEL"]
    return Recorder(detector(cfg["vad"]), **cfg["audio"]), mic, STT(**cfg["stt"])


def capture(*, commands=False):
    from jane.voice.speech import level, listen
    recorder, mic, stt = voice_engine()
    audio = listen(recorder, mic)
    if recorder.reason == "limit":
        print("Слишком длинная фраза. Попробуйте сказать короче.")
        return None
    return stt.transcribe(level(audio), commands=commands)


def dictate():
    text = capture()
    if not text:
        print("Речь не распознана.")
        return None
    if input(f"Распознано: {text}\nИспользовать эту фразу? [да/нет] ").strip().lower() == "да":
        return text
    return None


async def respond(line, agent, model, web_mode, *, spoken=False, local=False):
    if not local and (previous := recall(agent.memory, line)) is not None:
        return previous
    if not local and (action := local_action(line)):
        kind, value = action
        if kind in {"calc", "convert"}:
            return value.answer()
        if kind == "list_tasks":
            return agent.memory.planner.summary(value)
        if kind in {"add_task", "remind"}:
            return "Для сохранения задачи открой вкладку «Задачи» или используй команду /task с клавиатуры."
        if kind in {"reply", "help"}:
            return value
        return "Управление таймером и запуск программ доступны в окне Jane."
    if spoken and not local and (fact := facts.parse(line)):
        if fact.kind == "get":
            value = facts.lookup(agent.memory, fact)
            if value is not None:
                return value
        else:
            return "Для управления фактами открой вкладку «Память» или введи команду с клавиатуры."
    if web_mode == "off" and line.partition(" ")[0].lower() in {"/read", "/search", "/news"}:
        return "Интернет отключён. Включить: /web ask"
    request = None if local or web_mode == "off" else web.route(line)
    if request:
        if spoken or (web_mode == "ask" and not request.explicit):
            confirm = input(f"Отправить в интернет «{request.target()}»? [да/нет] ")
            if confirm.strip().casefold() not in {"да", "д", "yes", "y"}:
                return "Запрос отменён. Для локального ответа используйте /local вопрос."
        print("Проверяю источники…", flush=True)
        return await web.answer(request, model)
    if len(agent.history) == 1:
        print("Жду ответа модели. Первый запуск может занять несколько минут.", flush=True)
    return await agent.generate(line)


async def run(memory, model, web_mode="ask", *, speak=False, start_talk=False):
    agent = LLManager(model, PROMPT, memory=memory)
    speaker = Speaker(speak)

    async def voice_answer(line):
        try:
            return await respond(line, agent, model, web_mode, spoken=True)
        except ValueError as exc:
            return str(exc)

    print(f"Jane • {memory.profile} • {memory.path}")
    print("Факты, заметки и диалоги сохраняются локально." if memory.path != ":memory:"
          else "Временная память до выхода.")
    print("Введите /help для списка команд. Пример: запомни тема = голосовой ввод")
    print(f"Интернет: {web_mode}. /help — режимы и команды поиска.")
    if web_mode != "off":
        print("/search, /news и /read отправляют запрос сразу. /web off — отключить.")
    while True:
        line = "/talk" if start_talk else input("Вы: ").strip()
        start_talk = False
        if not line:
            continue
        if line == "/bye":
            return
        try:
            if line == "/talk":
                voice = Piper.discover()

                def say(text):
                    print("Jane:", text, flush=True)
                    voice.say(text)

                try:
                    print("Голосовой режим. Начните с «Джейн». Для выхода скажите «Джейн, стоп» или нажмите Ctrl+C.")
                    await talk(memory, capture, say, voice_answer, listen_command=lambda: capture(commands=True))
                except KeyboardInterrupt:
                    print()
                finally:
                    print("Микрофон выключен. Для разговора введите /talk.")
                continue
            if line in ("/tts on", "/tts off"):
                if line == "/tts on":
                    Piper.discover()
                speaker.enabled = line == "/tts on"
                print("Озвучивание включено." if speaker.enabled else "Озвучивание выключено.")
                continue
            if line == "/repeat":
                if speaker.last:
                    speaker.speak(speaker.last, force=True)
                else:
                    print("Пока нет ответа для повтора.")
                continue
            spoken = line == "/voice"
            local = line.startswith("/local ")
            if spoken or line.startswith("/dictate "):
                text = dictate()
                if not text:
                    continue
                if line.startswith("/dictate "):
                    memory.remember(line.split(maxsplit=1)[1], text)
                    print("Факт сохранён.")
                    continue
                # Dictated questions cannot execute destructive commands.
                line = text
            elif line == "/web" or line.startswith("/web "):
                mode = line[4:].strip().lower()
                if mode in {"auto", "ask", "off"}:
                    web_mode = mode
                print(f"Интернет: {web_mode}. Режимы: /web ask, /web auto, /web off.")
                continue
            elif local:
                line = line[7:].strip()
            elif line.partition(" ")[0].lower() not in {"/read", "/search", "/news", "/calc", "/convert"}:
                result = commands(memory, line)
                if result is not None:
                    print(result)
                    continue
            answer = await respond(line, agent, model, web_mode, spoken=spoken, local=local)
            print("Jane:", answer, flush=True)
            speaker.speak(answer)
        except OutputError as exc:
            print(exc)
        except (ValueError, sqlite3.Error) as exc:
            print(f"Ошибка: {exc}")
        except ConnectionRefusedError:
            print("Локальная Ollama не запущена. Команды /memory и /get доступны без неё.")
        except TimeoutError:
            print("Модель не ответила за 4 минуты. Запрос не сохранён. Попробуйте ещё раз.")
        except ImportError as exc:
            print(f"Проверьте установку зависимостей Jane: {exc}")
        except Exception as exc:
            print(f"Не удалось обработать запрос ({type(exc).__name__}). "
                  "Проверьте микрофон, Ollama и установленную модель. /help")


def default_model():
    config = yaml.safe_load(Path(__file__).with_name("config.yaml").read_text(encoding="utf-8"))
    active = config["models"][config["active"]]
    return f"{active['provider']}/{active['model']}"


def main():
    parser = argparse.ArgumentParser(description="Jane с локальной памятью")
    parser.add_argument("--profile", default="default")
    parser.add_argument("--private", action="store_true", help="чистый сеанс без записи в базу")
    parser.add_argument("--model", default=default_model())
    parser.add_argument("--speak", action="store_true", help="озвучивать ответы чата")
    parser.add_argument("--talk", action="store_true", help="начать голосовой разговор")
    parser.add_argument("--web", choices=("ask", "auto", "off"), help="режим доступа к интернету")
    args = parser.parse_args()
    try:
        with closing(Memory(":memory:" if args.private else None, args.profile)) as memory:
            mode = args.web or ("off" if args.private else "ask")
            asyncio.run(run(memory, args.model, mode, speak=args.speak, start_talk=args.talk))
    except (KeyboardInterrupt, EOFError):
        print()
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
