#!/usr/bin/env python3
"""Generate the static data API for the MOF search site (docs/api/).

Outputs (all < 3 MB each; bulk data stays in the existing gz.b64 shards):
  docs/api/series.json        index of the published series (stable IDs)
  docs/api/codebook.json      data dictionary (per-series definition/source/
                              missing/revision notes)
  docs/api/codebook.md        same, human-readable
  docs/api/manifest.json      catalog manifest (counts + sha256 of data files)
  docs/api/delta-latest.json  latest daily-sync changes (sync/last_report.json)
  docs/api/feed.xml           RSS 2.0 of the same changes
  docs/api/history.json       revision/deletion history (append-only across
                              runs; starts from an honest baseline because
                              only the current snapshot is retained)
  docs/history.json           identical copy at the site root

Inputs (resolved relative to this script, so it runs both in files/ and in
the repo/ copy): extract_merged.tsv, category_map.tsv, docs/data/manifest.json
+ series shards, docs/catalog.json.gz.b64, docs/search/manifest.json,
sync/last_report.json, sync/sync_state.json.  Missing optional inputs degrade
to explicit "unavailable" notes instead of fabricated values.

No network access.  Standard library only.
"""
import base64
import collections
import csv
import gzip
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from email.utils import format_datetime, parsedate_to_datetime
from xml.sax.saxutils import escape as xml_escape

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
# files/ layout: repo/docs + repo/sync ; repo layout: docs + sync
if os.path.isdir(os.path.join(SCRIPT_DIR, "repo", "docs")):
    REPO = os.path.join(SCRIPT_DIR, "repo")
else:
    REPO = SCRIPT_DIR
DOCS = os.path.join(REPO, "docs")
API = os.path.join(DOCS, "api")
SYNC = os.path.join(REPO, "sync")

RAW_UNIT_NAMES = {
    1: "円", 1000: "千円", 1000000: "百万円", 100000000: "億円",
    1000000000: "十億円", 1000000000000: "兆円",
}
LICENSE_NOTE = ("出典：財務省（*.mof.go.jp）。財務省ウェブサイトのコンテンツは"
                "特段の注記がない限り公共データ利用規約（第1.0版）PDL1.0 の下で"
                "利用可能。利用時は出典表示（「出典：財務省」）を行うこと。")


def series_id(name):
    """Stable ID: readable ASCII slug fragment (if any) + sha1 of the name.

    The hash is over the exact series name, so the ID never changes unless
    the series is renamed (a rename is a new series, by design).
    """
    h = hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]
    ascii_part = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    ascii_part = re.sub(r"-{2,}", "-", ascii_part)[:24].strip("-")
    return f"s-{ascii_part}-{h}" if ascii_part else f"s-{h}"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def decode_gz_b64(path):
    with open(path, "rb") as f:
        return gzip.decompress(base64.b64decode(f.read()))


def write_json(path, obj, compact=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if compact:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return os.path.getsize(path)


# ---------------------------------------------------------------- inputs
def read_extract():
    """Per-series aggregates from extract_merged.tsv (the extraction table)."""
    path = os.path.join(SCRIPT_DIR, "extract_merged.tsv")
    if not os.path.exists(path):
        path = os.path.join(REPO, "extract_merged.tsv")
    per = {}
    total = 0
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            total += 1
            s = per.setdefault(row["series"], {
                "n_extract": 0, "years": set(), "revisions": collections.Counter(),
                "keywords": set(), "titles": collections.Counter(),
                "relpaths": set(), "hosts": collections.Counter(),
                "factors": collections.Counter(), "empty_value": 0,
            })
            s["n_extract"] += 1
            y = row["fiscal_year"].strip()
            if y.isdigit():
                s["years"].add(int(y))
            s["revisions"][row["revision"]] += 1
            s["keywords"].add(row["keyword"])
            if row["title"]:
                s["titles"][row["title"]] += 1
            if row["relpath"]:
                s["relpaths"].add(row["relpath"])
                s["hosts"][row["relpath"].split("\\")[0].split("/")[0]] += 1
            raw = row["amount_raw"].replace(",", "").replace("△", "-").strip()
            try:
                a, v = float(raw), float(row["value_yen"])
                if a:
                    s["factors"][round(v / a)] += 1
            except ValueError:
                s["empty_value"] += 1
    return per, total


def read_category_map():
    path = os.path.join(SCRIPT_DIR, "category_map.tsv")
    if not os.path.exists(path):
        path = os.path.join(REPO, "category_map.tsv")
    out = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                out[row["series"]] = {"category": row["category"],
                                      "note": (row.get("備考") or "").strip()}
    return out


def read_published():
    """Published series set + per-series point counts from docs/data shards."""
    manifest = load_json(os.path.join(DOCS, "data", "manifest.json")) or {}
    published, counts, data_file = {}, collections.Counter(), {}
    for cat, info in (manifest.get("categories") or {}).items():
        for name in info.get("series", []):
            published[name] = cat
        for finfo in info.get("files", []):
            rel = finfo["f"]  # e.g. data/series_00_0.json.gz.b64
            for name in finfo.get("series", []):
                data_file.setdefault(name, rel)
            path = os.path.join(DOCS, rel)
            if os.path.exists(path):
                try:
                    for rec in json.loads(decode_gz_b64(path)):
                        counts[rec["s"]] += 1
                except (ValueError, KeyError, OSError):
                    pass
    return manifest, published, counts, data_file


def unit_fields(agg):
    factors = agg["factors"].most_common()
    raw_units = [{"factor_yen": f, "name": RAW_UNIT_NAMES.get(f, f"×{f}円"),
                  "rows": c} for f, c in factors]
    rev_text = " ".join(agg["revisions"])
    note = None
    if "ドル" in rev_text:
        note = "区分にドル建て表記を含む系列。value_yen の通貨単位は原典表記を要確認。"
    elif "%" in rev_text or "％" in rev_text:
        note = "区分に百分率表記を含む系列。value_yen が金額でない行がありうる。"
    return raw_units, note


def missing_years(years):
    """Gaps among 4-digit years only (6-digit YYYYMM series are monthly)."""
    ys = sorted(y for y in years if y < 10000)
    if len(ys) < 2:
        return []
    have = set(ys)
    return [y for y in range(ys[0], ys[-1] + 1) if y not in have]


# ---------------------------------------------------------------- outputs
def build_series_and_codebook(per, catmap, published, pub_counts, data_file,
                              as_of, generated_at):
    names = sorted(published) if published else sorted(per)
    excluded = sorted(set(per) - set(names))
    series_list, codebook_series = [], []
    cat_counts = collections.Counter()
    for name in names:
        agg = per.get(name)
        cat = published.get(name) or catmap.get(name, {}).get("category", "その他統計")
        cat_counts[cat] += 1
        sid = series_id(name)
        if agg is None:  # published but not in extract: say so, don't invent
            series_list.append({"id": sid, "name": name, "category": cat,
                                "unit": "円", "n": pub_counts.get(name),
                                "note": "extract_merged.tsv に行が無い系列"})
            continue
        years = sorted(agg["years"])
        raw_units, unit_note = unit_fields(agg)
        entry = {
            "id": sid, "name": name, "category": cat, "unit": "円",
            "raw_unit": raw_units[0]["name"] if raw_units else None,
            "year_min": years[0] if years else None,
            "year_max": years[-1] if years else None,
            "years": years,
            "n": pub_counts.get(name, agg["n_extract"]),
            "n_extract": agg["n_extract"],
            "n_keywords": len(agg["keywords"]),
            "revisions": sorted(agg["revisions"]),
            "data_file": data_file.get(name),
        }
        if unit_note:
            entry["unit_note"] = unit_note
        series_list.append(entry)

        gaps = missing_years(agg["years"])
        note = catmap.get(name, {}).get("note", "")
        codebook_series.append({
            "id": sid, "name": name, "category": cat,
            "definition": (f"「{name}」として抽出された系列（大分類：{cat}）。"
                           + (f"分類上の注記：{note}" if note else "")
                           + "原典の定義文そのものではなく、系列名と分類表に基づく説明。"),
            "unit": "円（value_yen）",
            "raw_units": raw_units,
            **({"unit_note": unit_note} if unit_note else {}),
            "source": {
                "hosts": [h for h, _ in agg["hosts"].most_common()],
                "source_documents": len(agg["relpaths"]),
                "example_titles": [t for t, _ in agg["titles"].most_common(3)],
                "example_relpaths": sorted(agg["relpaths"])[:2],
            },
            "coverage": {
                "year_min": years[0] if years else None,
                "year_max": years[-1] if years else None,
                "n_years": len(years),
                "missing_years": gaps[:60],
                "missing_years_total": len(gaps),
                "n_points_published": pub_counts.get(name),
                "n_rows_extract": agg["n_extract"],
                "n_keywords": len(agg["keywords"]),
                "rows_without_numeric_value": agg["empty_value"],
            },
            "revisions": [{"revision": r, "rows": c}
                          for r, c in agg["revisions"].most_common()],
            "revision_note": ("区分（revision）ごとに予算段階・決算・残高等が分かれる。"
                              "同一年度でも区分が違えば別系列として扱うこと。"
                              "区分の付け替え・遡及改定の履歴は history.json を参照"
                              "（現行スナップショット以前は未保持）。"),
            "data_file": data_file.get(name),
        })

    ids = [s["id"] for s in series_list]
    assert len(ids) == len(set(ids)), "series ID collision"

    series_doc = {
        "generated_at": generated_at, "as_of": as_of,
        "count": len(series_list),
        "license": LICENSE_NOTE,
        "fields": {
            "id": "安定ID。系列名のSHA-1先頭10桁（＋ASCII部分があればslug）。改名で変わる。",
            "unit": "公開データ点 v（value_yen）の単位。原則 円。",
            "raw_unit": "原典表記 amount_raw の支配的な単位（value_yen/amount_raw 比から推定）。",
            "years": "収録年度。4桁=年度/暦年、6桁=YYYYMM（月次）。",
            "n": "公開シャード内のデータ点数（重複除去後）。",
            "n_extract": "extract_merged.tsv の行数（重複除去前）。",
            "data_file": "docs/ からの相対パス。gzip+base64テキストのJSON配列"
                         "（s=系列,y=年度,r=区分,k=項目,v=円,raw=原典表記,t=表題,p=頁,u=出典URL）。",
        },
        "categories": [{"name": c, "series": cat_counts[c]}
                       for c in sorted(cat_counts)],
        "excluded_from_site": [
            {"name": n, "n_extract": per[n]["n_extract"],
             "note": "extract_merged.tsv にはあるが公開シャード（data/manifest.json）に無い系列"}
            for n in excluded],
        "series": series_list,
    }
    codebook_doc = {
        "generated_at": generated_at, "as_of": as_of,
        "count": len(codebook_series), "license": LICENSE_NOTE,
        "global_notes": [
            "値 v は円換算済み（value_yen）。原典表記 raw と単位 raw_units を併記する。",
            "年度 y は原則4月始まりの財政年度。暦年・四半期・月次（YYYYMM）の系列は区分（revision）で判別する。",
            "欠落は missing_years（4桁年度の範囲内の欠け）と rows_without_numeric_value で示す。原典に無いのか抽出漏れかは区別できない。",
            "定義文は原典から転記したものではなく系列名・分類表（category_map.tsv の備考）に基づく説明。",
            "外部参照系列（GDP・賃金等）は reference_data.json に別途収録し、本コードブックの対象外。",
        ],
        "series": codebook_series,
    }
    return series_doc, codebook_doc


def codebook_md(codebook, series_doc):
    lines = ["# コードブック（データ辞書）", "",
             f"- 生成: {codebook['generated_at']} / データ基準日: {codebook['as_of']}",
             f"- 系列数: {codebook['count']}",
             f"- {codebook['license']}", "", "## 共通注記", ""]
    lines += [f"- {n}" for n in codebook["global_notes"]]
    by_cat = collections.defaultdict(list)
    for s in codebook["series"]:
        by_cat[s["category"]].append(s)
    for cat in sorted(by_cat):
        lines += ["", f"## {cat}（{len(by_cat[cat])}系列）", "",
                  "| ID | 系列 | 年度 | 点数 | 原典単位 | 区分 | 欠落年度 |",
                  "|---|---|---|---:|---|---|---:|"]
        for s in by_cat[cat]:
            cov = s["coverage"]
            revs = "・".join(r["revision"] for r in s["revisions"][:4])
            if len(s["revisions"]) > 4:
                revs += f" 他{len(s['revisions']) - 4}"
            raw = s["raw_units"][0]["name"] if s["raw_units"] else "-"
            lines.append(
                f"| {s['id']} | {s['name']} | {cov['year_min']}–{cov['year_max']} "
                f"| {cov['n_points_published']} | {raw} | {revs} "
                f"| {cov['missing_years_total']} |")
        lines += ["", "### 系列別注記", ""]
        for s in by_cat[cat]:
            src = s["source"]
            lines.append(f"- **{s['name']}**（{s['id']}）: {s['definition']} "
                         f"出典文書{src['source_documents']}件"
                         f"（{', '.join(src['hosts'])}）。"
                         + (f" 例: {' / '.join(src['example_titles'][:2])}。" if src["example_titles"] else "")
                         + (f" {s['unit_note']}" if "unit_note" in s else ""))
    if series_doc["excluded_from_site"]:
        lines += ["", "## 公開シャードに無い抽出系列", ""]
        lines += [f"- {e['name']}（抽出行 {e['n_extract']}）: {e['note']}"
                  for e in series_doc["excluded_from_site"]]
    lines.append("")
    return "\n".join(lines)


def file_entry(rel_from_docs, note=None):
    path = os.path.join(DOCS, rel_from_docs)
    if not os.path.exists(path):
        return {"path": rel_from_docs, "missing": True}
    e = {"path": rel_from_docs, "bytes": os.path.getsize(path),
         "sha256": sha256_file(path)}
    if note:
        e["note"] = note
    return e


def build_manifest(series_doc, data_manifest, as_of, generated_at, api_files):
    catalog = {"available": False}
    cat_path = os.path.join(DOCS, "catalog.json.gz.b64")
    if os.path.exists(cat_path):
        try:
            docs = json.loads(decode_gz_b64(cat_path))
            catalog = {
                "available": True, "documents": len(docs),
                "by_type": dict(collections.Counter(d.get("ty", "") for d in docs)),
                "by_host": dict(collections.Counter(d.get("h", "") for d in docs)),
            }
        except (ValueError, OSError):
            catalog = {"available": False, "note": "catalog.json.gz.b64 を展開できなかった"}
    search_manifest = load_json(os.path.join(DOCS, "search", "manifest.json"))
    search_dir = os.path.join(DOCS, "search")
    search_files = [f for f in os.listdir(search_dir)] if os.path.isdir(search_dir) else []
    data_files = []
    for cat, info in sorted((data_manifest.get("categories") or {}).items()):
        for finfo in info.get("files", []):
            e = file_entry(finfo["f"], note=f"大分類：{cat}")
            e.update({"gz_bytes": finfo.get("gz_bytes"),
                      "raw_bytes": finfo.get("raw_bytes"),
                      "points": finfo.get("n")})
            data_files.append(e)
    bulk = []
    for name in sorted(os.listdir(REPO)):
        if name.startswith("extract_merged.tsv.gz.b64") or \
                name in ("mof_pdf_metadata.tsv.gz.b64", "mof_sheet_metadata.tsv.gz.b64"):
            p = os.path.join(REPO, name)
            bulk.append({"repo_path": name, "bytes": os.path.getsize(p),
                         "sha256": sha256_file(p),
                         "note": "リポジトリ直下（Pages対象外）。part00…を連結→base64復号→gzip展開でTSVになる。"})
    return {
        "generated_at": generated_at, "as_of": as_of, "license": LICENSE_NOTE,
        "counts": {
            "series_published": series_doc["count"],
            "points_published": sum(s.get("n") or 0 for s in series_doc["series"]),
            "rows_extract": sum(s.get("n_extract") or 0 for s in series_doc["series"]),
            "catalog_documents": catalog.get("documents"),
            "search_documents": (search_manifest or {}).get("docs"),
            "search_total_chars": (search_manifest or {}).get("total_chars"),
        },
        "catalog": catalog,
        "search_index": {
            "manifest": file_entry("search/manifest.json"),
            "files": len(search_files),
            "total_bytes": sum(os.path.getsize(os.path.join(search_dir, f))
                               for f in search_files),
            "built": (search_manifest or {}).get("built"),
            "note": "シャード個別のハッシュは載せず件数・総量のみ（search/manifest.json が正）。",
        },
        "data_files": data_files,
        "site_files": [file_entry(p) for p in
                       ("catalog.json.gz.b64", "kamoku_breakdown.json.gz.b64",
                        "category_map.json", "reference_data.json",
                        "data/manifest.json")],
        "api_files": api_files,
        "bulk_downloads": bulk,
        "note": "manifest.json 自身のハッシュは含まない。api_files は生成時点の値。",
    }


def read_sync():
    report = load_json(os.path.join(SYNC, "last_report.json"))
    state = load_json(os.path.join(SYNC, "sync_state.json")) or {}
    return report, state


def build_delta(report, state, generated_at):
    if not report:
        return {"generated_at": generated_at, "available": False,
                "note": "sync/last_report.json が無いため差分は不明（現行スナップショットのみ）。",
                "new": [], "changed": [], "dead": []}
    return {
        "generated_at": generated_at, "available": True,
        "run_at": report.get("run_at"), "mode": report.get("mode"),
        "catalog_rows": report.get("catalog_rows"),
        "counts": report.get("counts"),
        "written": report.get("written"),
        "state_last_run": state.get("last_run"),
        "note": ("日次同期の直近1回分の差分。dead は報告のみでカタログ行は削除されない"
                 "（sync/README.md）。過去回の差分は history.json に蓄積される。"),
        "new": report.get("new", []), "changed": report.get("changed", []),
        "dead": report.get("dead", []),
        "unverified": report.get("unverified", []),
    }


def build_feed(delta):
    items = []
    for kind, label in (("new", "新規"), ("changed", "変更"), ("dead", "消失")):
        for it in delta.get(kind, [])[:200]:
            lm = it.get("new_last_modified") or it.get("last_modified")
            try:
                pub = format_datetime(parsedate_to_datetime(lm)) if lm else None
            except (TypeError, ValueError):
                pub = None
            if not pub and delta.get("run_at"):
                pub = format_datetime(datetime.fromisoformat(delta["run_at"]))
            title = it.get("title") or it.get("url", "")
            items.append(
                "  <item>\n"
                f"    <title>{xml_escape(f'[{label}] {title}')}</title>\n"
                f"    <link>{xml_escape(it.get('url', ''))}</link>\n"
                f"    <guid isPermaLink=\"false\">{xml_escape(kind + ':' + it.get('url', '') + ':' + str(delta.get('run_at')))}</guid>\n"
                + (f"    <pubDate>{pub}</pubDate>\n" if pub else "")
                + f"    <description>{xml_escape(label + '文書。参照元: ' + str(it.get('referrer', '')))}</description>\n"
                "  </item>")
    now = format_datetime(datetime.now(timezone.utc))
    body = "\n".join(items) if items else \
        "  <!-- 直近同期で新規・変更・消失なし、または差分不明 -->"
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<rss version="2.0"><channel>\n'
            "  <title>財務省データ検索 更新フィード</title>\n"
            "  <link>../index.html</link>\n"
            "  <description>日次同期で検知した新規・変更・消失文書（直近1回分）。"
            "出典：財務省。</description>\n"
            f"  <lastBuildDate>{now}</lastBuildDate>\n{body}\n</channel></rss>\n")


def build_history(delta, series_doc, as_of, generated_at):
    """Append-only: keep prior events from an existing history.json."""
    prior = load_json(os.path.join(API, "history.json")) or {}
    events = prior.get("events", [])
    baseline = prior.get("baseline") or {
        "date": as_of, "type": "baseline",
        "note": ("履歴記録の開始点。これ以前の改定・削除履歴は保持されていない"
                 "（現行スナップショットのみ）。過去の値がどう変わったかは不明。"),
        "series_published": series_doc["count"],
        "points_published": sum(s.get("n") or 0 for s in series_doc["series"]),
        "catalog_documents": delta.get("catalog_rows"),
    }
    run_at = delta.get("run_at")
    if run_at and not any(e.get("run_at") == run_at for e in events):
        events.append({
            "run_at": run_at, "type": "sync",
            "counts": delta.get("counts"), "written": delta.get("written"),
            "catalog_rows": delta.get("catalog_rows"),
            "new_urls": [i.get("url") for i in delta.get("new", [])],
            "changed_urls": [i.get("url") for i in delta.get("changed", [])],
            "dead_urls": [i.get("url") for i in delta.get("dead", [])],
            "note": "dead は報告のみでカタログ行は削除されない。",
        })
    return {
        "generated_at": generated_at,
        "note": ("改定・削除履歴。baseline 以前は未保持のため遡れない。"
                 "build_api.py を同期後に実行するたび sync イベントが追記される"
                 "（同一 run_at は重複しない）。"),
        "baseline": baseline, "events": events,
    }


def main():
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    per, extract_total = read_extract()
    catmap = read_category_map()
    data_manifest, published, pub_counts, data_file = read_published()
    as_of = data_manifest.get("as_of")

    series_doc, codebook_doc = build_series_and_codebook(
        per, catmap, published, pub_counts, data_file, as_of, generated_at)
    report, state = read_sync()
    delta = build_delta(report, state, generated_at)
    history = build_history(delta, series_doc, as_of, generated_at)

    sizes = {}
    sizes["api/series.json"] = write_json(
        os.path.join(API, "series.json"), series_doc, compact=True)
    sizes["api/codebook.json"] = write_json(
        os.path.join(API, "codebook.json"), codebook_doc, compact=True)
    md = codebook_md(codebook_doc, series_doc)
    with open(os.path.join(API, "codebook.md"), "w", encoding="utf-8") as f:
        f.write(md)
    sizes["api/codebook.md"] = os.path.getsize(os.path.join(API, "codebook.md"))
    sizes["api/delta-latest.json"] = write_json(
        os.path.join(API, "delta-latest.json"), delta)
    with open(os.path.join(API, "feed.xml"), "w", encoding="utf-8") as f:
        f.write(build_feed(delta))
    sizes["api/feed.xml"] = os.path.getsize(os.path.join(API, "feed.xml"))
    sizes["api/history.json"] = write_json(
        os.path.join(API, "history.json"), history)
    sizes["history.json"] = write_json(
        os.path.join(DOCS, "history.json"), history)

    api_files = [file_entry(p) for p in
                 ("api/series.json", "api/codebook.json", "api/codebook.md",
                  "api/delta-latest.json", "api/feed.xml", "api/history.json",
                  "history.json")]
    manifest = build_manifest(series_doc, data_manifest, as_of,
                              generated_at, api_files)
    sizes["api/manifest.json"] = write_json(
        os.path.join(API, "manifest.json"), manifest)

    over = {k: v for k, v in sizes.items() if v >= 3_000_000}
    print(json.dumps({
        "as_of": as_of, "extract_rows": extract_total,
        "extract_series": len(per), "series_published": series_doc["count"],
        "excluded": [e["name"] for e in series_doc["excluded_from_site"]],
        "points_published": manifest["counts"]["points_published"],
        "catalog_documents": manifest["counts"]["catalog_documents"],
        "delta_counts": delta.get("counts"),
        "history_events": len(history["events"]),
        "files": sizes, "over_3mb": over,
    }, ensure_ascii=False, indent=1))
    return 1 if over else 0


if __name__ == "__main__":
    sys.exit(main())
