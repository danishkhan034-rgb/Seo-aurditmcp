"""Read-only Search Console API and offline row analysis."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
import math
import os
from urllib.parse import quote

import httpx

LIMITATIONS = "Observed rows only; Search Console omits some data. Average position is not a live rank."


def query_gsc(property_url: str, start_date: str, end_date: str, row_limit: int = 100, *, transport=None) -> dict:
    token = os.environ.get("SEOSCORE_GSC_ACCESS_TOKEN", "").strip()
    if not token:
        return {"error": "Set SEOSCORE_GSC_ACCESS_TOKEN locally using an authorized read-only OAuth access token."}
    allow = {p.strip() for p in os.environ.get("SEOSCORE_GSC_PROPERTIES", "").split(",") if p.strip()}
    if property_url not in allow:
        return {"error": "The property is not in the local SEOSCORE_GSC_PROPERTIES allowlist."}
    try:
        start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
        if start > end or (end - start).days > 365:
            raise ValueError
    except ValueError:
        return {"error": "Use ISO YYYY-MM-DD dates in ascending order; maximum 366-day range."}
    endpoint = "https://www.googleapis.com/webmasters/v3/sites/" + quote(property_url, safe="") + "/searchAnalytics/query"
    limit = min(1000, max(1, row_limit))
    try:
        with httpx.Client(timeout=20, trust_env=False, follow_redirects=False, transport=transport) as client:
            with client.stream("POST", endpoint, headers={"Authorization": "Bearer " + token}, json={
                "startDate": start_date, "endDate": end_date, "dimensions": ["query", "page"],
                "type": "web", "rowLimit": limit, "dataState": "final"
            }) as response:
                if response.status_code != 200:
                    return {"error": "Search Console API returned HTTP " + str(response.status_code) + ". Check token, scope, property and quota."}
                data = bytearray()
                for part in response.iter_bytes():
                    data.extend(part)
                    if len(data) > 2_000_000:
                        return {"error": "Search Console response exceeds 2 MB."}
        import json
        raw = json.loads(data)
        rows = []
        for row in raw.get("rows", [])[:limit]:
            keys = row.get("keys", [])
            if len(keys) == 2:
                rows.append({"query": keys[0], "page": keys[1], "clicks": row.get("clicks", 0),
                             "impressions": row.get("impressions", 0), "position": row.get("position", 0)})
        return {"property": property_url, "start_date": start_date, "end_date": end_date,
                "rows": rows, "analysis": analyze_rows(rows), "limitations": LIMITATIONS}
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return {"error": "Search Console request failed or returned invalid data. No credentials are included in this error."}


def analyze_rows(rows: list[dict]) -> dict:
    """Aggregate provided query/page rows; combine same query/page before comparisons."""
    grouped = defaultdict(lambda: {"clicks": 0.0, "impressions": 0.0, "weighted_position": 0.0})
    rejected = 0
    for row in rows[:2000]:
        try:
            q, p = str(row["query"]).strip(), str(row["page"]).strip()
            clicks, impressions, pos = (float(row[k]) for k in ("clicks", "impressions", "position"))
            if not q or not p or not all(math.isfinite(n) and n >= 0 for n in (clicks, impressions, pos)) or clicks > impressions:
                raise ValueError
        except (KeyError, ValueError, TypeError, OverflowError):
            rejected += 1
            continue
        bucket = grouped[(q, p)]
        bucket["clicks"] += clicks
        bucket["impressions"] += impressions
        bucket["weighted_position"] += pos * impressions
    queries = defaultdict(list)
    opportunities = []
    for (q, p), r in grouped.items():
        imp = r["impressions"]
        result = {"query": q, "page": p, "clicks": r["clicks"], "impressions": imp,
                  "ctr_percent": round(r["clicks"] / imp * 100, 2) if imp else None,
                  "average_position": round(r["weighted_position"] / imp, 2) if imp else None}
        queries[q].append(result)
        if imp >= 50 and result["average_position"] is not None and 4 <= result["average_position"] <= 20:
            opportunities.append(result)
    overlap = []
    for q, values in queries.items():
        observed = [v for v in values if v["impressions"] > 0]
        if len(observed) > 1:
            overlap.append({"query": q, "pages": sorted(observed, key=lambda r: r["impressions"], reverse=True)[:8]})
    opportunities.sort(key=lambda r: r["impressions"], reverse=True)
    overlap.sort(key=lambda r: sum(x["impressions"] for x in r["pages"]), reverse=True)
    return {"unique_query_page_pairs": len(grouped), "rejected_rows": rejected, "truncated_input": len(rows) > 2000,
            "opportunities": opportunities[:30], "multi_page_queries": overlap[:30],
            "limitations": LIMITATIONS + " Opportunity threshold is a configurable-in-code heuristic; multi-page queries do not prove cannibalization."}
