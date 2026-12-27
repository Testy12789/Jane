"""Keyless web search and dated headlines. No browser session or API keys."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import re
from urllib.parse import parse_qs, quote_plus, urlsplit
from xml.etree import ElementTree

from jane.core.pages import Source, WebError, clean, fetch, read_page, safe_url


def rss(query, news=False):
    base = ("https://news.google.com/rss/search?hl=ru&gl=RU&ceid=RU:ru&q=" if news
            else "https://www.bing.com/search?format=rss&q=")
    _, xml, _ = fetch(base + quote_plus(query), feed=True)
    if "<!ENTITY" in xml.upper() or "<!DOCTYPE" in xml.upper():
        raise WebError("Не удалось прочитать ленту.")
    found = []
    for item in ElementTree.fromstring(xml).findall("./channel/item")[:40]:
        try:
            url = safe_url(item.findtext("link") or "")
            title = clean(item.findtext("title") or "")[:180]
            if not title:
                continue
            if news:
                published = parsedate_to_datetime(item.findtext("pubDate") or "")
                stamp = published.astimezone(timezone.utc)
                if stamp > datetime.now(timezone.utc):
                    continue
                found.append(Source(title, url, "", stamp.strftime("%Y-%m-%d %H:%M UTC"), "заголовок"))
            else:
                # The date in a search feed may be its crawl date.
                snippet = clean(re.sub("<[^>]+>", " ", item.findtext("description") or ""))
                found.append(Source(title, url, snippet[:350], kind="выдача"))
        except (ValueError, TypeError, OverflowError):
            continue
    return found


class DuckResults(HTMLParser):
    def __init__(self):
        super().__init__()
        self.link = None
        self.found = []

    def handle_starttag(self, tag, attrs):
        info = dict(attrs)
        if tag == "a" and "result__a" in (info.get("class") or "").split():
            self.link = info.get("href") or ""
            self.title = []

    def handle_data(self, data):
        if self.link:
            self.title.append(data)

    def handle_endtag(self, tag):
        if tag != "a" or not self.link:
            return
        link, self.link = self.link, None
        try:
            parsed = urlsplit(link)
            if parsed.hostname in {"duckduckgo.com", "html.duckduckgo.com"}:
                link = parse_qs(parsed.query).get("uddg", [""])[0]
            self.found.append(Source(clean("".join(self.title))[:180],
                                     safe_url(link), "", kind="выдача"))
        except ValueError:
            pass


def duck(query):
    parser = DuckResults()
    parser.feed(fetch("https://html.duckduckgo.com/html/?q=" + quote_plus(query))[1])
    return parser.found


def lookup(engine, query):
    try:
        return engine(query)
    except (WebError, ElementTree.ParseError, ValueError, RecursionError):
        return []


def headlines(query):
    day = re.search(r"\b(сегодня|today|вчера|yesterday)\b", query, re.I)
    if day:
        query = (query[:day.start()] + query[day.end():]).strip() or "новости"
    results = lookup(lambda q: rss(q, news=True), query)
    today = datetime.now(timezone.utc).date()
    if day:
        if day.group().casefold() in {"вчера", "yesterday"}:
            today -= timedelta(days=1)
        results = [s for s in results if s.date.startswith(today.isoformat())]
    # A feed can match words in an article's body that don't appear in its
    # headline. Only display headlines whose relevance we can see ourselves.
    ignored = {"про", "что", "как", "для", "где", "последние", "свежие", "новости",
               "новостей", "новостях", "новость", "сейчас", "latest", "news", "the"}
    terms = {word[:5] if re.fullmatch(r"[а-яё]{6,}", word) else word
             for word in re.findall(r"\w{2,}", query.casefold()) if word not in ignored}
    def relevance(source):
        title = source.title.casefold()
        return sum(term in title for term in terms)

    if terms:
        results = [s for s in results if relevance(s)]
    results.sort(key=lambda s: (relevance(s), s.date), reverse=True)
    unique = {}
    for source in results:
        unique.setdefault(source.title, source)
    return list(unique.values())[:4]


def enrich(hit, query):
    try:
        page = read_page(hit.url, query, limit=900)
        if len(page.text) > 60:
            return page
    except (ValueError, RecursionError):
        pass
    return hit


def search(query):
    hits = lookup(rss, query) or lookup(duck, query)
    # RSS may return no results for a mixed Cyrillic/Latin query.
    if not hits and re.search("[а-яё]", query, re.I):
        terms = re.findall(r"[a-zA-Z][a-zA-Z0-9._+-]*", query)
        if terms:
            hits = lookup(rss, " ".join(terms))
    if not hits:
        return headlines(query)
    if re.search(r"верси|релиз|скача|latest|download|release", query, re.I):
        hits.sort(key=lambda s: not re.search("download|release|верси", s.title, re.I))
    selected = {}
    for hit in hits:
        selected.setdefault(hit.url, hit)
        if len(selected) == 3:
            break
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(copy_context().run, enrich, hit, query) for hit in selected.values()]
        return list({s.url: s for s in (f.result() for f in futures)}.values())
