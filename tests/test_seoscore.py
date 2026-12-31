import asyncio
import json
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from seoscore_mcp import audits, gsc
from seoscore_mcp.cli import main
from seoscore_mcp.html import extract, findings
from seoscore_mcp.net import FetchError, Fetcher, Response, RobotsPolicy, normalize_url, public_addresses, request_once

BASE = "https://example.com"

HOME = """<!doctype html><html lang="en"><head><title>Minneapolis gutter service</title>
<meta name="description" content="Find gutter service."><meta name="viewport" content="width=device-width">
<link rel="canonical" href="/"><script type="application/ld+json">{"@type":"LocalBusiness","address":{"@type":"PostalAddress"},"telephone":"612-555-0100"}</script>
</head><body><h1>Gutter service</h1>Minneapolis gutter service. Updated sources and author.
<img src="/x.jpg"><img src="/decor.png" alt=""><a href="/service">Gutter service</a>
<a href="/broken">Missing</a><a href="https://other.example/test">Outside</a></body></html>"""
SERVICE = """<html><head><title>Minneapolis gutter service</title><meta name="description" content="Find gutter service.">
<meta name="robots" content="noindex"><script type="application/ld+json">{bad}</script></head>
<body><h1>Gutter service</h1><h3>Options</h3>Gutter service Minneapolis.<a href="/">Home</a></body></html>"""
MAP = """<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.com/</loc></url><url><loc>https://example.com/</loc></url><url><loc>bad</loc></url></urlset>"""


def res(url, body="", status=200, content_type="text/html", **headers):
    return Response(url, status, {"content-type": content_type, **headers}, body.encode())


def fixture(overrides=None):
    table = {
        BASE + "/robots.txt": res(BASE+"/robots.txt", "User-agent: *\nDisallow: /private\nSitemap: "+BASE+"/sitemap.xml", content_type="text/plain"),
        BASE + "/": res(BASE+"/", HOME),
        BASE + "/service": res(BASE+"/service", SERVICE),
        BASE + "/broken": res(BASE+"/broken", "gone", 404, "text/plain"),
        BASE + "/sitemap.xml": res(BASE+"/sitemap.xml", MAP, content_type="application/xml"),
    }
    table.update(overrides or {})
    calls = []
    def transport(url):
        calls.append(url)
        if url not in table:
            raise FetchError("Unknown fixture URL.")
        return table[url]
    return Fetcher(delay=0, transport=transport), calls


class NetworkTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_url("https://EXAMPLE.COM:443/a#z"), BASE+"/a")
    def test_invalid(self):
        for value in ("file:///etc/passwd", "http://u:p@example.com", "https://example.com:444", "https://a/\nhi", "http://a\\b"):
            with self.subTest(value=value), self.assertRaises(FetchError):
                normalize_url(value)
    def test_dns_nonpublic(self):
        for addr in ("127.0.0.1","10.0.0.1","169.254.169.254","::1","::ffff:192.168.0.1","224.0.0.1"):
            with self.subTest(addr=addr), patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addr,80))]):
                with self.assertRaises(FetchError):
                    public_addresses("example.com", 80)
    def test_mixed_dns_blocked(self):
        with patch("socket.getaddrinfo", return_value=[(0,0,0,"",("8.8.8.8",80)),(0,0,0,"",("10.0.0.1",80))]):
            with self.assertRaises(FetchError):
                public_addresses("example.com", 80)
    def test_public_dns(self):
        with patch("socket.getaddrinfo", return_value=[(0,0,0,"",("8.8.8.8",80))]):
            self.assertEqual(public_addresses("example.com",80),["8.8.8.8"])
    def test_pinned_connection(self):
        from seoscore_mcp.net import PinnedHTTP
        with patch("socket.create_connection") as conn:
            h=PinnedHTTP("example.com","8.8.8.8",80,5)
            h.connect()
            conn.assert_called_once_with(("8.8.8.8",80),5)
    def test_robots_blocks(self):
        f, calls = fixture()
        with self.assertRaises(FetchError): f.fetch(BASE+"/private")
        self.assertEqual(calls,[BASE+"/robots.txt"])
    def test_robots_longest_match_and_wildcard(self):
        p=RobotsPolicy()
        p.parse(["User-agent: *","Allow: /","Disallow: /private","Allow: /private/public","Disallow: /*?secret=$"])
        self.assertFalse(p.can_fetch("SEOScoreAudit",BASE+"/private"))
        self.assertTrue(p.can_fetch("SEOScoreAudit",BASE+"/private/public"))
        self.assertFalse(p.can_fetch("SEOScoreAudit",BASE+"/a?secret="))
        self.assertTrue(p.can_fetch("SEOScoreAudit",BASE+"/a?secret=ok"))
    def test_robots_specific_group(self):
        p=RobotsPolicy()
        p.parse(["User-agent: *","Disallow: /","User-agent: SEOScoreAudit","Disallow: /secret"])
        self.assertTrue(p.can_fetch("SEOScoreAudit",BASE+"/"))
        self.assertFalse(p.can_fetch("SEOScoreAudit",BASE+"/secret"))
    def test_redirect_banned_path(self):
        f,calls=fixture({BASE+"/r":res(BASE+"/r",status=302,location="/private")})
        with self.assertRaises(FetchError): f.fetch(BASE+"/r")
        self.assertNotIn(BASE+"/private",calls)
    def test_redirect_outside_scope(self):
        f,calls=fixture({BASE+"/r":res(BASE+"/r",status=302,location="https://outside.example/")})
        with self.assertRaises(FetchError): f.fetch(BASE+"/r",BASE)
        self.assertNotIn("https://outside.example/robots.txt",calls)
    def test_robots_unavailable_fails_closed(self):
        f,calls=fixture({BASE+"/robots.txt":res(BASE+"/robots.txt","busy",503)})
        with self.assertRaises(FetchError): f.fetch(BASE+"/")
        self.assertEqual(calls,[BASE+"/robots.txt"])
    def test_robots_missing_allows(self):
        f,_=fixture({BASE+"/robots.txt":res(BASE+"/robots.txt","missing",404)})
        self.assertEqual(f.fetch(BASE+"/").status,200)
    def test_request_budget(self):
        f,_=fixture()
        f.max_requests=1
        with self.assertRaises(FetchError): f.fetch(BASE+"/")
    def test_redirect_loop(self):
        f,_=fixture({BASE+"/r":res(BASE+"/r",status=302,location="/r")})
        with self.assertRaises(FetchError): f.fetch(BASE+"/r")


class AuditTests(unittest.TestCase):
    def test_extraction(self):
        p=extract(res(BASE+"/",HOME))
        self.assertEqual(p["canonical"],[BASE+"/"])
        self.assertEqual(p["missing_alt"],1)
        self.assertEqual(p["empty_alt"],1)
        self.assertIn("LocalBusiness",p["schema"]["types"])
        self.assertEqual(p["internal_link_count"],2)
        self.assertNotIn("LocalBusiness",p["text"])
    def test_findings(self):
        p=extract(res(BASE+"/service",SERVICE))
        codes={i["code"] for i in findings(p)}
        self.assertTrue({"noindex_review","invalid_jsonld","heading_hierarchy","viewport_absent"} <= codes)
    def test_page(self):
        f,_=fixture()
        result=audits.audit_page(BASE,f)
        self.assertEqual(result["audit"]["title"],"Minneapolis gutter service")
        self.assertNotIn("text",result["audit"])
    def test_nonhtml(self):
        f,_=fixture()
        self.assertIn("error",audits.audit_page(BASE+"/broken",f))
    def test_robots_audit(self):
        f,_=fixture()
        self.assertFalse(audits.robots_audit(BASE+"/private",f)["allowed_for_seoscore"])
    def test_sitemap(self):
        f,_=fixture()
        result=audits.sitemap_audit(BASE+"/sitemap.xml",f)
        self.assertFalse(result["valid"])
        self.assertEqual(result["duplicates"],1)
        self.assertEqual(result["invalid_locations"],1)
    def test_sitemap_entities_blocked(self):
        f,_=fixture({BASE+"/sitemap.xml":res(BASE+"/sitemap.xml",'<!DOCTYPE x [<!ENTITY g "hi">]><urlset/>')})
        self.assertIn("DTD",audits.sitemap_audit(BASE+"/sitemap.xml",f)["reason"])
    def test_crawl_dedup(self):
        f,calls=fixture()
        result=audits.site_audit(BASE,3,f)
        self.assertEqual(result["pages_analyzed"],2)
        self.assertEqual(len(result["duplicate_titles"]),1)
        self.assertNotIn("https://other.example/test",calls)
    def test_links(self):
        f,_=fixture()
        result=audits.check_links(BASE,5,False,f)
        self.assertEqual([x["verdict"] for x in result["results"]],["ok","broken"])
    def test_local(self):
        f,_=fixture()
        result=audits.local_audit(BASE,"Minneapolis",f)
        self.assertTrue(result["address_fields_present"])
        self.assertTrue(result["city_in_title"])
    def test_geo(self):
        f,_=fixture()
        result=audits.geo_audit(BASE,f)
        self.assertTrue(result["source_mentions"]["author"])
    def test_compare(self):
        f,_=fixture()
        self.assertEqual(len(audits.compare_pages([BASE,BASE+"/service"],f)["results"]),2)
    def test_overlap(self):
        f,_=fixture()
        self.assertTrue(audits.content_overlap(BASE,"gutter service",3,f)["multiple_title_or_h1_targets"])
    def test_internal(self):
        f,_=fixture()
        self.assertEqual(audits.internal_links(BASE,3,f)["pages_analyzed"],2)
    def test_report(self):
        f,_=fixture()
        self.assertIn("Findings by page",audits.markdown_report(audits.site_audit(BASE,2,f)))


class GSCTests(unittest.TestCase):
    rows=[{"query":"gutter","page":BASE+"/","clicks":5,"impressions":100,"position":6},
          {"query":"gutter","page":BASE+"/service","clicks":2,"impressions":80,"position":9}]
    def test_analysis(self):
        result=gsc.analyze_rows(self.rows)
        self.assertEqual(len(result["multi_page_queries"]),1)
        self.assertEqual(len(result["opportunities"]),2)
    def test_bad_numbers(self):
        result=gsc.analyze_rows([{"query":"a","page":"b","clicks":"nan","impressions":10,"position":5}])
        self.assertEqual(result["rejected_rows"],1)
    def test_credentials_required(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertIn("error",gsc.query_gsc(BASE,"2026-01-01","2026-01-31"))
    def test_allowlist(self):
        with patch.dict(os.environ,{"SEOSCORE_GSC_ACCESS_TOKEN":"fake","SEOSCORE_GSC_PROPERTIES":"sc-domain:example.com"},clear=True):
            self.assertIn("allowlist",gsc.query_gsc("sc-domain:other.example","2026-01-01","2026-01-31")["error"])
    def test_api_mocked(self):
        def handler(request):
            self.assertEqual(request.url.host,"www.googleapis.com")
            self.assertEqual(request.headers["authorization"],"Bearer fake")
            self.assertEqual(json.loads(request.content)["dimensions"],["query","page"])
            return httpx.Response(200,json={"rows":[{"keys":["gutter",BASE+"/"],"clicks":2,"impressions":100,"position":8}]})
        with patch.dict(os.environ,{"SEOSCORE_GSC_ACCESS_TOKEN":"fake","SEOSCORE_GSC_PROPERTIES":"sc-domain:example.com"},clear=True):
            result=gsc.query_gsc("sc-domain:example.com","2026-01-01","2026-01-31",transport=httpx.MockTransport(handler))
        self.assertEqual(len(result["rows"]),1)
    def test_cli_csv(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"rows.csv"
            path.write_text("query,page,clicks,impressions,position\ngutter,https://example.com/,2,100,8\n")
            out=Path(d)/"report.json"
            self.assertEqual(main(["gsc-csv",str(path),"--output",str(out)]),0)
            self.assertEqual(json.loads(out.read_text())["unique_query_page_pairs"],1)


class MCPTests(unittest.TestCase):
    def test_stdio_protocol(self):
        async def roundtrip():
            params=StdioServerParameters(command=sys.executable,args=["-m","seoscore_mcp.server"], env={"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")})
            async with stdio_client(params) as (read,write):
                async with ClientSession(read,write) as session:
                    await session.initialize()
                    tools=await session.list_tools()
                    self.assertEqual(len(tools.tools),13)
                    result=await session.call_tool("analyze_gsc_rows",{"rows":GSCTests.rows})
                    self.assertFalse(result.isError)
                    self.assertIn("multi_page_queries",str(result))
        asyncio.run(roundtrip())


if __name__ == "__main__":
    unittest.main()
