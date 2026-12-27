#!/usr/bin/env python3
"""Daily sync for the MOF search platform catalogs.

Cadence: DAILY (user decision 2026-12-26, correcting an earlier 5-15 min
polling idea to 「1日ごと」).  Worst-case detection delay is ~1 day.
This script is one run of that daily job; scheduling lives in
.github/workflows/sync.yml (or cron / Task Scheduler locally).

What one run does
-----------------
1. Fetch the MOF 新着情報 RSS (https://www.mof.go.jp/news.rss, verified
   live 2026-12-27; the server truncates the transfer tail, so parsing
   tolerates a cut-off final <item>), follow each not-yet-seen item page,
   and extract PDF / spreadsheet links from it.
2. Fetch the key section index pages (予算・国債・税制・財政統計・
   理財局国有財産・対外資産関係） and extract PDF / spreadsheet links.
3. Diff the extracted links against mof_pdf_metadata.tsv /
   mof_sheet_metadata.tsv.
4. HEAD-verify new links and already-known links encountered again
   (changed detection: Last-Modified vs the catalog value, and
   Content-Length vs the size recorded in the state file when known --
   the catalog TSVs have no size column).  --weekly HEADs every catalog
   URL instead.
5. Append genuinely new, HEAD-verified (HTTP 200) rows to the catalog
   TSVs in the existing column format, update Last-Modified in place for
   changed rows, and print a JSON + text summary of new / changed /
   dead / unchanged.  Dead (404/410) rows are reported, never deleted:
   the catalog is also the history of what existed.

Politeness / safety
-------------------
- No body downloads except RSS and HTML index/item pages.  PDFs and
  spreadsheets are only HEADed; downloading them stays a PC job.
- Per-host rate limit, default 2 req/s, hard-capped at 10 req/s.
  HTTP 429 (or 403 with Retry-After) stops the run immediately and the
  partial report is still emitted; nothing is appended after a stop.
- Resumable: seen RSS item links and HEAD sizes persist in the state
  JSON; --weekly checkpoints each HEAD result to a JSONL file and
  --resume skips URLs already checkpointed.
- --dry-run writes nothing at all (no catalog, no state, no report
  file); the summary goes to stdout only.
- Standard library only, so it runs unchanged in GitHub Actions.

Catalog formats (no header row), preserved exactly:
  mof_pdf_metadata.tsv   : URL, host, section, title, referrer, Last-Modified
  mof_sheet_metadata.tsv : URL, host, section, title, referrer, Last-Modified, relpath
"""
import argparse
import http.client
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

RSS_URL = "https://www.mof.go.jp/news.rss"

# Key section index pages, two per section: the section top page (from
# the site's global navigation) plus a document-dense, year-stable
# index page chosen by catalog evidence (referrer counts in the
# existing TSVs, checked 2026-12-27).  Top pages alone carry almost no
# direct PDF/sheet links (measured: 0-3), so the second page is what
# actually catches quiet additions/replacements the RSS misses.
SECTION_INDEXES = [
    ("予算", "https://www.mof.go.jp/policy/budget/index.html"),
    ("予算・歳入歳出報告", "https://www.mof.go.jp/policy/budget/report/revenue_and_expenditure/"),
    ("国債", "https://www.mof.go.jp/jgbs/index.html"),
    ("国債・告示", "https://www.mof.go.jp/jgbs/reference/kokuji_jgbs/index.htm"),
    ("税制", "https://www.mof.go.jp/tax_policy/index.html"),
    ("税制・租税及印紙収入", "https://www.mof.go.jp/tax_policy/reference/taxes_and_stamp_revenues/data.htm"),
    ("財政統計", "https://www.mof.go.jp/policy/budget/reference/statistics/data.htm"),
    ("理財局国有財産", "https://www.mof.go.jp/policy/national_property/index.html"),
    ("国有財産・報告", "https://www.mof.go.jp/policy/national_property/publication/report/index.htm"),
    ("対外資産関係", "https://www.mof.go.jp/policy/international_policy/index.html"),
    ("対外・国際収支", "https://www.mof.go.jp/policy/international_policy/reference/balance_of_payments/notice/index.htm"),
    ("対外資産残高IIP", "https://www.mof.go.jp/english/policy/international_policy/reference/iip/index.htm"),
]

PDF_EXTS = {".pdf"}
SHEET_EXTS = {".xls", ".xlsx", ".xlsm", ".csv"}
USER_AGENT = "mof-search-sync/1.0 (daily catalog sync; stdlib urllib)"
MAX_RATE = 10.0  # req/s/host hard cap


class RateLimited(Exception):
    """Server asked us to stop (429 / 403+Retry-After).  Hard stop."""


class RateLimiter:
    """Thread-safe per-host minimum-interval limiter."""

    def __init__(self, rate_per_sec):
        self.interval = 1.0 / min(rate_per_sec, MAX_RATE)
        self._next = {}
        self._lock = threading.Lock()

    def wait(self, host):
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next.get(host, now))
            self._next[host] = start + self.interval
        delay = start - time.monotonic()
        if delay > 0:
            time.sleep(delay)


# ---------------------------------------------------------------- URLs
def normalize_url(url):
    """Canonical form for catalog comparison.

    Strips the fragment and upgrades http->https on mof.go.jp hosts
    (the catalog is all-https).  Query strings are kept: 365 catalog
    URLs carry one and it can identify the document.
    """
    url = url.strip()
    p = urllib.parse.urlsplit(url)
    scheme = p.scheme.lower()
    host = (p.hostname or "").lower()
    if scheme == "http" and host.endswith("mof.go.jp"):
        scheme = "https"
    return urllib.parse.urlunsplit((scheme, p.netloc.lower(), p.path, p.query, ""))


def link_kind(url):
    ext = Path(urllib.parse.urlsplit(url).path).suffix.lower()
    if ext in PDF_EXTS:
        return "pdf"
    if ext in SHEET_EXTS:
        return "sheet"
    return None


def section_of(url):
    """First two path segments, matching existing catalog values
    such as 'policy/budget' or 'kinki/content'."""
    parts = [s for s in urllib.parse.urlsplit(url).path.split("/") if s]
    return "/".join(parts[:2]) if len(parts) >= 2 else (parts[0] if parts else "")


def relpath_of(url):
    """Windows-style mirror relpath used by the sheet catalog,
    e.g. www.mof.go.jp\\policy\\budget\\...\\file.xlsx"""
    p = urllib.parse.urlsplit(url)
    return (p.hostname or "") + p.path.replace("/", "\\")


def clean_field(text):
    return re.sub(r"[\t\r\n]+", " ", text or "").strip()


# ------------------------------------------------------------- fetching
def _read_body(resp):
    """Read a response body, tolerating the MOF server's truncated
    transfers (observed 2026-12-27: connection closes ~5.9 KB before
    the declared Content-Length on news.rss; curl exits 18 likewise).
    The partial body is usable: complete RSS items / links survive."""
    try:
        return resp.read(), False
    except http.client.IncompleteRead as e:
        return e.partial, True


def fetch_text(url, limiter, timeout=30, retries=2):
    """GET an RSS/HTML page.  Returns (text, truncated_flag).

    The MOF server closes transfers early at a varying point (measured
    2026-12-27: news.rss yielded 70-81 complete items across fetches;
    one index page yielded 36 doc links once and 15 another time).
    On a truncated transfer we retry and keep the longest body, which
    recovers most of the tail; anything still missing is caught by the
    next daily run (RSS items stay 'unseen' only if never listed --
    see README limitations) or the weekly HEAD sweep."""
    best, best_truncated, ctype = b"", True, "utf-8"
    for _ in range(retries + 1):
        limiter.wait(urllib.parse.urlsplit(url).hostname or "")
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                    "Accept-Encoding": "identity"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body, truncated = _read_body(resp)
                ctype = resp.headers.get_content_charset() or "utf-8"
        except urllib.error.HTTPError as e:
            if e.code == 429 or (e.code == 403 and e.headers.get("Retry-After")):
                raise RateLimited(f"{e.code} on GET {url}")
            raise
        if len(body) > len(best):
            best, best_truncated = body, truncated
        if not truncated:
            break
    return best.decode(ctype, errors="replace"), best_truncated


def head(url, limiter, timeout=30):
    """HEAD one URL.  Returns dict(status, last_modified, size).
    Network errors give status=None.  429 raises RateLimited."""
    limiter.wait(urllib.parse.urlsplit(url).hostname or "")
    req = urllib.request.Request(url, method="HEAD",
                                 headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return {"status": resp.status,
                    "last_modified": resp.headers.get("Last-Modified", ""),
                    "size": _int_or_none(resp.headers.get("Content-Length"))}
    except urllib.error.HTTPError as e:
        if e.code == 429 or (e.code == 403 and e.headers.get("Retry-After")):
            raise RateLimited(f"{e.code} on HEAD {url}")
        return {"status": e.code,
                "last_modified": e.headers.get("Last-Modified", "") if e.headers else "",
                "size": _int_or_none(e.headers.get("Content-Length")) if e.headers else None}
    except Exception:
        return {"status": None, "last_modified": "", "size": None}


def _int_or_none(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# -------------------------------------------------------------- parsing
def parse_rss(text):
    """Return [{'title','link','pub_date'}].  Tries real XML first;
    on a truncated tail falls back to complete <item> blocks only."""
    items = []
    try:
        root = ET.fromstring(text)
        for it in root.iter("item"):
            items.append({
                "title": clean_field(it.findtext("title") or ""),
                "link": clean_field(it.findtext("link") or ""),
                "pub_date": clean_field(it.findtext("pubDate") or ""),
            })
        if items:
            return items
    except ET.ParseError:
        pass
    for block in re.findall(r"<item>(.*?)</item>", text, re.S):
        def grab(tag):
            m = re.search(rf"<{tag}>(.*?)</{tag}>", block, re.S)
            return clean_field(re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1))) if m else ""
        link = grab("link")
        if link:
            items.append({"title": grab("title"), "link": link,
                          "pub_date": grab("pubDate")})
    return items


class _LinkParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []          # (href, anchor_text)
        self._href = None
        self._text = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, clean_field("".join(self._text))))
            self._href = None


def extract_doc_links(html, base_url):
    """PDF/sheet links on a page: [{'url','title','referrer','kind'}],
    de-duplicated by normalized URL, first title wins."""
    parser = _LinkParser()
    try:
        parser.feed(html)
    except Exception:
        pass  # malformed tail: keep whatever links were collected
    out, seen = [], set()
    for href, title in parser.links:
        if not href:
            continue
        url = normalize_url(urllib.parse.urljoin(base_url, href))
        kind = link_kind(url)
        if kind is None or url in seen:
            continue
        if not (urllib.parse.urlsplit(url).hostname or "").endswith("mof.go.jp"):
            continue
        seen.add(url)
        out.append({"url": url, "title": title, "referrer": base_url, "kind": kind})
    return out


# -------------------------------------------------------------- catalog
def load_catalog(path):
    """Return {normalized_url: row_dict}.  Missing file -> {}."""
    rows = {}
    if not path.exists():
        return rows
    with open(path, encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 6 or not p[0]:
                continue
            rows[normalize_url(p[0])] = {
                "url": p[0], "host": p[1], "section": p[2], "title": p[3],
                "referrer": p[4], "last_modified": p[5],
                "relpath": p[6] if len(p) > 6 else "",
            }
    return rows


def catalog_row(link, last_modified):
    url = link["url"]
    row = [url, urllib.parse.urlsplit(url).hostname or "", section_of(url),
           clean_field(link.get("title", "")), link.get("referrer", ""),
           last_modified or ""]
    if link["kind"] == "sheet":
        row.append(relpath_of(url))
    return "\t".join(row) + "\n"


def _parse_http_date(s):
    try:
        dt = parsedate_to_datetime(s)
        return dt.astimezone(timezone.utc) if dt else None
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------ diff core
def classify(candidates, catalog, head_results, known_sizes=None):
    """Pure diff logic (unit-tested on synthetic fixtures).

    candidates   : iterable of link dicts (url/title/referrer/kind)
    catalog      : {normalized_url: row} merged pdf+sheet catalogs
    head_results : {normalized_url: {status,last_modified,size}}
    known_sizes  : {normalized_url: int} sizes recorded previously

    Returns dict with new / changed / dead / unchanged / unverified
    lists.  A candidate with no HEAD result, or a HEAD that failed at
    network level, is 'unverified' -- never silently treated as new,
    changed, or dead.
    """
    known_sizes = known_sizes or {}
    out = {"new": [], "changed": [], "dead": [], "unchanged": [], "unverified": []}
    seen = set()
    for link in candidates:
        url = normalize_url(link["url"])
        if url in seen:
            continue
        seen.add(url)
        h = head_results.get(url)
        if h is None or h.get("status") is None:
            out["unverified"].append({**link, "url": url})
            continue
        if h["status"] in (404, 410):
            out["dead"].append({**link, "url": url, "status": h["status"],
                                "in_catalog": url in catalog})
            continue
        if h["status"] != 200:
            out["unverified"].append({**link, "url": url, "status": h["status"]})
            continue
        if url not in catalog:
            out["new"].append({**link, "url": url,
                               "last_modified": h.get("last_modified", ""),
                               "size": h.get("size")})
            continue
        stored_lm = _parse_http_date(catalog[url]["last_modified"])
        live_lm = _parse_http_date(h.get("last_modified", ""))
        lm_changed = bool(stored_lm and live_lm and live_lm != stored_lm)
        size_changed = bool(url in known_sizes and h.get("size") is not None
                            and known_sizes[url] != h["size"])
        if lm_changed or size_changed:
            out["changed"].append({
                **link, "url": url,
                "old_last_modified": catalog[url]["last_modified"],
                "new_last_modified": h.get("last_modified", ""),
                "old_size": known_sizes.get(url), "new_size": h.get("size"),
                "reason": "+".join(r for r, on in
                                   (("last-modified", lm_changed),
                                    ("size", size_changed)) if on),
            })
        else:
            out["unchanged"].append({**link, "url": url})
    return out


# ----------------------------------------------------------------- state
def load_state(path):
    if path and path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass
    return {"seen_rss_links": [], "sizes": {}, "last_run": None}


def save_state(path, state):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


# ------------------------------------------------------------------- run
def gather_candidates(args, limiter, state, report):
    """RSS item pages (unseen ones) + section index pages -> links."""
    candidates, rss_done = [], []  # rss_done: item links fully processed
    if not args.no_rss:
        text, truncated = fetch_text(RSS_URL, limiter)
        rss_items = parse_rss(text)
        report["rss"] = {"url": RSS_URL, "items": len(rss_items),
                         "truncated_transfer": truncated}
        seen = set(state.get("seen_rss_links", []))
        todo = [it for it in rss_items if normalize_url(it["link"]) not in seen]
        report["rss"]["unseen_items"] = len(todo)
        for it in todo[: args.max_rss_pages]:
            link = normalize_url(it["link"])
            if link_kind(link):  # RSS item points straight at a document
                candidates.append({"url": link, "title": it["title"],
                                   "referrer": RSS_URL, "kind": link_kind(link)})
                rss_done.append(link)
                continue
            try:
                html, _ = fetch_text(link, limiter)
            except Exception as e:  # one bad page must not kill the run
                report.setdefault("page_errors", []).append(f"{link}: {e}")
                continue
            candidates.extend(extract_doc_links(html, link))
            rss_done.append(link)  # only now is the item 'seen'
    if not args.no_sections:
        report["sections"] = {}
        for name, url in SECTION_INDEXES:
            try:
                html, truncated = fetch_text(url, limiter)
            except Exception as e:
                report.setdefault("page_errors", []).append(f"{url}: {e}")
                report["sections"][name] = {"url": url, "error": str(e)}
                continue
            links = extract_doc_links(html, url)
            report["sections"][name] = {"url": url, "doc_links": len(links),
                                        "truncated_transfer": truncated}
            candidates.extend(links)
    # de-duplicate, first occurrence (title/referrer) wins
    uniq, seen_urls = [], set()
    for c in candidates:
        if c["url"] not in seen_urls:
            seen_urls.add(c["url"])
            uniq.append(c)
    return uniq, rss_done


def head_many(urls, limiter, workers, checkpoint=None, done=None):
    """HEAD a list of URLs concurrently under the per-host rate cap.
    checkpoint: optional open file; each result appended as JSONL so a
    killed --weekly run can --resume.  Raises RateLimited on 429."""
    results = dict(done or {})
    todo = [u for u in urls if u not in results]
    lock = threading.Lock()

    def work(url):
        r = head(url, limiter)
        with lock:
            results[url] = r
            if checkpoint:
                checkpoint.write(json.dumps({"url": url, **r}) + "\n")
                checkpoint.flush()
        return r

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = [ex.submit(work, u) for u in todo]
        for fut in futures:
            fut.result()  # propagates RateLimited
    return results


def apply_changes(args, diff, pdf_path, sheet_path):
    """Append new rows; update Last-Modified in place for changed rows.
    Returns counts actually written."""
    written = {"appended_pdf": 0, "appended_sheet": 0, "lm_updated": 0}
    for kind, path in (("pdf", pdf_path), ("sheet", sheet_path)):
        rows = [catalog_row(l, l["last_modified"])
                for l in diff["new"] if l["kind"] == kind]
        if rows:
            with open(path, "a", encoding="utf-8") as f:
                f.writelines(rows)
            written[f"appended_{kind}"] = len(rows)
    changed = {c["url"]: c["new_last_modified"] for c in diff["changed"]
               if c["new_last_modified"]}
    if changed:
        for path in (pdf_path, sheet_path):
            if not path.exists():
                continue
            lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
            dirty = False
            for i, line in enumerate(lines):
                p = line.rstrip("\n").split("\t")
                if len(p) >= 6 and normalize_url(p[0]) in changed:
                    p[5] = changed[normalize_url(p[0])]
                    lines[i] = "\t".join(p) + "\n"
                    dirty = True
                    written["lm_updated"] += 1
            if dirty:
                tmp = path.with_suffix(path.suffix + ".tmp")
                tmp.write_text("".join(lines), encoding="utf-8")
                tmp.replace(path)
    return written


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    here = Path(__file__).resolve().parent
    default_catalog_dir = here.parent if (here.parent / "mof_pdf_metadata.tsv").exists() else Path.cwd()
    ap.add_argument("--catalog-dir", type=Path, default=default_catalog_dir,
                    help="directory holding mof_pdf_metadata.tsv / mof_sheet_metadata.tsv")
    ap.add_argument("--state", type=Path, default=here / "sync_state.json")
    ap.add_argument("--report", type=Path, default=None,
                    help="also write the JSON summary to this path")
    ap.add_argument("--dry-run", action="store_true",
                    help="fetch + diff + HEAD, but write nothing")
    ap.add_argument("--weekly", action="store_true",
                    help="HEAD every catalog URL (changed/dead sweep) "
                         "instead of only links seen today")
    ap.add_argument("--resume", action="store_true",
                    help="with --weekly, skip URLs in the checkpoint file")
    ap.add_argument("--rate", type=float, default=None,
                    help="max req/s/host (default 2 daily, 5 weekly; cap 10)")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--max-rss-pages", type=int, default=100)
    ap.add_argument("--max-head", type=int, default=3000,
                    help="daily mode: cap HEADs (new links first)")
    ap.add_argument("--no-rss", action="store_true")
    ap.add_argument("--no-sections", action="store_true")
    ap.add_argument("--no-head-known", action="store_true",
                    help="daily mode: HEAD only new links, skip changed "
                         "detection on known links seen again")
    args = ap.parse_args(argv)

    rate = args.rate if args.rate is not None else (5.0 if args.weekly else 2.0)
    limiter = RateLimiter(rate)
    pdf_path = args.catalog_dir / "mof_pdf_metadata.tsv"
    sheet_path = args.catalog_dir / "mof_sheet_metadata.tsv"
    catalog = {**load_catalog(pdf_path), **load_catalog(sheet_path)}
    state = load_state(args.state)
    known_sizes = {normalize_url(k): v for k, v in state.get("sizes", {}).items()}

    report = {"run_at": datetime.now(timezone.utc).isoformat(),
              "mode": "weekly" if args.weekly else "daily",
              "dry_run": args.dry_run, "rate_per_sec_host": min(rate, MAX_RATE),
              "catalog_rows": len(catalog)}
    exit_code = 0
    try:
        if args.weekly:
            candidates = [{"url": u, "title": r["title"], "referrer": r["referrer"],
                           "kind": link_kind(u) or "pdf"}
                          for u, r in catalog.items()]
            ckpt_path = args.state.with_name("weekly_checkpoint.jsonl")
            done = {}
            if args.resume and ckpt_path.exists():
                for line in ckpt_path.read_text(encoding="utf-8").splitlines():
                    try:
                        rec = json.loads(line)
                        done[rec["url"]] = {k: rec[k] for k in
                                            ("status", "last_modified", "size")}
                    except (ValueError, KeyError):
                        continue
            report["weekly_resumed_from_checkpoint"] = len(done)
            ckpt = None
            if not args.dry_run:
                ckpt = open(ckpt_path, "a" if args.resume else "w", encoding="utf-8")
            try:
                head_results = head_many([c["url"] for c in candidates],
                                         limiter, args.workers, ckpt, done)
            finally:
                if ckpt:
                    ckpt.close()
            rss_done = []
        else:
            candidates, rss_done = gather_candidates(args, limiter, state, report)
            report["candidate_links"] = len(candidates)
            new_urls = [c["url"] for c in candidates if c["url"] not in catalog]
            known_urls = [c["url"] for c in candidates if c["url"] in catalog]
            to_head = new_urls if args.no_head_known else new_urls + known_urls
            if len(to_head) > args.max_head:
                report["head_truncated"] = {"wanted": len(to_head),
                                            "cap": args.max_head}
                to_head = to_head[: args.max_head]
            head_results = head_many(to_head, limiter, args.workers)
    except RateLimited as e:
        # Hard stop: report what we have, append nothing.
        report["rate_limited_stop"] = str(e)
        print(json.dumps(report, ensure_ascii=False, indent=1))
        print(f"STOPPED (rate limit): {e}; no catalog writes made.",
              file=sys.stderr)
        return 3

    diff = classify(candidates, catalog, head_results, known_sizes)
    report["counts"] = {k: len(v) for k, v in diff.items()}
    report["new"] = diff["new"]
    report["changed"] = diff["changed"]
    report["dead"] = diff["dead"]
    report["unverified"] = diff["unverified"][:50]

    if not args.dry_run:
        report["written"] = apply_changes(args, diff, pdf_path, sheet_path)
        # persist state: seen RSS links (bounded), HEAD sizes, last run
        seen = list(dict.fromkeys(
            state.get("seen_rss_links", []) +
            rss_done))[-2000:]
        sizes = dict(state.get("sizes", {}))
        for url, h in head_results.items():
            if h.get("size") is not None:
                sizes[url] = h["size"]
        state.update({"seen_rss_links": seen, "sizes": sizes,
                      "last_run": report["run_at"]})
        save_state(args.state, state)
        if args.weekly:
            ckpt_path = args.state.with_name("weekly_checkpoint.jsonl")
            if ckpt_path.exists():
                ckpt_path.unlink()  # completed sweep: checkpoint spent
        if args.report:
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=1),
                                   encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=1))
    c = report["counts"]
    print(f"[{report['mode']}{' dry-run' if args.dry_run else ''}] "
          f"new={c['new']} changed={c['changed']} dead={c['dead']} "
          f"unchanged={c['unchanged']} unverified={c['unverified']}",
          file=sys.stderr)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
