"""Public, evidence-first auditor. All network actions use a shared session."""
from __future__ import annotations

from collections import defaultdict, deque
import json
import re
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

from .html import clean, extract, findings, words
from .net import FetchError, Fetcher, normalize_url, origin

MAX_PAGES = 10
MAX_LINKS = 15
DISCLAIMER = "Source HTML evidence only; no ranking, indexation, rendered DOM, or Core Web Vitals verification."


def bound(value: int, maximum: int) -> int:
    return max(1, min(int(value), maximum))


def get_page(fetcher: Fetcher, url: str, allowed_origin: str | None = None) -> dict:
    response = fetcher.fetch(url, allowed_origin)
    return extract(response)


def public_page(page: dict, full_links: bool = False) -> dict:
    excluded = {"text", "internal_links", "external_links"}
    data = {k: v for k, v in page.items() if k not in excluded}
    if full_links:
        data["internal_link_sample"] = page["internal_links"][:25]
        data["external_link_sample"] = page["external_links"][:15]
    data["findings"] = findings(page)
    return data


def failure(url: str, exc: Exception) -> dict:
    return {"url": url[:2048], "error": str(exc), "observed": False}


def audit_page(url: str, fetcher: Fetcher | None = None) -> dict:
    f = fetcher or Fetcher()
    try:
        return {"audit": public_page(get_page(f, url), True), "limitations": DISCLAIMER, "requests": f.requests}
    except FetchError as exc:
        return failure(url, exc)


def robots_audit(url: str, fetcher: Fetcher | None = None) -> dict:
    f = fetcher or Fetcher()
    try:
        u = normalize_url(url)
        parser, info = f.robot_policy(u)
        return {**info, "tested_url": u, "allowed_for_seoscore": parser.can_fetch("SEOScoreAudit", u),
                "limitations": "Conservative crawler policy; not a complete Googlebot robots.txt validator."}
    except FetchError as exc:
        return failure(url, exc)


def sitemap_audit(url: str, fetcher: Fetcher | None = None) -> dict:
    f = fetcher or Fetcher()
    try:
        url = normalize_url(url)
        response = f.fetch(url)
        if response.status != 200:
            return {"url": response.url, "status": response.status, "valid": False, "reason": "Non-200 response."}
        try:
            raw = response.body.decode("utf-8-sig")
        except UnicodeError:
            return {"url": response.url, "valid": False, "reason": "Only UTF-8 XML is supported."}
        if "\x00" in raw or re.search(r"<!\s*(DOCTYPE|ENTITY)\b", raw, re.I):
            return {"url": response.url, "valid": False, "reason": "XML DTD/entity declarations are not allowed."}
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            return {"url": response.url, "valid": False, "reason": "Malformed XML."}
        def tag(element):
            return element.tag.rsplit("}", 1)[-1]
        kind = tag(root)
        expected = {"urlset": "url", "sitemapindex": "sitemap"}.get(kind)
        if not expected:
            return {"url": response.url, "valid": False, "reason": "Expected sitemap urlset or sitemapindex."}
        entries = [e for e in root if tag(e) == expected]
        seen, invalid, dupes, cross, samples = set(), 0, 0, 0, []
        for entry in entries:
            loc = next(((e.text or "").strip() for e in entry if tag(e) == "loc"), "")
            try:
                loc = normalize_url(loc)
            except FetchError:
                invalid += 1
                continue
            if loc in seen:
                dupes += 1
            seen.add(loc)
            if origin(loc) != origin(response.url):
                cross += 1
            if len(samples) < 25:
                samples.append(loc)
        return {"url": response.url, "status": response.status, "kind": kind, "valid": bool(entries) and invalid == 0,
                "entries": len(entries), "invalid_locations": invalid, "duplicates": dupes,
                "cross_origin_locations": cross, "sample": samples,
                "limitations": "Single UTF-8 XML document; no recursive fetch, URL indexation or XSD validation."}
    except FetchError as exc:
        return failure(url, exc)


def crawl_pages(url: str, max_pages: int, f: Fetcher) -> tuple[list[dict], list[dict], str]:
    queue = deque([normalize_url(url)])
    visited, final_seen = set(), set()
    pages, errors = [], []
    base = None
    cap = bound(max_pages, MAX_PAGES)
    while queue and len(visited) < cap:
        target = queue.popleft()
        if target in visited:
            continue
        if base and origin(target) != base:
            continue
        visited.add(target)
        try:
            page = get_page(f, target, base)
        except FetchError as exc:
            errors.append(failure(target, exc))
            continue
        if base is None:
            base = origin(page["url"])
        if origin(page["url"]) != base:
            errors.append({"url": target, "error": "Redirected outside crawl origin; page excluded."})
            continue
        if page["url"] in final_seen:
            continue
        final_seen.add(page["url"])
        pages.append(page)
        if not 200 <= page["status"] < 300:
            continue
        for link in page["internal_links"]:
            dest = link["url"]
            if origin(dest) == base and not urlsplit(dest).query and dest not in visited and dest not in queue:
                queue.append(dest)
                if len(queue) >= cap * 5:
                    break
    return pages, errors, base or origin(normalize_url(url))


def duplicate_groups(pages: list[dict], key: str) -> list[dict]:
    groups = defaultdict(list)
    for p in pages:
        val = clean(p[key]).casefold()
        if val:
            groups[val].append(p["url"])
    return [{"value": value, "urls": urls} for value, urls in groups.items() if len(urls) > 1]


def site_audit(url: str, max_pages: int = 5, fetcher: Fetcher | None = None) -> dict:
    f = fetcher or Fetcher()
    try:
        pages, errors, base = crawl_pages(url, max_pages, f)
    except FetchError as exc:
        return failure(url, exc)
    summaries = []
    counts = defaultdict(int)
    for p in pages:
        issues = findings(p)
        for issue in issues:
            counts[issue["severity"]] += 1
        summaries.append({"url": p["url"], "title": p["title"], "status": p["status"], "description": p["description"],
                          "word_count": p["word_count"], "findings": issues})
    return {"origin": base, "pages_analyzed": len(pages), "pages": summaries, "errors": errors,
            "duplicate_titles": duplicate_groups(pages, "title"), "duplicate_descriptions": duplicate_groups(pages, "description"),
            "findings_by_severity": dict(counts), "requests": f.requests,
            "limitations": DISCLAIMER + " Bounded same-origin sample; query URLs are not enqueued."}


def check_links(url: str, max_links: int = 10, include_external: bool = False, fetcher: Fetcher | None = None) -> dict:
    f = fetcher or Fetcher()
    try:
        page = get_page(f, url)
    except FetchError as exc:
        return failure(url, exc)
    links = page["internal_links"] + (page["external_links"] if include_external else [])
    targets = list(dict.fromkeys(x["url"] for x in links if x["url"] != page["url"]))[:bound(max_links, MAX_LINKS)]
    results = []
    for target in targets:
        try:
            response = f.fetch(target, origin(page["url"]) if not include_external else None)
            status = response.status
            verdict = "broken" if status in (404, 410) else "access_denied" if status in (401, 403) else "server_error" if status >= 500 else "ok" if 200 <= status < 300 else "review"
            results.append({"url": target, "final_url": response.url, "status": status, "verdict": verdict, "redirect_hops": len(response.redirects)})
        except FetchError as exc:
            results.append({"url": target, "verdict": "unknown", "reason": str(exc)})
    return {"source": page["url"], "checked": len(results), "results": results, "requests": f.requests,
            "limitations": "GET sample only. Blocked, oversized, and network failures are unknown, not broken links."}


def local_audit(url: str, target_city: str = "", fetcher: Fetcher | None = None) -> dict:
    f = fetcher or Fetcher()
    try:
        page = get_page(f, url)
    except FetchError as exc:
        return failure(url, exc)
    types = page["schema"]["types"]
    phone_matches = re.findall(r"(?:\+?\d[\d(). -]{7,16}\d)", page["text"])
    phones = [clean(x, 50) for x in phone_matches if 10 <= len(re.sub(r"\D", "", x)) <= 15]
    city = clean(target_city, 100)
    return {"url": page["url"], "city": city, "city_in_title": city.casefold() in page["title"].casefold() if city else None,
            "city_in_source_text": city.casefold() in page["text"].casefold() if city else None,
            "schema_types": types, "address_fields_present": any("address" in x["fields"] for x in page["schema"]["entities"]),
            "telephone_field_present": any("telephone" in x["fields"] for x in page["schema"]["entities"]),
            "possible_phone_strings": list(dict.fromkeys(phones))[:10],
            "recommendations": ["Verify real business name, address or service-area details, and telephone consistency.",
                                "Use relevant business schema only when supported by visible facts.",
                                "Validate the actual business listing separately."],
            "limitations": "On-page signals only; no Google Business Profile, map pack or NAP consistency verification."}


def geo_audit(url: str, fetcher: Fetcher | None = None) -> dict:
    f = fetcher or Fetcher()
    try:
        page = get_page(f, url)
    except FetchError as exc:
        return failure(url, exc)
    return {"url": page["url"], "title": page["title"], "word_count": page["word_count"], "headings": page["headings"][:20],
            "declared_schema_types": page["schema"]["types"], "external_link_count": page["external_link_count"],
            "source_mentions": {x: bool(re.search(r"\b" + x + r"\b", page["text"], re.I)) for x in ("author", "sources", "references", "updated")},
            "recommendations": ["Offer clear factual answers, cite reliable sources where appropriate, and keep claims current.",
                               "Use descriptive headings, correct structured data and transparent authorship."],
            "limitations": "Content evidence indicators, not an AI citation, GEO ranking, trust or quality score."}


def compare_pages(urls: list[str], fetcher: Fetcher | None = None) -> dict:
    f = fetcher or Fetcher()
    rows = []
    for url in urls[:5]:
        try:
            p = get_page(f, url)
            rows.append({"url": p["url"], "status": p["status"], "title": p["title"], "description": p["description"],
                         "h1_count": p["h1_count"], "word_count": p["word_count"], "schema_types": p["schema"]["types"],
                         "internal_link_count": p["internal_link_count"], "missing_alt": p["missing_alt"],
                         "findings": findings(p)})
        except FetchError as exc:
            rows.append(failure(url, exc))
    return {"results": rows, "requests": f.requests, "limitations": DISCLAIMER + " Maximum five supplied pages; not a SERP comparison."}


def content_overlap(url: str, keyword: str, max_pages: int = 5, fetcher: Fetcher | None = None) -> dict:
    f = fetcher or Fetcher()
    if not keyword.strip():
        return {"error": "Provide a non-empty keyword."}
    try:
        pages, errors, _ = crawl_pages(url, max_pages, f)
    except FetchError as exc:
        return failure(url, exc)
    expression = re.compile(r"(?<!\w)" + re.escape(clean(keyword, 150)) + r"(?!\w)", re.I)
    candidates = []
    for page in pages:
        title = bool(expression.search(page["title"]))
        heading = any(expression.search(h["text"]) for h in page["headings"] if h["level"] == 1)
        occurrences = len(expression.findall(page["text"]))
        if title or heading or occurrences:
            candidates.append({"url": page["url"], "title": page["title"], "in_title": title, "in_h1": heading, "text_occurrences": occurrences})
    candidates.sort(key=lambda c: (c["in_title"], c["in_h1"], c["text_occurrences"]), reverse=True)
    return {"keyword": keyword, "candidates": candidates, "pages_analyzed": len(pages), "errors": errors,
            "multiple_title_or_h1_targets": sum(c["in_title"] or c["in_h1"] for c in candidates) > 1,
            "limitations": "Exact phrase overlap is a review signal, not proof of search ranking cannibalization."}


def internal_links(url: str, max_pages: int = 6, fetcher: Fetcher | None = None) -> dict:
    f = fetcher or Fetcher()
    try:
        pages, errors, _ = crawl_pages(url, max_pages, f)
    except FetchError as exc:
        return failure(url, exc)
    suggestions = []
    for source in pages:
        existing = {x["url"] for x in source["internal_links"]}
        source_terms = set(words(source["text"]))
        for target in pages:
            if source["url"] == target["url"] or target["url"] in existing or not target["title"]:
                continue
            target_terms = set(words(target["title"]))
            shared = source_terms & target_terms
            if len(shared) >= 2 and len(shared) / max(1, len(target_terms)) >= .6:
                suggestions.append({"from": source["url"], "to": target["url"], "target_title": target["title"],
                                    "shared_terms": sorted(shared), "review": "Confirm intent and a natural contextual placement."})
    return {"pages_analyzed": len(pages), "suggestions": suggestions[:30], "errors": errors,
            "limitations": "Suggestions use title vocabulary and observed links; editorial review is required."}


def markdown_report(data: dict) -> str:
    """Readable findings followed by full evidence, with untrusted text fenced by indentation."""
    def field(value):
        return str(value).replace("\r", " ").replace("\n", " ").replace("<", "&lt;").replace(">", "&gt;").replace("|", "&#124;").replace(chr(96), "&#96;")
    lines = ["# SEOScore MCP — evidence report", ""]
    if "pages_analyzed" in data:
        lines += [f"Pages analyzed: {data['pages_analyzed']}", "", "## Findings by page", ""]
        for page in data.get("pages", []):
            lines.append(f"### {field(page['url'])}")
            issues = page.get("findings", [])
            if not issues:
                lines.append("- No configured checks flagged issues in the observed HTML.")
            for issue in issues:
                lines.append(f"- **{field(issue['severity']).upper()} — {field(issue['code'])}:** {field(issue['recommendation'])}")
            lines.append("")
        lines += ["## Coverage limitations", "", field(data.get("limitations", "")), ""]
    if "error" in data:
        lines += ["Audit error: " + field(data["error"]), ""]
    lines += ["## Structured evidence", "", *("    " + line for line in json.dumps(data, ensure_ascii=False, indent=2).splitlines())]
    return "\n".join(lines) + "\n"
