"""Bounded public-HTTP client. No browser, cookies, proxies or credentials."""
from __future__ import annotations

import fnmatch
import re
import http.client
import ipaddress
import socket
import ssl
import time
from dataclasses import dataclass
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

AGENT = "SEOScoreAudit"
USER_AGENT = AGENT + "/0.1"
MAX_BODY = 2_000_000


class FetchError(Exception):
    """User-facing, sanitized network or scope error."""


def normalize_url(value: str) -> str:
    if not isinstance(value, str) or len(value) > 2048 or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value) or "\\" in value:
        raise FetchError("Invalid URL (spaces, backslashes or control characters are not allowed).")
    try:
        p = urlsplit(value)
        if p.scheme not in ("http", "https") or not p.hostname or p.username is not None or p.password is not None:
            raise FetchError("Use an absolute HTTP(S) URL without credentials.")
        host = p.hostname.encode("idna").decode("ascii").lower().rstrip(".")
        if not host or "%" in host:
            raise FetchError("Invalid hostname.")
        port = p.port
        expected = 443 if p.scheme == "https" else 80
        if port not in (None, expected):
            raise FetchError("Only standard HTTP and HTTPS ports are supported.")
        netloc = f"[{host}]" if ":" in host else host
        path = quote(p.path or "/", safe="/%:@!$&'()*+,;=-._~")
        query = quote(p.query, safe="/?%:@!$&'()*+,;=-._~")
        return urlunsplit((p.scheme, netloc, path, query, ""))
    except (ValueError, UnicodeError) as exc:
        raise FetchError("Invalid URL.") from exc


def origin(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


def public_addresses(host: str, port: int) -> list[str]:
    """Reject any non-global DNS answer, including IPv4-mapped private IPv6."""
    try:
        answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise FetchError("DNS lookup failed.") from exc
    addresses = list(dict.fromkeys(a[4][0] for a in answers))
    if not addresses:
        raise FetchError("No DNS address found.")
    for address in addresses:
        try:
            ip = ipaddress.ip_address(address)
            if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
                ip = ip.ipv4_mapped
            if not ip.is_global or ip.is_multicast or ip.is_reserved:
                raise FetchError("Private, loopback, reserved, or non-public addresses are blocked.")
        except ValueError as exc:
            raise FetchError("Invalid resolved address.") from exc
    return addresses


class PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host: str, ip: str, port: int, timeout: float):
        super().__init__(host, port, timeout=timeout)
        self.ip = ip

    def connect(self):
        self.sock = socket.create_connection((self.ip, self.port), self.timeout)


class PinnedHTTPS(PinnedHTTP):
    def connect(self):
        super().connect()
        try:
            self.sock = ssl.create_default_context().wrap_socket(self.sock, server_hostname=self.host)
        except Exception:
            if self.sock:
                self.sock.close()
            raise


@dataclass
class Response:
    url: str
    status: int
    headers: dict[str, str]
    body: bytes
    elapsed_ms: int = 0
    redirects: tuple[str, ...] = ()

    def text(self) -> str:
        content_type = self.headers.get("content-type", "")
        encoding = "utf-8"
        if "charset=" in content_type.lower():
            encoding = content_type.lower().split("charset=", 1)[1].split(";", 1)[0].strip(' "\'')
        try:
            return self.body.decode(encoding, errors="replace")
        except (LookupError, UnicodeError):
            return self.body.decode("utf-8", errors="replace")


def request_once(url: str, timeout: float = 8, max_body: int = MAX_BODY) -> Response:
    """Connect to the vetted IP, retaining hostname for Host and TLS validation."""
    p = urlsplit(url)
    port = 443 if p.scheme == "https" else 80
    addresses = public_addresses(p.hostname or "", port)
    klass = PinnedHTTPS if p.scheme == "https" else PinnedHTTP
    started = time.monotonic()
    last_error = None
    for ip in addresses[:2]:
        connection = klass(p.hostname or "", ip, port, timeout)
        try:
            target = p.path or "/"
            if p.query:
                target += "?" + p.query
            connection.request("GET", target, headers={
                "User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,application/xml,text/plain,*/*;q=0.1",
                "Accept-Encoding": "identity", "Connection": "close",
            })
            result = connection.getresponse()
            headers = {k.lower(): v for k, v in result.getheaders()}
            x_robots = result.headers.get_all("X-Robots-Tag")
            if x_robots:
                headers["x-robots-tag"] = ", ".join(x_robots)
            status = result.status
            if status in (301, 302, 303, 307, 308):
                return Response(url, status, headers, b"", round((time.monotonic() - started) * 1000))
            if headers.get("content-encoding", "identity").lower() not in ("identity", ""):
                raise FetchError("Compressed responses are not supported by the bounded client.")
            if headers.get("content-length", "").isdigit() and int(headers["content-length"]) > max_body:
                raise FetchError("Response exceeds the 2 MB limit.")
            body = bytearray()
            while True:
                if time.monotonic() - started > timeout * 2:
                    raise FetchError("Response exceeded the read deadline.")
                chunk = result.read1(min(65536, max_body + 1 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > max_body:
                    raise FetchError("Response exceeds the 2 MB limit.")
            return Response(url, status, headers, bytes(body), round((time.monotonic() - started) * 1000))
        except FetchError:
            raise
        except (OSError, http.client.HTTPException) as exc:
            last_error = exc
        finally:
            connection.close()
    raise FetchError("Connection failed or timed out.") from last_error


def _robots_path(value: str) -> str:
    # Unreserved percent-escapes are equivalent to their literal characters.
    def replace(match):
        n = int(match.group(0)[1:], 16)
        char = chr(n)
        return char if (n < 128 and (char.isalnum() or char in "-._~")) else "%" + match.group(0)[1:].upper()
    value = re.sub(r"%[0-9a-fA-F]{2}", replace, value)
    return quote(value, safe="/%:@!$&'()*+,;=-._~?[]")


class RobotsPolicy(RobotFileParser):
    """Longest-match Allow/Disallow, wildcard and end-anchor support for our agent."""

    def parse(self, lines):
        lines = list(lines)
        super().parse(lines)
        self.groups = []
        agents, rules = [], []
        for raw in lines:
            key, sep, value = raw.split("#", 1)[0].partition(":")
            if not sep:
                continue
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if rules:
                    self.groups.append((agents, rules))
                    agents, rules = [], []
                if value:
                    agents.append(value.lower())
            elif key in ("allow", "disallow") and agents:
                # Empty directives delimit groups but impose no restriction.
                rules.append((key, value))
        if agents:
            self.groups.append((agents, rules))

    def can_fetch(self, useragent, url):
        if self.disallow_all:
            return False
        if self.allow_all:
            return True
        if not hasattr(self, "groups"):
            return False
        agent = useragent.lower().split("/", 1)[0]
        matches = []
        for agents, rules in self.groups:
            specificity = max((len(a) if a in agent else 0 for a in agents if a != "*"), default=0)
            if specificity or "*" in agents:
                matches.append((specificity, rules))
        if not matches:
            return True
        best_group = max(x[0] for x in matches)
        p = urlsplit(url)
        path = _robots_path(p.path or "/")
        if p.query:
            path += "?" + _robots_path(p.query)
        best = (-1, False)
        for size, rules in matches:
            if size != best_group:
                continue
            for kind, rule in rules:
                if not rule:
                    continue
                if len(rule) > 4096:
                    # Oversized restrictions are refused rather than silently ignored.
                    if kind == "disallow":
                        return False
                    continue
                anchored = rule.endswith("$")
                raw_path = rule[:-1] if anchored else rule
                normalized = _robots_path(raw_path)
                pattern = normalized.replace("[", "[[]").replace("?", "[?]")
                if not anchored:
                    pattern += "*"
                if fnmatch.fnmatchcase(path, pattern):
                    specificity = len(normalized.replace("*", ""))
                    candidate = (specificity, kind == "allow")
                    best = max(best, candidate)
        return best[0] < 0 or best[1]


class Fetcher:
    """One bounded audit session; robots checked per origin and redirect hop."""

    def __init__(self, max_requests: int = 45, delay: float = 1.0, transport=request_once, sleeper=time.sleep):
        self.max_requests = max_requests
        self.delay = delay
        self.transport = transport
        self.sleeper = sleeper
        self.requests = 0
        self.robots: dict[str, tuple[RobotFileParser, dict]] = {}
        self.last: dict[str, float] = {}
        self.deadline = time.monotonic() + 100

    def _one(self, url: str, delay: float | None = None) -> Response:
        if self.requests >= self.max_requests:
            raise FetchError("Request budget exhausted.")
        if time.monotonic() >= self.deadline:
            raise FetchError("Audit time budget exhausted.")
        base = origin(url)
        wait = max(self.delay, delay or 0) - (time.monotonic() - self.last.get(base, 0))
        if wait > 0:
            if time.monotonic() + wait >= self.deadline:
                raise FetchError("Required crawl delay exceeds remaining audit time.")
            self.sleeper(wait)
        self.requests += 1
        try:
            return self.transport(url)
        finally:
            self.last[base] = time.monotonic()

    def _fetch(self, url: str, check_robots: bool, max_redirects: int = 4, allowed_origin: str | None = None) -> Response:
        url = normalize_url(url)
        seen = []
        for _ in range(max_redirects + 1):
            if allowed_origin and origin(url) != allowed_origin:
                raise FetchError("Redirect outside the allowed crawl origin.")
            if url in seen:
                raise FetchError("Redirect loop detected.")
            delay = None
            if check_robots:
                parser, info = self.robot_policy(url)
                if not parser.can_fetch(AGENT, url):
                    raise FetchError("robots.txt disallows this URL or could not be verified.")
                delay = info.get("crawl_delay")
            result = self._one(url, delay)
            if result.status not in (301, 302, 303, 307, 308):
                result.redirects = tuple(seen)
                return result
            location = result.headers.get("location")
            if not location:
                raise FetchError("Redirect missing Location.")
            seen.append(url)
            url = normalize_url(urljoin(url, location))
        raise FetchError("Redirect limit exceeded.")

    def robot_policy(self, url: str) -> tuple[RobotFileParser, dict]:
        base = origin(normalize_url(url))
        if base in self.robots:
            return self.robots[base]
        robots_url = base + "/robots.txt"
        parser = RobotsPolicy(robots_url)
        info: dict = {"url": robots_url, "status": None, "sitemaps": [], "crawl_delay": None, "policy": "deny"}
        try:
            response = self._fetch(robots_url, False)
            info["status"] = response.status
            if response.status in (404, 410):
                parser.parse(["User-agent: *", "Allow: /"])
                info["policy"] = "missing_allow"
            elif response.status == 200 and "text/html" not in response.headers.get("content-type", "").lower() and not response.text().lstrip().lower().startswith(("<!doctype html", "<html")):
                parser.parse(response.text().splitlines())
                info["sitemaps"] = (parser.site_maps() or [])[:20]
                info["crawl_delay"] = parser.crawl_delay(AGENT) or parser.crawl_delay("*")
                rate = parser.request_rate(AGENT) or parser.request_rate("*")
                if rate and rate.requests > 0:
                    info["crawl_delay"] = max(info["crawl_delay"] or 0, rate.seconds / rate.requests)
                info["policy"] = "parsed"
            else:
                parser.disallow_all = True
        except FetchError as exc:
            parser.disallow_all = True
            info["error"] = str(exc)
        self.robots[base] = (parser, info)
        return parser, info

    def fetch(self, url: str, allowed_origin: str | None = None) -> Response:
        return self._fetch(url, True, allowed_origin=allowed_origin)
