"""Commands for SEO professionals who do not use an MCP client."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from . import __version__, audits, gsc


def main(argv=None):
    p = argparse.ArgumentParser(description="SEOScore MCP — evidence-first audits")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)
    def command(name, description):
        s = sub.add_parser(name, help=description)
        s.add_argument("--format", choices=["json", "markdown"], default="json")
        s.add_argument("--output", type=Path, help="Save to a local file (must not already exist).")
        return s
    for name in ("page", "robots", "sitemap", "local", "geo", "links", "crawl", "overlap", "internal", "report"):
        s = command(name, name + " audit")
        s.add_argument("url")
        if name in ("crawl", "overlap", "internal", "report"):
            s.add_argument("--max-pages", type=int, default=5)
        if name == "overlap":
            s.add_argument("keyword")
        if name == "local":
            s.add_argument("--city", default="")
        if name == "links":
            s.add_argument("--max-links", type=int, default=10)
            s.add_argument("--external", action="store_true")
        if name == "report":
            s.set_defaults(format="markdown")
    s = command("compare", "Compare publicly accessible pages")
    s.add_argument("urls", nargs="+")
    s = command("gsc-csv", "Analyze an explicitly supplied query/page CSV")
    s.add_argument("csv", type=Path)
    s = command("gsc", "Read-only Search Console query")
    s.add_argument("property")
    s.add_argument("start_date")
    s.add_argument("end_date")
    s.add_argument("--row-limit", type=int, default=100)
    args = p.parse_args(argv)
    c = args.command
    if c == "page": data = audits.audit_page(args.url)
    elif c == "robots": data = audits.robots_audit(args.url)
    elif c == "sitemap": data = audits.sitemap_audit(args.url)
    elif c == "crawl" or c == "report": data = audits.site_audit(args.url, args.max_pages)
    elif c == "links": data = audits.check_links(args.url, args.max_links, args.external)
    elif c == "local": data = audits.local_audit(args.url, args.city)
    elif c == "geo": data = audits.geo_audit(args.url)
    elif c == "overlap": data = audits.content_overlap(args.url, args.keyword, args.max_pages)
    elif c == "internal": data = audits.internal_links(args.url, args.max_pages)
    elif c == "compare": data = audits.compare_pages(args.urls)
    elif c == "gsc": data = gsc.query_gsc(args.property, args.start_date, args.end_date, args.row_limit)
    else:
        try:
            if args.csv.stat().st_size > 2_000_000:
                p.error("CSV exceeds 2 MB.")
            with args.csv.open(encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                from itertools import islice
                rows = list(islice(reader, 2001))
            data = gsc.analyze_rows(rows)
        except (OSError, UnicodeError, csv.Error):
            p.error("CSV could not be opened or parsed.")
    result = audits.markdown_report(data) if args.format == "markdown" else json.dumps(data, ensure_ascii=False, indent=2)
    if args.output:
        try:
            with args.output.open("x", encoding="utf-8") as f:
                f.write(result + "\n")
            print(f"Saved: {args.output}")
        except OSError:
            p.error("Unable to create the output file (existing files are not overwritten).")
    else:
        print(result)
    return 1 if "error" in data else 0

if __name__ == "__main__":
    raise SystemExit(main())
