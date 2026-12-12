"""Small, bounded website researcher using only Python's standard library."""
from __future__ import annotations

import html
import ipaddress
import math
import re
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
import certifi

USER_AGENT = "SalesIntelPrototype/1.0 (lead research; contact site owner for removal)"
MAX_BYTES = 3_000_000
MAX_PAGES = 4
BLOCKED_HOSTS = {"facebook.com", "instagram.com", "linkedin.com", "yelp.com", "yellowpages.com", "mapquest.com", "wikipedia.org", "youtube.com", "x.com"}
USEFUL_WORDS = ("about", "services", "products", "solutions", "commercial", "business", "industries", "customers")
SKIP_TAGS = {"script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg"}


def _public_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Only public HTTP(S) website URLs are allowed")
    host = parsed.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost") or "." not in host:
        raise ValueError("Local addresses are not allowed")
    try:
        addresses = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ValueError(f"Website host could not be resolved: {host}") from exc
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError("Private or non-public website addresses are not allowed")
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch(url: str) -> tuple[str, str]:
    url = _public_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/rss+xml,application/xml;q=0.8"})
    opener = urllib.request.build_opener(_SafeRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where())))
    with opener.open(request, timeout=12) as response:
        content_type = response.headers.get_content_type()
        if content_type not in {"text/html", "application/xhtml+xml", "application/rss+xml", "application/xml", "text/xml"}:
            raise ValueError("Unsupported page content type")
        raw = response.read(MAX_BYTES)
        charset = response.headers.get_content_charset() or "utf-8"
        return response.geturl(), raw.decode(charset, errors="replace")


class _PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.title = []
        self.lines = []
        self.current = []
        self.links = []
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in SKIP_TAGS:
            self.skip += 1
        if tag == "title":
            self.in_title = True
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        if tag in {"p", "li", "h1", "h2", "h3", "h4", "div", "br", "section", "article"}:
            self._flush()

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self.skip:
            self.skip -= 1
        if tag == "title":
            self.in_title = False
        if tag in {"p", "li", "h1", "h2", "h3", "h4", "div", "section", "article"}:
            self._flush()

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        if not self.skip and not self.in_title:
            self.current.append(data)

    def _flush(self):
        line = " ".join(" ".join(self.current).split())
        if len(line) >= 25:
            self.lines.append(line)
        self.current = []

    def result(self):
        self._flush()
        seen, clean = set(), []
        for line in self.lines:
            key = re.sub(r"\W+", "", line.lower())
            if key not in seen and len(key) >= 20:
                clean.append(line)
                seen.add(key)
        return {"title": " ".join(self.title).strip(), "text": "\n".join(clean)[:12000], "links": self.links}


def _is_url(lead: str) -> bool:
    return bool(re.match(r"^https?://", lead, re.I))


def _lead_city(lead: str) -> str | None:
    match = re.search(r"(?:,|[–—-])\s*([A-Za-z][A-Za-z ]+?)\s+[A-Z]{2}$", lead)
    return match.group(1).strip() if match else None


def _candidate_domain_matches(name: str, url: str) -> bool:
    core_name = re.split(r"\s+[–—-]\s+|,", name, maxsplit=1)[0]
    tokens = [token for token in re.findall(r"[a-z0-9]+", core_name.lower()) if len(token) >= 3 and token not in {"and", "the", "llc", "inc"}]
    host = (urllib.parse.urlsplit(url).hostname or "").lower().removeprefix("www.")
    if not host or any(host == blocked or host.endswith("." + blocked) for blocked in BLOCKED_HOSTS):
        return False
    domain = host.split(".")[0]
    return bool(tokens and tokens[0] in domain and sum(token in domain for token in tokens) >= min(len(tokens), max(2, math.ceil(len(tokens) * 0.75))))


def _resolve_name(name: str) -> str:
    core_name = re.split(r"\s+[–—-]\s+|,", name, maxsplit=1)[0]
    for query_text in (name, core_name):
        try:
            _, markup = _fetch("https://lite.duckduckgo.com/lite/?q=" + urllib.parse.quote(query_text + " official website"))
        except (ValueError, urllib.error.URLError, TimeoutError):
            continue
        page = _PageParser()
        page.feed(markup)
        for link in page.links:
            parsed = urllib.parse.urlsplit(link)
            if not (parsed.hostname or "").endswith("duckduckgo.com"):
                continue
            target = urllib.parse.parse_qs(parsed.query).get("uddg", [""])[0]
            if _candidate_domain_matches(name, target):
                return _public_url(target)
    tokens = [token for token in re.findall(r"[a-z0-9]+", core_name.lower()) if len(token) >= 3 and token not in {"and", "the", "llc", "inc"}]
    if tokens:
        try:
            return _public_url("https://" + "".join(tokens) + ".com/")
        except ValueError:
            pass
    raise ValueError("No reliable company website found; enter a verified URL instead")


def research(lead: str) -> dict:
    """Find a website, collect its home page and at most three useful same-site pages."""
    start = _public_url(lead) if _is_url(lead) else _resolve_name(lead)
    home_host = (urllib.parse.urlsplit(start).hostname or "").removeprefix("www.")
    queue, seen, pages, errors = [start], set(), [], []
    while queue and len(pages) < MAX_PAGES:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            final_url, markup = _fetch(url)
            final_host = (urllib.parse.urlsplit(final_url).hostname or "").removeprefix("www.")
            if final_host != home_host:
                raise ValueError("Website redirected to a different domain; verify the lead URL")
            page = _PageParser()
            page.feed(markup)
            result = page.result()
            if result["text"]:
                pages.append({"url": final_url, "title": result["title"], "text": result["text"]})
            if len(pages) == 1:
                candidates = []
                for link in result["links"]:
                    joined = urllib.parse.urljoin(final_url, link)
                    parsed = urllib.parse.urlsplit(joined)
                    if parsed.scheme not in {"http", "https"} or (parsed.hostname or "").removeprefix("www.") != home_host:
                        continue
                    path = parsed.path.lower()
                    score = sum(word in path for word in USEFUL_WORDS)
                    if score and not re.search(r"\.(pdf|jpg|png|webp)$", path):
                        candidates.append((-score, urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))))
                queue.extend(url for _, url in sorted(set(candidates))[:MAX_PAGES - 1])
        except (ValueError, urllib.error.URLError, TimeoutError) as exc:
            errors.append(f"{url}: {exc}")
    if not pages:
        raise ValueError("No usable website text was extracted. " + "; ".join(errors[:2]))
    city = _lead_city(lead) if not _is_url(lead) else None
    if city and city.lower() not in "\n".join(page["title"] + "\n" + page["text"] for page in pages).lower():
        raise ValueError(f"Website did not confirm the lead location ({city}); enter a verified URL")
    return {"lead": lead, "website": pages[0]["url"], "pages": pages, "warnings": errors}
