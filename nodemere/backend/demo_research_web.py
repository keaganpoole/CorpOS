"""Public, read-only website retrieval for the demo research engine."""
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from io import BytesIO
import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree

AGENT = "NodemereDemoResearch"
MAX_BYTES = 2_000_000


class SourceError(Exception):
    pass


def observed_now():
    return datetime.now(timezone.utc).isoformat()


def canonical(url):
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").encode("idna").decode().lower().rstrip(".")
        if (parsed.scheme not in {"http", "https"} or not host or "." not in host
                or parsed.username or parsed.password or parsed.port not in (None, 80, 443)
                or parsed.port not in (None, 443 if parsed.scheme == "https" else 80)):
            raise ValueError()
        # Only discard known tracking parameters. Booking and branch IDs can be in the query.
        query = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
                 if not k.lower().startswith("utm_") and k.lower() not in {"gclid", "fbclid"}]
        if len(url) > 2048 or len(query) > 16 or any(ord(c) < 32 for c in url):
            raise ValueError()
        return urlunsplit((parsed.scheme, host, parsed.path or "/", urlencode(sorted(query)), ""))
    except (UnicodeError, ValueError, AttributeError):
        raise SourceError("Invalid public HTTP(S) URL") from None


def domain(url):
    return urlsplit(canonical(url)).hostname.removeprefix("www.")


def booking_platform(url):
    host = domain(url)
    for platform in ("fresha.com", "booksy.com", "vagaro.com", "glossgenius.com", "square.site",
                     "joinblvd.com", "phorest.com", "mindbodyonline.com", "acuityscheduling.com",
                     "schedulicity.com", "squareup.com"):
        if host == platform or host.endswith("." + platform):
            return platform.split(".")[0]
    return None


def public_addresses(host, port):
    try:
        addresses = {row[4][0] for row in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except OSError:
        raise SourceError("DNS resolution failed") from None
    if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
        raise SourceError("Non-public network destination")
    return sorted(addresses)


@dataclass(frozen=True)
class PageResponse:
    url: str
    body: str | bytes
    observed_at: str
    content_type: str


def _decode_page_bytes(body, content_type):
    charset = re.search(r"charset=([\w-]+)", content_type, re.I)
    if not charset:
        meta = re.search(rb"<meta\b[^>]*\bcharset\s*=\s*['\"]?\s*([\w-]+)", body[:8192], re.I)
        if not meta:
            meta = re.search(rb"<meta\b[^>]*\bcontent\s*=\s*['\"][^'\"]*charset\s*=\s*([\w-]+)", body[:8192], re.I)
        if meta:
            try:
                declared = meta.group(1).decode("ascii")
                if declared.lower() in {"iso-8859-1", "latin-1", "latin1"}:
                    declared = "windows-1252"
                return body.decode(declared, errors="replace")
            except (LookupError, UnicodeDecodeError):
                pass
        try:
            return body.decode("utf-8")
        except UnicodeDecodeError:
            # Legacy CMS pages sometimes emit Windows-1252 punctuation without
            # declaring a charset. Use it only after strict UTF-8 fails.
            return body.decode("windows-1252", errors="replace")
    try:
        declared = charset[1]
        if declared.lower() in {"iso-8859-1", "latin-1", "latin1"}:
            # HTML's ISO-8859-1 labels are defined as Windows-1252.
            declared = "windows-1252"
        return body.decode(declared, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def public_request(url, timeout=12):
    """Pin the connection to a validated IP. Keep original Host and TLS SNI."""
    parsed = urlsplit(canonical(url))
    host = parsed.hostname
    secure = parsed.scheme == "https"
    port = 443 if secure else 80
    addresses = public_addresses(host, port)
    conn = http.client.HTTPSConnection(host, port, timeout=timeout) if secure else http.client.HTTPConnection(host, port, timeout=timeout)
    # Never resolve the hostname again after validating it. No proxy, cookies, or auth.
    def connect(address, timeout=None, source_address=None):
        for ip in addresses:
            try:
                return socket.create_connection((ip, port), timeout, source_address)
            except OSError:
                continue
        raise SourceError("Website connection failed")
    conn._create_connection = connect
    path = parsed.path + ("?" + parsed.query if parsed.query else "")
    try:
        conn.request("GET", path, headers={"User-Agent": AGENT, "Accept-Encoding": "identity",
                                          "Accept": "text/html,application/xhtml+xml,text/plain,application/xml,text/xml,application/pdf"})
        response = conn.getresponse()
        headers = {k.lower(): v for k, v in response.getheaders()}
        if response.status != 200:
            return response.status, headers, ""
        deadline = time.monotonic() + timeout
        chunks, length = [], 0
        while length <= MAX_BYTES:
            if time.monotonic() > deadline:
                raise SourceError("Website response timed out")
            chunk = response.read1(min(65536, MAX_BYTES + 1 - length))
            if not chunk:
                break
            chunks.append(chunk)
            length += len(chunk)
        body = b"".join(chunks)
        if len(body) > MAX_BYTES or headers.get("content-encoding", "identity") != "identity":
            raise SourceError("Website response exceeds retrieval limits or uses unsupported encoding")
        if headers.get("content-type", "").split(";")[0].lower().strip() in {"application/pdf", "image/jpeg", "image/png", "image/webp"}:
            return response.status, headers, body
        content = _decode_page_bytes(body, headers.get("content-type", ""))
        return response.status, headers, content
    except (OSError, http.client.HTTPException, ssl.SSLError):
        raise SourceError("Website request failed") from None
    finally:
        conn.close()


class RobotsPolicy:
    """Match the applicable user-agent groups and longest wildcard rule."""
    def __init__(self, text):
        groups, agents, rules = [], [], []
        self.sitemaps = []
        for line in text.splitlines():
            key, sep, value = line.split("#", 1)[0].partition(":")
            if not sep:
                continue
            key, value = key.strip().lower(), value.strip()
            if key == "sitemap":
                self.sitemaps.append(value)
            elif key == "user-agent":
                if rules:
                    groups.append((agents, rules))
                    agents, rules = [], []
                agents.append(value.lower())
            elif agents and key in {"allow", "disallow", "crawl-delay", "request-rate"}:
                rules.append((key, value))
        groups.append((agents, rules))
        applicable = [(max((len(a) if a != "*" else 0 for a in agents
                            if a == "*" or (a and a in AGENT.lower())), default=-1), rules)
                      for agents, rules in groups]
        best = max((score for score, _ in applicable), default=-1)
        self.rules = [rule for score, rules in applicable if score >= 0 and score == best for rule in rules]

    def can_fetch(self, url):
        parsed = urlsplit(url)
        path = unquote(parsed.path + ("?" + parsed.query if parsed.query else ""))
        matches = []
        for key, rule in self.rules:
            if key not in {"allow", "disallow"} or not rule:
                continue
            pattern = unquote(rule)
            anchored = pattern.endswith("$")
            if anchored:
                pattern = pattern[:-1]
            regex = "^" + ".*".join(re.escape(piece) for piece in pattern.split("*")) + ("$" if anchored else "")
            if re.search(regex, path):
                matches.append((len(pattern.replace("*", "")), key == "allow"))
        return max(matches, default=(0, True))[1]

    def delay(self):
        values = [0.65]
        for key, value in self.rules:
            try:
                if key == "crawl-delay":
                    values.append(float(value))
                elif key == "request-rate":
                    count, seconds = value.split("/")
                    values.append(float(seconds) / float(count))
            except (ValueError, ZeroDivisionError):
                continue
        return max(values)


class PublicWeb:
    def __init__(self, request=public_request, *, pause=time.sleep, guard=lambda: None):
        self.request = request
        self.pause = pause
        self.guard = guard
        self.robots = {}
        self.last_request = {}
        self.requests = 0

    def _get(self, url, delay=0.65):
        self.guard()
        host = urlsplit(url).hostname
        remaining = self.last_request.get(host, 0) + delay - time.monotonic()
        if remaining > 0:
            self.pause(remaining)
        self.guard()
        self.requests += 1
        try:
            return self.request(url)
        finally:
            self.last_request[host] = time.monotonic()

    def policy(self, url):
        parsed = urlsplit(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in self.robots:
            target = origin + "/robots.txt"
            for _ in range(4):
                status, headers, text = self._get(target)
                if status not in (301, 302, 303, 307, 308) or not headers.get("location"):
                    break
                target = canonical(urljoin(target, headers["location"]))
                if domain(target) != domain(url):
                    raise SourceError("Robots redirect outside source")
            if status not in (200, 404, 410):
                raise SourceError(f"Robots policy unavailable (HTTP {status})")
            if status == 200 and (not isinstance(text, str)
                                  or re.search(r"<(?:html|!doctype|head|body)\b", text[:500], re.I)):
                raise SourceError("Robots policy returned an HTML page")
            parser = RobotsPolicy(text if status == 200 else "")
            self.robots[origin] = parser
        parser = self.robots[origin]
        if not parser.can_fetch(url):
            raise SourceError("Robots policy disallows this page")
        delay = parser.delay()
        if delay > 60:
            raise SourceError("Published crawl delay exceeds run budget")
        return delay, parser.sitemaps

    def fetch(self, url, allowed, *, image=False):
        target = canonical(url)
        seen = set()
        for _ in range(5):
            if target in seen or not allowed(target):
                raise SourceError("Redirect loop or URL outside verified source")
            seen.add(target)
            delay, _ = self.policy(target)
            status, headers, body = self._get(target, delay)
            if status in (301, 302, 303, 307, 308) and headers.get("location"):
                target = canonical(urljoin(target, headers["location"]))
                continue
            if status != 200:
                raise SourceError(f"HTTP {status}")
            media = headers.get("content-type", "").split(";")[0].lower().strip()
            if image:
                if media not in {"image/jpeg", "image/png", "image/webp"} or not isinstance(body, bytes):
                    raise SourceError("Unsupported staff image")
                return PageResponse(target, body, observed_now(), media)
            if media == "application/pdf":
                body = pdf_text(body)
                media = "text/plain"
            if media not in {"text/html", "application/xhtml+xml", "text/plain", "application/xml", "text/xml"}:
                raise SourceError("Unsupported document type")
            return PageResponse(target, body, observed_now(), media)
        raise SourceError("Redirect limit exceeded")


def pdf_text(body):
    from pypdf import PdfReader
    try:
        reader = PdfReader(BytesIO(body))
        if reader.is_encrypted or len(reader.pages) > 40:
            raise SourceError("Encrypted or oversized PDF requires review")
        parts, length = [], 0
        for page in reader.pages:
            extracted = page.extract_text(extraction_mode="layout") or ""
            length += len(extracted)
            if length > 300_000:
                raise SourceError("PDF text exceeds research budget")
            parts.append(extracted)
        result = "\n".join(parts)
        if not result.strip():
            raise SourceError("Image-only PDF requires manual review")
        return result
    except SourceError:
        raise
    except Exception:
        raise SourceError("PDF could not be read") from None


class Page(HTMLParser):
    """Keep short service/price lines, navigation links and JSON-LD."""
    BLOCKS = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "dt", "dd", "td", "tr", "br", "pre", "section", "article", "address", "header", "nav", "footer"}

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.lines, self.links, self.structured, self.parts = [], [], [], []
        self.images = []
        self.image_urls_seen = set()
        self.hidden = []
        self.script = None
        self.anchor = None
        self.in_title = False
        self.in_pre = False
        self.title_parts = []
        self.feed(html)
        self.flush()

    def flush(self):
        value = " ".join(" ".join(self.parts).split())
        if value:
            self.lines.append(value)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"script", "style", "noscript", "template"}:
            self.hidden.append(tag)
            if tag == "script" and attrs.get("type", "").lower() == "application/ld+json":
                self.script = []
            return
        if self.hidden:
            return
        if tag == "pre":
            self.in_pre = True
        if tag == "title":
            self.in_title = True
        if tag == "img":
            sources = [attrs.get("src"), attrs.get("data-src"), attrs.get("data-lazy-src"),
                       attrs.get("data-original")]
            srcset = attrs.get("srcset", "")
            sources.extend(part.strip().split()[0] for part in srcset.split(",") if part.strip())
            for src in sources:
                if src and src not in self.image_urls_seen:
                    self.image_urls_seen.add(src)
                    self.images.append((src, attrs.get("alt", "")))
        if tag == "meta" and attrs.get("property", "").lower() in {"og:image", "og:image:url"}:
            src = attrs.get("content")
            if src and src not in self.image_urls_seen:
                self.image_urls_seen.add(src)
                self.images.append((src, attrs.get("alt", "")))
        if tag == "meta" and attrs.get("name", "").lower() == "twitter:image":
            src = attrs.get("content")
            if src and src not in self.image_urls_seen:
                self.image_urls_seen.add(src)
                self.images.append((src, attrs.get("alt", "")))
        if tag in self.BLOCKS:
            self.flush()
        if tag == "a" and attrs.get("href"):
            self.anchor = (attrs["href"], [])
        if tag == "iframe" and attrs.get("src"):
            self.links.append((attrs["src"], "embedded booking"))
        if tag == "a" and attrs.get("href", "").startswith("mailto:"):
            self.parts.append(attrs["href"].split(":", 1)[1].split("?", 1)[0])

    def handle_data(self, data):
        if self.script is not None:
            self.script.append(data)
        elif not self.hidden:
            if self.in_title:
                self.title_parts.append(data)
            if self.in_pre and "\n" in data:
                self.flush()
                for line in data.splitlines():
                    self.parts.append(line)
                    self.flush()
                return
            self.parts.append(data)
            if self.anchor:
                self.anchor[1].append(data)

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
                if self.script is not None and tag == "script":
                    try:
                        self.structured.append(json.loads("".join(self.script)))
                    except (ValueError, RecursionError):
                        pass
                    self.script = None
            return
        if tag == "pre":
            self.in_pre = False
        if tag == "title":
            self.in_title = False
        if tag in self.BLOCKS:
            self.flush()
        if tag == "a" and self.anchor:
            self.links.append((self.anchor[0], " ".join(self.anchor[1]).strip()))
            self.anchor = None

    @property
    def full_text(self):
        """Visible text in source order, before duplicate-layout cleanup."""
        return "\n".join(line for line in self.lines if line.strip())

    @property
    def text(self):
        # Shared navigation and footer fragments can be repeated in DOM markup.
        # Exact-line dedupe retains every distinct fact and short catalog line.
        return "\n".join(dict.fromkeys(line for line in self.lines if line.strip()))

    @property
    def title(self):
        return " ".join(" ".join(self.title_parts).split())

    @property
    def excerpt(self):
        return " ".join(self.text.split())[:420]


def sitemap_links(body):
    if "<!DOCTYPE" in body.upper() or "<!ENTITY" in body.upper():
        raise SourceError("Unsupported sitemap declaration")
    try:
        root = ElementTree.fromstring(body)
        return root.tag.split("}")[-1], [node.text.strip() for node in root.iter()
                                        if node.tag.split("}")[-1] == "loc" and node.text]
    except ElementTree.ParseError:
        raise SourceError("Invalid sitemap") from None
