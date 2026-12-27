#!/usr/bin/env python3
"""Synthetic tests for sync_daily diff logic + 50k-row load test.

No network.  Run: python3 test_sync_daily.py
Exit 0 = all pass.  Prints timings for the load test.
"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_daily as sd

FAILURES = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}  {detail}")
    if not cond:
        FAILURES.append(name)


LM_OLD = "Mon, 01 Dec 2026 00:00:00 GMT"
LM_NEW = "Fri, 25 Dec 2026 00:00:00 GMT"


def link(url, title="t", ref="https://www.mof.go.jp/policy/budget/index.html"):
    return {"url": url, "title": title, "referrer": ref, "kind": sd.link_kind(url)}


def test_classify():
    catalog = {
        "https://www.mof.go.jp/a/unchanged.pdf": {"last_modified": LM_OLD, "title": "", "referrer": ""},
        "https://www.mof.go.jp/a/changed_lm.pdf": {"last_modified": LM_OLD, "title": "", "referrer": ""},
        "https://www.mof.go.jp/a/changed_size.xlsx": {"last_modified": LM_OLD, "title": "", "referrer": ""},
        "https://www.mof.go.jp/a/dead_known.pdf": {"last_modified": LM_OLD, "title": "", "referrer": ""},
    }
    candidates = [
        link("https://www.mof.go.jp/a/new.pdf"),
        link("https://www.mof.go.jp/a/new_sheet.xlsx"),
        link("https://www.mof.go.jp/a/unchanged.pdf"),
        link("https://www.mof.go.jp/a/changed_lm.pdf"),
        link("https://www.mof.go.jp/a/changed_size.xlsx"),
        link("https://www.mof.go.jp/a/dead_known.pdf"),
        link("https://www.mof.go.jp/a/dead_new.pdf"),
        link("https://www.mof.go.jp/a/no_head.pdf"),          # unverified
        link("https://www.mof.go.jp/a/net_error.pdf"),        # unverified
        link("http://www.mof.go.jp/a/unchanged.pdf#frag"),    # dup after normalize
    ]
    heads = {
        "https://www.mof.go.jp/a/new.pdf": {"status": 200, "last_modified": LM_NEW, "size": 111},
        "https://www.mof.go.jp/a/new_sheet.xlsx": {"status": 200, "last_modified": LM_NEW, "size": 222},
        "https://www.mof.go.jp/a/unchanged.pdf": {"status": 200, "last_modified": LM_OLD, "size": 333},
        "https://www.mof.go.jp/a/changed_lm.pdf": {"status": 200, "last_modified": LM_NEW, "size": 444},
        "https://www.mof.go.jp/a/changed_size.xlsx": {"status": 200, "last_modified": LM_OLD, "size": 999},
        "https://www.mof.go.jp/a/dead_known.pdf": {"status": 404, "last_modified": "", "size": None},
        "https://www.mof.go.jp/a/dead_new.pdf": {"status": 410, "last_modified": "", "size": None},
        "https://www.mof.go.jp/a/net_error.pdf": {"status": None, "last_modified": "", "size": None},
    }
    sizes = {"https://www.mof.go.jp/a/changed_size.xlsx": 555,
             "https://www.mof.go.jp/a/unchanged.pdf": 333}
    d = sd.classify(candidates, catalog, heads, sizes)
    check("new = 2 (pdf+sheet)", len(d["new"]) == 2, str([x["url"] for x in d["new"]]))
    check("changed = 2 (lm + size)", len(d["changed"]) == 2,
          str([(x["url"], x["reason"]) for x in d["changed"]]))
    check("dead = 2 (known 404 + new 410)", len(d["dead"]) == 2)
    check("dead known flagged in_catalog",
          any(x["in_catalog"] for x in d["dead"]) and
          any(not x["in_catalog"] for x in d["dead"]))
    check("unchanged = 1 (http/#frag dup collapsed)", len(d["unchanged"]) == 1)
    check("unverified = 2 (no HEAD + network error)", len(d["unverified"]) == 2)


def test_parse():
    rss = ('<?xml version="1.0"?><rss version="2.0"><channel>'
           '<item><title>A</title><link>https://www.mof.go.jp/x.html</link>'
           '<pubDate>Fri, 25 Dec 2026 10:00:00 +0900</pubDate></item>'
           '<item><title>B</title><link>https://www.mof.go.jp/y.pdf</link></item>'
           '<item><title>truncated tail, no close')
    items = sd.parse_rss(rss)
    check("truncated RSS recovers complete items", len(items) == 2, str(items))

    html = ('<a href="/policy/budget/a.pdf">予算資料（PDF）</a>'
            '<a href="b.xlsx">表</a><a href="/policy/budget/c.html">html</a>'
            '<a href="https://example.com/d.pdf">external</a>'
            '<a href="/policy/budget/a.pdf">dup</a>')
    links = sd.extract_doc_links(html, "https://www.mof.go.jp/policy/budget/index.html")
    check("link extraction: pdf+sheet, no html/external/dup",
          [l["url"] for l in links] == ["https://www.mof.go.jp/policy/budget/a.pdf",
                                         "https://www.mof.go.jp/policy/budget/b.xlsx"],
          str(links))
    check("anchor text kept as title", links[0]["title"] == "予算資料（PDF）")


def test_catalog_roundtrip():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        pdf, sheet = td / "mof_pdf_metadata.tsv", td / "mof_sheet_metadata.tsv"
        pdf.write_text("https://www.mof.go.jp/a/old.pdf\twww.mof.go.jp\ta\told\t"
                       f"https://www.mof.go.jp/index.html\t{LM_OLD}\n", encoding="utf-8")
        sheet.write_text("", encoding="utf-8")
        diff = {"new": [{**link("https://www.mof.go.jp/policy/budget/n.pdf", "新規"),
                         "last_modified": LM_NEW},
                        {**link("https://www.mof.go.jp/policy/budget/n.xlsx", "新規表"),
                         "last_modified": LM_NEW}],
                "changed": [{"url": "https://www.mof.go.jp/a/old.pdf",
                             "new_last_modified": LM_NEW}],
                "dead": [], "unchanged": [], "unverified": []}
        w = sd.apply_changes(None, diff, pdf, sheet)
        pdf_lines = pdf.read_text(encoding="utf-8").splitlines()
        sheet_lines = sheet.read_text(encoding="utf-8").splitlines()
        check("append pdf row, 6 cols", len(pdf_lines) == 2 and
              len(pdf_lines[1].split("\t")) == 6, str(pdf_lines))
        check("append sheet row, 7 cols + relpath", len(sheet_lines) == 1 and
              len(sheet_lines[0].split("\t")) == 7 and
              sheet_lines[0].split("\t")[6] == r"www.mof.go.jp\policy\budget\n.xlsx",
              str(sheet_lines))
        check("changed LM updated in place",
              pdf_lines[0].split("\t")[5] == LM_NEW and w["lm_updated"] == 1)
        cat = sd.load_catalog(pdf)
        check("catalog reloads", len(cat) == 2)


def test_load_50k():
    n = 50_000
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "big.tsv"
        with open(p, "w", encoding="utf-8") as f:
            for i in range(n):
                f.write(f"https://www.mof.go.jp/policy/budget/f{i}.pdf\twww.mof.go.jp\t"
                        f"policy/budget\ttitle {i}\thttps://www.mof.go.jp/index.html\t{LM_OLD}\n")
        t0 = time.perf_counter()
        catalog = sd.load_catalog(p)
        t_load = time.perf_counter() - t0
        # candidates: 25k known (half changed) + 5k new; HEADs precomputed
        candidates, heads = [], {}
        for i in range(25_000):
            u = f"https://www.mof.go.jp/policy/budget/f{i}.pdf"
            candidates.append(link(u))
            heads[u] = {"status": 200, "size": 100,
                        "last_modified": LM_NEW if i % 2 else LM_OLD}
        for i in range(5_000):
            u = f"https://www.mof.go.jp/policy/budget/new{i}.pdf"
            candidates.append(link(u))
            heads[u] = {"status": 200, "size": 100, "last_modified": LM_NEW}
        t0 = time.perf_counter()
        d = sd.classify(candidates, catalog, heads, {})
        t_diff = time.perf_counter() - t0
        check("50k catalog load", len(catalog) == n, f"{t_load:.2f}s")
        check("50k diff counts", len(d["new"]) == 5_000 and
              len(d["changed"]) == 12_500 and len(d["unchanged"]) == 12_500,
              f"diff {t_diff:.2f}s")
        print(f"      load={t_load:.2f}s diff(30k candidates vs 50k catalog)={t_diff:.2f}s")


if __name__ == "__main__":
    test_classify()
    test_parse()
    test_catalog_roundtrip()
    test_load_50k()
    print("FAILURES:", FAILURES or "none")
    sys.exit(1 if FAILURES else 0)
