"""Small, source-HTML-only parser and deterministic SEO checks."""
from __future__ import annotations

import json
import re
from collections import Counter
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from .net import FetchError, Response, normalize_url, origin

SPACE = re.compile(r"\s+")
WORDS = re.compile(r"[^\W_]+(?:['’-][^\W_]+)?", re.UNICODE)
STOP = set("a an and are as at be by for from in is it of on or that the this to with you your we our".split())


def clean(value: str, limit: int = 500) -> str:
    return SPACE.sub(" ", value).strip()[:limit]


def words(text: str) -> list[str]:
    return [w.casefold() for w in WORDS.findall(text) if len(w) > 2 and w.casefold() not in STOP]


def link_url(base: str, value: str) -> str | None:
    if not value or value.startswith("#"):
        return None
    try:
        return normalize_url(urljoin(base, value.strip()))
    except FetchError:
        return None


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, list[str]] = {}
        self.links: list[dict] = []
        self.images: list[dict] = []
        self.canonicals: list[str] = []
        self.hreflang: list[dict] = []
        self.headings: list[dict] = []
        self.titles: list[str] = []
        self.schema: list[str] = []
        self.body_text: list[str] = []
        self.lang = ""
        self.base_href = ""
        self.skip: list[str] = []
        self.capture: tuple[str, list[str]] | None = None
        self.anchor: tuple[dict, list[str]] | None = None
        self.in_body = False
        self.seen_body = False
        self.fallback_text: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "html":
            self.lang = a.get("lang", "")
        if tag == "body":
            self.in_body = self.seen_body = True
        if tag == "base" and not self.base_href:
            self.base_href = a.get("href", "")
        if tag == "meta":
            key = (a.get("name") or a.get("property") or a.get("http-equiv") or "").lower().strip()
            if key:
                self.meta.setdefault(key, []).append(clean(a.get("content", ""), 1000))
        if tag == "link":
            rel = a.get("rel", "").lower().split()
            if "canonical" in rel:
                self.canonicals.append(a.get("href", ""))
            if "alternate" in rel and a.get("hreflang"):
                self.hreflang.append({"lang": a["hreflang"], "href": a.get("href", "")})
        if tag == "img":
            self.images.append({"src": clean(a.get("src", ""), 500), "alt": clean(a["alt"]) if "alt" in a else None})
        if tag == "a" and "href" in a:
            if self.anchor:
                self._end_anchor()
            self.anchor = ({"href": a["href"], "rel": a.get("rel", "").lower().split()}, [])
        if tag in {"title", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self.capture = (tag, [])
        if tag in {"script", "style", "template", "noscript", "svg"}:
            self.skip.append(tag)
            if tag == "script" and a.get("type", "").lower().split(";", 1)[0].strip() == "application/ld+json":
                self.capture = ("jsonld", [])

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in {"img", "meta", "link", "base", "br", "hr", "input"}:
            self.handle_endtag(tag)

    def _end_anchor(self):
        if self.anchor:
            item, parts = self.anchor
            item["text"] = clean(" ".join(parts), 200)
            self.links.append(item)
            self.anchor = None

    def handle_endtag(self, tag):
        if tag == "a":
            self._end_anchor()
        if self.capture and (tag == self.capture[0] or (tag == "script" and self.capture[0] == "jsonld")):
            kind, parts = self.capture
            value = "".join(parts)
            if kind == "jsonld":
                self.schema.append(value)
            elif kind == "title":
                self.titles.append(clean(value))
            else:
                self.headings.append({"level": int(kind[1]), "text": clean(value)})
            self.capture = None
        if self.skip and self.skip[-1] == tag:
            self.skip.pop()
        if tag == "body":
            self.in_body = False

    def handle_data(self, data):
        if self.capture:
            self.capture[1].append(data)
        if not self.skip:
            if self.anchor:
                self.anchor[1].append(data)
            if self.in_body:
                self.body_text.append(data)
            elif not self.capture or self.capture[0] != "title":
                self.fallback_text.append(data)


def parse_page(response: Response) -> PageParser:
    ctype = response.headers.get("content-type", "").lower()
    if "html" not in ctype and not (not ctype and "<html" in response.text()[:1000].lower()):
        raise FetchError("Response is not HTML.")
    p = PageParser()
    try:
        p.feed(response.text())
        p.close()
    except (ValueError, RecursionError) as exc:
        raise FetchError("HTML parsing failed.") from exc
    p._end_anchor()
    return p


def schema_info(p: PageParser) -> dict:
    types: set[str] = set()
    errors = []
    entities: list[dict] = []
    for i, block in enumerate(p.schema[:100]):
        try:
            value = json.loads(block)
        except (ValueError, RecursionError):
            errors.append({"block": i + 1, "error": "Invalid JSON-LD syntax"})
            continue
        stack = [value]
        visited = 0
        while stack and visited < 5000:
            visited += 1
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                t = node.get("@type", [])
                t = [t] if isinstance(t, str) else t
                if isinstance(t, list):
                    valid = [x.rsplit("/", 1)[-1] for x in t if isinstance(x, str)]
                    types.update(valid)
                    if valid:
                        entities.append({"types": valid[:15], "fields": sorted(str(k) for k in node)[:40]})
                stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
    return {"blocks": len(p.schema), "types": sorted(types)[:100], "syntax_errors": errors, "entities": entities[:50],
            "scope": "JSON-LD syntax and declared types only; not rich-result eligibility."}


def extract(response: Response) -> dict:
    p = parse_page(response)
    base = link_url(response.url, p.base_href) or response.url
    # Base URL affects link resolution but not the site scope.
    internal, external = [], []
    for item in p.links:
        target = link_url(base, item["href"])
        if target:
            dest = internal if origin(target) == origin(response.url) else external
            dest.append({"url": target, "anchor": item["text"], "rel": item["rel"]})
    text = clean(" ".join(p.body_text if p.seen_body else p.fallback_text), 200_000)
    all_words = WORDS.findall(text)
    tokens = words(text)
    meta = p.meta
    return {
        "url": response.url, "status": response.status, "elapsed_ms": response.elapsed_ms,
        "redirects": list(response.redirects), "title": p.titles[0] if p.titles else "",
        "title_count": len(p.titles), "description": (meta.get("description") or [""])[0],
        "description_count": len(meta.get("description", [])),
        "headings": p.headings[:100], "h1_count": sum(h["level"] == 1 for h in p.headings),
        "heading_skips": sum(b["level"] > a["level"] + 1 for a, b in zip(p.headings, p.headings[1:])),
        "canonical": [link_url(base, x) or x for x in p.canonicals[:15]], "lang": p.lang,
        "robots": meta.get("robots", []) + meta.get("googlebot", []) + ([response.headers["x-robots-tag"]] if "x-robots-tag" in response.headers else []),
        "viewport": (meta.get("viewport") or [""])[0],
        "social": {k: v[0] for k, v in meta.items() if k.startswith(("og:", "twitter:"))},
        "hreflang": p.hreflang[:50], "schema": schema_info(p),
        "word_count": len(all_words), "top_terms": Counter(tokens).most_common(15),
        "text": text, "internal_links": internal[:500], "external_links": external[:500],
        "internal_link_count": len(internal), "external_link_count": len(external),
        "image_count": len(p.images), "missing_alt": sum(x["alt"] is None for x in p.images),
        "empty_alt": sum(x["alt"] == "" for x in p.images),
        "images_missing_alt": [x["src"] for x in p.images if x["alt"] is None][:30],
        "headers": {k: response.headers[k] for k in ("content-type", "x-robots-tag", "cache-control",
                     "strict-transport-security", "content-security-policy") if k in response.headers},
    }


def findings(page: dict) -> list[dict]:
    out = []
    def add(code, level, evidence, action):
        out.append({"code": code, "severity": level, "evidence": evidence, "recommendation": action})
    if not 200 <= page["status"] < 300:
        add("http_status", "high", page["status"], "Investigate the HTTP status for this page.")
    if not page["title"]:
        add("title_missing", "high", "No non-empty title.", "Add a specific, descriptive title.")
    elif len(page["title"]) > 65:
        add("title_length", "info", len(page["title"]), "Review readability; character lengths are approximate, not ranking rules.")
    if page["title_count"] > 1:
        add("title_multiple", "medium", page["title_count"], "Use one meaningful title element.")
    if not page["description"]:
        add("description_missing", "medium", "No non-empty meta description.", "Write a unique summary of the page.")
    elif len(page["description"]) > 170:
        add("description_length", "info", len(page["description"]), "Review snippet readability; there is no fixed search-engine character limit.")
    if page["description_count"] > 1:
        add("description_multiple", "medium", page["description_count"], "Use one meta description.")
    if page["h1_count"] != 1:
        add("h1_review", "info", page["h1_count"], "Review the primary heading and document hierarchy.")
    if page["heading_skips"]:
        add("heading_hierarchy", "info", page["heading_skips"], "Review skipped heading levels for accessibility.")
    if not page["canonical"]:
        add("canonical_absent", "info", "No canonical link found.", "Consider a canonical declaration if duplicate URLs are possible.")
    elif len(page["canonical"]) > 1:
        add("canonical_multiple", "medium", page["canonical"], "Check for conflicting canonical declarations.")
    elif page["canonical"][0] != page["url"]:
        add("canonical_other", "info", page["canonical"][0], "Confirm that the declared canonical matches the intended indexable URL.")
    if any(re.search(r"\b(?:noindex|none)\b", x, re.I) for x in page["robots"]):
        add("noindex_review", "high", page["robots"], "Confirm whether this page should intentionally be excluded from indexing.")
    if not page["viewport"]:
        add("viewport_absent", "medium", "No viewport meta tag.", "Review mobile viewport configuration.")
    if not page["lang"]:
        add("language_absent", "info", "No HTML lang attribute.", "Declare the primary language.")
    if page["missing_alt"]:
        add("alt_missing", "medium", page["missing_alt"], "Add descriptive alt text or empty alt for decorative images.")
    if page["schema"]["syntax_errors"]:
        add("invalid_jsonld", "medium", page["schema"]["syntax_errors"], "Correct JSON-LD syntax.")
    if urlsplit(page["url"]).scheme == "http":
        add("http_not_https", "medium", page["url"], "Consider serving the site over HTTPS.")
    return out
