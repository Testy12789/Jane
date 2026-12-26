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
from jane.llm.manager import LLManager
from jane.llm import web

PROMPT = (
    "Ты Jane, персональный голосовой помощник. Отвечай на все части последнего вопроса. "
    "Указания о формате предыдущих ответов не переносятся на новый вопрос. Отвечай на русском языке "
    "и на ты. Если данных нет, уточни вопрос. Не выдумывай факты и не утверждай, "
    "что выполнила команду или что-то сохранила. Память меняет только пользователь."
)
HELP = """Запомни тема = голосовой помощник   или /remember тема = голосовой помощник
Напомни тема   или /get тема          показать значение
/memory         все закреплённые факты
/forget тема    удалить факт, оставив диалоги
/history        последние шесть вопросов и ответов
/find текст     найти до пяти диалогов в архиве
/clear          удалить диалоги, оставив факты
/erase          удалить всю память текущего профиля с подтверждением
/voice          продиктовать вопрос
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
    if action in ("/remember", "запомни"):
        name, sep, value = arg.partition("=")
        if not sep:
            name, sep, value = arg.partition(":")
        if not sep:
            return "Пример: запомни тема = распознавание речи"
        memory.remember(name, value)
        return f"Сохранено: {normalize(name)} = {value.strip()}"
    if action in ("/get", "напомни"):
        return memory.facts().get(normalize(arg), "Такой записи нет.")
    if action == "/memory":
        return "\n".join(f"{k} = {v}" for k, v in memory.facts().items()) or "Фактов нет."
    if action == "/forget":
        return "Факт удалён. История сохранена." if memory.forget(arg) else "Такой записи нет."
    if action in ("/find", "/history"):
        pairs = memory.search(arg) if action == "/find" else memory.turns()
        return "\n".join(f"Вы: {q}\nJane: {a}" for q, a in pairs) or "Диалогов нет."
    if action == "/clear":
        memory.clear()
        return "История профиля удалена. Закреплённые факты сохранены."
    if action == "/erase":
        if input("Удалить все факты и диалоги этого профиля? Введите УДАЛИТЬ: ") == "УДАЛИТЬ":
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


def dictate():
    from jane.voice.speech import level, listen
    recorder, mic, stt = voice_engine()
    text = stt.transcribe(level(listen(recorder, mic)))
    if not text:
        print("Речь не распознана.")
        return None
    if input(f"Распознано: {text}\nИспользовать эту фразу? [да/нет] ").strip().lower() == "да":
        return text
    return None


async def run(memory, model, web_mode="ask"):
    agent = LLManager(model, PROMPT, memory=memory)
    print(f"Jane • {memory.profile} • {memory.path}")
    print("Факты и диалоги сохраняются локально." if memory.path != ":memory:"
          else "Временная память до выхода.")
    print("Введите /help для списка команд. Пример: запомни тема = голосовой ввод")
    print(f"Интернет: {web_mode}. /help — режимы и команды поиска.")
    if web_mode != "off":
        print("/search, /news и /read отправляют запрос сразу. /web off — отключить.")
    while True:
        line = input("Вы: ").strip()
        if not line:
            continue
        if line == "/bye":
            return
        try:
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
            elif line.partition(" ")[0].lower() not in {"/read", "/search", "/news"}:
                result = commands(memory, line)
                if result is not None:
                    print(result)
                    continue
            if web_mode == "off" and line.partition(" ")[0].lower() in {"/read", "/search", "/news"}:
                print("Интернет отключён. Включить: /web ask")
                continue
            request = None if local or web_mode == "off" else web.route(line)
            if request:
                if spoken or (web_mode == "ask" and not request.explicit):
                    confirm = input(f"Отправить в интернет «{request.target()}»? [да/нет] ")
                    if confirm.strip().casefold() not in {"да", "д", "yes", "y"}:
                        print("Запрос отменён. Для локального ответа используйте /local вопрос.")
                        continue
                print("Проверяю источники…", flush=True)
                print("Jane:", await web.answer(request, model))
                continue
            if len(agent.history) == 1:
                print("Жду ответа модели. Первый запуск может занять несколько минут.", flush=True)
            print("Jane:", await agent.generate(line))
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
    parser.add_argument("--web", choices=("ask", "auto", "off"), help="режим доступа к интернету")
    args = parser.parse_args()
    try:
        with closing(Memory(":memory:" if args.private else None, args.profile)) as memory:
            mode = args.web or ("off" if args.private else "ask")
            asyncio.run(run(memory, args.model, mode))
    except (KeyboardInterrupt, EOFError):
        print()
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
