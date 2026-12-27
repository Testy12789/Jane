"""Read bounded public HTTPS pages. No cookies, proxy, JS or form submission."""

from contextlib import closing
from dataclasses import dataclass
from html.parser import HTMLParser
from http.client import HTTPSConnection, HTTPException
from ipaddress import ip_address, ip_network
import os
import re
import socket
import time
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
from jane.core.cancellation import checkpoint, watching

MAX_BYTES = 1_500_000
TIMEOUT = 8
FAKE_DNS = ip_network("198.18.0.0/15")


class WebError(ValueError):
    pass


def clean(text):
    return " ".join(re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", "", text).split())


def safe_url(url):
    if len(url) > 2048 or "\\" in url or clean(url) != url or re.search(r"\s", url):
        raise WebError("Некорректная ссылка.")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").encode("idna").decode().lower()
        port = parts.port
    except (UnicodeError, ValueError) as exc:
        raise WebError("Не удалось разобрать адрес.") from exc
    if (parts.scheme != "https" or parts.username is not None or port not in (None, 443)
            or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]+", host)
            or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa"))):
        raise WebError("Поддерживаются только общедоступные HTTPS-сайты без логина и пароля.")
    path = quote(parts.path or "/", safe="/%:@,;=~+-!$&'()*")
    query = quote(parts.query, safe="=&%:/?+,;@~")
    return urlunsplit(("https", host, path, query, ""))


def resolve(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    for _, _, _, _, addr in addresses:
        ip = ip_address(addr[0])
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        # Some VPN clients use synthetic IPv4 addresses for public DNS names.
        # This compatibility option never permits literals or disables TLS.
        if ip in FAKE_DNS and os.getenv("JANE_FAKE_DNS") == "1":
            continue
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise WebError("Чтение локальных и служебных адресов запрещено.")
    if not addresses:
        raise WebError("Не удалось найти сайт.")
    return addresses


class PublicHTTPS(HTTPSConnection):
    def connect(self):
        # Pin the checked IP, keeping the original hostname for TLS and SNI.
        for family, kind, proto, _, addr in resolve(self.host):
            with socket.socket(family, kind, proto) as sock:
                sock.settimeout(self.timeout)
                try:
                    sock.connect(addr)
                except OSError:
                    continue
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
                return
        raise WebError("Сайт недоступен.")


def fetch(url, *, feed=False):
    deadline = time.monotonic() + TIMEOUT
    for _ in range(4):
        checkpoint()
        url = safe_url(url)
        parsed = urlsplit(url)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise WebError("Сайт отвечает слишком долго.")
        conn = PublicHTTPS(parsed.hostname, timeout=remaining)
        try:
            path = parsed.path + ("?" + parsed.query if parsed.query else "")
            conn.request("GET", path, headers={"User-Agent": "JaneAssistant/0.1 (+https://github.com/Testy12789/Jane)",
                                               "Accept-Encoding": "identity"})
            with watching(conn.sock), closing(conn.getresponse()) as response:
                if response.status in (301, 302, 303, 307, 308):
                    url = urljoin(url, response.getheader("Location", ""))
                    continue
                if response.status != 200:
                    raise WebError(f"Сайт вернул HTTP {response.status}.")
                kind = response.headers.get_content_type()
                allowed = {"text/html", "application/xhtml+xml", "text/plain"}
                if feed:
                    allowed.update({"text/xml", "application/rss+xml", "application/xml"})
                if kind not in allowed or response.getheader("Content-Encoding", "identity") != "identity":
                    raise WebError("Не удалось прочитать формат страницы.")
                data = bytearray()
                while len(data) < MAX_BYTES:
                    if time.monotonic() > deadline:
                        raise WebError("Сайт отвечает слишком долго.")
                    checkpoint()
                    chunk = response.read1(min(65536, MAX_BYTES - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                charset = response.headers.get_content_charset() or "utf-8"
                return url, data.decode(charset, errors="replace"), kind
        except (OSError, HTTPException, LookupError, UnicodeError) as exc:
            raise WebError("Ошибка HTTPS. Проверьте соединение и адрес сайта.") from exc
        finally:
            conn.close()
    raise WebError("Слишком много перенаправлений.")


@dataclass(frozen=True)
class Source:
    title: str
    url: str
    text: str
    date: str = ""
    kind: str = "страница"


class Article(HTMLParser):
    SKIP = {"script", "style", "svg", "nav", "footer", "noscript", "form", "template", "aside"}
    BLOCK = {"p", "h1", "h2", "h3", "h4", "br", "li", "tr", "div", "section", "article"}

    def __init__(self):
        super().__init__()
        self.hidden = []
        self.in_title = False
        self.title = self.date = ""
        self.body = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.hidden.append(tag)
        if self.hidden:
            return
        if tag == "title":
            self.in_title = True
        if tag == "meta":
            a = dict(attrs)
            key = a.get("property") or a.get("name")
            value = a.get("content") or ""
            if key in {"article:modified_time", "article:published_time", "date", "datePublished", "dateModified"}:
                if re.match(r"\d{4}-\d\d-\d\d", value):
                    self.date = max(self.date, value[:10])
        if tag in self.BLOCK:
            self.body.append("\n")

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()
        if tag == "title":
            self.in_title = False
        if tag in self.BLOCK:
            self.body.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            if self.in_title:
                self.title += data
            else:
                self.body.append(data)


def excerpt(lines, question, limit):
    terms = set(re.findall(r"[\w.-]{3,}", question.casefold()))
    lines = list(dict.fromkeys(t for s in lines if len(t := clean(s)) >= 15))
    if not lines:
        return ""
    def score(i):
        line = lines[i].casefold()
        return sum(token in line for token in terms) - i / (len(lines) + 1)
    selected = []
    for i in sorted(range(len(lines)), key=score, reverse=True):
        if limit <= 0 or (selected and limit < 30):
            break
        part = lines[i]
        if len(part) > limit:
            clipped = part[:max(1, limit - 1)]
            part = (clipped.rpartition(" ")[0] or clipped) + "…"
        selected.append((i, part))
        limit -= len(part) + 1
    return "\n".join(part for _, part in sorted(selected))


def read_page(url, question="", limit=3000):
    final, text, kind = fetch(url)
    article = Article()
    if kind != "text/plain":
        article.feed(text)
        text = "".join(article.body)
    title = clean(article.title)[:160] or urlsplit(final).hostname
    if re.search(r"captcha|just a moment|вы не робот|access denied", title, re.I):
        raise WebError("Сайт требует подтверждения доступа.")
    content = excerpt(text.splitlines(), question, limit)
    if not content:
        raise WebError("На странице нет доступного текста.")
    return Source(title, final, content, article.date)
