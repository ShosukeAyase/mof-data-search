#!/usr/bin/env python3
"""Build a static-site export of the MOF search platform.

Generates index.html + data/series_<cat>_<chunk>.json.gz.b64 shards
+ data/manifest.json + catalog.json.gz.b64 + category_map.json + README.md from:
  - extract_merged.tsv     (series, fiscal_year, revision, title, keyword,
                            amount_raw, value_yen, page, relpath)
  - category_map.tsv       (series<TAB>category; optional. Series absent
                            from it, or mapped to a category outside
                            CATEGORIES, fall back to その他統計)
  - reference_data.json    (external GDP / wage reference series)
  - mof_pdf_metadata.tsv   (URL, host, section, title, referrer, Last-Modified)
  - mof_sheet_metadata.tsv (URL, host, section, title, referrer, Last-Modified, relpath)

Series data is split into per-category JSON shards under data/
(each <= ~20MB raw, packed by series), gzip-compressed then base64-encoded as UTF-8 text
(.json.gz.b64, typically ~10x smaller; base64 because the GitHub
connector snapshot push accepts UTF-8 text only, no binary .gz),
and lazy-loaded by fetch (text) -> atob -> Uint8Array ->
DecompressionStream('gzip') on category selection, so no
generated file approaches GitHub's 100MB/file limit and each
file also fits small snapshot/push limits. index.html embeds
only UI + i18n + label glossary + a small manifest.
catalog.json.gz.b64 is fetched on first search-tab
use; full-text index shards live under search/ (built separately
on the corpus PC). Everything therefore needs http(s) serving
(GitHub Pages, or locally `python -m http.server`); file:// will
not load the data shards. No external dependencies.
"""
import argparse, base64, csv, gzip, json, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
AS_OF = "2027-01-01"

# 大分類 (exactly one per series). Order is the pulldown order.
CATEGORIES = ["一般会計", "特別会計", "政府関係機関", "純計・全体", "国有財産",
              "国債・債務・国庫", "国際収支・対外資産", "税収・租税",
              "国の財務書類", "財政投融資・地方財政", "その他統計"]
FALLBACK_CATEGORY = "その他統計"


def relpath_to_url(relpath):
    parts = relpath.replace("\\", "/").split("/")
    return "https://" + "/".join(parts)


def load_series(path):
    rows = list(csv.DictReader(open(path, encoding="utf-8"), delimiter="\t"))
    points, disagreements = {}, 0
    for r in rows:
        try:
            fy = int(r["fiscal_year"]); value = int(r["value_yen"])
        except (ValueError, TypeError):
            continue
        key = (r["series"], fy, r["revision"], r["keyword"])
        if key in points:
            if points[key]["v"] != value:
                points[key]["dis"] = 1
                disagreements += 1
            continue
        points[key] = {
            "s": r["series"], "y": fy, "r": r["revision"], "k": r["keyword"],
            "v": value, "raw": r["amount_raw"], "t": r["title"],
            "p": r["page"], "u": relpath_to_url(r["relpath"]),
        }
    pts = sorted(points.values(), key=lambda x: (x["s"], x["k"], x["r"], x["y"]))
    return pts, disagreements, len(rows)


def load_category_map(path, series_names):
    """Resolve series -> 大分類 from category_map.tsv (series<TAB>category).

    Missing file, unmapped series, and rows naming a category outside
    CATEGORIES all fall back to その他統計, so every series in the data
    has exactly one category and stays reachable in the 資料別 cascade.
    Rows for series not in the data are ignored (counted in meta).
    A header row (series/category or 系列/大分類) is skipped if present.
    Duplicate rows for one series: the last row wins (counted in meta).
    Returns (resolved mapping for series_names, meta dict)."""
    raw, meta = {}, {"map_present": False, "mapped": 0, "unmapped_fallback": 0,
                     "invalid_category": 0, "unknown_series": 0,
                     "duplicate_rows": 0}
    p = Path(path) if path else None
    if p is not None and p.exists():
        meta["map_present"] = True
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            series, category = parts[0].strip(), parts[1].strip()
            if series in ("series", "系列") and category in ("category", "大分類"):
                continue
            if series in raw:
                meta["duplicate_rows"] += 1
            raw[series] = category
    known = set(series_names)
    meta["unknown_series"] = sum(1 for s in raw if s not in known)
    resolved = {}
    for s in series_names:
        cat = raw.get(s)
        if cat in CATEGORIES:
            resolved[s] = cat
            meta["mapped"] += 1
        else:
            resolved[s] = FALLBACK_CATEGORY
            meta["unmapped_fallback"] += 1
            if cat is not None:
                meta["invalid_category"] += 1
    return resolved, meta


def load_catalog(pdf_path, sheet_path):
    out = []
    for path, typ in ((pdf_path, "pdf"), (sheet_path, "sheet")):
        with open(path, encoding="utf-8") as f:
            for line in f:
                p = line.rstrip("\n").split("\t")
                if len(p) < 6:
                    continue
                url, host, section, title, _ref, lastmod = p[:6]
                out.append({"u": url, "h": host, "sec": section,
                            "t": title, "lm": lastmod, "ty": typ})
    return out


HTML = r"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title data-i18n="title">財務省データ検索（系列推移＋文書検索）</title>
<style>
:root {
  --g-blue: #1a73e8;
  --g-blue-hover: #1557b0;
  --g-blue-tint: #e8f0fe;
  --g-blue-text: #1967d2;
  --g-surface: #f8f9fa;
  --g-surface-2: #f0f4f9;
  --g-card: #ffffff;
  --g-border: #dadce0;
  --g-border-soft: #e6e9ed;
  --g-text: #202124;
  --g-text-sub: #5f6368;
  --g-green-bg: #e6f4ea;
  --g-green-text: #137333;
  --g-cat-bg: #e1f5fe;
  --g-cat-text: #0277bd;
  --g-shadow: 0 1px 2px rgba(60, 64, 67, 0.08), 0 1px 3px 1px rgba(60, 64, 67, 0.04);
  --g-shadow-hover: 0 1px 3px rgba(60, 64, 67, 0.14), 0 4px 8px 3px rgba(60, 64, 67, 0.06);
  --g-radius: 16px;
}

* { box-sizing: border-box; }

body {
  font-family: 'Inter', 'Noto Sans JP', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
  margin: 0;
  padding: 0 0 3em;
  background: var(--g-surface);
  color: var(--g-text);
  line-height: 1.6;
  font-size: 14px;
}

.g-header {
  position: sticky;
  top: 0;
  z-index: 20;
  background: rgba(255, 255, 255, 0.96);
  backdrop-filter: blur(8px);
  border-bottom: 1px solid var(--g-border);
}

.g-header-inner,
.g-main {
  max-width: 1280px;
  margin: 0 auto;
  padding: 0 1.25em;
}

.g-topbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.75em;
  padding: 0.75em 0 0.35em;
}

.g-brand {
  display: flex;
  align-items: center;
  gap: 0.7em;
  min-width: 0;
}

.g-brand-icon {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: var(--g-blue-tint);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

h1 {
  font-size: 1.25em;
  font-weight: 600;
  margin: 0;
  letter-spacing: -0.01em;
  color: var(--g-text);
}

.langbar {
  display: flex;
  justify-content: flex-end;
  gap: 0.5em;
  align-items: center;
  font-size: 0.85em;
  color: var(--g-text-sub);
}

.langbar label {
  margin: 0;
  font-weight: 500;
}

#lang-select {
  border: 1px solid var(--g-border);
  border-radius: 9999px;
  background: #fff;
  color: var(--g-text);
  padding: 0.38em 0.9em;
  font-size: 0.95em;
  font-weight: 500;
  cursor: pointer;
}

.tabs {
  display: flex;
  gap: 0.4em;
  padding: 0.35em 0 0.65em;
  margin: 0;
  border-bottom: none;
  overflow-x: auto;
}

.tabs button {
  margin: 0;
  padding: 0.5em 1.2em;
  border: none;
  background: transparent;
  color: var(--g-text-sub);
  font-size: 0.92em;
  font-weight: 500;
  border-radius: 9999px;
  cursor: pointer;
  white-space: nowrap;
  transition: background-color 0.15s ease, color 0.15s ease;
}

.tabs button:hover {
  background: #f1f3f4;
  color: var(--g-text);
}

.tabs button.active {
  background: var(--g-blue-tint);
  color: var(--g-blue-text);
  font-weight: 600;
}

.g-source-strip {
  margin: 1.1em 0;
  padding: 0.65em 1em;
  border-radius: 12px;
  background: var(--g-surface-2);
  border: 1px solid #dce3ec;
}

.g-source-strip .note {
  margin: 0;
  color: #444746;
  font-size: 0.86em;
}

.panel { display: none; }
.panel.active { display: block; }

.g-card {
  background: var(--g-card);
  border: 1px solid var(--g-border-soft);
  border-radius: var(--g-radius);
  box-shadow: var(--g-shadow);
  padding: 1em 1.2em;
  margin-bottom: 1em;
}

.g-card:hover {
  box-shadow: var(--g-shadow-hover);
}

.controls {
  display: flex;
  flex-wrap: wrap;
  gap: 0.7em 0.95em;
  align-items: flex-end;
  margin: 0.5em 0;
}

.controls + .controls {
  margin-top: 0.9em;
  padding-top: 0.85em;
  border-top: 1px solid #eef0f3;
}

.controls .field {
  display: flex;
  flex-direction: column;
  gap: 0.25em;
  min-width: 120px;
}

.controls .field span {
  font-size: 0.78em;
  color: var(--g-text-sub);
  font-weight: 500;
}

select,
input[type="number"],
input[type="text"] {
  max-width: 24em;
  padding: 0.48em 0.72em;
  border: 1px solid var(--g-border);
  border-radius: 10px;
  background: #fff;
  color: var(--g-text);
  font-size: 0.92em;
  outline: none;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}

select:focus,
input[type="number"]:focus,
input[type="text"]:focus {
  border-color: var(--g-blue);
  box-shadow: 0 0 0 3px rgba(26, 115, 232, 0.16);
}

input[type="number"] { width: 6.8em; }
#min-ministry, #min-series { max-width: 38em; }

/* Comparison overlay checkboxes styled as clean Material chips */
.controls > label {
  display: inline-flex;
  align-items: center;
  gap: 0.4em;
  margin: 0;
  padding: 0.36em 0.72em;
  border: 1px solid var(--g-border);
  border-radius: 8px;
  background: #fff;
  color: #3c4043;
  font-size: 0.84em;
  font-weight: 500;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease;
}

.controls > label:hover {
  background: #f1f3f4;
}

.controls > label:has(input:checked) {
  background: var(--g-blue-tint);
  border-color: #aecbfa;
  color: var(--g-blue-text);
}

button {
  margin-left: 0;
  padding: 0.52em 1.25em;
  border: none;
  border-radius: 9999px;
  background: var(--g-blue);
  color: #fff;
  font-size: 0.88em;
  font-weight: 500;
  cursor: pointer;
  transition: background-color 0.15s ease, box-shadow 0.15s ease;
}

button:hover {
  background: var(--g-blue-hover);
  box-shadow: 0 1px 3px rgba(26, 115, 232, 0.32);
}

.note {
  color: var(--g-text-sub);
  font-size: 0.86em;
  margin: 0.45em 0;
}

.warn {
  color: #c5221f;
  font-weight: 600;
}

canvas {
  width: 100%;
  height: 440px;
  border: 1px solid var(--g-border-soft);
  border-radius: 12px;
  display: block;
  background: #fff;
  direction: ltr;
}

.legend {
  font-size: 0.88em;
  margin: 0.65em 0 0.2em;
  color: #3c4043;
}

.readout {
  min-height: 1.5em;
  font-size: 0.92em;
  font-weight: 500;
  color: var(--g-text);
  margin: 0.3em 0;
}


.chart-tooltip {
  position: absolute; pointer-events: none; z-index: 30;
  background: rgba(32,33,36,0.94); color: #e8eaed;
  border-radius: 8px; padding: 6px 10px; font-size: 12.5px;
  line-height: 1.45; max-width: 420px; white-space: pre-line;
  box-shadow: 0 2px 8px rgba(0,0,0,0.35); display: none;
}

.g-table-wrap {
  overflow-x: auto;
  border-radius: 12px;
  border: 1px solid var(--g-border-soft);
}

table {
  border-collapse: collapse;
  width: 100%;
  font-size: 0.88em;
  background: #fff;
}

th, td {
  border: none;
  border-bottom: 1px solid #eef0f3;
  padding: 0.62em 0.85em;
  text-align: left;
  vertical-align: top;
}

th {
  background: #f8f9fa;
  color: var(--g-text-sub);
  font-weight: 600;
  font-size: 0.84em;
  white-space: nowrap;
}

tr:hover td {
  background: #f8fbff;
}

td.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
  font-weight: 500;
}

td a {
  color: var(--g-blue);
  text-decoration: none;
}

td a:hover {
  text-decoration: underline;
}

/* Search panel (Google Search inspired) */
.g-search-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 0.65em 0.85em;
  align-items: center;
  margin: 0.75em 0;
}

.g-search-bar label {
  display: inline-flex;
  align-items: center;
  gap: 0.4em;
  margin: 0;
  font-size: 0.88em;
  color: var(--g-text-sub);
}

#sq {
  min-width: 260px;
  max-width: 100%;
  border-radius: 9999px;
  padding: 0.58em 1.1em;
}

.hit {
  background: #fff;
  border: 1px solid var(--g-border-soft);
  border-radius: 12px;
  padding: 0.85em 1.1em;
  margin: 0.65em 0;
  box-shadow: 0 1px 2px rgba(60, 64, 67, 0.04);
}

.hit a {
  color: #1a0dab;
  font-weight: 500;
  text-decoration: none;
}

.hit a:hover {
  text-decoration: underline;
}

.meta {
  color: var(--g-text-sub);
  font-size: 0.82em;
}

.badge {
  display: inline-block;
  padding: 0.12em 0.6em;
  border-radius: 9999px;
  font-size: 0.76em;
  font-weight: 600;
  margin-left: 0.45em;
  vertical-align: middle;
}

.badge-cat { background: var(--g-cat-bg); color: var(--g-cat-text); }
.badge-fts { background: var(--g-green-bg); color: var(--g-green-text); }
.snippet { color: #3c4043; font-size: 0.9em; margin-top: 0.25em; }
mark { background: #fef08a; border-radius: 3px; padding: 0 2px; }

/* RTL Support for Arabic / Hebrew */
[dir="rtl"] .controls,
[dir="rtl"] .tabs,
[dir="rtl"] .g-topbar,
[dir="rtl"] .g-search-bar {
  flex-direction: row-reverse;
}
[dir="rtl"] .badge { margin-left: 0; margin-right: 0.45em; }

/* Dark Mode (Google Material 3 dark palette) */
.theme-toggle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.35em;
  padding: 0.38em 0.78em;
  border: 1px solid var(--g-border);
  border-radius: 9999px;
  background: var(--g-card);
  color: var(--g-text);
  font-size: 0.85em;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition: background-color 0.15s ease, border-color 0.15s ease;
}
.theme-toggle:hover {
  background: #f1f3f4;
  box-shadow: none;
}

[data-theme="dark"] {
  --g-blue: #8ab4f8;
  --g-blue-hover: #aecbfa;
  --g-blue-tint: rgba(138, 180, 248, 0.16);
  --g-blue-text: #8ab4f8;
  --g-surface: #131314;
  --g-surface-2: #1e1f20;
  --g-card: #1e1f20;
  --g-border: #3c4043;
  --g-border-soft: #303134;
  --g-text: #e8eaed;
  --g-text-sub: #9aa0a6;
  --g-green-bg: rgba(129, 201, 149, 0.18);
  --g-green-text: #81c995;
  --g-cat-bg: rgba(120, 217, 236, 0.18);
  --g-cat-text: #78d9ec;
  --g-shadow: 0 1px 3px rgba(0, 0, 0, 0.45);
  --g-shadow-hover: 0 2px 6px rgba(0, 0, 0, 0.6);
  color-scheme: dark;
}

[data-theme="dark"] .g-header {
  background: rgba(19, 19, 20, 0.94);
}
[data-theme="dark"] .g-source-strip {
  border-color: #303134;
}
[data-theme="dark"] .g-source-strip .note {
  color: #c4c7c5;
}
[data-theme="dark"] .tabs button:hover,
[data-theme="dark"] .theme-toggle:hover,
[data-theme="dark"] .controls > label:hover {
  background: #28292a;
}
[data-theme="dark"] #lang-select,
[data-theme="dark"] select,
[data-theme="dark"] input[type="number"],
[data-theme="dark"] input[type="text"],
[data-theme="dark"] .controls > label,
[data-theme="dark"] table,
[data-theme="dark"] .hit {
  background: #202124;
  color: var(--g-text);
  border-color: var(--g-border);
}
[data-theme="dark"] .controls > label:has(input:checked) {
  background: var(--g-blue-tint);
  border-color: rgba(138, 180, 248, 0.45);
  color: var(--g-blue-text);
}
[data-theme="dark"] th {
  background: #28292a;
  color: #bdc1c6;
}
[data-theme="dark"] th,
[data-theme="dark"] td {
  border-bottom-color: #303134;
}
[data-theme="dark"] tr:hover td {
  background: #28292a;
}
[data-theme="dark"] .controls + .controls {
  border-top-color: #303134;
}
[data-theme="dark"] button:not(.tabs button):not(.theme-toggle) {
  color: #202124;
}
[data-theme="dark"] .legend,
[data-theme="dark"] .snippet {
  color: #bdc1c6;
}
[data-theme="dark"] .hit a {
  color: #8ab4f8;
}
[data-theme="dark"] canvas {
  background: #202124;
  border-color: #3c4043;
}
[data-theme="dark"] mark {
  background: rgba(253, 214, 99, 0.35);
  color: #fef7e0;
}

@media (max-width: 640px) {
  .g-card { padding: 0.85em 0.9em; border-radius: 12px; }
  canvas { height: 320px; }
  #sq { width: 100%; min-width: 0; }
}
</style>

</head>
<body>
<header class="g-header">
  <div class="g-header-inner">
    <div class="g-topbar">
      <div class="g-brand">
        <div class="g-brand-icon" aria-hidden="true">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
            <rect x="3" y="13" width="4" height="8" rx="1.5" fill="#1a73e8"/>
            <rect x="10" y="8" width="4" height="13" rx="1.5" fill="#34a853"/>
            <rect x="17" y="4" width="4" height="17" rx="1.5" fill="#fbbc04"/>
            <circle cx="5" cy="9" r="2" fill="#ea4335"/>
          </svg>
        </div>
        <h1 data-i18n="h1">財務省データ検索</h1>
      </div>
      <div class="langbar">
        <button id="theme-toggle" class="theme-toggle" type="button" aria-label="ライト／ダークモード切替" data-i18n-aria="theme_toggle_aria">
          <span id="theme-icon" aria-hidden="true">🌙</span>
          <span id="theme-label" data-i18n="theme_dark">ダーク</span>
        </button>
        <label for="lang-select" data-i18n="language">言語</label>
        <select id="lang-select"></select>
      </div>
    </div>

    <div class="tabs" role="tablist">
      <button id="tabbtn-doc" class="active" data-i18n="tab_doc">資料別</button>
      <button id="tabbtn-min" data-i18n="tab_min">省庁別</button>
      <button id="tabbtn-search" data-i18n="tab_search">検索</button>
    </div>
  </div>
</header>

<main class="g-main">
  <div class="g-source-strip">
    <p class="note" id="source-note"></p>
  </div>

  <section id="panel-doc" class="panel active">
    <div class="g-card">
      <div class="controls">
        <div class="field"><span data-i18n="category">大分類</span><select id="doc-category"></select></div>
        <div class="field"><span data-i18n="series">系列（資料）</span><select id="doc-series"></select></div>
        <div class="field"><span data-i18n="revision">区分</span><select id="doc-revision"></select></div>
        <div class="field" id="doc-account-field" style="display:none"><span data-i18n="account">会計</span><select id="doc-account"></select></div>
        <div class="field"><span data-i18n="item">項目</span><select id="doc-keyword"></select></div>
        <div class="field" id="doc-region-field" style="display:none"><span data-i18n="region">地域・国</span><select id="doc-region"></select></div>
        <div class="field"><span data-i18n="start_year">開始年度</span><input type="number" id="doc-y0"></div>
        <div class="field"><span data-i18n="end_year">終了年度</span><input type="number" id="doc-y1"></div>
        <button id="doc-csv" data-i18n="csv_download">CSVダウンロード</button>
      </div>
      <p class="note" id="doc-catnote"></p>
      <p class="note" id="doc-loading"></p>
      <div class="controls">
        <div class="field"><span data-i18n="chart_type">グラフ形式</span><select id="doc-type">
          <option value="auto" data-i18n="type_auto">自動</option>
          <option value="line" data-i18n="type_line">折れ線</option>
          <option value="bar" data-i18n="type_bar">棒</option>
          <option value="stacked" data-i18n="type_stacked">積み上げ（構成項目）</option>
          <option value="log" data-i18n="type_log">対数折れ線</option>
        </select></div>
        <label><input type="checkbox" id="doc-ratio-nom"> <span data-i18n="ratio_nom">名目GDP比</span></label>
        <label><input type="checkbox" id="doc-ratio-real"> <span data-i18n="ratio_real">実質GDP比</span></label>
        <label><input type="checkbox" id="doc-gdp-nom"> <span data-i18n="gdp_nom">名目GDP額面</span></label>
        <label><input type="checkbox" id="doc-gdp-real"> <span data-i18n="gdp_real">実質GDP額面（2020年価格・連鎖価格表示）</span></label>
        <label><input type="checkbox" id="doc-gdp-growth"> <span data-i18n="gdp_growth">実質GDP成長率（前年度比%）</span></label>
        <label><input type="checkbox" id="doc-minwage"> <span data-i18n="minwage">東京最低賃金</span></label>
        <label><input type="checkbox" id="doc-median"> <span data-i18n="median">厚労省の所定内給与中位数（月額、賞与・残業除く）</span></label>
      </div>
    </div>

    <div class="g-card">
      <canvas id="doc-chart"></canvas>
      <div id="doc-legend" class="legend"></div>
      <p class="readout" id="doc-readout"></p>
      <p class="note" id="doc-refnote"></p>
      <p class="note" data-i18n="chart_note_doc"></p>
    </div>

    <div class="g-card">
      <div class="g-table-wrap">
        <table id="doc-points"><thead><tr>
          <th data-i18n="th_year">年度</th><th data-i18n="th_value">値</th><th data-i18n="th_raw">原表記</th><th data-i18n="th_source">出典（文書名・ページ）</th>
        </tr></thead><tbody></tbody></table>
      </div>
    </div>
  </section>

  <section id="panel-min" class="panel">
    <div class="g-card" style="padding:0.75em 1.2em">
      <div class="controls" style="margin:0">
        <div class="field" style="min-width:280px">
          <span data-i18n="km_mode_label">何を見ますか（省庁別タブ）</span>
          <select id="min-view-mode">
            <option value="series" data-i18n="km_mode_series">省庁ごとの総額の年度推移</option>
            <option value="kamoku" data-i18n="km_mode_kamoku">予算の中身の内訳（部局・外局ごと、項・目レベル）</option>
          </select>
        </div>
        <span class="note" style="margin:0" data-i18n="km_mode_note">「総額の推移」は省庁全体の金額、「予算の中身の内訳」はその金額が何に使われるかの明細です。</span>
      </div>
    </div>

    <div id="min-mode-series">
    <div class="g-card">
      <div class="controls">
        <div class="field"><span data-i18n="ministry_label">省庁・所管（現行／旧／その他）</span><select id="min-ministry"></select></div>
        <div class="field"><span data-i18n="bureau_label">部局・外局</span><select id="min-bureau"></select></div>
        <div class="field"><span data-i18n="breakdown_label">内訳項目（資料・区分別）</span><select id="min-series"></select></div>
        <div class="field"><span data-i18n="start_year">開始年度</span><input type="number" id="min-y0"></div>
        <div class="field"><span data-i18n="end_year">終了年度</span><input type="number" id="min-y1"></div>
        <button id="min-csv" data-i18n="csv_download">CSVダウンロード</button>
      </div>
      <div class="controls">
        <div class="field"><span data-i18n="chart_type">グラフ形式</span><select id="min-type">
          <option value="auto" data-i18n="type_auto">自動</option>
          <option value="line" data-i18n="type_line">折れ線</option>
          <option value="bar" data-i18n="type_bar">棒</option>
          <option value="stacked" data-i18n="type_stacked">積み上げ（構成項目）</option>
          <option value="log" data-i18n="type_log">対数折れ線</option>
        </select></div>
        <label><input type="checkbox" id="min-ratio-nom"> <span data-i18n="ratio_nom">名目GDP比</span></label>
        <label><input type="checkbox" id="min-ratio-real"> <span data-i18n="ratio_real">実質GDP比</span></label>
        <label><input type="checkbox" id="min-gdp-nom"> <span data-i18n="gdp_nom">名目GDP額面</span></label>
        <label><input type="checkbox" id="min-gdp-real"> <span data-i18n="gdp_real">実質GDP額面（2020年価格・連鎖価格表示）</span></label>
        <label><input type="checkbox" id="min-gdp-growth"> <span data-i18n="gdp_growth">実質GDP成長率（前年度比%）</span></label>
        <label><input type="checkbox" id="min-minwage"> <span data-i18n="minwage">東京最低賃金</span></label>
        <label><input type="checkbox" id="min-median"> <span data-i18n="median">厚労省の所定内給与中位数（月額、賞与・残業除く）</span></label>
      </div>
      <p class="note" id="min-loading"></p>
    </div>

    <div class="g-card">
      <canvas id="min-chart"></canvas>
      <div id="min-legend" class="legend"></div>
      <p class="readout" id="min-readout"></p>
      <p class="note" id="min-refnote"></p>
      <p class="note" data-i18n="chart_note_min1"></p>
      <p class="note" data-i18n="chart_note_min2"></p>
    </div>

    <div class="g-card">
      <div class="g-table-wrap">
        <table id="min-points"><thead><tr>
          <th data-i18n="th_year">年度</th><th data-i18n="th_value">値</th><th data-i18n="th_raw">原表記</th><th data-i18n="th_source">出典（文書名・ページ）</th>
        </tr></thead><tbody></tbody></table>
      </div>
    </div>
    </div>

    <div id="min-mode-kamoku" style="display:none">
      <div class="g-card">
        <div class="controls">
          <div class="field"><span data-i18n="km_file_label">歳入・歳出のどちらを見ますか</span><select id="km-file"><option value="__primary__" data-i18n="km_file_primary">歳出のみ（使い道の内訳）</option><option value="DL11001a.csv" data-i18n="km_file_revenue">歳入のみ（収入の内訳）</option><option value="" data-i18n="km_file_all">歳入・歳出の両方</option></select></div>
          <div class="field"><span data-i18n="km_agency_label">省庁で絞り込む</span><select id="km-agency"><option value="" data-i18n="all">すべて</option></select></div>
          <div class="field"><span data-i18n="km_org_type_label">本省の部局か、外局か</span><select id="km-org-type">
            <option value="" data-i18n="all">すべて</option>
            <option value="内部部局" data-i18n="km_org_internal">内部部局</option>
            <option value="内部部局・官房" data-i18n="km_org_internal_secretariat">内部部局・官房</option>
            <option value="外局" data-i18n="km_org_external">外局</option>
            <option value="特別の機関" data-i18n="km_org_special">特別の機関</option>
            <option value="その他" data-i18n="km_org_other">その他</option>
          </select></div>
          <div class="field"><span data-i18n="km_org_label">部局・外局名（例：国税庁、金融庁）</span><select id="km-org"><option value="" data-i18n="all">すべて</option></select></div>
          <div class="field"><span data-i18n="km_keyword_label">使い道の名前で検索（項・目・事業名）</span><input type="text" id="km-q" data-i18n-ph="km_keyword_ph" placeholder="例：税務、金融監督、給与"></div>
          <div class="field"><span data-i18n="chart_type">グラフ形式</span><select id="km-type">
            <option value="auto" data-i18n="type_auto">自動</option>
            <option value="line" data-i18n="type_line">折れ線</option>
            <option value="bar" data-i18n="type_bar">棒</option>
            <option value="stacked" data-i18n="type_stacked">積み上げ（構成項目）</option>
            <option value="log" data-i18n="type_log">対数折れ線</option>
          </select></div>
          <button id="km-csv" type="button" data-i18n="csv_download">CSVダウンロード</button>
        </div>
        <p class="note" data-i18n="km_note">予算書の歳出明細です。省庁（所管）→部局・外局（組織）→項→目の順に細かくなります。例えば財務省→国税庁→徴税費のように、省庁の予算が何にいくら使われるかを年度ごとに比べられます。出典：一般会計予算書（FY1971–FY2026）。</p>
        <p class="note" id="km-status" data-i18n="km_status_initial">「予算の中身の内訳」を選ぶと明細データを読み込みます。</p>
        <div class="controls" id="km-summary" style="gap:1.5em;font-size:0.9em;border-top:1px solid #eef0f3;padding-top:0.7em;margin-top:0.5em">
          <span><span data-i18n="km_match_count_label">一致件数: </span><strong id="km-count">0</strong> <span data-i18n="km_count_unit">件</span></span>
          <span><span data-i18n="km_total_label">合計要求・予算額: </span><strong id="km-total">0</strong> <span data-i18n="km_unit_thousand_yen">千円</span></span>
        </div>
      </div>

      <div class="g-card">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.5em;margin-bottom:0.5em">
          <strong id="km-chart-title" style="font-size:0.95em" data-i18n="km_chart_title">上位12項目の年度推移</strong>
          <span class="note" id="km-bar-legend" style="margin:0;display:none">
            <span style="display:inline-block;width:10px;height:10px;background:#1a73e8;border-radius:2px;margin-right:4px"></span><span data-i18n="km_legend_amount">本年度額</span>
            <span style="display:inline-block;width:10px;height:10px;background:#9aa0a6;border-radius:2px;margin:0 4px 0 10px"></span><span data-i18n="km_legend_prev">前年度額</span>
          </span>
        </div>
        <canvas id="km-chart" style="height:360px"></canvas>
      </div>

      <div class="g-card">
        <div class="g-table-wrap">
          <table id="km-table">
            <thead>
              <tr>
                <th data-i18n="km_th_agency">所管</th>
                <th data-i18n="km_th_org">組織</th>
                <th data-i18n="km_th_type">種別</th>
                <th data-i18n="km_th_kou">項</th>
                <th data-i18n="km_th_moku">目</th>
                <th data-i18n="km_th_detail">目の細分・事業名</th>
                <th class="num" data-i18n="km_th_amount">本年度額（千円）</th>
                <th class="num" data-i18n="km_th_prev">前年度額（千円）</th>
                <th class="num" data-i18n="km_th_change">増減率</th>
                <th data-i18n="km_th_source">出典</th>
              </tr>
            </thead>
            <tbody></tbody>
          </table>
        </div>
        <p class="note" id="km-note" style="margin-top:0.6em"></p>
      </div>
    </div>
  </section>

  <section id="panel-search" class="panel">
    <div class="g-card">
      <p class="note"><span data-i18n="search_note"></span> <span class="badge badge-cat" data-i18n="badge_cat">カタログ一致</span>／<span class="badge badge-fts" data-i18n="badge_fts">全文一致</span></p>
      <p id="search-status" class="note" data-i18n="search_loading">カタログと全文検索インデックスを読み込み中…</p>
      <div class="g-search-bar">
        <label><span data-i18n="keyword">キーワード</span> <input type="text" id="sq" size="32" data-i18n-ph="keyword_placeholder" placeholder="例：税制改正 予算"></label>
        <label><span data-i18n="doc_type">種別</span> <select id="sty">
          <option value="" data-i18n="all">すべて</option>
          <option value="pdf">PDF</option>
          <option value="sheet" data-i18n="spreadsheet">スプレッドシート</option>
        </select></label>
        <label><span data-i18n="host">ホスト</span> <select id="shost"><option value="" data-i18n="all">すべて</option></select></label>
        <button id="ssearch" data-i18n="search_btn">検索</button>
      </div>
      <p id="search-hits" class="note"></p>
    </div>
    <div id="search-results"></div>
  </section>

</main>

<script>
"use strict";
const SERIES = [];  // filled by lazy shard loading (data/*.json)
const MANIFEST = __MANIFEST_JSON__;
const REFERENCE = __REFERENCE_JSON__;
const CATEGORIES = __CATEGORIES_JSON__;
const CATEGORY_MAP = __CATEGORY_MAP_JSON__;
const CATEGORY_META = __CATEGORY_META_JSON__;
const I18N = __I18N_JSON__;
const LABEL_I18N = __LABEL_I18N_JSON__;
const AS_OF = "__AS_OF__";
/* ---------- i18n: UI strings in 15 languages ---------- */
// UI text is fully translated (i18n.json, embedded). Data labels
// (series, revisions, items, ministries, regions, chart labels) are
// compositionally translated via LABEL_I18N (label_glossary.json).
// Choice persists in localStorage and the
// ?lang= URL parameter; ar/he set dir=rtl (canvas stays LTR).
const LANGS = [["ja","日本語"],["en","English"],["zh","中文"],["es","Español"],
  ["ru","Русский"],["fr","Français"],["de","Deutsch"],["it","Italiano"],
  ["id","Bahasa Indonesia"],["ar","العربية"],["pt","Português"],
  ["hi","हिन्दी"],["ko","한국어"],["th","ไทย"],["he","עברית"]];
const LOCALES = {ja:"ja-JP",en:"en-US",zh:"zh-CN",es:"es-ES",ru:"ru-RU",
  fr:"fr-FR",de:"de-DE",it:"it-IT",id:"id-ID",ar:"ar-EG",pt:"pt-PT",
  hi:"hi-IN",ko:"ko-KR",th:"th-TH",he:"he-IL"};
let LANG = "ja";
try {
  const q = new URLSearchParams(location.search).get("lang");
  const saved = localStorage.getItem("mof-lang");
  if (I18N[q]) LANG = q; else if (I18N[saved]) LANG = saved;
} catch (e) { /* file:// or node test harness */ }
const t = (key, vars) => {
  let str = (I18N[LANG] && I18N[LANG][key]) || I18N.ja[key] || key;
  if (vars) for (const k in vars) str = str.split("{" + k + "}").join(vars[k]);
  return str;
};
// Exposed for later scripts (theme/kamoku/features) that are not part
// of this script's lexical scope: live t() + current language.
window.MOF_I18N = {t: t, get lang() { return LANG; },
  get locale() { return LOCALES[LANG] || "ja-JP"; }};
const fmtNum = (v, opts) => v.toLocaleString(LOCALES[LANG] || "ja-JP", opts);
const CAT_KEYS = {"一般会計":"cat_general","特別会計":"cat_special",
  "政府関係機関":"cat_govorg","純計・全体":"cat_net","国有財産":"cat_property",
  "国債・債務・国庫":"cat_bonds","国際収支・対外資産":"cat_bop",
  "税収・租税":"cat_tax","国の財務書類":"cat_fs",
  "財政投融資・地方財政":"cat_filp","その他統計":"cat_other"};
const catLabel = c => CAT_KEYS[c] ? t(CAT_KEYS[c]) : c;
// Data-label translation: LABEL_I18N (label_glossary.json) maps
// Japanese label components (revisions, fiscal terms, account and
// ministry names, countries/regions, expense categories) to each
// language. trLabel does longest-match compositional replacement, so
// series names, item names, revisions and chart/legend labels are
// translated as far as the glossary covers their components; any
// uncovered specific fragment stays Japanese (coverage measured in
// the report). Exact whole-label entries win first.
const labelDicts = {};  // lang -> {dict, re}, built lazily on switch
function labelDict() {
  if (!labelDicts[LANG]) {
    const dict = (LABEL_I18N && LABEL_I18N[LANG]) || {};
    const keys = Object.keys(dict).sort((a, b) => b.length - a.length);
    labelDicts[LANG] = {dict, re: keys.length ? new RegExp(
      keys.map(k => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|"),
      "g") : null};
  }
  return labelDicts[LANG];
}
const trCache = new Map();
const trLabel = s => {
  if (LANG === "ja" || !s) return s;
  const src = String(s);
  const cacheKey = LANG + "\t" + src;
  if (trCache.has(cacheKey)) return trCache.get(cacheKey);
  const {dict: LABEL_DICT, re: LABEL_RE} = labelDict();
  let out;
  if (LABEL_DICT[src]) out = LABEL_DICT[src];
  else {
    // Structural patterns first (glossary would consume their parts).
    out = src
      .replace(/財政統計第(\d+)表/g, (m, n) =>
        (LABEL_DICT["財政統計"] || "財政統計") + " No. " + n)
      .replace(/月報(\d+)号/g, (m, n) =>
        (LABEL_DICT["月報"] || "月報") + " No. " + n)
      .replace(/（同名(\d+)）/g, " ($1)")
      .replace(/（その(\d+)）/g, " ($1)")
      .replace(/令和(\d+)年度/g, (m, n) => "FY" + (2018 + +n))
      .replace(/平成(\d+)年度/g, (m, n) => "FY" + (1988 + +n))
      .replace(/昭和(\d+)年度/g, (m, n) => "FY" + (1925 + +n))
      .replace(/令和(\d+)年/g, (m, n) => String(2018 + +n))
      .replace(/平成(\d+)年/g, (m, n) => String(1988 + +n))
      .replace(/昭和(\d+)年/g, (m, n) => String(1925 + +n));
    if (LABEL_RE) out = out.replace(LABEL_RE, m => LABEL_DICT[m]);
  }
  trCache.set(cacheKey, out);
  return out;
};
const ministryLabel = m => LANG === "ja" ? m : trLabel(m);
window.MOF_I18N.trLabel = trLabel;

/*PURE-BEGIN*/
/* Pure data logic (no DOM): data indexing, 大分類 cascade entries with
   地域・国 / 会計 parsing, composition detection, secondary-axis series,
   and the 省庁別 grouping. The UI-lane test extracts this block together
   with the embedded data consts above and enumerates it under node. */

/* ---------- data indexing ---------- */
// indicator key: series \t keyword \t revision -> points sorted by year
let indicators = new Map();  // rebuilt by rebuildIndex() after shard loads
// Monthly points encode y as YYYYMM; annual points as YYYY.
const fmtYear = y => y >= 100000
  ? `${Math.floor(y / 100)}/${String(y % 100).padStart(2, "0")}` : String(y);
function rangeText(y0, y1, n) {
  const range = `${fmtYear(y0)}–${fmtYear(y1)}`;
  const years = (y0 >= 100000 || y1 >= 100000) ? range
    : t("fiscal_years", {range});
  return `${years}・${t("points", {n: fmtNum(n)})}`;
}
const rangeLabel = pts =>
  rangeText(pts[0].y, pts[pts.length - 1].y, pts.length);
// Label for a set of cascade entries: total points and overall year span.
function entriesRangeLabel(entries) {
  let y0 = Infinity, y1 = -Infinity, n = 0;
  for (const e of entries) for (const p of e.pts) {
    if (p.y < y0) y0 = p.y;
    if (p.y > y1) y1 = p.y;
    n++;
  }
  return n ? rangeText(y0, y1, n) : t("points", {n: 0});
}

/* ---------- nice-number ticks ---------- */
// 1/2/5 x 10^n step aiming for ~target intervals; ticks aligned to step.
function niceTicks(lo, hi, target) {
  if (!(hi > lo)) { hi = lo + 1; }
  const raw = (hi - lo) / target;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  let step = 10 * mag, best = Infinity;
  for (const m of [1, 2, 5, 10]) {
    const d = Math.abs(Math.log(m * mag / raw));
    if (d < best) { best = d; step = m * mag; }
  }
  const start = Math.floor(lo / step + 1e-9) * step;
  const end = Math.ceil(hi / step - 1e-9) * step;
  const ticks = [];
  for (let v = start; v <= end + step * 1e-9; v += step)
    ticks.push(Math.round(v / step) * step + 0);  // +0 kills -0
  return {step, ticks};
}
function fmtTick(v, step) {
  const dec = Math.max(0, -Math.floor(Math.log10(step)));
  return v.toLocaleString(LOCALES[LANG],
    {minimumFractionDigits: dec, maximumFractionDigits: dec});
}
/*CHART-PURE-BEGIN*/
/* ---------- axis unit auto-scaling / chart-type resolution ---------- */
// Tick unit chosen from the tick STEP in yen: the largest unit not
// larger than the step. A 0.05兆円 step therefore renders in 億円
// (500億円刻み) instead of 0.05兆円; a 5兆円 step stays in 兆円.
const YEN_UNITS = [
  {scale: 1e12, key: "unit_trillion"}, {scale: 1e8, key: "unit_100m"},
  {scale: 1e6, key: "unit_million"}, {scale: 1e4, key: "unit_10k"},
  {scale: 1, key: "unit_yen"},
].map(u => ({...u, get label() { return t(u.key); }}));
function chooseUnit(stepYen) {
  const st = Math.abs(stepYen);
  for (const u of YEN_UNITS) if (st >= u.scale * 0.999999) return u;
  return YEN_UNITS[YEN_UNITS.length - 1];
}
// Unit for a single amount (table/hover): largest unit not larger
// than the amount itself, so 0.3兆円 -> 3,000億円, 3兆円 -> 3兆円.
function unitForAmount(yen) {
  const a = Math.abs(yen);
  for (const u of YEN_UNITS) if (a >= u.scale) return u;
  return YEN_UNITS[YEN_UNITS.length - 1];
}
function fmtScaled(v, step) {
  const dec = step >= 1 ? 0
    : Math.min(4, Math.max(0, -Math.floor(Math.log10(step))));
  return v.toLocaleString(LOCALES[LANG],
    {minimumFractionDigits: dec, maximumFractionDigits: dec});
}
function fmtAxisTick(vYen, stepYen, unit) {
  return fmtScaled(vYen / unit.scale, stepYen / unit.scale);
}
function fmtYen(yen) {
  if (!isFinite(yen)) return "—";
  if (yen === 0) return "0" + t("unit_yen");
  const u = unitForAmount(yen);
  const v = yen / u.scale;
  const dec = Math.abs(v) >= 1000 ? 0 : Math.abs(v) >= 100 ? 1
    : Math.abs(v) >= 10 ? 2 : 3;
  return v.toLocaleString(LOCALES[LANG],
    {minimumFractionDigits: 0, maximumFractionDigits: dec}) + u.label;
}
// Observation interval of a series: median gap between consecutive
// x positions. A 5-yearly table has interval 5, not 4 missing years.
function medianGap(xs) {
  if (xs.length < 2) return 0;
  const gaps = [];
  for (let i = 1; i < xs.length; i++) gaps.push(xs[i] - xs[i - 1]);
  gaps.sort((a, b) => a - b);
  return gaps[Math.floor((gaps.length - 1) / 2)];  // lower median
}
// Break a line only across a gap clearly wider than the series' own
// observation interval (annual: >1.01yr when yearly; 5-yearly: >7.5yr).
// This is the fix for "折れ線を選択しても線が表示されない": sparse
// series (182 indicators have every gap >1yr) previously had every
// segment suppressed by a fixed 1.01yr limit, leaving only dots.
function gapLimitFor(xs, monthly) {
  const base = monthly ? 0.26 : 1.01;
  return Math.max(base, medianGap(xs) * 1.5);
}
// Explicit user selection is always honoured; 自動 only resolves when
// requested. The two impossible cases fall back to line WITH a note:
// stacked without identifiable components, log with no positive value.
function resolveChartType(requested, pts, comps) {
  if (requested === "auto") return {type: autoType(pts, comps), fallback: false};
  if (requested === "stacked" && !comps) return {type: "line", fallback: true};
  if (requested === "log" && !pts.some(p => p.v > 0))
    return {type: "line", fallback: true};
  return {type: requested, fallback: false};
}
// Clamp a bar rectangle into the plot rectangle (nothing overflows).
function clampRect(x, y, w, h, plot) {
  const x0 = Math.max(plot.x, Math.min(x, plot.x + plot.w));
  const x1 = Math.max(plot.x, Math.min(x + w, plot.x + plot.w));
  const y0 = Math.max(plot.y, Math.min(y, plot.y + plot.h));
  const y1 = Math.max(plot.y, Math.min(y + h, plot.y + plot.h));
  return {x: x0, y: y0, w: Math.max(0, x1 - x0), h: Math.max(0, y1 - y0)};
}
// Axis sides: primary series LEFT; every overlay family RIGHT on its
// own scale (GDP額面 included) so no overlay squashes the series.
function overlayAxisSides() {
  return {main: "left", gdp: "right", pct: "right",
          gdpGrowth: "right", wageHour: "right", wageMonth: "right"};
}
/*CHART-PURE-END*/
function yearTicks(yMin, yMax, maxLabels) {
  const span = Math.max(1, yMax - yMin);
  let step = 1;
  for (const s of [1, 2, 5, 10, 20, 50]) { step = s; if (span / s <= maxLabels) break; }
  const ticks = [];
  for (let y = Math.ceil(yMin / step) * step; y <= yMax; y += step) ticks.push(y);
  if (!ticks.length) ticks.push(yMin);
  return ticks;
}

/* ---------- external reference data (reference_data.json) ---------- */
// REFERENCE is embedded by the generator from reference_data.json.
// External sources (Cabinet Office / MHLW), cited separately from MOF PDL1.0.
const refVal = (name, year) => {
  const s = REFERENCE.series[name];
  if (!s) return null;
  const v = s.values[String(year)];
  return v === undefined ? null : v;
};
const refBreakPairs = name =>
  ((REFERENCE.series[name] || {}).breaks || []).map(b => b.between);
// Ratio of an annual point to fiscal-year GDP, in %. Monthly points
// (y = YYYYMM) have no fiscal-year GDP counterpart: return null (gap).
function ratioPct(p, name) {
  if (p.y >= 100000) return null;
  const g = refVal(name, p.y);  // GDP stored in trillion yen
  return g ? p.v / (g * 1e12) * 100 : null;
}
const PALETTE = ["#1a73e8", "#ea4335", "#34a853", "#fbbc04", "#9334e6", "#12b5cb", "#fa7b17", "#e52592", "#4285f4", "#00897b", "#a142f4", "#188038", "#c5221f", "#1967d2", "#e37400", "#7627bb", "#007b83", "#b80672", "#3c4043", "#80868b"];

/* ---------- composition-group detection for stacked charts ---------- */
// Components = sibling keywords of the selected keyword within the same
// series+revision (same parent prefix before ':' and same depth), minus
// aggregate keywords （合計・小計・総計・純計・うち…・差額・純債務） so a
// total and its parts are never stacked together (no double counting).
const AGG_RE = /合計|小計|総計|純計|差額|純債務|総額$|^うち|^新規国債$|一般会計/;
/* ---------- 純債務 sign convention ---------- */
// 純債務 items are stored as 負債-資産, so a positive value means the
// liabilities exceed the assets: 正=債務超過, 負=資産超過. Every surface
// (axis title, legend, hover, table header, CSV sign_convention column,
// notes) states this, and the original-notation triangle-minus marker
// is never shown for these items (displayRaw strips it; the stored
// value itself is already positive when in debt excess).
const isNetDebt = (seriesName, keyword) =>
  /純債務/.test(keyword || "") || /純債務/.test(seriesName || "");
const netDebtSign = () => t("net_debt_sign");
const displayRaw = p => isNetDebt(p.s, p.k)
  ? String(p.raw).replace(/\u25b2/g, "") : p.raw;
function componentsFor(s, r, selectedKw) {
  const kws = [...new Set(SERIES.filter(p => p.s === s && p.r === r)
                                .map(p => p.k))];
  const depth = k => (k.match(/[:：]/g) || []).length;
  const parent = k => {
    const m = k.match(/[:：]/);
    return m ? k.slice(0, m.index) : "";
  };
  const leaf = k => k.split(/[:：]/).pop();
  const siblings = kws.filter(k =>
    depth(k) === depth(selectedKw) && parent(k) === parent(selectedKw));
  // Groups containing an overlap adjustment （重複分） or a combined total
  // （国及び地方…） are not simple compositions: stacking would double count.
  if (siblings.some(k => /重複|及び/.test(leaf(k)))) return null;
  const cand = siblings.filter(k => !AGG_RE.test(leaf(k)));
  if (cand.length < 2 || cand.length > 20) return null;
  const comps = cand.sort().map(k => ({
    label: depth(k) ? k.slice(parent(k).length + 1) : k,
    keyword: k,
    pts: indicators.get([s, k, r].join("\t")) || [],
  })).filter(c => c.pts.length);
  if (comps.length < 2) return null;
  // Require some years where at least two components coexist, and mostly
  // non-negative values (a stack of signed balances is not a composition).
  const perYear = new Map();
  let neg = 0, tot = 0;
  for (const c of comps) for (const p of c.pts) {
    if (p.y < 100000) perYear.set(p.y, (perYear.get(p.y) || 0) + 1);
    tot++; if (p.v < 0) neg++;
  }
  const sharedYears = [...perYear.values()].filter(n => n >= 2).length;
  if (sharedYears < 2 || (tot && neg / tot > 0.2)) return null;
  // Numeric subtotal detection: drop a candidate whose value equals the
  // sum of the rest (a subtotal listed alongside its parts). A merely
  // dominant component (e.g. 借換債） is kept.
  const maps = comps.map(c => new Map(
    c.pts.filter(p => p.y < 100000).map(p => [p.y, p.v])));
  const keep = comps.filter((c, i) => {
    const ratios = [];
    for (const [y, v] of maps[i]) {
      let rest = 0, n = 0;
      maps.forEach((m, j) => { if (j !== i && m.has(y)) { rest += m.get(y); n++; } });
      if (n >= 2 && rest > 0 && v > 0) ratios.push(v / rest);
    }
    if (ratios.length < 3) return true;
    ratios.sort((a, b) => a - b);
    const med = ratios[Math.floor(ratios.length / 2)];
    return !(med >= 0.97 && med <= 1.03);
  });
  return keep.length >= 2 ? keep : null;
}
// Sensible default chart type by data kind (see laneB_report.md audit):
//   <=3 points (single-year breakdown) -> bar
//   monthly -> line; composition group -> stacked
//   very long span with huge growth, all positive -> log line
//   otherwise -> line
function autoType(pts, comps) {
  if (pts.length <= 3) return "bar";
  const monthly = pts.some(p => p.y >= 100000);
  if (monthly) return "line";
  if (comps) return "stacked";
  const ys = pts.map(p => p.y), vs = pts.map(p => p.v);
  if (Math.max(...ys) - Math.min(...ys) >= 80 && vs.every(v => v > 0) &&
      Math.max(...vs) / Math.min(...vs) >= 500) return "log";
  return "line";
}

/* ---------- 大分類 cascade: category / region / account parsing ---------- */
// 資料別 cascade: 大分類 -> 系列 -> 区分 -> 会計 (only when the series
// breaks down by special account) -> 項目 -> 地域・国 (only when the
// series breaks down by region/country). Every (series, keyword,
// revision) in the data maps to exactly one cascade entry, so no point
// becomes unselectable: parsing only splits the keyword for display,
// the original keyword is kept on the entry and used for lookup,
// stacked-component detection, CSV and source links.
//
// Region patterns (verified against extract_merged.tsv keywords):
//   地域別国際収支…: keyword = 地域:項目… (28 regions incl. 合計・（参考）,
//     e.g. アジア:経常収支:貿易・サービス収支）
//   地域別証券投資残高… / 地域別直接投資残高…:
//     keyword = 資産|負債:地域群[:国]:項目
//     (3 segments = region-group aggregate, e.g. 資産:アジア:証券投資;
//      4 segments = country, e.g. 資産:アジア:インド:証券投資）.
//     Region is shown as 地域群 or 地域群／国 so an aggregate and its
//     member countries are never conflated; item keeps 資産|負債：項目.
//   アメリカ合衆国/英国/ドイツ/フランス国際収支…: the country is in the
//     series name; region is that country, item is the keyword intact.
//   Anything else (incl. 国際収支総括…, whose keywords carry no region):
//     region = null, keyword intact, no 地域・国 pulldown.
// Account patterns (特別会計 category detail):
//   特別会計別… / 特別会計項別… series: keyword = 会計名:項目…
//     (第8表 short names e.g. 年金：歳入， 第9表 full names e.g.
//      年金特別会計：…, 第31/33表 e.g. エネルギー対策：…; aggregates such
//      as 合計・計 appear as their own 会計 option so nothing is hidden).
//   Single-account series whose name starts with the account name
//     (財政投融資特別会計投資勘定… etc.): account = that name (one
//     option), item = keyword intact. Captures containing ・/及
//     (一般・特別会計…) are not a single account and are excluded.
//   Other series (incl. 特別会計歳出主要経費別… expense breakdowns):
//     account = null, no 会計 pulldown.
const COUNTRY_SERIES_RE = /^(アメリカ合衆国|英国|ドイツ|フランス)国際収支/;
function parseEntry(s, k) {
  let region = null, account = null, item = k;
  const cm = s.match(COUNTRY_SERIES_RE);
  if (cm) {
    region = cm[1];
  } else if (/^地域別国際収支/.test(s)) {
    const i = k.search(/[:：]/);
    if (i > 0) { region = k.slice(0, i); item = k.slice(i + 1); }
  } else if (/^地域別(証券投資|直接投資)残高/.test(s)) {
    const seg = k.split(/[:：]/);
    if (seg.length >= 3 && (seg[0] === "資産" || seg[0] === "負債")) {
      if (seg.length === 3) {
        region = seg[1]; item = seg[0] + ":" + seg[2];
      } else {
        region = seg[1] + "／" + seg[2];
        item = seg[0] + ":" + seg.slice(3).join(":");
      }
    }
  }
  if (/^(特別会計別|特別会計項別)/.test(s)) {
    const i = k.search(/[:：]/);
    if (i > 0) { account = k.slice(0, i); item = k.slice(i + 1); }
  }
  if (account === null) {
    const am = s.match(/^(.+?特別会計)/);
    if (am && am[1].length > 4 && !/[・及]/.test(am[1])) account = am[1];
  }
  return {s, k, item, region, account};
}
// categoryOf: CATEGORY_MAP is resolved by the generator (fallback
// その他統計 already applied); the guard keeps the cascade total even
// if embedded data were hand-edited.
const categoryOf = s =>
  CATEGORIES.includes(CATEGORY_MAP[s]) ? CATEGORY_MAP[s] : "その他統計";
const seriesNames = Object.keys(MANIFEST.series)
  .sort((a, b) => a.localeCompare(b, "ja"));
const seriesByCategory = new Map(CATEGORIES.map(c =>
  [c, (MANIFEST.categories[c] || {series: []}).series]));
let ptsBySeries = new Map(seriesNames.map(s => [s, []]));
let entriesBySeriesRev = new Map();
const cascadeEntries = (s, r) => entriesBySeriesRev.get(s + "\t" + r) || [];
const revisionsOf = s =>
  [...new Set((ptsBySeries.get(s) || []).map(p => p.r))].sort();
// Distinct values of a field over entries, in Japanese collation order
// (numeric-aware so 02職員… sorts before 10…).
function distinctSorted(entries, field) {
  return [...new Set(entries.map(e => e[field]).filter(v => v !== null))]
    .sort((a, b) => a.localeCompare(b, "ja", {numeric: true}));
}

/* ---------- overlay series (GDP ratios / GDP levels / nominal wages) ---------- */
// Axis handling (user directive 2026-12-27): primary series LEFT;
// every overlay family RIGHT on its own scale, GDP額面 included, so
// neither the series nor GDP squashes the other. Right axes, in order:
//   gdp       GDP額面（名目・実質共有、単位は目盛りで自動切替）
//   pct       対GDP比（%）            名目GDP比・実質GDP比 (shared, both %)
//   gdpGrowth 実質GDP成長率（前年度比%） own % axis (not 対GDP比), 0 included
//   wageHour  東京最低賃金（円/時）    nominal yen/hour, own scale, min 0
//   wageMonth 厚労省の所定内給与中位数（円/月、賞与・残業除く）
//                                      nominal yen/month as published,
//                                      own scale, min 0
// Wage values are plotted at face value in yen (no index/rescaling):
// the two wage series differ by ~2 orders of magnitude (about
// 1,000円/時 vs 280,000円/月) and are therefore never put on one yen
// axis. Both wage axes start at exactly 0 (axis.min = 0, enforced in
// secondaryAxisDomain). All toggles together show at most 5 right
// axes (gdp / pct / gdpGrowth / wageHour / wageMonth), each titled
// and named in the legend, so no line's scale is ambiguous. Overlay
// lines cover the displayed year span only; missing years are gaps.
function secondarySeries(pts, view) {
  const series = [], axes = [];
  const annual = pts.filter(p => p.y < 100000);
  if (view.ratioNom || view.ratioReal)
    axes.push({id: "pct", title: t("axis_ratio"), color: "#5f6368",
               includeZero: true});
  if (view.ratioNom) series.push({
    label: t("ratio_nom"), color: "#fa7b17", axis: "pct", axisTitle: t("axis_ratio"),
    breaks: refBreakPairs("nominal_gdp"),
    data: annual.map(p => ({y: p.y, v: ratioPct(p, "nominal_gdp")}))
                .filter(d => d.v !== null),
  });
  if (view.ratioReal) series.push({
    label: t("ratio_real"), color: "#9334e6", axis: "pct", axisTitle: t("axis_ratio"),
    breaks: refBreakPairs("real_gdp"),
    data: annual.map(p => ({y: p.y, v: ratioPct(p, "real_gdp")}))
                .filter(d => d.v !== null),
  });
  if (pts.length && (view.gdpNom || view.gdpReal ||
                     view.gdpGrowth || view.minWage || view.median)) {
    const y0 = Math.min(...pts.map(p => p.y >= 100000 ? Math.floor(p.y / 100) : p.y));
    const y1 = Math.max(...pts.map(p => p.y >= 100000 ? Math.floor(p.y / 100) : p.y));
    const spanData = name => {
      const data = [];
      for (let y = y0; y <= y1; y++) {
        const v = refVal(name, y);
        if (v !== null) data.push({y, v});  // face value, gaps stay gaps
      }
      return data;
    };
    const gdpAxis = () => {
      if (!axes.some(a => a.id === "gdp"))
        axes.push({id: "gdp", title: t("axis_gdp"), color: "#b06000",
                   includeZero: true, min: 0, yenTrillion: true});
    };
    if (view.gdpNom) {
      const data = spanData("nominal_gdp");
      if (data.length) { gdpAxis(); series.push({
        label: t("gdp_nom"), color: "#e37400", axis: "gdp",
        axisTitle: t("axis_gdp_right"),
        breaks: refBreakPairs("nominal_gdp"), data}); }
    }
    if (view.gdpReal) {
      const data = spanData("real_gdp");
      if (data.length) { gdpAxis(); series.push({
        label: t("gdp_real"), color: "#12b5cb", axis: "gdp",
        axisTitle: t("axis_gdp_2020"),
        breaks: refBreakPairs("real_gdp"), data}); }
    }
    if (view.gdpGrowth) {
      const data = spanData("real_gdp_growth");
      if (data.length) {
        axes.push({id: "gdpGrowth", title: t("gdp_growth"),
                   color: "#ea4335", includeZero: true});
        series.push({
          label: t("gdp_growth"), color: "#ea4335",
          axis: "gdpGrowth",
          axisTitle: t("gdp_growth"),
          breaks: refBreakPairs("real_gdp_growth"), data});
      }
    }
    const nominal = (name, label, color, axisId, title) => {
      const data = spanData(name);
      if (!data.length) return;
      axes.push({id: axisId, title, color, includeZero: true, min: 0});
      series.push({label, color, axis: axisId, axisTitle: title,
                   breaks: [], data});
    };
    if (view.minWage) nominal("tokyo_min_wage", t("minwage"), "#34a853",
                              "wageHour", t("axis_minwage"));
    if (view.median) nominal("mhlw_scheduled_wage_median_monthly",
      t("median"), "#00897b", "wageMonth", t("axis_median"));
  }
  return {series, axes};
}
// Domain/ticks for one right axis. axis.min (0 for both wage axes) is a
// hard floor: the domain starts exactly there and no tick below it is
// produced, whatever the data range.
function secondaryAxisDomain(ax, values) {
  let aLo = Math.min(...values), aHi = Math.max(...values);
  if (ax.includeZero) { aLo = Math.min(0, aLo); aHi = Math.max(0, aHi); }
  if (ax.min !== undefined) aLo = ax.min;
  if (!(aHi > aLo)) aHi = aLo + 1;
  const nt = niceTicks(aLo, aHi, 6);
  const ticks = ax.min !== undefined
    ? nt.ticks.filter(t => t >= ax.min) : nt.ticks;
  return {ticks, step: nt.step,
          lo: ax.min !== undefined ? ax.min : Math.min(aLo, ticks[0]),
          hi: Math.max(aHi, ticks[ticks.length - 1])};
}

/* ---------- 省庁別 grouping (pure data; DOM fill below) ---------- */
// Cascade: 省庁 -> 部局・外局 -> 内訳項目（資料・区分別）. Every item
// belongs to exactly one (ministry, bureau) pair; items whose keyword
// carries no bureau/agency segment go under 本省/全体, so the bureau
// counts of a ministry always sum to its item count (no data loss).
const AGGREGATES = new Set(["合計", "小計", "総合計", "うち一般歳出",
  "うち地方交付税交付金等", "国債費", "その他の事項経費", "予備費",
  "経済危機対応・地域活性化予備費", "所管"]);
const NON_MINISTRY = new Set(["決算見込", "合計", "小計"]);
// Source-notation variants of one 所管 are unified under one entry;
// the original notation stays in the item label (labelBase).
// 内閣本府等 (概算要求系 2022-) and 内閣・内閣本府等 (同 2011-2021)
// are the same 内閣所管 as 内閣 in the budget/財務書類 series.
const MINISTRY_ALIASES = {"内閣本府等": "内閣", "内閣・内閣本府等": "内閣"};
const canonMinistry = m => MINISTRY_ALIASES[m] || m;
const BUREAU_MAIN = "本省/全体";
const BUREAU_ALL = "__all__";
// Group definitions. 現行省庁 = ministries/agencies existing now
// (防災庁: established 2026-11-02, FY2026 当初予算 24億1457万3千円 in
// the 所管別総額 data, FY2027 概算要求 present -> current; 警察庁
// likewise). 旧省庁 = abolished/renamed ministries kept under their
// original names. その他機関 = Diet/courts/Board of Audit and other
// 所管 labels that are not ministries. 連結消去 = 相殺消去等, the
// consolidation-elimination column of 国の財務書類: not a ministry,
// kept reachable in its own clearly-labelled group instead of being
// mixed into その他機関. Any ministry name not listed here (future
// data) falls into その他機関, so every ministry in the data appears
// exactly once.
const MINISTRY_GROUPS = [
  ["現行省庁", ["内閣府", "デジタル庁", "復興庁", "こども家庭庁", "総務省",
    "法務省", "外務省", "財務省", "文部科学省", "厚生労働省", "農林水産省",
    "経済産業省", "国土交通省", "環境省", "防衛省", "防災庁", "警察庁"]],
  ["旧省庁", ["大蔵省", "通商産業省", "建設省", "郵政省", "厚生省", "労働省",
    "文部省", "運輸省", "自治省", "農林省", "商工省", "農商省", "農商務省",
    "逓信省", "電気通信省", "運輸通信省", "内務省", "司法省", "法務庁",
    "法務府", "総理府", "総理庁", "経済安定本部", "大東亜省", "拓務省",
    "軍需省", "陸軍省", "海軍省", "第一復員省", "第二復員省"]],
  ["その他機関", ["国会", "衆議院", "参議院", "裁判所", "最高裁判所",
    "会計検査院", "内閣", "皇室費"]],
  ["連結消去", ["相殺消去等"]],
];
const KNOWN_MINISTRIES = new Set([
  ...MINISTRY_GROUPS.flatMap(([, names]) => names),
  ...Object.keys(MINISTRY_ALIASES)]);
// 内部部局・外局 (and data-derived org units: 地方支分部局・施設等機関
// etc. as they appear as keyword segments in 第9表 / 月報881号）.
// Known organisation names are listed even where the current data has
// no item carrying that segment (e.g. 財務省 主計局）: they classify
// future data, and only bureaus with items appear in the pulldown.
// A segment ending 本省/本府 （財務本省・内閣本府 etc.) is 本省/全体.
const BUREAUS = {
  "内閣": ["内閣官房", "内閣法制局", "人事院", "国家安全保障局"],
  "内閣府": ["大臣官房", "政策統括官", "男女共同参画局", "沖縄振興局",
    "宮内庁", "公正取引委員会", "国家公安委員会", "警察庁",
    "個人情報保護委員会", "カジノ管理委員会", "金融庁", "消費者庁",
    "こども家庭庁", "日本学術会議", "沖縄総合事務局"],
  "デジタル庁": ["大臣官房"],
  "復興庁": ["大臣官房"],
  "こども家庭庁": ["長官官房"],
  "防災庁": ["大臣官房"],
  "警察庁": ["長官官房"],
  "総務省": ["大臣官房", "行政管理局", "行政評価局", "自治行政局",
    "自治財政局", "自治税務局", "国際戦略局", "情報流通行政局",
    "総合通信基盤局", "統計局", "消防庁", "総合通信局"],
  "法務省": ["大臣官房", "民事局", "刑事局", "矯正局", "保護局",
    "人権擁護局", "訟務局", "公安調査庁", "出入国在留管理庁",
    "入国者収容所・出入国在留管理庁", "検察庁", "法務局", "矯正官署",
    "更生保護官署", "地方入国管理官署"],
  "外務省": ["大臣官房", "総合外交政策局", "アジア大洋州局", "北米局",
    "中南米局", "欧州局", "中東アフリカ局", "経済局", "国際協力局",
    "国際法局", "領事局", "在外公館"],
  "財務省": ["大臣官房", "主計局", "主税局", "関税局", "理財局",
    "国際局", "国税庁", "財務局", "税関"],
  "文部科学省": ["大臣官房", "総合教育政策局", "初等中等教育局",
    "高等教育局", "科学技術・学術政策局", "研究振興局", "研究開発局",
    "国際統括官", "文化庁", "スポーツ庁", "文部科学省施設等機関"],
  "厚生労働省": ["大臣官房", "医政局", "健康・生活衛生局", "医薬局",
    "労働基準局", "職業安定局", "雇用環境・均等局", "社会・援護局",
    "老健局", "保険局", "年金局", "人材開発統括官", "政策統括官",
    "中央労働委員会", "地方厚生局", "都道府県労働局", "検疫所",
    "国立更生援護機関", "更生援護機関", "国立ハンセン病療養所",
    "厚生労働本省試験研究機関", "厚生労働省試験研究機関"],
  "農林水産省": ["大臣官房", "消費・安全局", "輸出・国際局", "農産局",
    "畜産局", "経営局", "農村振興局", "農林水産技術会議", "林野庁",
    "水産庁", "地方農政局", "北海道開発局", "農林水産省地方官署",
    "農林水産省検査指導機関", "農林水産研修所"],
  "経済産業省": ["大臣官房", "経済産業政策局", "通商政策局",
    "貿易経済協力局", "産業技術環境局", "製造産業局",
    "商務情報政策局", "資源エネルギー庁", "特許庁", "中小企業庁",
    "経済産業局"],
  "国土交通省": ["大臣官房", "総合政策局", "国土政策局",
    "不動産・建設経済局", "都市局", "水管理・国土保全局", "道路局",
    "住宅局", "鉄道局", "物流・自動車局", "海事局", "港湾局",
    "航空局", "北海道局", "政策統括官", "国際統括官", "観光庁",
    "気象庁", "運輸安全委員会", "海上保安庁", "地方整備局",
    "北海道開発局", "国土交通省地方官署", "国土交通省施設等機関",
    "特別の機関", "航空官署"],
  "環境省": ["大臣官房", "総合環境政策統括官", "地球環境局",
    "水・大気環境局", "自然環境局", "環境再生・資源循環局",
    "原子力規制委員会", "地方環境事務所"],
  "防衛省": ["大臣官房", "防衛政策局", "整備計画局", "人事教育局",
    "地方協力局", "防衛装備庁", "統合幕僚監部", "陸上幕僚監部",
    "海上幕僚監部", "航空幕僚監部"],
  "国会": ["衆議院", "参議院", "国立国会図書館"],
  "最高裁判所": ["高等裁判所", "地方裁判所", "家庭裁判所"],
};
// Bureau for a candidate segment under ministry m (already canon).
const bureauOf = (m, cand) => {
  if (!cand || /本省$|本府$/.test(cand)) return BUREAU_MAIN;
  return (BUREAUS[m] || []).includes(cand) ? cand : BUREAU_MAIN;
};
// Returns {m: ministry, bureau, labelBase, rank} or null.
// Keyword layouts:
//  - 省庁別/所管別 series: 省庁[:内訳...] (内訳 head may be a bureau)
//  - 国の財務書類（…・所管別）: 表名:科目:省庁 (ministry is LAST segment;
//    taking the first segment put 貸借対照表 etc. in the ministry list)
//  - フルコスト合計（事業別）: 省庁:事業名
//  - その他の事項経費:省庁 inside 主要経費別 series
//  - 国有財産現在額（月報881号）: 省庁[:部局]:資産区分... or
//    （1）一般会計/（2）特別会計:省庁:表題:... (ministry mid-keyword;
//    dedicated parse, known ministries only)
//  - 特別会計項別歳入歳出決算（財政統計第9表）:
//    会計:歳出:省庁[:部局[:費目]] (bureau-level 項別決算； a 4th segment
//    that is not a known bureau is a 費目, e.g. 復興庁's 事業費）
const ministryParts = p => {
  const seg = p.k.split(/[:：]/);
  if (seg[0] === "その他の事項経費") {
    const raw = seg[1];
    if (!raw || NON_MINISTRY.has(raw) || /^[0-9０-９]+$/.test(raw))
      return null;
    const m = canonMinistry(raw);
    return {m, bureau: BUREAU_MAIN, rank: 1,
            labelBase: m === raw ? "その他の事項経費"
                                 : `その他の事項経費（原表記：${raw}）`};
  }
  if (p.s.startsWith("国の財務書類") && p.s.includes("所管別")) {
    const raw = seg[seg.length - 1];
    if (!raw || raw === "check" || AGGREGATES.has(raw) ||
        raw.startsWith("うち")) return null;
    const m = canonMinistry(raw);
    const base = seg.slice(0, -1).join(":");
    return {m, bureau: BUREAU_MAIN, rank: 2,
            labelBase: m === raw ? base : `${base}（原表記：${raw}）`};
  }
  if (p.s === "国有財産現在額（月報881号）") {
    const i = KNOWN_MINISTRIES.has(seg[0]) ? 0
            : KNOWN_MINISTRIES.has(seg[1]) ? 1 : -1;
    if (i < 0) return null;
    const raw = seg[i], m = canonMinistry(raw);
    const rest = seg.filter((_, j) => j !== i);
    return {m, rank: 2,
            bureau: i === 0 ? bureauOf(m, seg[1]) : BUREAU_MAIN,
            labelBase: (m === raw ? "" : `${raw}:`) + rest.join(":")};
  }
  if (p.s === "特別会計項別歳入歳出決算（財政統計第9表）" &&
      seg[1] === "歳出" && KNOWN_MINISTRIES.has(seg[2])) {
    const raw = seg[2], m = canonMinistry(raw);
    const bureau = bureauOf(m, seg[3]);
    const tail = seg.slice(3);
    return {m, bureau, rank: seg.length === 3 ? 1 : 2,
            labelBase: [seg[0], seg[1],
                        ...(tail.length ? tail : ["合計"])].join(":")};
  }
  if (p.s.includes("省庁別") || p.s.includes("所管別") ||
      p.s === "フルコスト合計（事業別）") {
    const raw = seg[0];
    if (!raw || AGGREGATES.has(raw) || NON_MINISTRY.has(raw) ||
        raw.startsWith("うち")) return null;
    const m = canonMinistry(raw);
    const sub = seg.slice(1).join(":");
    return {m, bureau: bureauOf(m, seg[1]), rank: sub ? 2 : 0,
            labelBase: sub ? (m === raw ? sub : `${raw}:${sub}`) : raw};
  }
  return null;
};
const ministryOf = p => { const r = ministryParts(p); return r ? r.m : null; };
const yearOf = p => p.y >= 100000 ? Math.floor(p.y / 100) : p.y;
let ministries = new Map();
function ministryOption(m) {
  const entries = [...ministries.get(m).values()];
  const y0 = Math.min(...entries.map(e => e.y0));
  const y1 = Math.max(...entries.map(e => e.y1));
  return [m, `${ministryLabel(m)}（${t("items_n",{n:entries.length})}・${t("fiscal_years",{range:`${y0}–${y1}`})}）`];
}
// Bureau breakdown of one ministry: [[bureau, itemCount, y0, y1], ...]
// with 本省/全体 first, then bureaus by item count (ja order on ties).
// Counts sum to the ministry's item count by construction.
function ministryBureaus(m) {
  const by = new Map();
  for (const e of (ministries.get(m) || new Map()).values()) {
    if (!by.has(e.bureau)) by.set(e.bureau, {n: 0, y0: e.y0, y1: e.y1});
    const b = by.get(e.bureau);
    b.n++; b.y0 = Math.min(b.y0, e.y0); b.y1 = Math.max(b.y1, e.y1);
  }
  return [...by.entries()]
    .map(([bureau, b]) => [bureau, b.n, b.y0, b.y1])
    .sort((a, b) => (a[0] === BUREAU_MAIN ? -1 : b[0] === BUREAU_MAIN ? 1
                     : b[1] - a[1] || a[0].localeCompare(b[0], "ja")));
}
// Items of a ministry under one bureau (BUREAU_ALL = every bureau).
function ministryItems(m, bureau) {
  const items = [...(ministries.get(m) || new Map()).values()];
  return bureau === BUREAU_ALL ? items
    : items.filter(e => e.bureau === bureau);
}
/* ---------- shared chart specification (both tabs) ---------- */
// One pure function turns (points, series, revision, keyword, view,
// year range) into everything the chart draws: shown points, stacked
// components, resolved chart type and overlay series/axes. Both tabs
// call it through renderPanel with the SAME shared view state and
// mirrored year inputs, so an identical data selection renders an
// identical chart in 資料別 and 省庁別 (previously each panel kept its
// own chart-type/overlay/year state, so the same selection could show
// e.g. stacked in one tab and line, or a different year span, in the
// other).
function chartSpec(pts, s, r, kw, view, y0, y1) {
  const shown = pts.filter(p =>
    (y0 === null || y0 === undefined || isNaN(y0) || p.y >= y0) &&
    (y1 === null || y1 === undefined || isNaN(y1) || p.y <= y1));
  const rawComps = (s && r !== undefined && kw)
    ? componentsFor(s, r, kw) : null;
  const comps = rawComps
    ? rawComps.map(c => ({label: c.label, keyword: c.keyword,
        pts: c.pts.filter(p =>
          (y0 === null || y0 === undefined || isNaN(y0) || p.y >= y0) &&
          (y1 === null || y1 === undefined || isNaN(y1) || p.y <= y1))}))
        .filter(c => c.pts.length)
    : null;
  const components = comps && comps.length >= 2 ? comps : null;
  const resolved = resolveChartType(view.type, shown, components);
  return {pts: shown, components, resolvedType: resolved.type,
          stackedFallback: resolved.fallback,
          secondary: secondarySeries(shown, view)};
}
// Rebuild all point indexes from whatever shards are loaded so far.
function rebuildIndex() {
  indicators = new Map();
  for (const p of SERIES) {
    const key = [p.s, p.k, p.r].join("\t");
    if (!indicators.has(key)) indicators.set(key, []);
    indicators.get(key).push(p);
  }
  for (const pts of indicators.values()) pts.sort((a, b) => a.y - b.y);
  ptsBySeries = new Map(seriesNames.map(s => [s, []]));
  for (const p of SERIES) if (ptsBySeries.has(p.s)) ptsBySeries.get(p.s).push(p);
  entriesBySeriesRev = new Map();
  for (const [key, pts] of indicators) {
    const p0 = pts[0];
    const e = {...parseEntry(p0.s, p0.k), r: p0.r, pts, key};
    const sr = p0.s + "\t" + p0.r;
    if (!entriesBySeriesRev.has(sr)) entriesBySeriesRev.set(sr, []);
    entriesBySeriesRev.get(sr).push(e);
  }
  ministries = new Map();
  for (const [key, pts] of indicators) {
    const part = ministryParts(pts[0]);
    if (!part) continue;
    const m = part.m;
    if (!ministries.has(m)) ministries.set(m, new Map());
    const p0 = pts[0];
    const labelBase = part.labelBase;
    const label = `${labelBase}（${rangeLabel(pts)}）`;
    ministries.get(m).set(key, {
      key, s: p0.s, r: p0.r, k: p0.k, label, labelBase,
      bureau: part.bureau || BUREAU_MAIN,
      range: [pts[0].y, pts[pts.length - 1].y, pts.length],
      rank: part.rank,
      y0: Math.min(...pts.map(yearOf)), y1: Math.max(...pts.map(yearOf)),
    });
  }
}
/*PURE-END*/
const $ = id => document.getElementById(id);

/* ---------- chart component ---------- */
// Line vs point colours must be clearly distinguishable (user
// directive: 点とグラフに近い色を使うな): the line is dark blue, the
// observation markers are vivid orange with a dark-brown outline, so
// a point never blends into the line it sits on. Overlay markers are
// white-filled rings in the overlay colour (hollow, unlike the solid
// orange main markers).
const LINE_COLOR = "#1a73e8";
const POINT_FILL = "#f29900";
const POINT_EDGE = "#ffffff";

// Cursor tooltip shared by every chart （資料別/省庁別/科目別内訳）.
function chartTooltip(cv) {
  const host = cv.parentElement;
  if (getComputedStyle(host).position === "static") host.style.position = "relative";
  const tip = document.createElement("div");
  tip.className = "chart-tooltip";
  host.appendChild(tip);
  return {
    show(text, clientX, clientY) {
      tip.textContent = text;
      tip.style.display = "block";
      const hr = host.getBoundingClientRect();
      let x = clientX - hr.left + 14, y = clientY - hr.top + 14;
      x = Math.min(x, Math.max(0, hr.width - tip.offsetWidth - 4));
      y = Math.min(y, Math.max(0, hr.height - tip.offsetHeight - 4));
      tip.style.left = Math.max(0, x) + "px";
      tip.style.top = Math.max(0, y) + "px";
    },
    hide() { tip.style.display = "none"; },
  };
}

function makeChart(canvasId, readoutId) {
  const cv = $(canvasId), readout = $(readoutId);
  const tip = chartTooltip(cv);
  let pts = [], view = {resolvedType: "line"}, geom = null, hover = null;
  const xOf = y => y >= 100000 ? Math.floor(y / 100) + (y % 100 - 1) / 12 : y;
  function refSuffix(p) {
    let out = "";
    const fy = p.y >= 100000 ? Math.floor(p.y / 100) : p.y;
    const pct = (on, name, key) => {
      if (!on) return;
      const v = ratioPct(p, name);
      out += "／" + t(key) + " " + (v === null ? "—" : v.toFixed(2) + "%");
    };
    const lvl = (on, name, key, noteKey) => {
      if (!on) return;
      const v = refVal(name, fy);
      out += "／" + t(key) + " " + (v === null ? "—"
        : fmtNum(v, {minimumFractionDigits: 1, maximumFractionDigits: 4})
          + t("unit_trillion") + (noteKey ? t(noteKey) : ""));
    };
    pct(view.ratioNom, "nominal_gdp", "ratio_nom");
    pct(view.ratioReal, "real_gdp", "ratio_real");
    lvl(view.gdpNom, "nominal_gdp", "gdp_nom");
    lvl(view.gdpReal, "real_gdp", "gdp_real");
    if (view.gdpGrowth) {
      const v = refVal("real_gdp_growth", fy);
      out += "／" + t("gdp_growth") + " " + (v === null ? "—"
        : v.toFixed(1) + "%" + t("yoy_note"));
    }
    if (view.minWage) {
      const v = refVal("tokyo_min_wage", fy);
      out += "／" + t("minwage") + " " + (v === null ? "—"
        : fmtNum(v) + t("yen_per_hour"));
    }
    if (view.median) {
      const v = refVal("mhlw_scheduled_wage_median_monthly", fy);
      out += "／" + t("median") + " " + (v === null ? "—"
        : fmtNum(v) + t("yen_per_month"));
    }
    return out;
  }
  function draw() {
    const dpr = window.devicePixelRatio || 1;
    const cssW = cv.clientWidth || 920, cssH = cv.clientHeight || 440;
    cv.width = Math.round(cssW * dpr); cv.height = Math.round(cssH * dpr);
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);
    ctx.font = "12.5px sans-serif";
    if (!pts.length) {
      ctx.fillStyle = document.documentElement.dataset.theme === "dark" ? "#9aa0a6" : "#5f6368"; ctx.fillText(t("no_data"), 20, 30);
      geom = null; return;
    }
    const type = view.resolvedType || "line";
    const comps = type === "stacked" ? (view.components || []) : [];
    const monthly = pts.some(p => p.y >= 100000);
    // X domain with padding so first/last points sit inside the plot.
    let xMin = Math.min(...pts.map(p => xOf(p.y)));
    let xMax = Math.max(...pts.map(p => xOf(p.y)));
    if (comps.length) for (const c of comps) for (const p of c.pts) {
      xMin = Math.min(xMin, xOf(p.y)); xMax = Math.max(xMax, xOf(p.y));
    }
    const xSpan = xMax - xMin;
    const xPad = xSpan === 0 ? 0.5
      : Math.min(monthly ? 0.25 : 1, Math.max(monthly ? 1 / 24 : 0.35,
                                              xSpan * 0.02));
    xMin -= xPad; xMax += xPad;
    // Overlays: all on right axes with their own scales (GDP額面 too),
    // so the primary series domain is computed from the series alone.
    const sec = secondarySeries(pts, view);
    // Y domain in yen (log10 of 兆円 for log type). Bars/stacked include
    // zero; lines include zero only when data crosses or nears it, so a
    // large level (e.g. debt ~1,400兆円) is not flattened against the top.
    let lo, hi, ticks, tickLabels, yVal, unit;
    if (type === "log") {
      const pos = pts.filter(p => p.v > 0).map(p => Math.log10(p.v / 1e12));
      let a = Math.floor(Math.min(...pos)), b = Math.ceil(Math.max(...pos));
      if (b === a) b = a + 1;
      lo = a - 0.08; hi = b + 0.08; yVal = p => Math.log10(p.v / 1e12);
      ticks = []; tickLabels = [];
      for (let e = a; e <= b; e++) {
        ticks.push(e);
        tickLabels.push(fmtYen(Math.pow(10, e) * 1e12).replace(new RegExp(t("unit_yen") + "$"), ""));
      }
      unit = {scale: 1e12, get label() { return t("unit_log_yen"); }};
    } else {
      let vals;
      if (type === "stacked") {
        const byYear = new Map();
        for (const c of comps) for (const p of c.pts) {
          if (!byYear.has(p.y)) byYear.set(p.y, {pos: 0, neg: 0});
          const t = byYear.get(p.y);
          if (p.v >= 0) t.pos += p.v; else t.neg += p.v;
        }
        const totals = [...byYear.values()];
        vals = totals.flatMap(t => [t.pos, t.neg]);
      } else {
        vals = pts.map(p => p.v);
      }
      let dLo = Math.min(...vals), dHi = Math.max(...vals);
      // Always include 0 on non-log monetary axes
      dLo = Math.min(0, dLo); dHi = Math.max(0, dHi);
      if (!(dHi > dLo)) { dHi = dLo + Math.abs(dLo) * 0.1 + 1; }
      const nt = niceTicks(dLo, dHi, 6);
      ticks = nt.ticks;
      unit = chooseUnit(nt.step);
      if (dLo >= 0) ticks = ticks.filter(t => t >= 0);
      tickLabels = ticks.map(t => fmtAxisTick(t, nt.step, unit));
      lo = dLo >= 0 ? 0 : Math.min(dLo, ticks[0]); hi = Math.max(dHi, ticks[ticks.length - 1]);
      const pad = (hi - lo) * 0.03;
      lo = dLo < 0 ? lo - pad : 0; hi += pad;
      yVal = p => p.v;
    }
    view.axisUnitLabel = unit.label;
    // Right axes: one per overlay family, own scale, side by side.
    // GDP額面 values are stored in 兆円; its tick unit is chosen
    // independently (億円 when the step is sub-兆円). Wage axes start
    // at exactly 0. An axis with no data in range is dropped.
    const secAxes = [];
    for (const ax of sec.axes) {
      const vs = sec.series.filter(s2 => s2.axis === ax.id)
                           .flatMap(s2 => s2.data.map(d => d.v));
      if (!vs.length) continue;
      let dom, labels, title = ax.title;
      if (ax.id === "gdp" && type === "log") {
        const pos = vs.filter(v => v > 0).map(v => Math.log10(v));
        if (!pos.length) continue;
        let a = Math.floor(Math.min(...pos)), b = Math.ceil(Math.max(...pos));
        if (b === a) b = a + 1;
        const tk = [];
        for (let e = a; e <= b; e++) tk.push(e);
        dom = {ticks: tk, lo: a - 0.08, hi: b + 0.08};
        labels = tk.map(e => fmtYen(Math.pow(10, e) * 1e12).replace(new RegExp(t("unit_yen") + "$"), ""));
        title = t("axis_gdp_log");
      } else {
        dom = secondaryAxisDomain(ax, vs);
        if (ax.yenTrillion) {
          const u = chooseUnit(dom.step * 1e12);
          labels = dom.ticks.map(t => fmtAxisTick(t * 1e12, dom.step * 1e12, u));
          title = t("axis_gdp_unit", {unit: u.label});
        } else {
          labels = dom.ticks.map(t => fmtTick(t, dom.step));
        }
      }
      secAxes.push({...ax, title, ticks: dom.ticks, labels,
        lo: dom.lo, hi: dom.hi,
        labelW: Math.max(...labels.map(l => ctx.measureText(l).width))});
    }
    const secAxisById = new Map(secAxes.map(ax => [ax.id, ax]));
    const padL = Math.ceil(Math.max(
      ...tickLabels.map(l => ctx.measureText(l).width))) + 12;
    const padR = secAxes.length
      ? secAxes.reduce((a, ax) => a + ax.labelW + 34, 0) + 6 : 18;
    const padT = 30, padB = 44;
    const W = Math.max(120, cssW - padL - padR), H = cssH - padT - padB;
    const plot = {x: padL, y: padT, w: W, h: H};
    const X = y => padL + (xOf(y) - xMin) / (xMax - xMin) * W;
    const Y = v => padT + (hi - v) / (hi - lo) * H;
    const axisY = ax => v => padT + (ax.hi - v) / (ax.hi - ax.lo) * H;
    let axisXCursor = padL + W;
    for (const ax of secAxes) {
      ax.x = axisXCursor;
      axisXCursor += ax.labelW + 34;
    }
    geom = {X, Y, padL, padT, W, H, comps};
    // Y gridlines + labels (labels right-aligned inside the canvas)
    ctx.textAlign = "right"; ctx.textBaseline = "middle";
    ticks.forEach((t, i) => {
      const y = Y(t);
      if (y < padT - 1 || y > padT + H + 1) return;
      ctx.strokeStyle = document.documentElement.dataset.theme === "dark" ? (t === 0 ? "#5f6368" : "#3c4043") : (t === 0 ? "#9aa0a6" : "#e8eaed");
      ctx.lineWidth = t === 0 ? 1.5 : 1;
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(padL + W, y); ctx.stroke();
      ctx.fillStyle = document.documentElement.dataset.theme === "dark" ? "#e8eaed" : "#3c4043"; ctx.fillText(tickLabels[i], padL - 6, y);
    });
    ctx.lineWidth = 1;
    // Left axis title above the plot, clamped inside the canvas.
    ctx.textAlign = "left"; ctx.textBaseline = "alphabetic";
    ctx.fillStyle = document.documentElement.dataset.theme === "dark" ? "#e8eaed" : "#3c4043"; ctx.font = "600 13px Inter, Noto Sans JP, sans-serif";
    const leftTitle = unit.label +
      (isNetDebt(view.seriesName, view.keyword)
        ? `（${t("net_debt_colon", {sign: netDebtSign()})}）` : "");
    ctx.fillText(leftTitle, Math.max(2, padL - ctx.measureText(leftTitle).width),
                 padT - 10);
    ctx.font = "12.5px sans-serif";
    // Right axes: tick labels right of each axis line, short unit title
    // vertical beside them, in the axis colour; all inside the canvas
    // because padR reserved labelW + title space per axis.
    for (const ax of secAxes) {
      const Y2 = axisY(ax);
      ctx.textAlign = "left"; ctx.textBaseline = "middle";
      ctx.fillStyle = ax.color;
      ax.ticks.forEach((t, i) => {
        const y = Y2(t);
        if (y >= padT - 1 && y <= padT + H + 1)
          ctx.fillText(ax.labels[i], ax.x + 6, y);
      });
      ctx.save();
      ctx.translate(Math.min(cssW - 8, ax.x + ax.labelW + 22), padT + H / 2);
      ctx.rotate(-Math.PI / 2);
      ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.font = "bold 12px sans-serif";
      ctx.fillText(ax.title, 0, 0);
      ctx.restore();
      ctx.font = "12.5px sans-serif";
    }
    // X year ticks: labels clamped so they never leave the canvas.
    const maxLabels = Math.max(2, Math.floor(W / 64));
    ctx.textAlign = "center"; ctx.textBaseline = "alphabetic";
    for (const y of yearTicks(Math.ceil(xMin), Math.floor(xMax), maxLabels)) {
      const x = X(y);
      if (x < padL || x > padL + W) continue;
      ctx.strokeStyle = document.documentElement.dataset.theme === "dark" ? "#2d2e31" : "#f1f3f4";
      ctx.beginPath(); ctx.moveTo(x, padT); ctx.lineTo(x, padT + H); ctx.stroke();
      const label = String(y);
      const half = ctx.measureText(label).width / 2;
      ctx.fillStyle = document.documentElement.dataset.theme === "dark" ? "#e8eaed" : "#3c4043";
      ctx.fillText(label, Math.max(half + 2, Math.min(cssW - half - 2, x)),
                   padT + H + 20);
    }
    ctx.fillStyle = document.documentElement.dataset.theme === "dark" ? "#e8eaed" : "#3c4043";
    ctx.fillText(monthly ? t("axis_ym") : t("axis_year"), padL + W / 2, cssH - 6);
    // Plot frame + right axis lines
    ctx.strokeStyle = document.documentElement.dataset.theme === "dark" ? "#80868b" : "#9aa0a6"; ctx.lineWidth = 1.2;
    ctx.strokeRect(padL, padT, W, H);
    ctx.beginPath();
    for (const ax of secAxes) { ctx.moveTo(ax.x, padT); ctx.lineTo(ax.x, padT + H); }
    ctx.stroke();
    ctx.lineWidth = 1;
    // ---- data drawing: clipped to the plot rectangle, always ----
    ctx.save();
    ctx.beginPath(); ctx.rect(plot.x, plot.y, plot.w, plot.h); ctx.clip();
    if (type === "bar") {
      const spacing = W / Math.max(1, xMax - xMin);
      const bw = Math.max(1.5, Math.min(36, spacing * 0.7));
      ctx.fillStyle = LINE_COLOR;
      for (const p of pts) {
        const x = X(p.y), y = Y(yVal(p)), y0 = Y(0);
        const r = clampRect(x - bw / 2, Math.min(y, y0), bw,
                            Math.max(1, Math.abs(y0 - y)), plot);
        if (r.w > 0 && r.h > 0) ctx.fillRect(r.x, r.y, r.w, r.h);
      }
    } else if (type === "stacked") {
      const years = [...new Set(comps.flatMap(c => c.pts.map(p => p.y)))].sort((a, b) => a - b);
      const spacing = W / Math.max(1, xMax - xMin);
      const bw = Math.max(1.5, Math.min(36, spacing * 0.7));
      const lookup = comps.map(c => new Map(c.pts.map(p => [p.y, p.v])));
      for (const y of years) {
        let posBase = 0, negBase = 0;
        comps.forEach((c, i) => {
          const v = lookup[i].get(y);
          if (v === undefined) return;  // missing component = gap, no zero-fill
          ctx.fillStyle = PALETTE[i % PALETTE.length];
          let r;
          if (v >= 0) {
            r = clampRect(X(y) - bw / 2, Y(posBase + v), bw,
                          Math.max(0, Y(posBase) - Y(posBase + v)), plot);
            posBase += v;
          } else {
            r = clampRect(X(y) - bw / 2, Y(negBase), bw,
                          Math.max(0, Y(negBase + v) - Y(negBase)), plot);
            negBase += v;
          }
          if (r.w > 0 && r.h > 0) ctx.fillRect(r.x, r.y, r.w, r.h);
        });
      }
    } else {  // line / log line
      const xs = pts.map(p => xOf(p.y));
      const gapLimit = gapLimitFor(xs, monthly);
      const showDots = pts.length <= 160;
      ctx.strokeStyle = document.documentElement.dataset.theme === "dark" ? "#8ab4f8" : LINE_COLOR;
      ctx.lineWidth = 2.6; ctx.lineJoin = "round"; ctx.lineCap = "round";
      // prev carries the data year AND the pixel position under
      // distinct names. (Bug fixed 2026-12-27: prev = {y: p.y, x, y}
      // has a duplicate key, so the pixel y overwrote the year; the
      // gap test then compared e.g. 1971 against a pixel ~400 and
      // every segment was suppressed — only dots were drawn, for
      // dense annual series too. The gap-threshold fix could not
      // help because the comparison itself was year-vs-pixel.)
      let prev = null, segments = 0;
      for (const p of pts) {
        if (type === "log" && p.v <= 0) { prev = null; continue; }
        const x = X(p.y), y = Y(yVal(p));
        if (prev && xOf(p.y) - xOf(prev.year) <= gapLimit &&
            xOf(p.y) > xOf(prev.year)) {
          ctx.beginPath(); ctx.moveTo(prev.px, prev.py);
          ctx.lineTo(x, y); ctx.stroke();
          segments++;
        }
        if (showDots || pts.length === 1) {
          ctx.beginPath();
          ctx.arc(x, y, pts.length === 1 ? 5.5 : 3.6, 0, 7);
          ctx.fillStyle = POINT_FILL; ctx.fill();
          ctx.strokeStyle = document.documentElement.dataset.theme === "dark" ? "#202124" : POINT_EDGE; ctx.lineWidth = 1.4; ctx.stroke();
          ctx.strokeStyle = document.documentElement.dataset.theme === "dark" ? "#8ab4f8" : LINE_COLOR; ctx.lineWidth = 2.6;
        }
        prev = {year: p.y, px: x, py: y};
      }
      ctx.lineWidth = 1;
    }
    // Overlay series lines (break on gaps and basis breaks), right axes.
    for (const s of sec.series) {
      const ax = secAxisById.get(s.axis);
      if (!ax) continue;
      const Y2 = (s.axis === "gdp" && type === "log")
        ? v => axisY(ax)(Math.log10(v)) : axisY(ax);
      ctx.strokeStyle = s.color; ctx.lineWidth = 2.2;
      ctx.setLineDash([7, 4]);
      let prev = null;  // {year, px, py} — see main-line note above
      for (const d of s.data) {
        if (s.axis === "gdp" && type === "log" && !(d.v > 0)) {
          prev = null; continue;
        }
        const x = X(d.y), y = Y2(d.v);
        const crossesBreak = prev &&
          s.breaks.some(([a, b]) => prev.year <= a && d.y >= b);
        if (prev && d.y - prev.year <= 1.01 && d.y > prev.year &&
            !crossesBreak) {
          ctx.beginPath(); ctx.moveTo(prev.px, prev.py);
          ctx.lineTo(x, y); ctx.stroke();
        }
        if (s.data.length <= 160) {
          // Hollow white marker ringed in the overlay colour: distinct
          // from both the dashed line and the solid orange main points.
          ctx.beginPath(); ctx.arc(x, y, 3.2, 0, 7);
          ctx.fillStyle = "#fff"; ctx.fill();
          ctx.setLineDash([]); ctx.lineWidth = 1.8; ctx.stroke();
          ctx.setLineDash([7, 4]); ctx.lineWidth = 2.2;
        }
        prev = {year: d.y, px: x, py: y};
      }
      ctx.setLineDash([]);
      ctx.lineWidth = 1;
    }
    if (hover && type !== "stacked" && !(type === "log" && hover.v <= 0)) {
      const x = X(hover.y), y = Y(yVal(hover));
      ctx.strokeStyle = "#d93025"; ctx.lineWidth = 2.4;
      ctx.beginPath(); ctx.arc(x, y, 6.5, 0, 7); ctx.stroke();
      ctx.lineWidth = 1;
    }
    ctx.restore();  // end plot clip
  }
  cv.addEventListener("mousemove", e => {
    if (!geom || !pts.length) return;
    const rect = cv.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    let best = null, bestD = Infinity;
    for (const p of pts) {
      const d = Math.abs(geom.X(p.y) - mx);
      if (d < bestD) { bestD = d; best = p; }
    }
    hover = best;
    if (!best) { readout.textContent = ""; tip.hide(); draw(); return; }
    const yearLabel = best.y >= 100000
      ? t("year_month", {y: Math.floor(best.y / 100), m: best.y % 100})
      : t("fiscal_year_one", {y: best.y});
    if (view.resolvedType === "stacked" && geom.comps.length) {
      const parts = geom.comps
        .map(c => ({label: c.label,
                    p: c.pts.find(p => p.y === best.y)}))
        .filter(x => x.p)
        .sort((a, b) => Math.abs(b.p.v) - Math.abs(a.p.v));
      const total = parts.reduce((a, x) => a + x.p.v, 0);
      const shown = parts.slice(0, 6)
        .map(x => `${trLabel(x.label)} ${fmtYen(x.p.v)}`).join("／");
      readout.textContent =
        `${yearLabel}：${t("component_total")} ${fmtYen(total)}（${shown}` +
        (parts.length > 6 ? "／" + t("others_n", {n: parts.length - 6}) : "")
        + "）" + refSuffix(best);
    } else {
      readout.textContent =
        `${yearLabel}：${fmtYen(best.v)}` +
        (isNetDebt(best.s, best.k)
          ? `（${t("net_debt_colon", {sign: netDebtSign()})}）` : "") +
        `（${t("raw_label", {raw: displayRaw(best)})}）` + refSuffix(best);
    }
    tip.show((view.seriesName ? trLabel(view.seriesName) + "\n" : "") +
             readout.textContent, e.clientX, e.clientY);
    draw();
  });
  cv.addEventListener("mouseleave", () => { hover = null; readout.textContent = ""; tip.hide(); draw(); });
  return {
    set(points, v) {
      pts = points; view = v || {resolvedType: "line"};
      hover = null; readout.textContent = ""; draw();
    },
    redraw: draw,
  };
}

/* ---------- shared table / CSV / legend / notes ---------- */
function renderTable(tableId, pts, view) {
  view = view || {};
  const table = $(tableId);
  const netDebt = isNetDebt(view.seriesName, view.keyword) ||
    pts.some(p => isNetDebt(p.s, p.k));
  const maxAbs = pts.length ? Math.max(...pts.map(p => Math.abs(p.v))) : 0;
  const tUnit = unitForAmount(maxAbs);
  const tDec = maxAbs / tUnit.scale >= 1000 ? 1
    : maxAbs / tUnit.scale >= 100 ? 2 : maxAbs / tUnit.scale >= 10 ? 3 : 4;
  const cols = [t("th_year"), netDebt
    ? t("value_unit_netdebt", {unit: tUnit.label, sign: netDebtSign()})
    : t("value_unit", {unit: tUnit.label})];
  if (view.ratioNom) cols.push(t("col_ratio_nom"));
  if (view.ratioReal) cols.push(t("col_ratio_real"));
  if (view.gdpNom) cols.push(t("col_gdp_nom"));
  if (view.gdpReal) cols.push(t("col_gdp_real"));
  if (view.gdpGrowth) cols.push(t("col_gdp_growth"));
  if (view.minWage) cols.push(t("col_minwage"));
  if (view.median) cols.push(t("col_median"));
  cols.push(t("th_raw"), t("th_source"));
  table.querySelector("thead").innerHTML =
    "<tr>" + cols.map(c => `<th>${c}</th>`).join("") + "</tr>";
  const tb = table.querySelector("tbody");
  tb.innerHTML = "";
  const num = (v, dec) => v === null || v === undefined ? "—"
    : `<td class="num">${v.toLocaleString(LOCALES[LANG],
        {minimumFractionDigits: dec, maximumFractionDigits: dec})}</td>`;
  for (const p of pts) {
    const fy = p.y >= 100000 ? Math.floor(p.y / 100) : p.y;
    const warn = p.dis ? ' <span class="warn">' + t("mismatch") + "</span>" : "";
    let row = `<td>${p.y}</td><td class="num">${(p.v / tUnit.scale).toLocaleString(LOCALES[LANG], {minimumFractionDigits: tDec, maximumFractionDigits: tDec})}${warn}</td>`;
    if (view.ratioNom) row += num(ratioPct(p, "nominal_gdp"), 2);
    if (view.ratioReal) row += num(ratioPct(p, "real_gdp"), 2);
    if (view.gdpNom) row += num(refVal("nominal_gdp", fy), 4);
    if (view.gdpReal) row += num(refVal("real_gdp", fy), 4);
    if (view.gdpGrowth) row += num(refVal("real_gdp_growth", fy), 1);
    if (view.minWage) row += num(refVal("tokyo_min_wage", fy), 0);
    if (view.median)
      row += num(refVal("mhlw_scheduled_wage_median_monthly", fy), 0);
    row += `<td>${displayRaw(p)}</td><td><a href="${p.u}">${p.t}</a> p.${p.p}</td>`;
    const tr = document.createElement("tr");
    tr.innerHTML = row;
    tb.appendChild(tr);
  }
}
function downloadCsv(pts, view) {
  view = view || {};
  const netDebt = pts.some(p => isNetDebt(p.s, p.k));
  let head = "series,keyword,revision,fiscal_year,value_yen,value_trillion_yen";
  if (netDebt) head += ",sign_convention";
  if (view.ratioNom) head += ",nominal_gdp_ratio_pct";
  if (view.ratioReal) head += ",real_gdp_ratio_pct";
  if (view.gdpNom) head += ",nominal_gdp_trillion_yen";
  if (view.gdpReal) head += ",real_gdp_trillion_yen_2020_prices_chain_linked_published";
  if (view.gdpGrowth) head += ",real_gdp_growth_pct_yoy";
  if (view.minWage) head += ",tokyo_min_wage_yen_per_hour";
  if (view.median) head += ",mhlw_scheduled_wage_median_yen_per_month";
  head += ",amount_raw,title,page,source_url\n";
  let csv = head;
  for (const p of pts) {
    const fy = p.y >= 100000 ? Math.floor(p.y / 100) : p.y;
    const cells = [p.s, p.k, p.r, p.y, p.v, (p.v / 1e12).toFixed(6)];
    const push = v => cells.push(v === null || v === undefined ? "" : v);
    if (netDebt) push(isNetDebt(p.s, p.k)
      ? t("net_debt_full") : "");
    if (view.ratioNom) { const v = ratioPct(p, "nominal_gdp"); push(v === null ? null : v.toFixed(4)); }
    if (view.ratioReal) { const v = ratioPct(p, "real_gdp"); push(v === null ? null : v.toFixed(4)); }
    if (view.gdpNom) push(refVal("nominal_gdp", fy));
    if (view.gdpReal) push(refVal("real_gdp", fy));
    if (view.gdpGrowth) push(refVal("real_gdp_growth", fy));
    if (view.minWage) push(refVal("tokyo_min_wage", fy));
    if (view.median) push(refVal("mhlw_scheduled_wage_median_monthly", fy));
    cells.push(displayRaw(p), '"' + p.t.replace(/"/g, '""') + '"', p.p, p.u);
    csv += cells.join(",") + "\n";
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["\ufeff" + csv], {type: "text/csv"}));
  a.download = "series.csv"; a.click();
  URL.revokeObjectURL(a.href);
}
function renderLegend(prefix, view, selectedKw) {
  const el = $(prefix + "-legend");
  const items = [];
  if (view.resolvedType === "stacked" && view.components) {
    view.components.forEach((c, i) => items.push(
      `<span style="color:${PALETTE[i % PALETTE.length]}">■</span> ${trLabel(c.label)}` +
      (c.keyword === selectedKw ? t("selected") : "")));
  } else {
    const isLine = view.resolvedType === "line" ||
                   view.resolvedType === "log";
    items.push(`<span style="color:${LINE_COLOR}">■</span> ${trLabel(selectedKw)}（${t("left_axis", {unit: view.axisUnitLabel || t("unit_yen")})}` +
      (isNetDebt(view.seriesName, selectedKw)
        ? "、" + t("net_debt_colon", {sign: netDebtSign()}) : "") + "）" +
      (isLine
        ? `　<span style="color:${POINT_FILL}">●</span> ${t("points_legend")}`
        : ""));
  }
  for (const s of (view.secondaryLabels || []))
    items.push(`<span style="color:${s.color}">■</span> ${s.label}` +
      `（${t("right_axis_dashed", {title: s.axisTitle})}）`);
  el.innerHTML = items.join("　");
}
function refNoteText(pts, view) {
  const parts = [];
  const typeLabel = {line: t("type_line"), bar: t("type_bar"),
                     stacked: t("type_stacked"),
                     log: t("type_log")}[view.resolvedType];
  parts.push(t("format_label", {type: typeLabel}) +
    (view.type === "auto" ? t("auto_judged") : ""));
  if (view.stackedFallback) parts.push(t("stacked_fallback"));
  if (view.resolvedType === "stacked" && view.components)
    parts.push(t("stacked_note", {n: view.components.length}));
  if (view.resolvedType === "log") {
    const excluded = pts.filter(p => p.v <= 0).length;
    parts.push(t("log_note") +
      (excluded ? t("log_excluded", {n: excluded}) : ""));
  }
  const monthly = pts.some(p => p.y >= 100000);
  if (view.ratioNom) parts.push(t("note_ratio_nom"));
  if (view.ratioReal) parts.push(t("note_ratio_real"));
  if (view.gdpNom) parts.push(t("note_gdp_nom"));
  if (view.gdpReal) parts.push(t("note_gdp_real"));
  if (view.gdpGrowth) parts.push(t("note_gdp_growth"));
  if (monthly && (view.ratioNom || view.ratioReal))
    parts.push(t("note_monthly"));
  if (isNetDebt(view.seriesName, view.keyword) ||
      pts.some(p => isNetDebt(p.s, p.k)))
    parts.push(t("note_netdebt", {sign: netDebtSign()}));
  if (view.minWage) parts.push(t("note_minwage"));
  if (view.median) parts.push(t("note_median"));
  if (view.minWage || view.median) parts.push(t("note_wages"));
  if (view.ratioNom || view.ratioReal || view.gdpNom || view.gdpReal ||
      view.gdpGrowth || view.minWage || view.median)
    parts.push(t("note_reference"));
  return parts.join("／");
}
// Chart view state (type + overlays) is SHARED by both tabs and the
// year inputs are mirrored, so the same data selection renders the
// identical chart in 資料別 and 省庁別. (Root cause of the former
// divergence: each panel kept independent type/overlay/year state.)
const sharedView = {type: "auto", ratioNom: false, ratioReal: false,
  gdpNom: false, gdpReal: false, gdpGrowth: false, minWage: false,
  median: false};
const VIEW_CONTROLS = [["-type", "type", "value"],
  ["-ratio-nom", "ratioNom", "checked"],
  ["-ratio-real", "ratioReal", "checked"],
  ["-gdp-nom", "gdpNom", "checked"],
  ["-gdp-real", "gdpReal", "checked"],
  ["-gdp-growth", "gdpGrowth", "checked"],
  ["-minwage", "minWage", "checked"],
  ["-median", "median", "checked"]];
function readViewControls(prefix) {
  for (const [id, key, prop] of VIEW_CONTROLS)
    sharedView[key] = $(prefix + id)[prop] || (prop === "value" ? "auto" : false);
}
function syncViewControls() {
  for (const prefix of ["doc", "min"])
    for (const [id, key, prop] of VIEW_CONTROLS)
      $(prefix + id)[prop] = sharedView[key];
}
function panelView(prefix) { return {...sharedView}; }
// Shared render for both chart panels. Returns the resolved view (for CSV).
// pts here is already year-filtered by the caller with the mirrored
// year inputs; chartSpec re-applies the same range to components.
function renderPanel(prefix, chart, pts, s, r, kw) {
  const view = panelView(prefix);
  const y0 = parseInt($(prefix + "-y0").value);
  const y1 = parseInt($(prefix + "-y1").value);
  const spec = chartSpec(pts, s, r, kw, view, y0, y1);
  view.components = spec.components;
  view.resolvedType = spec.resolvedType;
  view.stackedFallback = spec.stackedFallback;
  const sec = spec.secondary;
  view.secondaryAxes = sec.axes;
  view.seriesName = s || "";
  view.keyword = kw || "";
  view.secondaryLabels = sec.series.map(s2 => (
    {label: s2.label, color: s2.color, axis: s2.axis,
     axisTitle: s2.axisTitle}));
  chart.set(pts, view);
  renderTable(prefix + "-points", pts, view);
  renderLegend(prefix, view, kw || "");
  $(prefix + "-refnote").textContent = refNoteText(pts, view);
  return view;
}
function wirePanelControls(prefix, render) {
  for (const [id] of VIEW_CONTROLS)
    $(prefix + id).onchange = () => {
      readViewControls(prefix); syncViewControls(); render();
    };
}

function fillSelect(sel, entries) {  // entries: [value, label]
  const prev = sel.value;
  sel.innerHTML = "";
  for (const [value, label] of entries) {
    const o = document.createElement("option");
    o.value = value; o.textContent = label;
    sel.appendChild(o);
  }
  if (entries.some(([v]) => v === prev)) sel.value = prev;
}
// groups: [{label, entries: [[value, label], ...]}, ...] -> <optgroup>s.
// Empty groups are skipped; the previous selection is kept if still present.
function fillSelectGrouped(sel, groups) {
  const prev = sel.value;
  sel.innerHTML = "";
  let hasPrev = false;
  for (const g of groups) {
    if (!g.entries.length) continue;
    const og = document.createElement("optgroup");
    og.label = g.label;
    for (const [value, label] of g.entries) {
      const o = document.createElement("option");
      o.value = value; o.textContent = label;
      og.appendChild(o);
      if (value === prev) hasPrev = true;
    }
    sel.appendChild(og);
  }
  if (hasPrev) sel.value = prev;
}
function yearFilter(pts, y0id, y1id) {
  const y0 = parseInt($(y0id).value), y1 = parseInt($(y1id).value);
  return pts.filter(p => (isNaN(y0) || p.y >= y0) && (isNaN(y1) || p.y <= y1));
}
function syncYearInputs(pts, y0id, y1id) {
  if (!pts.length) return;
  // Mirror to the other tab so both panels always share the year span.
  for (const prefix of ["doc", "min"]) {
    $(prefix + "-y0").value = pts[0].y;
    $(prefix + "-y1").value = pts[pts.length - 1].y;
  }
}
function mirrorYear(id) {
  const other = (id.startsWith("doc-") ? "min-" : "doc-") + id.slice(4);
  $(other).value = $(id).value;
}

/* ---------- 資料別 tab: 大分類 -> 系列 -> 区分 -> 会計 -> 項目 -> 地域・国 ---------- */
// 会計 and 地域・国 pulldowns appear only when the selected series
// breaks down that way (see parseEntry). Every option label carries
// counts and a year range. Selection resolves to exactly one cascade
// entry, whose original keyword drives chart/table/CSV.
const docChart = makeChart("doc-chart", "doc-readout");
function seriesOption(s) {
  const m = MANIFEST.series[s];
  return [s, `${trLabel(s)}（${t("items_n",{n:m.nInd})}・${rangeText(m.y0, m.y1, m.n)}）`];
}
function fillDocCategories() {
  fillSelect($("doc-category"), CATEGORIES
    .filter(c => seriesByCategory.get(c).length)
    .map(c => {
      const m = MANIFEST.categories[c];
      return [c, `${catLabel(c)}（${t("series_n",{n:m.series.length})}・${rangeText(m.y0, m.y1, m.n)}）`];
    }));
}
fillDocCategories();
function refreshCatNote() {
  $("doc-catnote").textContent = CATEGORY_META.map_present
    ? t("cat_note", {mapped: CATEGORY_META.mapped}) +
      (CATEGORY_META.unmapped_fallback
        ? t("cat_note_fallback", {n: CATEGORY_META.unmapped_fallback}) : "")
    : t("cat_note_none");
}
refreshCatNote();
function docEntry() {
  const entries = cascadeEntries($("doc-series").value,
                                 $("doc-revision").value);
  const account = $("doc-account-field").style.display === "none"
    ? null : $("doc-account").value;
  const region = $("doc-region-field").style.display === "none"
    ? null : $("doc-region").value;
  return entries.find(e => e.item === $("doc-keyword").value &&
                           e.account === account && e.region === region)
         || entries[0] || null;
}
function docPoints() {
  const e = docEntry();
  return e ? e.pts : [];
}
let docView = {};
function docRender() {
  const e = docEntry();
  const pts = yearFilter(docPoints(), "doc-y0", "doc-y1");
  docView = renderPanel("doc", docChart, pts, $("doc-series").value,
                        $("doc-revision").value, e ? e.k : "");
}
wirePanelControls("doc", docRender);
function docSyncRegions() {
  const entries = cascadeEntries($("doc-series").value,
                                 $("doc-revision").value);
  const account = $("doc-account-field").style.display === "none"
    ? null : $("doc-account").value;
  const mine = entries.filter(e => e.account === account &&
                                   e.item === $("doc-keyword").value);
  const regions = distinctSorted(mine, "region");
  $("doc-region-field").style.display = regions.length ? "" : "none";
  if (regions.length)
    fillSelect($("doc-region"), regions.map(rg => [rg,
      `${trLabel(rg)}（${entriesRangeLabel(mine.filter(e => e.region === rg))}）`]));
  syncYearInputs(docPoints(), "doc-y0", "doc-y1");
  docRender();
}
function docSyncKeywords() {
  const entries = cascadeEntries($("doc-series").value,
                                 $("doc-revision").value);
  const account = $("doc-account-field").style.display === "none"
    ? null : $("doc-account").value;
  const mine = entries.filter(e => e.account === account);
  const items = distinctSorted(mine, "item");
  fillSelect($("doc-keyword"), items.map(it => {
    const es = mine.filter(e => e.item === it);
    const nRegion = new Set(es.map(e => e.region).filter(Boolean)).size;
    return [it, `${trLabel(it)}（${nRegion ? t("regions_n",{n:nRegion}) + "・" : ""}` +
                `${entriesRangeLabel(es)}）`];
  }));
  docSyncRegions();
}
function docSyncAccounts() {
  const entries = cascadeEntries($("doc-series").value,
                                 $("doc-revision").value);
  const accounts = distinctSorted(entries, "account");
  $("doc-account-field").style.display = accounts.length ? "" : "none";
  if (accounts.length)
    fillSelect($("doc-account"), accounts.map(a => {
      const es = entries.filter(e => e.account === a);
      return [a, `${trLabel(a)}（${t("items_n",{n:new Set(es.map(e => e.item)).size})}・` +
                 `${entriesRangeLabel(es)}）`];
    }));
  docSyncKeywords();
}
function docSyncRevisions() {
  if (!loadedCats.has($("doc-category").value)) return;
  const s = $("doc-series").value;
  const revs = revisionsOf(s);
  const prevRev = $("doc-revision").value;
  fillSelect($("doc-revision"), revs.map(r => {
    const es = cascadeEntries(s, r);
    return [r, `${trLabel(r)}（${t("items_n",{n:es.length})}・${entriesRangeLabel(es)}）`];
  }));
  // prefer 実績/当初 as default revision (only when no valid prior choice,
  // so a language switch does not reset the user's selection)
  if (!revs.includes(prevRev))
    for (const pref of ["実績", "当初", "当初予算", "概算要求"])
      if (revs.includes(pref)) { $("doc-revision").value = pref; break; }
  docSyncAccounts();
}
const loadedFiles = new Set(), loadedCats = new Set();
// Data shards/catalog are gzip-compressed JSON stored as base64
// UTF-8 text (.json.gz.b64; the GitHub connector snapshot push
// accepts text only). Fetch text -> atob -> Uint8Array ->
// DecompressionStream('gzip').
function b64ToBytes(text) {
  const bin = atob(text.replace(/\s+/g, ""));
  const buf = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
  return buf;
}
async function gunzipBytes(buf) {
  if (typeof DecompressionStream === "undefined")
    throw new Error(t("gzip_unsupported"));
  const ds = new DecompressionStream("gzip");
  return new Uint8Array(await new Response(
    new Blob([buf]).stream().pipeThrough(ds)).arrayBuffer());
}
async function fetchJsonGz(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(url + " HTTP " + r.status);
  const buf = b64ToBytes(await r.text());
  return JSON.parse(new TextDecoder().decode(await gunzipBytes(buf)));
}
let loadSeq = 0;
async function loadCategory(cat, noteId) {
  if (loadedCats.has(cat)) return true;
  const files = (MANIFEST.categories[cat] || {files: []}).files
    .filter(f => !loadedFiles.has(f.f));
  const note = noteId ? $(noteId) : null;
  if (note) note.textContent = t("loading_data");
  try {
    for (const f of files) {
      const pts = await fetchJsonGz(f.f);
      for (const p of pts) SERIES.push(p);
      loadedFiles.add(f.f);
    }
  } catch (e) {
    if (note) note.textContent = t("load_failed") + " (" + e.message + ")";
    return false;
  }
  loadedCats.add(cat);
  rebuildIndex();
  if (note) note.textContent = "";
  return true;
}
async function loadAllCategories(noteId) {
  for (const c of CATEGORIES)
    if (seriesByCategory.get(c).length)
      if (!await loadCategory(c, noteId)) return false;
  return true;
}
function docSyncSeries() {
  const cat = $("doc-category").value;
  const prev = $("doc-series").value;
  fillSelect($("doc-series"),
             seriesByCategory.get(cat).map(seriesOption));
  if (prev && seriesByCategory.get(cat).includes(prev))
    $("doc-series").value = prev;
  const seq = ++loadSeq;
  loadCategory(cat, "doc-loading").then(ok => {
    if (ok && seq === loadSeq && $("doc-category").value === cat)
      docSyncRevisions();
  });
}
$("doc-category").onchange = docSyncSeries;
$("doc-series").onchange = docSyncRevisions;
$("doc-revision").onchange = docSyncAccounts;
$("doc-account").onchange = docSyncKeywords;
$("doc-keyword").onchange = docSyncRegions;
$("doc-region").onchange = () => {
  syncYearInputs(docPoints(), "doc-y0", "doc-y1"); docRender();
};
$("doc-y0").onchange = () => { mirrorYear("doc-y0"); docRender(); };
$("doc-y1").onchange = () => { mirrorYear("doc-y1"); docRender(); };
$("doc-csv").onclick = () =>
  downloadCsv(yearFilter(docPoints(), "doc-y0", "doc-y1"), docView);
// default: 長期債務残高 (in its category) if present
if (seriesNames.includes("長期債務残高")) {
  $("doc-category").value = categoryOf("長期債務残高");
  fillSelect($("doc-series"),
             seriesByCategory.get($("doc-category").value).map(seriesOption));
  $("doc-series").value = "長期債務残高";
}

/* ---------- 省庁別 tab ---------- */
// Ministry cascade, three grouped pulldowns (no mega-pulldown):
//   1) ministry, grouped 現行省庁 / 旧省庁 / その他機関 / 連結消去
//      （相殺消去等）, each option showing item count and year range;
//   2) 部局・外局 within the ministry （すべて / 本省/全体 / each bureau
//      or agency with items, counts shown; counts sum to the ministry
//      total, so no item is lost by the extra level);
//   3) breakdown item, grouped by 資料（series) / 区分（revision).
// Ministry keywords come from 省庁別/所管別 series, その他の事項経費:<省庁>
// inside 主要経費別 series, 国の財務書類（…・所管別） last segment,
// 国有財産現在額（月報881号） mid-keyword ministry, and 第9表
// 会計:歳出:省庁:部局. Aggregate rows （合計:… etc.) and non-ministry
// suffixes （決算見込, bare numbers) are left to the 資料別 tab.
const minChart = makeChart("min-chart", "min-readout");
function fillMinistryGroups() {
  if (!ministries.size) return;  // lazy: filled after all shards load
  const seen = new Set();
  const groups = [];
  const groupKeys = {"現行省庁":"group_current","旧省庁":"group_former",
                     "その他機関":"group_other",
                     "連結消去":"group_elimination"};
  const listed = new Set(MINISTRY_GROUPS.flatMap(([, names]) => names));
  for (const [glabel, names] of MINISTRY_GROUPS) {
    const entries = [];
    for (const m of names)
      if (ministries.has(m) && !seen.has(m)) {
        seen.add(m); entries.push(ministryOption(m));
      }
    if (glabel === "その他機関")
      for (const m of [...ministries.keys()]
             .sort((a, b) => a.localeCompare(b, "ja")))
        if (!seen.has(m) && !listed.has(m)) {
          seen.add(m); entries.push(ministryOption(m));
        }
    if (entries.length)
      groups.push({label: t(groupKeys[glabel] || glabel), entries});
  }
  fillSelectGrouped($("min-ministry"), groups);
}
let ministryReady = false;
async function ensureMinistry() {
  if (ministryReady) return;
  if (!await loadAllCategories("min-loading")) return;
  fillMinistryGroups();
  if (ministries.has("財務省")) $("min-ministry").value = "財務省";
  ministryReady = true;
  minSyncBureaus();
}

function minPoints() {
  return indicators.get($("min-series").value) || [];
}
let minView = {};
function minRender() {
  const pts = yearFilter(minPoints(), "min-y0", "min-y1");
  const p0 = pts[0] || minPoints()[0] || {};
  minView = renderPanel("min", minChart, pts, p0.s, p0.r, p0.k);
}
wirePanelControls("min", minRender);
function minSyncBureaus() {
  if (!ministryReady) return;
  const m = $("min-ministry").value;
  const bureaus = ministryBureaus(m);
  const total = bureaus.reduce((a, [, n]) => a + n, 0);
  const entries = [[BUREAU_ALL,
    `${t("bureau_all")}（${t("items_n", {n: total})}）`]];
  for (const [bureau, n, y0, y1] of bureaus)
    entries.push([bureau,
      `${bureau === BUREAU_MAIN ? t("bureau_main") : trLabel(bureau)}` +
      `（${t("items_n", {n})}・${t("fiscal_years", {range: `${y0}–${y1}`})}）`]);
  fillSelect($("min-bureau"), entries);
  minSyncSeries();
}
function minSyncSeries() {
  if (!ministryReady) return;
  const items = ministryItems($("min-ministry").value,
                              $("min-bureau").value || BUREAU_ALL);
  const byGroup = new Map();  // "資料 / 区分" -> entries
  for (const e of items) {
    const g = `${trLabel(e.s)} / ${trLabel(e.r)}`;
    if (!byGroup.has(g)) byGroup.set(g, []);
    byGroup.get(g).push(e);
  }
  const groups = [...byGroup.entries()]
    .sort((a, b) => a[0].localeCompare(b[0], "ja"))
    .map(([label, es]) => ({label, entries: es
      .sort((a, b) => a.rank - b.rank ||
            a.label.localeCompare(b.label, "ja", {numeric: true}))
      .map(e => [e.key, `${trLabel(e.labelBase)}（${rangeText(...e.range)}）`])}));
  fillSelectGrouped($("min-series"), groups);
  syncYearInputs(minPoints(), "min-y0", "min-y1");
  minRender();
}
$("min-ministry").onchange = minSyncBureaus;
$("min-bureau").onchange = minSyncSeries;
$("min-series").onchange = () => {
  syncYearInputs(minPoints(), "min-y0", "min-y1"); minRender();
};
$("min-y0").onchange = () => { mirrorYear("min-y0"); minRender(); };
$("min-y1").onchange = () => { mirrorYear("min-y1"); minRender(); };
$("min-csv").onclick = () =>
  downloadCsv(yearFilter(minPoints(), "min-y0", "min-y1"), minView);

/* ---------- tabs ---------- */
const charts = {doc: docChart, min: minChart};
for (const name of ["doc", "min", "search"]) {
  $("tabbtn-" + name).onclick = () => {
    for (const n of ["doc", "min", "search"]) {
      $("tabbtn-" + n).classList.toggle("active", n === name);
      $("panel-" + n).classList.toggle("active", n === name);
    }
    if (name === "min") ensureMinistry();
    if (name === "search") ensureSearchInit();
    if (charts[name]) charts[name].redraw();  // canvas sized while visible
  };
}
window.addEventListener("resize", () => { docChart.redraw(); minChart.redraw(); });

docSyncSeries();

/*SEARCH-BEGIN*/
/* ---------- full-text search over sharded bigram index ----------
   Index built by build_search_index.py into search/ next to this page.
   Browser fetches only term shards for the query bigrams. */
const FTS = {manifest: null, arrays: null, shardCache: new Map(),
             metaCache: new Map(), base: "search/"};
const TF_APPROX = [1, 2, 3, 4, 6, 9, 14, 22];
const ALLOWED = cp =>
  (cp >= 0x30 && cp <= 0x39) || (cp >= 0x61 && cp <= 0x7A) ||
  (cp >= 0x3041 && cp <= 0x3096) || (cp >= 0x30A1 && cp <= 0x30FA) ||
  cp === 0x30FC || (cp >= 0x3400 && cp <= 0x4DBF) ||
  (cp >= 0x4E00 && cp <= 0x9FFF) || (cp >= 0xF900 && cp <= 0xFAFF) ||
  (cp >= 0x20000 && cp <= 0x2A6DF);
const normalizeText = t =>
  t.normalize("NFKC").toLowerCase().replace(/\s+/g, "");
function shardOf(cp1, cp2, nShards) {
  let h = (Math.imul(cp1, 0x9E3779B1) ^ Math.imul(cp2, 0x85EBCA6B)) >>> 0;
  h = (h ^ (h >>> 13)) >>> 0; h = Math.imul(h, 0xC2B2AE35) >>> 0;
  h = (h ^ (h >>> 16)) >>> 0;
  return h % nShards;
}
async function fetchGz(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(url + " HTTP " + r.status);
  // Full-text index shards are likewise stored as base64 text
  // (.bin.gz.b64 / .json.gz.b64) for text-only snapshot push.
  return gunzipBytes(b64ToBytes(await r.text()));
}
function Reader(buf) { this.buf = buf; this.i = 0; }
Reader.prototype.varint = function () {
  let v = 0, shift = 0;
  for (;;) {
    const b = this.buf[this.i++];
    v += (b & 0x7F) * Math.pow(2, shift);
    if (!(b & 0x80)) return v;
    shift += 7;
  }
};
async function ftsInit() {
  if (FTS.manifest) return FTS.manifest;
  const r = await fetch(FTS.base + "manifest.json");
  if (!r.ok) throw new Error("manifest HTTP " + r.status);
  FTS.manifest = await r.json();
  const buf = await fetchGz(FTS.base + "docarrays.bin.gz.b64");
  const rd = new Reader(buf);
  const n = rd.varint();
  const lens = new Uint32Array(n);
  for (let i = 0; i < n; i++) lens[i] = rd.varint();
  FTS.arrays = {lens, hosts: buf.slice(rd.i, rd.i + n),
                types: buf.slice(rd.i + n, rd.i + 2 * n)};
  return FTS.manifest;
}
async function termPostings(cp1, cp2) {
  const m = FTS.manifest;
  const s = shardOf(cp1, cp2, m.shards);
  if (!FTS.shardCache.has(s)) {
    const buf = await fetchGz(
      FTS.base + "terms-" + String(s).padStart(4, "0") + ".bin.gz.b64");
    const rd = new Reader(buf);
    const nTerms = rd.varint();
    const map = new Map();
    for (let t = 0; t < nTerms; t++) {
      const a = rd.varint(), b = rd.varint(), df = rd.varint(),
            len = rd.varint();
      map.set(a * 0x110000 + b, {df, off: rd.i, len, buf});
      rd.i += len;
    }
    FTS.shardCache.set(s, map);
  }
  const ent = FTS.shardCache.get(s).get(cp1 * 0x110000 + cp2);
  if (!ent) return null;
  const rd = new Reader(ent.buf); rd.i = ent.off;
  const end = ent.off + ent.len;
  const docs = new Uint32Array(ent.df), tfs = new Uint8Array(ent.df);
  let prev = 0;
  for (let i = 0; rd.i < end; i++) {
    const v = rd.varint();
    prev += Math.floor(v / 8);
    docs[i] = prev; tfs[i] = v % 8;
  }
  return {df: ent.df, docs, tfs};
}
async function docMeta(docid) {
  const m = FTS.manifest;
  const s = Math.floor(docid / m.meta_per_shard);
  if (!FTS.metaCache.has(s)) {
    const buf = await fetchGz(
      FTS.base + "docs-" + String(s).padStart(3, "0") + ".json.gz.b64");
    FTS.metaCache.set(s, JSON.parse(new TextDecoder().decode(buf)));
  }
  return FTS.metaCache.get(s)[docid % m.meta_per_shard];
}
async function docText(meta) {
  if (!meta.tp) return "";
  const [fileIdx, off, compLen, innerOff] = meta.tp;
  const url = FTS.base + "text-" + String(fileIdx).padStart(3, "0") + ".bin";
  let buf;
  const r = await fetch(url, {headers: {Range: `bytes=${off}-${off + compLen - 1}`}});
  if (!r.ok && r.status !== 206) throw new Error("text HTTP " + r.status);
  const raw = new Uint8Array(await r.arrayBuffer());
  // If the host ignored Range, raw is the whole file: slice the block out.
  const block = (r.status === 206 || raw.length === compLen)
    ? raw : raw.slice(off, off + compLen);
  if (typeof DecompressionStream === "undefined")
    throw new Error(t("gzip_unsupported"));
  const ds = new DecompressionStream("gzip");
  const plain = new Uint8Array(await new Response(
    new Blob([block]).stream().pipeThrough(ds)).arrayBuffer());
  // This doc's text runs from innerOff to the next doc in the block;
  // we only know its char length, so decode from innerOff and cut.
  return new TextDecoder().decode(plain.slice(innerOff))
    .slice(0, meta.tp[4]);
}
function queryBigrams(query) {
  const terms = query.trim().split(/\s+/).filter(Boolean)
    .map(normalizeText).filter(Boolean);
  const grams = [], phrases = [];
  for (const term of terms) {
    const cps = [...term].map(c => c.codePointAt(0));
    const allowed = cps.filter(ALLOWED);
    if (allowed.length < 2) return {error: term};
    phrases.push(term);
    for (let i = 0; i + 1 < cps.length; i++)
      if (ALLOWED(cps[i]) && ALLOWED(cps[i + 1]))
        grams.push([cps[i], cps[i + 1]]);
  }
  // dedupe bigrams
  const seen = new Set(), uniq = [];
  for (const g of grams) {
    const k = g[0] * 0x110000 + g[1];
    if (!seen.has(k)) { seen.add(k); uniq.push(g); }
  }
  return {grams: uniq, phrases};
}
async function ftsSearch(query, hostFilter, typeFilter) {
  const m = await ftsInit();
  const {grams, phrases, error} = queryBigrams(query);
  if (error) return {error};
  if (!grams.length) return {hits: 0, results: []};
  const lists = [];
  for (const [a, b] of grams) {
    const p = await termPostings(a, b);
    if (!p) return {hits: 0, results: [], phrases};
    lists.push(p);
  }
  lists.sort((x, y) => x.df - y.df);
  const {lens, hosts, types} = FTS.arrays;
  const avgLen = m.avg_doc_len, N = m.docs, k1 = 1.2, bpar = 0.75;
  const idf = lists.map(p =>
    Math.log(1 + (N - p.df + 0.5) / (p.df + 0.5)));
  const scored = [];
  outer:
  for (let i = 0; i < lists[0].docs.length; i++) {
    const docid = lists[0].docs[i];
    if (hostFilter !== "" && hosts[docid] !== hostFilter) continue;
    if (typeFilter !== "" && types[docid] !== typeFilter) continue;
    let score = 0;
    for (let j = 0; j < lists.length; j++) {
      const p = lists[j];
      // binary search docid in p.docs
      let lo = 0, hi = p.docs.length - 1, found = -1;
      while (lo <= hi) {
        const mid = (lo + hi) >> 1;
        if (p.docs[mid] === docid) { found = mid; break; }
        if (p.docs[mid] < docid) lo = mid + 1; else hi = mid - 1;
      }
      if (found < 0) continue outer;
      const tf = TF_APPROX[p.tfs[found]];
      score += idf[j] * tf * (k1 + 1) /
        (tf + k1 * (1 - bpar + bpar * lens[docid] / avgLen));
    }
    scored.push({docid, score});
  }
  scored.sort((x, y) => y.score - x.score);
  return {hits: scored.length, candidates: scored, phrases};
}
function makeSnippet(text, phrases) {
  for (const ph of phrases) {
    const i = text.indexOf(ph);
    if (i >= 0) {
      const s = Math.max(0, i - 40), e = Math.min(text.length, i + ph.length + 60);
      return {found: true, html: escapeHtml(text.slice(s, i)) + "<mark>" +
        escapeHtml(text.slice(i, i + ph.length)) + "</mark>" +
        escapeHtml(text.slice(i + ph.length, e))};
    }
  }
  return {found: false, html: escapeHtml(text.slice(0, 100))};
}
const escapeHtml = t => t.replace(/[&<>"']/g,
  c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

/* ---------- unified catalog + full-text search ----------
   One query box searches both sources; results are merged by URL.
   Ranking: Reciprocal Rank Fusion (RRF), k=60, equal weights:
     rrf(doc) = (catalog rank ? 1/(60+rank) : 0)
              + (full-text rank ? 1/(60+rank) : 0)
   Ranks are 1-based within each source's own ranking (catalog:
   field-weighted term score, see catalogSearch; full-text: BM25).
   Only the top MERGE_WINDOW of each source enter the merge (full-text
   metadata is fetched for those), so a document ranked below the
   window in one source shows only the other source's badge.
   Hit counts per source are exact totals, not window sizes. */
const MERGE_WINDOW = 100, DISPLAY_MAX = 50, RRF_K = 60;
const SEARCH_STATE = {catalog: null, catalogError: null};

function prepareCatalog(data) {
  for (const d of data) {
    d._t = normalizeText(d.t || "");
    d._sec = normalizeText(d.sec || "");
    d._u = normalizeText(d.u || "");
    d._hay = d._t + " " + d._u + " " + d._sec;
    const t = Date.parse(d.lm || "");
    d._lmTime = isNaN(t) ? 0 : t;
  }
  return data;
}
function catalogSearch(query, ty, host) {
  const terms = query.trim().split(/\s+/).filter(Boolean).map(normalizeText)
    .filter(Boolean);
  if (!terms.length || !SEARCH_STATE.catalog)
    return {hits: 0, ranked: [], terms};
  const phrase = terms.join("");
  const scored = [];
  for (const d of SEARCH_STATE.catalog) {
    if (ty && d.ty !== ty) continue;
    if (host && d.h !== host) continue;
    if (!terms.every(t => d._hay.includes(t))) continue;
    // field-weighted score: title 10 / section 3 / URL 2 per term,
    // +10 if the whole phrase appears adjacently in the title
    let score = 0;
    for (const t of terms) {
      if (d._t.includes(t)) score += 10;
      if (d._sec.includes(t)) score += 3;
      if (d._u.includes(t)) score += 2;
    }
    if (terms.length > 1 && d._t.includes(phrase)) score += 10;
    scored.push({doc: d, score});
  }
  scored.sort((a, b) => b.score - a.score ||
    b.doc._lmTime - a.doc._lmTime ||
    (a.doc.u < b.doc.u ? -1 : a.doc.u > b.doc.u ? 1 : 0));
  const ranked = scored.slice(0, MERGE_WINDOW)
    .map((e, i) => ({doc: e.doc, score: e.score, rank: i + 1}));
  return {hits: scored.length, ranked, terms};
}
function urlKey(u) {
  try {
    const x = new URL(u);
    let path = x.pathname;
    try { path = decodeURIComponent(path); } catch (e) { /* keep raw */ }
    return x.host.toLowerCase() + path + x.search;
  } catch (e) { return String(u || ""); }
}
function mergeResults(catRanked, ftsRanked) {
  const byKey = new Map();
  const entry = key => {
    if (!byKey.has(key))
      byKey.set(key, {key, cat: null, fts: null, rrf: 0});
    return byKey.get(key);
  };
  for (const c of catRanked) {
    const e = entry(urlKey(c.doc.u));
    e.cat = c; e.rrf += 1 / (RRF_K + c.rank);
  }
  for (const f of ftsRanked) {
    if (!f.meta || !f.meta.u) continue;
    const e = entry(urlKey(f.meta.u));
    e.fts = f; e.rrf += 1 / (RRF_K + f.rank);
  }
  const merged = [...byKey.values()];
  merged.sort((a, b) => b.rrf - a.rrf ||
    ((b.cat && b.fts) ? 1 : 0) - ((a.cat && a.fts) ? 1 : 0) ||
    ((b.fts && b.fts.score) || 0) - ((a.fts && a.fts.score) || 0) ||
    ((b.cat && b.cat.score) || 0) - ((a.cat && a.cat.score) || 0) ||
    (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
  return merged;
}
async function unifiedSearch(query, ty, host) {
  const notices = [];
  if (!query.trim()) return {error: "empty", notices};
  // --- catalog side (synchronous scan of catalog.json.gz.b64) ---
  let cat = null;
  if (SEARCH_STATE.catalog) cat = catalogSearch(query, ty, host);
  else notices.push(t("search_catalog_fail"));
  // --- full-text side (sharded index under search/) ---
  let ftsHits = null, ftsRanked = [], phrases = [];
  const qb = queryBigrams(query);
  if (qb.error) {
    notices.push(t("search_term_short", {term: qb.error}));
  } else {
    try {
      const m = await ftsInit();
      const hostId = host === "" ? "" : m.hosts.indexOf(host);
      if (hostId === -1) {
        ftsHits = 0;  // host absent from the full-text index
      } else {
        const res = await ftsSearch(query, hostId,
          ty === "" ? "" : (ty === "sheet" ? 1 : 0));
        ftsHits = res.hits; phrases = res.phrases || [];
        const top = (res.candidates || []).slice(0, MERGE_WINDOW);
        ftsRanked = await Promise.all(top.map(async (c, i) => {
          let meta = null;
          try { meta = await docMeta(c.docid); } catch (e) { /* dropped */ }
          return {docid: c.docid, score: c.score, rank: i + 1, meta};
        }));
        const dropped = ftsRanked.filter(f => !f.meta).length;
        if (dropped) notices.push(t("search_meta_fail", {total: top.length, n: dropped}));
      }
    } catch (e) {
      notices.push(t("search_no_index"));
    }
  }
  const merged = mergeResults(cat ? cat.ranked : [], ftsRanked);
  return {
    catHits: cat ? cat.hits : null,
    ftsHits,
    bothCount: merged.filter(e => e.cat && e.fts).length,
    merged, phrases, notices,
  };
}
/*SEARCH-END*/

/* ---------- unified search tab (DOM wiring) ---------- */
function refreshSearchStatus() {
  const parts = [];
  if (SEARCH_STATE.catalog)
    parts.push(t("status_catalog_n", {n: fmtNum(SEARCH_STATE.catalog.length)}));
  else if (SEARCH_STATE.catalogError)
    parts.push(t("status_catalog_fail"));
  if (FTS.manifest)
    parts.push(t("status_fts_n", {docs: fmtNum(FTS.manifest.docs), chars: (FTS.manifest.total_chars / 1e8).toFixed(1)}));
  else if (SEARCH_STATE.ftsError)
    parts.push(t("status_no_index"));
  if (parts.length) $("search-status").textContent = parts.join(" ／ ");
}
function refreshHostOptions() {
  const hosts = new Set();
  if (SEARCH_STATE.catalog)
    for (const d of SEARCH_STATE.catalog) hosts.add(d.h);
  if (FTS.manifest) for (const h of FTS.manifest.hosts) hosts.add(h);
  const sel = $("shost"), prev = sel.value;
  sel.innerHTML = '<option value="">' + t("all") + "</option>";
  for (const h of [...hosts].sort()) {
    const o = document.createElement("option");
    o.value = h; o.textContent = h; sel.appendChild(o);
  }
  if ([...hosts].includes(prev)) sel.value = prev;
}
let searchInitStarted = false;
function ensureSearchInit() {
  if (searchInitStarted) return;
  searchInitStarted = true;
  fetchJsonGz("catalog.json.gz.b64").then(data => {
  SEARCH_STATE.catalog = prepareCatalog(data);
  refreshHostOptions(); refreshSearchStatus();
}).catch(e => {
  SEARCH_STATE.catalogError = e.message; refreshSearchStatus();
});
ftsInit().then(() => {
    refreshHostOptions(); refreshSearchStatus();
  }).catch(e => {
    SEARCH_STATE.ftsError = e.message; refreshSearchStatus();
  });
}

async function runUnifiedSearch() {
  const box = $("search-results"), hitsEl = $("search-hits");
  const query = $("sq").value;
  if (!query.trim()) { hitsEl.textContent = t("enter_keyword"); return; }
  box.innerHTML = ""; hitsEl.textContent = t("searching");
  const res = await unifiedSearch(query, $("sty").value, $("shost").value);
  const counts = [];
  if (res.catHits !== null)
    counts.push(t("hits_catalog", {n: fmtNum(res.catHits)}));
  if (res.ftsHits !== null)
    counts.push(t("hits_fts", {n: fmtNum(res.ftsHits)}));
  if (res.catHits !== null && res.ftsHits !== null)
    counts.push(t("hits_both", {n: fmtNum(res.bothCount), window: MERGE_WINDOW}));
  const show = res.merged.slice(0, DISPLAY_MAX);
  hitsEl.textContent = counts.join(" ／ ") +
    (res.merged.length > show.length
      ? t("hits_showing", {n: show.length}) : "") +
    (res.notices.length ? "　" + res.notices.join(" ") : "");
  // snippets for displayed full-text hits (phrase-verified highlight;
  // bigram-only matches show the text head without a highlight)
  let snippetBudget = 20;  // cap text-block fetches per query
  await Promise.all(show.map(async e => {
    e.snippet = null;
    if (!e.fts || !FTS.manifest || !FTS.manifest.has_text) return;
    if (snippetBudget-- <= 0) return;
    try {
      e.snippet = makeSnippet(await docText(e.fts.meta), res.phrases);
    } catch (err) { /* snippet optional */ }
  }));
  for (const e of show) {
    const d = e.cat ? e.cat.doc : null;
    const m = e.fts ? e.fts.meta : null;
    const url = d ? d.u : m.u;
    const title = (d && d.t) || (m && m.t) || url;
    const ty = d ? d.ty : m.ty;
    const host = d ? d.h : (FTS.manifest.hosts[m.h] || "");
    const sec = (d && d.sec) || (m && m.sec) || "";
    const lm = (d && d.lm) || (m && m.lm) || "";
    const badges =
      (e.cat ? '<span class="badge badge-cat">' + t("badge_cat") + "</span>" : "") +
      (e.fts ? '<span class="badge badge-fts">' + t("badge_fts") + "</span>" : "");
    const div = document.createElement("div");
    div.className = "hit";
    div.innerHTML = `<a href="${escapeHtml(url)}">${escapeHtml(title)}</a>${badges}` +
      `<div class="meta">${ty === "pdf" ? "PDF" : t("spreadsheet")} / ` +
      `${escapeHtml(host)}${sec ? " / " + escapeHtml(sec) : ""}` +
      `${lm ? " / " + escapeHtml(t("updated", {date: lm})) : ""}<br>${escapeHtml(url)}</div>` +
      (e.snippet && e.snippet.html
        ? `<div class="snippet">…${e.snippet.html}…` +
          (e.snippet.found ? "" : t("snippet_partial")) + "</div>"
        : "");
    box.appendChild(div);
  }
  if (!show.length && !res.notices.length)
    hitsEl.textContent += "　" + t("no_results");
}
$("ssearch").onclick = runUnifiedSearch;
$("sq").onkeydown = e => { if (e.key === "Enter") runUnifiedSearch(); };

/* ---------- language switcher ---------- */
function applyI18n() {
  document.documentElement.lang = LANG;
  document.documentElement.dir = (LANG === "ar" || LANG === "he") ? "rtl" : "ltr";
  document.title = t("title");
  for (const el of document.querySelectorAll("[data-i18n]"))
    el.textContent = t(el.getAttribute("data-i18n"));
  for (const el of document.querySelectorAll("[data-i18n-ph]"))
    el.placeholder = t(el.getAttribute("data-i18n-ph"));
  for (const el of document.querySelectorAll("[data-i18n-aria]"))
    el.setAttribute("aria-label", t(el.getAttribute("data-i18n-aria")));
  $("source-note").textContent = t("source_note", {date: AS_OF});
  const sel = $("lang-select");
  if (sel.value !== LANG) sel.value = LANG;
  fillDocCategories(); refreshCatNote();
  const cat = $("doc-category").value;
  docSyncSeries();
  if (cat) { $("doc-category").value = cat; docSyncSeries(); }
  fillMinistryGroups();
  minSyncBureaus();
  refreshHostOptions(); refreshSearchStatus();
}
{
  const sel = $("lang-select");
  for (const [code, name] of LANGS) {
    const o = document.createElement("option");
    o.value = code; o.textContent = name; sel.appendChild(o);
  }
  sel.value = LANG;
  sel.onchange = () => {
    LANG = sel.value;
    try {
      localStorage.setItem("mof-lang", LANG);
      const u = new URL(location.href);
      u.searchParams.set("lang", LANG);
      history.replaceState(null, "", u);
    } catch (e) { /* ignore */ }
    applyI18n();
  };
  if (LANG !== "ja") applyI18n();
  else { document.documentElement.lang = "ja";
         $("source-note").textContent = t("source_note", {date: AS_OF}); }
}
</script>
<script>
(function () {
  const root = document.documentElement;
  const btn = document.getElementById("theme-toggle");
  const icon = document.getElementById("theme-icon");
  const label = document.getElementById("theme-label");

  function applyTheme(mode, save) {
    const isDark = mode === "dark";
    root.dataset.theme = isDark ? "dark" : "light";
    if (icon) icon.textContent = isDark ? "☀️" : "🌙";
    const tt = (k, ja) => (window.MOF_I18N ? window.MOF_I18N.t(k) : ja);
    if (label) label.textContent = isDark ? tt("theme_light", "ライト") : tt("theme_dark", "ダーク");
    if (btn) btn.setAttribute("aria-label", tt("theme_toggle_aria", "ライト／ダークモード切替"));
    if (save) {
      try { localStorage.setItem("mof-theme", mode); } catch (_) {}
    }
    window.dispatchEvent(new Event("resize"));
  }

  let initial = "light";
  try {
    const saved = localStorage.getItem("mof-theme");
    if (saved === "dark" || saved === "light") {
      initial = saved;
    } else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
      initial = "dark";
    }
  } catch (_) {}
  applyTheme(initial, false);

  if (btn) {
    btn.addEventListener("click", function () {
      applyTheme(root.dataset.theme === "dark" ? "light" : "dark", true);
    });
  }
  const langSel = document.getElementById("lang-select");
  if (langSel) langSel.addEventListener("change", function () {
    applyTheme(root.dataset.theme === "dark" ? "dark" : "light", false);
  });
})();
</script>
<script>
(function () {
  const modeSelect = document.getElementById("min-view-mode");
  const modeSeries = document.getElementById("min-mode-series");
  const modeKamoku = document.getElementById("min-mode-kamoku");
  if (!modeSelect || !modeSeries || !modeKamoku) return;

  let kmData = null;
  let kmFts = null;
  let kmFiltered = [];
  let kmLoading = false;
  let kmLoadState = "initial";  // initial | loading | loaded | error
  let kmAgencies = [];
  // i18n helpers: the main script exposes live t()/trLabel()/locale
  // via window.MOF_I18N; the ja argument is only a fallback for when
  // that script is absent (same pattern as the theme script's tt()).
  const kmT = (key, vars, ja) => {
    if (window.MOF_I18N && window.MOF_I18N.t)
      return window.MOF_I18N.t(key, vars);
    let s = ja || key;
    if (vars) for (const k in vars) s = s.split("{" + k + "}").join(vars[k]);
    return s;
  };
  const kmTr = s => (window.MOF_I18N && window.MOF_I18N.trLabel)
    ? window.MOF_I18N.trLabel(s) : s;
  const kmLocale = () =>
    (window.MOF_I18N && window.MOF_I18N.locale) || "ja-JP";
  const kmNum = (v, opts) => v.toLocaleString(kmLocale(), opts);
  const KM_ORG_TYPE_KEYS = {"内部部局": "km_org_internal",
    "内部部局・官房": "km_org_internal_secretariat",
    "外局": "km_org_external", "特別の機関": "km_org_special",
    "その他": "km_org_other"};
  const kmOrgTypeLabel = v => KM_ORG_TYPE_KEYS[v]
    ? kmT(KM_ORG_TYPE_KEYS[v], null, v) : kmTr(v);
  const kmLabelOf = r => [r.org, r.moku || r.kou || r.detail]
    .filter(Boolean).map(kmTr).join(" / ");

  function toBigrams(text) {
    const s = String(text || "").toLowerCase().replace(/\s+/g, "");
    if (!s) return [];
    if (s.length === 1) return [s];
    const out = [];
    for (let i = 0; i < s.length - 1; i++) out.push(s.slice(i, i + 2));
    return [...new Set(out)];
  }

  function ftsMatchIds(query) {
    if (!kmFts || !kmFts.index || !kmFts.doc_count) return null;
    const tokens = String(query || "").trim().split(/\s+/).filter(Boolean);
    if (!tokens.length) return null;
    let allowed = null;
    for (const tok of tokens) {
      for (const bg of toBigrams(tok)) {
        const hits = kmFts.index[bg];
        if (!hits) return new Set();
        const hitSet = new Set(hits);
        allowed = allowed === null ? hitSet : new Set([...allowed].filter(id => hitSet.has(id)));
        if (allowed.size === 0) return allowed;
      }
    }
    return allowed;
  }

  const elFile = document.getElementById("km-file");
  const elAgency = document.getElementById("km-agency");
  const elOrgType = document.getElementById("km-org-type");
  const elOrg = document.getElementById("km-org");
  const elQ = document.getElementById("km-q");
  const elStatus = document.getElementById("km-status");
  const elCount = document.getElementById("km-count");
  const elTotal = document.getElementById("km-total");
  const elBody = document.querySelector("#km-table tbody");
  const elNote = document.getElementById("km-note");
  const elCanvas = document.getElementById("km-chart");
  const kmTip = elCanvas ? chartTooltip(elCanvas) : null;
  let kmHits = [];  // {x,y,text} in CSS px, rebuilt every draw
  if (elCanvas) {
    elCanvas.addEventListener("mousemove", e => {
      const rect = elCanvas.getBoundingClientRect();
      const mx = e.clientX - rect.left, my = e.clientY - rect.top;
      let best = null, bestD = 48 * 48;
      for (const h of kmHits) {
        const d = (h.x - mx) ** 2 + (h.y - my) ** 2;
        if (d < bestD) { bestD = d; best = h; }
      }
      if (best) kmTip.show(best.text, e.clientX, e.clientY);
      else kmTip.hide();
    });
    elCanvas.addEventListener("mouseleave", () => kmTip && kmTip.hide());
  }

  function esc(s) {
    return String(s || "").replace(/[&<>"']/g, c => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  }

  function fmtNum(v) {
    return (typeof v === "number" && isFinite(v)) ? kmNum(v) : "—";
  }

  // #km-status / #km-chart-title are JS-owned once this script runs:
  // drop data-i18n so applyI18n() on language switch cannot overwrite
  // the loaded status / unit-suffixed title with the initial strings.
  // The language-change handler below re-renders them instead.
  const elKmTitle = document.getElementById("km-chart-title");
  if (elStatus) elStatus.removeAttribute("data-i18n");
  if (elKmTitle) elKmTitle.removeAttribute("data-i18n");
  let kmStatusRender = () => kmT("km_status_initial", null,
    "「予算の中身の内訳」を選ぶと明細データを読み込みます。");
  function setKmStatus(key, vars, ja) {
    // vars may be a function so numbers re-format in the new locale
    // when the status is re-rendered on language switch.
    kmStatusRender = () => kmT(key,
      typeof vars === "function" ? vars() : vars, ja);
    elStatus.textContent = kmStatusRender();
  }

  function formatSourceLink(src) {
    const raw = String(src || "").trim();
    if (!raw) return "—";
    const parts = raw.split("::");
    const url = parts[0];
    const member = parts[1] || "";
    if (/^https?:\/\//i.test(url)) {
      const label = kmT("km_source_original", null, "出典（原典）");
      return `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>`;
    }
    return esc(member || raw.split("/").pop() || raw);
  }

  function fillSelect(sel, values) {
    const cur = sel.value;
    sel.innerHTML = '<option value="" data-i18n="all">' +
      esc(kmT("all", null, "すべて")) + "</option>" +
      values.map(v =>
        `<option value="${esc(v)}">${esc(kmTr(v))}</option>`).join("");
    if (values.includes(cur)) sel.value = cur;
  }

  function syncOrgOptions() {
    if (!kmData) return;
    const ag = elAgency.value;
    const ot = elOrgType.value;
    const orgs = [...new Set(kmData
      .filter(r => (!ag || r.agency === ag) && (!ot || r.org_type === ot))
      .map(r => r.org).filter(Boolean))].sort();
    fillSelect(elOrg, orgs);
  }

  function drawKamokuChart(rows) {
    if (!elCanvas) return;
    const dpr = window.devicePixelRatio || 1;
    const rect = elCanvas.getBoundingClientRect();
    const W = Math.max(320, rect.width || 800);
    const H = 360;
    elCanvas.width = W * dpr;
    elCanvas.height = H * dpr;
    const ctx = elCanvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const isDark = document.documentElement.dataset.theme === "dark";
    const txtColor = isDark ? "#e8eaed" : "#3c4043";
    const subColor = isDark ? "#9aa0a6" : "#5f6368";
    const gridColor = isDark ? "#3c4043" : "#e8eaed";
    const barCurr = isDark ? "#8ab4f8" : "#1a73e8";
    const barPrev = isDark ? "#5f6368" : "#bdc1c6";

    ctx.clearRect(0, 0, W, H);
    kmHits = [];

    const top = [...rows]
      .filter(r => typeof r.amount_thousand_yen === "number" && r.amount_thousand_yen > 0)
      .sort((a, b) => b.amount_thousand_yen - a.amount_thousand_yen)
      .slice(0, 12);

    // Same chart-type selector as other items （自動/折れ線/棒/積み上げ/対数）.
    // 科目別 data is multi-year (amounts[] aligned to __kmYears);
    // line/log draw one line per top item over all years, stacked stacks
    // per year, bar keeps latest-vs-prev horizontal comparison. 自動=折れ線.
    const kmTypeEl = document.getElementById("km-type");
    const kmType = kmTypeEl ? kmTypeEl.value : "auto";
    const kmTitleEl = document.getElementById("km-chart-title");
    // unit: amounts are thousand yen; display 兆円 (>=1兆) else 億円
    const kmMaxAll = Math.max(...top.map(r=>Math.max(r.amount_thousand_yen||0, r.prev_amount_thousand_yen||0,
      ...(Array.isArray(r.amounts)?r.amounts.filter(v=>typeof v==="number"):[]))), 1);
    const kmUnit = kmMaxAll >= 1e9 ? {div:1e9, name:kmT("unit_trillion", null, "兆円")} : {div:1e5, name:kmT("unit_100m", null, "億円")};
    const kmFmt = v => { const u=v/kmUnit.div; return kmNum(Math.abs(u)>=100?Math.round(u):Math.round(u*10)/10); };
    if (kmTitleEl) kmTitleEl.textContent = kmT("km_chart_title_unit",
      {title: kmT(kmType==="bar" ? "km_chart_title_bar" : "km_chart_title", null,
                  kmType==="bar" ? "上位12項目の本年度額と前年度額" : "上位12項目の年度推移"),
       unit: kmUnit.name},
      (kmType==="bar" ? "上位12項目の本年度額と前年度額" : "上位12項目の年度推移") +
      "（単位：" + kmUnit.name + "）");
    const kmBarLegend = document.getElementById("km-bar-legend");
    if (kmBarLegend) kmBarLegend.style.display = kmType === "bar" ? "" : "none";
    if (!top.length) {
      ctx.fillStyle = subColor;
      ctx.font = "13px Inter, Noto Sans JP, sans-serif";
      ctx.fillText(kmT("km_chart_no_data", null,
        "グラフに表示できる金額データがありません。"), 20, 40);
      return;
    }
    if (kmType !== "bar") {
      const palette = ["#1a73e8","#d93025","#188038","#f29900","#9334e6","#12a5af",
                       "#e37400","#b06000","#5f6368","#c2185b","#00897b","#3949ab"];
      const labelOf = kmLabelOf;
      let padL2 = 70, padR2 = Math.min(300, Math.max(170, W * 0.34));
      const padT2 = 18, padB2 = 34;
      let plotW2 = Math.max(80, W - padL2 - padR2);
      const plotH2 = H - padT2 - padB2;
      const allYears = window.__kmYears || [0, 1];
      // trim x-axis to years where top items actually have data
      let yi0 = allYears.length-1, yi1 = 0;
      top.forEach(r=>{ const a=Array.isArray(r.amounts)?r.amounts:null;
        if(a) a.forEach((v,i)=>{ if(typeof v==="number"&&v>0){ yi0=Math.min(yi0,i); yi1=Math.max(yi1,i);} }); });
      if (yi1<yi0){ yi0=0; yi1=allYears.length-1; }
      const kmYears = allYears.slice(yi0, yi1+1);
      const kmSlice = r => Array.isArray(r.amounts) ? r.amounts.slice(yi0, yi1+1)
        : [r.prev_amount_thousand_yen, r.amount_thousand_yen];
      const seriesOf = kmSlice;
      const vals = top.flatMap(r => seriesOf(r))
                      .filter(v => typeof v === "number" && v > 0);
      const maxV = Math.max(...vals, 1);
      const minV = Math.min(...vals, maxV);
      const isLog = kmType === "log";
      const lo = isLog ? Math.floor(Math.log10(Math.max(minV, 1))) : 0;
      const hi = isLog ? Math.ceil(Math.log10(maxV)) : maxV;
      const yOf = v => {
        const t = isLog ? (Math.log10(Math.max(v, 1)) - lo) / Math.max(hi - lo, 1)
                        : v / hi;
        return padT2 + plotH2 * (1 - t);
      };
      // gridlines + y ticks
      ctx.font = "11px Inter, Noto Sans JP, sans-serif";
      ctx.textAlign = "right";
      const ticks = isLog
        ? Array.from({length: hi - lo + 1}, (_, i) => Math.pow(10, lo + i))
        : [0, .25, .5, .75, 1].map(f => Math.round(maxV * f));
      ctx.font = "11px Inter, Noto Sans JP, sans-serif";
      padL2 = Math.max(56, Math.ceil(Math.max(...ticks.map(tv=>ctx.measureText(kmFmt(tv)).width))) + 16);
      plotW2 = Math.max(80, W - padL2 - padR2);
      for (const tv of ticks) {
        const y = yOf(tv);
        ctx.strokeStyle = tv === 0 ? subColor : gridColor;
        ctx.beginPath(); ctx.moveTo(padL2, y); ctx.lineTo(padL2 + plotW2, y); ctx.stroke();
        ctx.fillStyle = subColor;
        ctx.fillText(kmFmt(tv), padL2 - 8, y + 4);
      }
      ctx.save();
      ctx.beginPath(); ctx.rect(padL2, padT2, plotW2, plotH2); ctx.clip();
      const xOf = i => padL2 + plotW2 * (kmYears.length === 1 ? 0.5
        : i / (kmYears.length - 1));
      if (kmType === "stacked") {
        const totals = kmYears.map((_, yi) =>
          top.reduce((a, r) => a + Math.max(0, seriesOf(r)[yi] || 0), 0));
        const scale = plotH2 / Math.max(...totals, 1);
        const bw = Math.max(4, Math.min(36, plotW2 / kmYears.length * 0.7));
        kmYears.forEach((_, yi) => {
          let acc = 0;
          top.forEach((r, i) => {
            const h = Math.max(0, seriesOf(r)[yi] || 0) * scale;
            ctx.fillStyle = palette[i % palette.length];
            ctx.fillRect(xOf(yi) - bw / 2, padT2 + plotH2 - acc - h, bw, h);
            if (h > 0) kmHits.push({x: xOf(yi), y: padT2 + plotH2 - acc - h / 2,
              text: labelOf(r) + "\n" + kmT("km_tip_year_amount",
                    {year: kmYears[yi], value: kmFmt(seriesOf(r)[yi]),
                     unit: kmUnit.name},
                    "{year}年度：{value} {unit}")});
            acc += h;
          });
        });
      } else {
        top.forEach((r, i) => {
          const c = palette[i % palette.length];
          const s = seriesOf(r);
          ctx.strokeStyle = c; ctx.lineWidth = 2.6;
          ctx.beginPath();
          let pen = false;
          s.forEach((v, yi) => {
            if (typeof v !== "number" || v <= 0) { pen = false; return; }
            if (!pen) { ctx.moveTo(xOf(yi), yOf(v)); pen = true; }
            else ctx.lineTo(xOf(yi), yOf(v));
          });
          ctx.stroke();
          s.forEach((v, yi) => {
            if (typeof v !== "number" || v <= 0) return;
            ctx.beginPath(); ctx.arc(xOf(yi), yOf(v), 3.5, 0, Math.PI * 2);
            ctx.fillStyle = "#f29900"; ctx.fill();
            ctx.strokeStyle = c; ctx.lineWidth = 1.6; ctx.stroke();
            kmHits.push({x: xOf(yi), y: yOf(v),
              text: labelOf(r) + "\n" + kmT("km_tip_year_amount",
                    {year: kmYears[yi], value: kmFmt(v), unit: kmUnit.name},
                    "{year}年度：{value} {unit}")});
          });
        });
      }
      ctx.restore();
      // x labels
      ctx.fillStyle = txtColor; ctx.textAlign = "center";
      ctx.font = "12px Inter, Noto Sans JP, sans-serif";
      kmYears.forEach((yr, yi) => {
        if (kmYears.length > 2 && yi % 2 === 1 && yi !== kmYears.length - 1) return;
        ctx.fillText(String(yr), xOf(yi), H - 12);
      });
      // legend (right)
      ctx.textAlign = "left"; ctx.font = "11px Inter, Noto Sans JP, sans-serif";
      top.forEach((r, i) => {
        const y = padT2 + 12 + i * ((plotH2 - 12) / Math.max(top.length, 1));
        ctx.fillStyle = palette[i % palette.length];
        ctx.fillRect(padL2 + plotW2 + 14, y - 8, 14, 4);
        ctx.fillStyle = txtColor;
        let lab = labelOf(r);
        const labMaxW = W - (padL2 + plotW2 + 34) - 6;
        while (lab.length > 4 && ctx.measureText(lab).width > labMaxW) lab = lab.slice(0,-2);
        if (lab !== labelOf(r)) lab += "…";
        ctx.fillText(lab, padL2 + plotW2 + 34, y);
      });
      return;
    }

    const padL = Math.min(280, Math.max(150, W * 0.30));
    const padR = 122;
    const padT = 18;
    const padB = 34;
    const plotW = Math.max(80, W - padL - padR);
    const plotH = H - padT - padB;

    const maxVal = Math.max(
      ...top.map(r => Math.max(r.amount_thousand_yen || 0, r.prev_amount_thousand_yen || 0)),
      1
    );

    // 0-baseline vertical gridlines
    ctx.font = "11px Inter, Noto Sans JP, sans-serif";
    ctx.textAlign = "center";
    for (let i = 0; i <= 4; i++) {
      const x = padL + (plotW * i) / 4;
      ctx.strokeStyle = i === 0 ? subColor : gridColor;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, padT);
      ctx.lineTo(x, padT + plotH);
      ctx.stroke();
      const tickVal = Math.round((maxVal * i) / 4);
      ctx.fillStyle = subColor;
      ctx.fillText(kmFmt(tickVal), x, H - 12);
    }

    const rowH = plotH / top.length;
    const bh = Math.max(4, Math.min(11, rowH * 0.34));

    top.forEach((r, idx) => {
      const yMid = padT + rowH * (idx + 0.5);
      const rawLabel = kmLabelOf(r);
      const label = rawLabel.length > 28 ? rawLabel.slice(0, 27) + "…" : rawLabel;

      ctx.fillStyle = txtColor;
      ctx.textAlign = "right";
      ctx.font = "11.5px Inter, Noto Sans JP, sans-serif";
      ctx.fillText(label || "—", padL - 10, yMid + 4);

      const wCurr = (Math.max(0, r.amount_thousand_yen || 0) / maxVal) * plotW;
      ctx.fillStyle = barCurr;
      ctx.fillRect(padL, yMid - bh - 1, wCurr, bh);

      const wPrev = (Math.max(0, r.prev_amount_thousand_yen || 0) / maxVal) * plotW;
      ctx.fillStyle = barPrev;
      ctx.fillRect(padL, yMid + 1, wPrev, bh);
      const kmLabel = kmLabelOf(r);
      kmHits.push({x: padL + wCurr / 2, y: yMid - bh / 2 - 1,
        text: kmLabel + "\n" + kmT("km_tip_current",
          {value: kmFmt(r.amount_thousand_yen || 0), unit: kmUnit.name},
          "本年度額：{value} {unit}")});
      kmHits.push({x: padL + wPrev / 2, y: yMid + bh / 2 + 1,
        text: kmLabel + "\n" + kmT("km_tip_prev",
          {value: kmFmt(r.prev_amount_thousand_yen || 0), unit: kmUnit.name},
          "前年度額：{value} {unit}")});

      ctx.fillStyle = subColor;
      ctx.textAlign = "left";
      ctx.font = "10.5px Inter, Noto Sans JP, sans-serif";
      ctx.fillText(kmNum(r.amount_thousand_yen || 0), padL + wCurr + 6, yMid - 1);
    });
  }

  function getSourceFile(r) {
    if (r.source_file) return r.source_file;
    const raw = String(r.source || "");
    const member = raw.split("::").pop() || "";
    return member.split("/").pop() || raw.split("/").pop() || "unknown";
  }

  function isRowSummary(r) {
    if (r.is_summary === true) return true;
    const sf = getSourceFile(r).toLowerCase();
    if (/a\.csv$/.test(sf)) return true;
    if (!String(r.org || "").trim()) return true;
    const ag = String(r.agency || "");
    if (ag.length > 18 && (ag.includes("、") || ag.includes("及び"))) return true;
    return false;
  }

  function normalizeRow(r, idx) {
    const sf = getSourceFile(r);
    const low = sf.toLowerCase();
    let factor = 1;
    // Fallback unit normalization for legacy kamoku_breakdown.json without unit_detected
    if (!r.unit_detected && /(?:77|78)\d{3}[ab]?\.csv$/.test(low)) factor = 0.001;
    const amt = (typeof r.amount_thousand_yen === "number" && isFinite(r.amount_thousand_yen))
      ? Math.round(r.amount_thousand_yen * factor * 10) / 10
      : null;
    const prev = (typeof r.prev_amount_thousand_yen === "number" && isFinite(r.prev_amount_thousand_yen))
      ? Math.round(r.prev_amount_thousand_yen * factor * 10) / 10
      : null;
    return {
      ...r,
      _origIdx: idx,
      _file: sf,
      _isSummary: isRowSummary(r),
      _amt: amt,
      _prev: prev,
    };
  }

  function dedupeNormalized(rows) {
    const seen = new Set();
    const out = [];
    for (const r of rows) {
      const k = [r._file, r.agency, r.org, r.kou, r.moku, r.detail || "", r._amt, r._prev].join("\t");
      if (seen.has(k)) continue;
      seen.add(k);
      out.push(r);
    }
    return out;
  }

  function pickPrimaryFile(rows) {
    const counts = new Map();
    for (const r of rows) {
      if (r._isSummary) continue;
      counts.set(r._file, (counts.get(r._file) || 0) + 1);
    }
    let best = "";
    let bestN = -1;
    for (const [f, n] of counts.entries()) {
      const bonus = /11001b\.csv$/i.test(f) ? 1e9 : (/b\.csv$/i.test(f) ? 1e6 : 0);
      if (n + bonus > bestN) {
        bestN = n + bonus;
        best = f;
      }
    }
    return best;
  }

  let kmNorm = [];
  let kmPrimaryFile = "";

  function renderKamoku() {
    if (!kmData) return;
    const fSel = elFile ? elFile.value : "__primary__";
    const ag = elAgency.value;
    const ot = elOrgType.value;
    const org = elOrg.value;
    const qRaw = (elQ.value || "").trim();
    const q = qRaw.toLowerCase();
    const ftsIds = (qRaw.length >= 1) ? ftsMatchIds(qRaw) : null;

    kmFiltered = kmNorm.filter(r => {
      if (fSel === "__primary__") {
        if (kmPrimaryFile && r._file !== kmPrimaryFile) return false;
        if (r._isSummary) return false;
      } else if (fSel) {
        if (r._file !== fSel) return false;
      }
      if (ag && r.agency !== ag) return false;
      if (ot && r.org_type !== ot) return false;
      if (org && r.org !== org) return false;
      if (q) {
        if (ftsIds !== null && !ftsIds.has(r._origIdx)) return false;
        const hay = `${r.agency} ${r.org} ${r.kou} ${r.moku} ${r.detail || ""} ${r._file}`.toLowerCase();
        if (!q.split(/\s+/).every(tok => hay.includes(tok))) return false;
      }
      return true;
    });

    const total = kmFiltered.reduce((acc, r) => acc + (typeof r._amt === "number" ? r._amt : 0), 0);
    const oku = kmNum(total / 100000, { maximumFractionDigits: 1 });
    elCount.textContent = kmNum(kmFiltered.length);
    elTotal.textContent = kmT("km_total_approx",
      {total: kmNum(Math.round(total)), oku,
       unit: kmT("unit_100m", null, "億円")},
      "{total}（約 {oku} {unit}）");

    const limit = 300;
    const slice = kmFiltered.slice(0, limit);
    elBody.innerHTML = slice.map(r => {
      const diffPct = (typeof r._amt === "number" && typeof r._prev === "number" && r._prev !== 0)
        ? kmNum(((r._amt - r._prev) / Math.abs(r._prev)) * 100,
            {minimumFractionDigits: 1, maximumFractionDigits: 1}) + "%"
        : "—";
      return `
        <tr>
          <td>${esc(kmTr(r.agency))}</td>
          <td>${esc(kmTr(r.org))}</td>
          <td><span class="badge badge-cat" style="margin:0">${esc(kmOrgTypeLabel(r.org_type))}</span></td>
          <td>${esc(kmTr(r.kou))}</td>
          <td>${esc(kmTr(r.moku))}</td>
          <td>${esc(kmTr(r.detail || "—"))}</td>
          <td class="num">${fmtNum(r._amt)}</td>
          <td class="num">${fmtNum(r._prev)}</td>
          <td class="num">${diffPct}</td>
          <td>${formatSourceLink(r.source)}</td>
        </tr>
      `;
    }).join("");

    const modeTag = (fSel === "__primary__")
      ? kmT("km_mode_primary_tag", null, "歳出のみ・集計行除外")
      : (fSel ? (/a\.csv$/i.test(fSel)
            ? kmT("km_mode_revenue_tag", null, "歳入のみ")
            : kmT("km_mode_expenditure_tag", null, "歳出のみ"))
              : kmT("km_file_all", null, "歳入・歳出の両方"));
    const ftsTag = q
      ? (ftsIds !== null
          ? kmT("km_fts_match_n", {n: kmNum(kmFiltered.length)},
                " / 全文検索(2-gram)一致: {n}件")
          : kmT("km_partial_match_n", {n: kmNum(kmFiltered.length)},
                " / 部分一致: {n}件"))
      : "";
    elNote.textContent = (kmFiltered.length > limit
      ? kmT("km_showing_top",
          {limit: kmNum(limit), n: kmNum(kmFiltered.length), mode: modeTag},
          "上位 {limit} 件を表示中（全 {n} 件・{mode}）")
      : kmT("km_showing_n",
          {n: kmNum(kmFiltered.length), mode: modeTag},
          "表示件数：{n} 件（{mode}）")) + ftsTag;

    drawKamokuChart(kmFiltered.map(r => ({
      ...r,
      amount_thousand_yen: r._amt,
      prev_amount_thousand_yen: r._prev,
    })));
  }

  async function ensureKamokuLoaded() {
    if (kmData !== null || kmLoading) return;
    kmLoading = true;
    kmLoadState = "loading";
    setKmStatus("km_loading", null, "科目別内訳データを読み込み中…");
    try {
      const [resp, ftsResp] = await Promise.all([
        fetch("./kamoku_breakdown.json.gz.b64", { cache: "no-store" }),
        fetch("./kamoku_fts_index.json", { cache: "no-store" }).catch(() => null),
      ]);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const b64 = (await resp.text()).replace(/\s/g, "");
      const bin = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
      const ds = new DecompressionStream("gzip");
      const json = await new Response(
        new Blob([bin]).stream().pipeThrough(ds)).json();
      if (Array.isArray(json)) { kmData = json; }
      else if (json && Array.isArray(json.items)) {
        // Multi-year form: {years:[...], items:[{...,amounts:[...]}]}
        window.__kmYears = json.years;
        const yi = json.years.length - 1;
        kmData = json.items.map(it => ({
          ...it,
          amount_thousand_yen: it.amounts[yi],
          prev_amount_thousand_yen: it.amounts[yi - 1],
          source_file: it.table_level === "revenue" ? "DL11001a.csv" : "DL11001b.csv",
        }));
      } else throw new Error(kmT("km_bad_json", null, "JSON形式が不正です"));
      kmNorm = dedupeNormalized(kmData.map(normalizeRow));
      kmPrimaryFile = pickPrimaryFile(kmNorm);

      if (elFile) {
        const files = [...new Set(kmNorm.map(r => r._file).filter(Boolean))].sort();
        const fileLabelKey = f => /a\.csv$/i.test(f) ? "km_file_revenue"
          : /b\.csv$/i.test(f) ? "km_file_primary" : "km_file_detail_only";
        const fileLabelJa = {km_file_revenue: "歳入のみ（収入の内訳）",
          km_file_primary: "歳出のみ（使い道の内訳）",
          km_file_detail_only: "明細のみ"};
        // Keep data-i18n on rebuilt options so applyI18n() retranslates
        // them on language switch instead of losing the attribute.
        const fileOption = (value, key) =>
          `<option value="${esc(value)}" data-i18n="${key}">` +
          `${esc(kmT(key, null, fileLabelJa[key]))}</option>`;
        elFile.innerHTML =
          fileOption("__primary__", "km_file_primary") +
          files.filter(f => f !== kmPrimaryFile)
            .map(f => fileOption(f, fileLabelKey(f))).join("") +
          fileOption("", "km_file_all");
      }

      if (ftsResp && ftsResp.ok) {
        try { kmFts = await ftsResp.json(); } catch (_) { kmFts = null; }
      }
      const agencies = [...new Set(kmNorm.map(r => r.agency).filter(Boolean))].sort();
      kmAgencies = agencies;
      fillSelect(elAgency, agencies);
      syncOrgOptions();
      const ftsInfo = () => (kmFts && kmFts.term_count)
        ? kmT("km_fts_on", {n: kmNum(kmFts.term_count)},
              " / 全文検索インデックス有効（{n}語）")
        : kmT("km_fts_off", null,
              " / 全文検索インデックス未配置（部分一致フォールバック）");
      const droppedN = kmData.length - kmNorm.length;
      kmLoadState = "loaded";
      if (kmData.length) {
        setKmStatus("km_loaded", () => ({
          raw: kmNum(kmData.length), dedup: kmNum(kmNorm.length),
          dropped: kmNum(droppedN), agencies: kmNum(agencies.length),
          fts: ftsInfo()}),
          "読み込み完了：生データ {raw} 件 → 重複除外後 {dedup} 件（除外 {dropped} 件・所管 {agencies} 区分）{fts}");
      } else {
        setKmStatus("km_empty", null, "科目別内訳データが空です。");
      }
      renderKamoku();
    } catch (err) {
      kmData = [];
      kmNorm = [];
      kmLoadState = "error";
      setKmStatus("km_not_deployed", null,
        "科目別内訳データがまだ配置されていません。");
      elBody.innerHTML = "";
    } finally {
      kmLoading = false;
    }
  }

  modeSelect.addEventListener("change", () => {
    const isKamoku = modeSelect.value === "kamoku";
    modeSeries.style.display = isKamoku ? "none" : "block";
    modeKamoku.style.display = isKamoku ? "block" : "none";
    if (isKamoku) {
      ensureKamokuLoaded().then(() => drawKamokuChart(kmFiltered.map(r => ({...r, amount_thousand_yen: r._amt !== undefined ? r._amt : r.amount_thousand_yen, prev_amount_thousand_yen: r._prev !== undefined ? r._prev : r.prev_amount_thousand_yen}))));
    } else {
      window.dispatchEvent(new Event("resize"));
    }
  });

  const kmLangSel = document.getElementById("lang-select");
  if (kmLangSel) kmLangSel.addEventListener("change", () => {
    // The main script's onchange (registered first) has already
    // updated LANG and run applyI18n() for static data-i18n nodes
    // (incl. km-file / km-org-type options). Re-render everything
    // JS-owned here: status, agency/org option labels, count/total/
    // note, table cells, and the chart (title, labels, tooltips).
    elStatus.textContent = kmStatusRender();
    if (kmLoadState === "loaded") {
      fillSelect(elAgency, kmAgencies);
      syncOrgOptions();
      renderKamoku();
    } else if (elKmTitle) {
      elKmTitle.textContent = kmT("km_chart_title", null,
        "上位12項目の年度推移");
    }
  });
  window.addEventListener("resize", () => {
    if (modeSelect.value === "kamoku" && kmFiltered.length) {
      drawKamokuChart(kmFiltered.map(r => ({...r, amount_thousand_yen: r._amt !== undefined ? r._amt : r.amount_thousand_yen, prev_amount_thousand_yen: r._prev !== undefined ? r._prev : r.prev_amount_thousand_yen})));
    }
  });

  const elKmType = document.getElementById("km-type");
  if (elKmType) {
    if (typeof sharedView !== "undefined") elKmType.value = sharedView.type || "auto";
    elKmType.addEventListener("change", () => {
      if (typeof sharedView !== "undefined") {
        sharedView.type = elKmType.value;
        ["doc-type", "min-type"].forEach(id => {
          const e = document.getElementById(id);
          if (e) e.value = elKmType.value;
        });
      }
      drawKamokuChart(kmFiltered.map(r => ({
        ...r,
        amount_thousand_yen: r._amt !== undefined ? r._amt : r.amount_thousand_yen,
        prev_amount_thousand_yen: r._prev !== undefined ? r._prev : r.prev_amount_thousand_yen,
      })));
    });
  }
  if (elFile) elFile.addEventListener("change", () => { syncOrgOptions(); renderKamoku(); });
  elAgency.addEventListener("change", () => { syncOrgOptions(); renderKamoku(); });
  elOrgType.addEventListener("change", () => { syncOrgOptions(); renderKamoku(); });
  elOrg.addEventListener("change", renderKamoku);
  elQ.addEventListener("input", renderKamoku);

  document.getElementById("km-csv").addEventListener("click", () => {
    if (!kmFiltered.length) return;
    const NL = String.fromCharCode(10);
    const BOM = String.fromCharCode(0xFEFF);
    const header = [["km_th_agency", "所管"], ["km_th_org", "組織"],
      ["km_th_type", "種別"], ["km_th_kou", "項"], ["km_th_moku", "目"],
      ["km_th_detail", "目の細分・事業名"],
      ["km_th_amount", "本年度額（千円）"],
      ["km_th_prev", "前年度額（千円）"], ["km_th_source", "出典"]]
      .map(([k, ja]) =>
        `"${kmT(k, null, ja).replace(/"/g, '""')}"`).join(",") + NL;
    const rows = kmFiltered.map(r => [
      r.agency, r.org, r.org_type, r.kou, r.moku, r.detail ?? "",
      r._amt ?? r.amount_thousand_yen ?? "", r._prev ?? r.prev_amount_thousand_yen ?? "", r.source ?? ""
    ].map(v => `"${String(v).replace(/"/g, '""')}"`).join(",")).join(NL);
    const blob = new Blob([BOM + header + rows], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "kamoku_breakdown_filtered.csv";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  });
})();
</script>
<!--FEATURES-2027-01-01-->
<script>
"use strict";
(function(){
const SYN={"国債費":["利払費","償還費","国債整理基金"],"利払費":["国債費"],"概算要求":["要望額","概算要求額"],"要望額":["概算要求"],"税収":["租税及印紙収入","租税収入"],"租税収入":["税収"],"社会保障":["社会保障関係費"],"防衛費":["防衛関係費"],"公共事業":["公共事業関係費"],"地方交付税":["交付税","地方交付税交付金"],"決算":["歳入歳出決算"],"補正予算":["補正後"],"当初予算":["当初"],"債務残高":["国債残高","長期債務残高"],"財政投融資":["財投"],"国有財産":["国有資産"],"為替介入":["外国為替平衡操作"],"外貨準備":["外貨準備高"],"国際収支":["経常収支"],"貿易収支":["貿易・サービス収支"],"年金":["公的年金"],"医療費":["医療給付費"]};
// UI strings come from i18n.json (single source). In the built site the
// main script exposes window.MOF_I18N (live language switching); the
// embedded FEAT_I18N dict below is the standalone fallback, regenerated
// from i18n.json by sync_features_i18n.py -- do not edit it by hand.
const FEAT_I18N = /*FEAT-I18N-BEGIN*/{"ja":{"h1":"財務省データ検索","feat_share":"共有リンクをコピー","feat_embed":"埋め込みコードをコピー","feat_cite":"引用をコピー","feat_rss":"保存検索RSSをダウンロード","feat_copy_prompt":"コピーしてください","feat_citation":"{title}「{query}」 {url} （出典: 財務省、アクセス日 {date}）","feat_rss_title":"保存検索: {query}","feat_rss_desc":"日次差分は api/feed.xml を購読し、キーワードで絞り込んでください","feat_rss_default_query":"財務省","feat_synonyms_label":"同義語・関連語で検索: ","feat_facet":"カタログ一致の内訳（{n}件） ホスト: {hosts}　種別: {types}　更新年: {years}","feat_match_reason":"一致理由: {reasons}　※本文抜粋は容量制約のため未提供（原典PDFで確認）","feat_match_title":"タイトルに「{term}」","feat_match_meta":"分類・URLに「{term}」","feat_match_body":"本文に「{term}」の構成文字（隣接は未保証）","feat_match_sep":"、","feat_api_label":"機械可読データ: ","feat_api_series":"系列API","feat_api_codebook":"コードブック","feat_api_manifest":"マニフェスト・一括DL","feat_api_delta":"日次差分","feat_api_feed":"新着RSS","feat_api_history":"改定・削除履歴","feat_api_trace":"編成過程トレース","feat_api_rs":"事業・支出先リンク","feat_citation_hit":"{title} {url} （出典: 財務省、アクセス日 {date}）"},"en":{"h1":"Japan Ministry of Finance Data Search","feat_share":"Copy share link","feat_embed":"Copy embed code","feat_cite":"Copy citation","feat_rss":"Download saved-search RSS","feat_copy_prompt":"Please copy this","feat_citation":"{title} \"{query}\" {url} (Source: Ministry of Finance, Japan; accessed {date})","feat_rss_title":"Saved search: {query}","feat_rss_desc":"Subscribe to api/feed.xml for daily changes and filter by keyword","feat_rss_default_query":"Ministry of Finance","feat_synonyms_label":"Search with synonyms / related terms: ","feat_facet":"Catalogue matches breakdown ({n}) Host: {hosts} Type: {types} Year updated: {years}","feat_match_reason":"Match reason: {reasons} *No body excerpt is provided due to size constraints (see the original PDF)","feat_match_title":"\"{term}\" in title","feat_match_meta":"\"{term}\" in category/URL","feat_match_body":"Characters of \"{term}\" in body (adjacency not guaranteed)","feat_match_sep":", ","feat_api_label":"Machine-readable data: ","feat_api_series":"Series API","feat_api_codebook":"Codebook","feat_api_manifest":"Manifest / bulk download","feat_api_delta":"Daily delta","feat_api_feed":"New-items RSS","feat_api_history":"Revision / deletion history","feat_api_trace":"Budget compilation trace","feat_api_rs":"Program / payee links","feat_citation_hit":"{title} {url} (Source: Ministry of Finance, Japan; accessed {date})"},"zh":{"h1":"日本财务省数据检索","feat_share":"复制分享链接","feat_embed":"复制嵌入代码","feat_cite":"复制引用","feat_rss":"下载已保存搜索的RSS","feat_copy_prompt":"请复制","feat_citation":"{title}“{query}” {url}（出处：日本财务省，访问日期 {date}）","feat_rss_title":"已保存搜索：{query}","feat_rss_desc":"请订阅 api/feed.xml 获取每日变更，并按关键词筛选","feat_rss_default_query":"财务省","feat_synonyms_label":"用同义词·相关词搜索：","feat_facet":"目录匹配明细（{n}件） 主机：{hosts} 类别：{types} 更新年份：{years}","feat_match_reason":"匹配原因：{reasons} ※因容量限制不提供正文摘录（请查看原版PDF）","feat_match_title":"标题中有“{term}”","feat_match_meta":"分类·URL中有“{term}”","feat_match_body":"正文中有“{term}”的构成文字（不保证相邻）","feat_match_sep":"，","feat_api_label":"机器可读数据：","feat_api_series":"数据系列API","feat_api_codebook":"代码手册","feat_api_manifest":"清单·批量下载","feat_api_delta":"每日差异","feat_api_feed":"最新RSS","feat_api_history":"修订·删除历史","feat_api_trace":"编制过程追踪","feat_api_rs":"事业·支出对象链接","feat_citation_hit":"{title} {url}（出处：日本财务省，访问日期 {date}）"},"es":{"h1":"Búsqueda de datos del Ministerio de Finanzas de Japón","feat_share":"Copiar enlace para compartir","feat_embed":"Copiar código de inserción","feat_cite":"Copiar cita","feat_rss":"Descargar RSS de la búsqueda guardada","feat_copy_prompt":"Copie esto, por favor","feat_citation":"{title} «{query}» {url} (Fuente: Ministerio de Finanzas de Japón; acceso el {date})","feat_rss_title":"Búsqueda guardada: {query}","feat_rss_desc":"Suscríbase a api/feed.xml para los cambios diarios y filtre por palabra clave","feat_rss_default_query":"Ministerio de Finanzas","feat_synonyms_label":"Buscar con sinónimos / términos relacionados: ","feat_facet":"Desglose de coincidencias en el catálogo ({n}) Host: {hosts} Tipo: {types} Año de actualización: {years}","feat_match_reason":"Motivo de coincidencia: {reasons} *No se ofrece extracto del texto por limitaciones de tamaño (consulte el PDF original)","feat_match_title":"«{term}» en el título","feat_match_meta":"«{term}» en la categoría/URL","feat_match_body":"Caracteres de «{term}» en el texto (adyacencia no garantizada)","feat_match_sep":", ","feat_api_label":"Datos legibles por máquina: ","feat_api_series":"API de series","feat_api_codebook":"Libro de códigos","feat_api_manifest":"Manifiesto / descarga masiva","feat_api_delta":"Diferencias diarias","feat_api_feed":"RSS de novedades","feat_api_history":"Historial de revisiones y eliminaciones","feat_api_trace":"Trazabilidad del proceso de elaboración presupuestaria","feat_api_rs":"Enlaces a programas y destinatarios del gasto","feat_citation_hit":"{title} {url} (Fuente: Ministerio de Finanzas de Japón; acceso el {date})"},"ru":{"h1":"Поиск данных Министерства финансов Японии","feat_share":"Копировать ссылку для обмена","feat_embed":"Копировать код встраивания","feat_cite":"Копировать цитату","feat_rss":"Скачать RSS сохранённого поиска","feat_copy_prompt":"Скопируйте это","feat_citation":"{title} «{query}» {url} (Источник: Министерство финансов Японии; дата обращения: {date})","feat_rss_title":"Сохранённый поиск: {query}","feat_rss_desc":"Подпишитесь на api/feed.xml для ежедневных изменений и фильтруйте по ключевому слову","feat_rss_default_query":"Министерство финансов","feat_synonyms_label":"Поиск по синонимам / связанным терминам: ","feat_facet":"Разбивка совпадений в каталоге ({n}) Хост: {hosts} Тип: {types} Год обновления: {years}","feat_match_reason":"Причина совпадения: {reasons} *Фрагмент текста не предоставляется из-за ограничений объёма (см. исходный PDF)","feat_match_title":"«{term}» в заголовке","feat_match_meta":"«{term}» в категории/URL","feat_match_body":"Символы «{term}» в тексте (смежность не гарантируется)","feat_match_sep":", ","feat_api_label":"Машиночитаемые данные: ","feat_api_series":"API серий","feat_api_codebook":"Кодовая книга","feat_api_manifest":"Манифест / массовая загрузка","feat_api_delta":"Ежедневные изменения","feat_api_feed":"RSS новинок","feat_api_history":"История изменений и удалений","feat_api_trace":"Трассировка процесса составления бюджета","feat_api_rs":"Ссылки на программы и получателей расходов","feat_citation_hit":"{title} {url} (Источник: Министерство финансов Японии; дата обращения: {date})"},"fr":{"h1":"Recherche de données du ministère des Finances du Japon","feat_share":"Copier le lien de partage","feat_embed":"Copier le code d'intégration","feat_cite":"Copier la citation","feat_rss":"Télécharger le flux RSS de la recherche enregistrée","feat_copy_prompt":"Veuillez copier ceci","feat_citation":"{title} « {query} » {url} (Source : ministère des Finances du Japon ; consulté le {date})","feat_rss_title":"Recherche enregistrée : {query}","feat_rss_desc":"Abonnez-vous à api/feed.xml pour les changements quotidiens et filtrez par mot-clé","feat_rss_default_query":"ministère des Finances","feat_synonyms_label":"Rechercher avec des synonymes / termes associés : ","feat_facet":"Détail des correspondances du catalogue ({n}) Hôte : {hosts} Type : {types} Année de mise à jour : {years}","feat_match_reason":"Raison de la correspondance : {reasons} *Aucun extrait du texte n'est fourni en raison de contraintes de taille (voir le PDF original)","feat_match_title":"« {term} » dans le titre","feat_match_meta":"« {term} » dans la catégorie/URL","feat_match_body":"Caractères de « {term} » dans le texte (adjacence non garantie)","feat_match_sep":", ","feat_api_label":"Données lisibles par machine : ","feat_api_series":"API des séries","feat_api_codebook":"Livre de codes","feat_api_manifest":"Manifeste / téléchargement en masse","feat_api_delta":"Différences quotidiennes","feat_api_feed":"Flux RSS des nouveautés","feat_api_history":"Historique des révisions et suppressions","feat_api_trace":"Traçabilité du processus d'élaboration budgétaire","feat_api_rs":"Liens programmes / bénéficiaires des dépenses","feat_citation_hit":"{title} {url} (Source : ministère des Finances du Japon ; consulté le {date})"},"de":{"h1":"Datensuche des japanischen Finanzministeriums","feat_share":"Link zum Teilen kopieren","feat_embed":"Einbettungscode kopieren","feat_cite":"Zitat kopieren","feat_rss":"RSS der gespeicherten Suche herunterladen","feat_copy_prompt":"Bitte kopieren","feat_citation":"{title} „{query}“ {url} (Quelle: Japanisches Finanzministerium; Zugriff am {date})","feat_rss_title":"Gespeicherte Suche: {query}","feat_rss_desc":"Abonnieren Sie api/feed.xml für tägliche Änderungen und filtern Sie nach Stichwort","feat_rss_default_query":"Finanzministerium","feat_synonyms_label":"Mit Synonymen / verwandten Begriffen suchen: ","feat_facet":"Aufschlüsselung der Katalogtreffer ({n}) Host: {hosts} Typ: {types} Aktualisierungsjahr: {years}","feat_match_reason":"Treffergrund: {reasons} *Wegen Größenbeschränkungen wird kein Textauszug bereitgestellt (siehe Original-PDF)","feat_match_title":"„{term}“ im Titel","feat_match_meta":"„{term}“ in Kategorie/URL","feat_match_body":"Zeichen von „{term}“ im Text (Nachbarschaft nicht garantiert)","feat_match_sep":", ","feat_api_label":"Maschinenlesbare Daten: ","feat_api_series":"Serien-API","feat_api_codebook":"Codebuch","feat_api_manifest":"Manifest / Massendownload","feat_api_delta":"Tägliche Änderungen","feat_api_feed":"RSS neuer Einträge","feat_api_history":"Revisions- und Löschverlauf","feat_api_trace":"Nachverfolgung der Haushaltsaufstellung","feat_api_rs":"Links zu Programmen / Zahlungsempfängern","feat_citation_hit":"{title} {url} (Quelle: Japanisches Finanzministerium; Zugriff am {date})"},"it":{"h1":"Ricerca dati del Ministero delle Finanze del Giappone","feat_share":"Copia link di condivisione","feat_embed":"Copia codice di incorporamento","feat_cite":"Copia citazione","feat_rss":"Scarica RSS della ricerca salvata","feat_copy_prompt":"Copiare questo","feat_citation":"{title} «{query}» {url} (Fonte: Ministero delle Finanze del Giappone; accesso il {date})","feat_rss_title":"Ricerca salvata: {query}","feat_rss_desc":"Iscriversi a api/feed.xml per le modifiche giornaliere e filtrare per parola chiave","feat_rss_default_query":"Ministero delle Finanze","feat_synonyms_label":"Cerca con sinonimi / termini correlati: ","feat_facet":"Dettaglio delle corrispondenze nel catalogo ({n}) Host: {hosts} Tipo: {types} Anno di aggiornamento: {years}","feat_match_reason":"Motivo della corrispondenza: {reasons} *Nessun estratto del testo è fornito per limiti di dimensione (vedere il PDF originale)","feat_match_title":"«{term}» nel titolo","feat_match_meta":"«{term}» nella categoria/URL","feat_match_body":"Caratteri di «{term}» nel testo (adiacenza non garantita)","feat_match_sep":", ","feat_api_label":"Dati leggibili da macchina: ","feat_api_series":"API delle serie","feat_api_codebook":"Codebook","feat_api_manifest":"Manifesto / download in blocco","feat_api_delta":"Variazioni giornaliere","feat_api_feed":"RSS delle novità","feat_api_history":"Cronologia di revisioni ed eliminazioni","feat_api_trace":"Tracciamento del processo di formazione del bilancio","feat_api_rs":"Link a programmi / beneficiari della spesa","feat_citation_hit":"{title} {url} (Fonte: Ministero delle Finanze del Giappone; accesso il {date})"},"id":{"h1":"Pencarian Data Kementerian Keuangan Jepang","feat_share":"Salin tautan berbagi","feat_embed":"Salin kode sematan","feat_cite":"Salin kutipan","feat_rss":"Unduh RSS pencarian tersimpan","feat_copy_prompt":"Silakan salin","feat_citation":"{title} \"{query}\" {url} (Sumber: Kementerian Keuangan Jepang; diakses {date})","feat_rss_title":"Pencarian tersimpan: {query}","feat_rss_desc":"Berlangganan api/feed.xml untuk perubahan harian dan saring berdasarkan kata kunci","feat_rss_default_query":"Kementerian Keuangan","feat_synonyms_label":"Cari dengan sinonim / istilah terkait: ","feat_facet":"Rincian kecocokan katalog ({n}) Host: {hosts} Jenis: {types} Tahun pembaruan: {years}","feat_match_reason":"Alasan kecocokan: {reasons} *Kutipan isi tidak disediakan karena keterbatasan ukuran (lihat PDF asli)","feat_match_title":"\"{term}\" di judul","feat_match_meta":"\"{term}\" di kategori/URL","feat_match_body":"Karakter \"{term}\" di isi (kedekatan tidak dijamin)","feat_match_sep":", ","feat_api_label":"Data yang dapat dibaca mesin: ","feat_api_series":"API seri","feat_api_codebook":"Buku kode","feat_api_manifest":"Manifes / unduhan massal","feat_api_delta":"Perubahan harian","feat_api_feed":"RSS item baru","feat_api_history":"Riwayat revisi / penghapusan","feat_api_trace":"Jejak proses penyusunan anggaran","feat_api_rs":"Tautan program / penerima belanja","feat_citation_hit":"{title} {url} (Sumber: Kementerian Keuangan Jepang; diakses {date})"},"ar":{"h1":"بحث بيانات وزارة المالية اليابانية","feat_share":"نسخ رابط المشاركة","feat_embed":"نسخ كود التضمين","feat_cite":"نسخ الاقتباس","feat_rss":"تنزيل RSS للبحث المحفوظ","feat_copy_prompt":"يرجى النسخ","feat_citation":"{title} «{query}» {url} (المصدر: وزارة المالية اليابانية؛ تاريخ الاطلاع {date})","feat_rss_title":"البحث المحفوظ: {query}","feat_rss_desc":"اشترك في api/feed.xml للتغييرات اليومية وقم بالتصفية حسب الكلمة المفتاحية","feat_rss_default_query":"وزارة المالية","feat_synonyms_label":"البحث بالمرادفات / المصطلحات ذات الصلة: ","feat_facet":"تفصيل مطابقات الكتالوج ({n}) المضيف: {hosts} النوع: {types} سنة التحديث: {years}","feat_match_reason":"سبب المطابقة: {reasons} *لا يُقدَّم مقتطف من النص بسبب قيود الحجم (راجع ملف PDF الأصلي)","feat_match_title":"«{term}» في العنوان","feat_match_meta":"«{term}» في التصنيف/URL","feat_match_body":"أحرف «{term}» في النص (التجاور غير مضمون)","feat_match_sep":"، ","feat_api_label":"بيانات قابلة للقراءة آليًا: ","feat_api_series":"واجهة API للسلاسل","feat_api_codebook":"كتاب الرموز","feat_api_manifest":"البيان / التنزيل الجماعي","feat_api_delta":"التغييرات اليومية","feat_api_feed":"RSS للعناصر الجديدة","feat_api_history":"سجل التعديلات والحذف","feat_api_trace":"تتبع عملية إعداد الميزانية","feat_api_rs":"روابط البرامج / الجهات المستفيدة من الإنفاق","feat_citation_hit":"{title} {url} (المصدر: وزارة المالية اليابانية؛ تاريخ الاطلاع {date})"},"pt":{"h1":"Busca de dados do Ministério das Finanças do Japão","feat_share":"Copiar link de compartilhamento","feat_embed":"Copiar código de incorporação","feat_cite":"Copiar citação","feat_rss":"Baixar RSS da busca salva","feat_copy_prompt":"Copie isto, por favor","feat_citation":"{title} \"{query}\" {url} (Fonte: Ministério das Finanças do Japão; acesso em {date})","feat_rss_title":"Busca salva: {query}","feat_rss_desc":"Assine api/feed.xml para alterações diárias e filtre por palavra-chave","feat_rss_default_query":"Ministério das Finanças","feat_synonyms_label":"Buscar com sinônimos / termos relacionados: ","feat_facet":"Detalhamento das correspondências do catálogo ({n}) Host: {hosts} Tipo: {types} Ano de atualização: {years}","feat_match_reason":"Motivo da correspondência: {reasons} *Nenhum trecho do texto é fornecido devido a restrições de tamanho (veja o PDF original)","feat_match_title":"\"{term}\" no título","feat_match_meta":"\"{term}\" na categoria/URL","feat_match_body":"Caracteres de \"{term}\" no texto (adjacência não garantida)","feat_match_sep":", ","feat_api_label":"Dados legíveis por máquina: ","feat_api_series":"API de séries","feat_api_codebook":"Livro de códigos","feat_api_manifest":"Manifesto / download em massa","feat_api_delta":"Alterações diárias","feat_api_feed":"RSS de novidades","feat_api_history":"Histórico de revisões e exclusões","feat_api_trace":"Rastreamento do processo de elaboração orçamentária","feat_api_rs":"Links de programas / destinatários da despesa","feat_citation_hit":"{title} {url} (Fonte: Ministério das Finanças do Japão; acesso em {date})"},"hi":{"h1":"जापान वित्त मंत्रालय डेटा खोज","feat_share":"साझा लिंक कॉपी करें","feat_embed":"एम्बेड कोड कॉपी करें","feat_cite":"उद्धरण कॉपी करें","feat_rss":"सहेजी गई खोज का RSS डाउनलोड करें","feat_copy_prompt":"कृपया कॉपी करें","feat_citation":"{title} “{query}” {url} (स्रोत: जापान वित्त मंत्रालय; पहुँच तिथि {date})","feat_rss_title":"सहेजी गई खोज: {query}","feat_rss_desc":"दैनिक परिवर्तनों के लिए api/feed.xml की सदस्यता लें और कीवर्ड से छाँटें","feat_rss_default_query":"वित्त मंत्रालय","feat_synonyms_label":"पर्यायवाची / संबंधित शब्दों से खोजें: ","feat_facet":"कैटलॉग मिलान विवरण ({n}) होस्ट: {hosts} प्रकार: {types} अद्यतन वर्ष: {years}","feat_match_reason":"मिलान का कारण: {reasons} *आकार सीमा के कारण मुख्य पाठ का अंश नहीं दिया गया है (मूल PDF देखें)","feat_match_title":"शीर्षक में “{term}”","feat_match_meta":"श्रेणी/URL में “{term}”","feat_match_body":"मुख्य पाठ में “{term}” के अक्षर (समीपता की गारंटी नहीं)","feat_match_sep":", ","feat_api_label":"मशीन-पठनीय डेटा: ","feat_api_series":"श्रृंखला API","feat_api_codebook":"कोडबुक","feat_api_manifest":"मैनिफ़ेस्ट / थोक डाउनलोड","feat_api_delta":"दैनिक परिवर्तन","feat_api_feed":"नए आइटम RSS","feat_api_history":"संशोधन / विलोपन इतिहास","feat_api_trace":"बजट निर्माण प्रक्रिया ट्रेस","feat_api_rs":"कार्यक्रम / व्यय प्राप्तकर्ता लिंक","feat_citation_hit":"{title} {url} (स्रोत: जापान वित्त मंत्रालय; पहुँच तिथि {date})"},"ko":{"h1":"일본 재무성 데이터 검색","feat_share":"공유 링크 복사","feat_embed":"삽입 코드 복사","feat_cite":"인용 복사","feat_rss":"저장한 검색 RSS 다운로드","feat_copy_prompt":"복사해 주세요","feat_citation":"{title} 「{query}」 {url} (출처: 일본 재무성, 접속일 {date})","feat_rss_title":"저장한 검색: {query}","feat_rss_desc":"일일 변경 사항은 api/feed.xml을 구독하고 키워드로 좁혀 주세요","feat_rss_default_query":"재무성","feat_synonyms_label":"동의어·관련어로 검색: ","feat_facet":"카탈로그 일치 내역({n}건) 호스트: {hosts} 종별: {types} 갱신 연도: {years}","feat_match_reason":"일치 이유: {reasons} ※용량 제약으로 본문 발췌는 제공하지 않습니다(원본 PDF 확인)","feat_match_title":"제목에 「{term}」","feat_match_meta":"분류·URL에 「{term}」","feat_match_body":"본문에 「{term}」의 구성 문자(인접 보장 없음)","feat_match_sep":", ","feat_api_label":"기계 판독 가능 데이터: ","feat_api_series":"계열 API","feat_api_codebook":"코드북","feat_api_manifest":"매니페스트·일괄 다운로드","feat_api_delta":"일일 변경분","feat_api_feed":"새 항목 RSS","feat_api_history":"개정·삭제 이력","feat_api_trace":"예산 편성 과정 추적","feat_api_rs":"사업·지출처 링크","feat_citation_hit":"{title} {url} (출처: 일본 재무성, 접속일 {date})"},"th":{"h1":"ค้นหาข้อมูลกระทรวงการคลังญี่ปุ่น","feat_share":"คัดลอกลิงก์แชร์","feat_embed":"คัดลอกโค้ดฝัง","feat_cite":"คัดลอกการอ้างอิง","feat_rss":"ดาวน์โหลด RSS การค้นหาที่บันทึกไว้","feat_copy_prompt":"กรุณาคัดลอก","feat_citation":"{title} “{query}” {url} (ที่มา: กระทรวงการคลังญี่ปุ่น เข้าถึงเมื่อ {date})","feat_rss_title":"การค้นหาที่บันทึกไว้: {query}","feat_rss_desc":"สมัครรับ api/feed.xml สำหรับการเปลี่ยนแปลงรายวันและกรองด้วยคำค้น","feat_rss_default_query":"กระทรวงการคลัง","feat_synonyms_label":"ค้นหาด้วยคำพ้องความหมาย / คำที่เกี่ยวข้อง: ","feat_facet":"รายละเอียดผลที่ตรงกับแคตตาล็อก ({n} รายการ) โฮสต์: {hosts} ประเภท: {types} ปีที่อัปเดต: {years}","feat_match_reason":"เหตุผลที่ตรงกัน: {reasons} *ไม่มีข้อความตัดตอนจากเนื้อหาเนื่องจากข้อจำกัดด้านขนาด (ดู PDF ต้นฉบับ)","feat_match_title":"“{term}” ในชื่อเรื่อง","feat_match_meta":"“{term}” ในหมวดหมู่/URL","feat_match_body":"ตัวอักษรของ “{term}” ในเนื้อหา (ไม่รับประกันว่าอยู่ติดกัน)","feat_match_sep":", ","feat_api_label":"ข้อมูลที่เครื่องอ่านได้: ","feat_api_series":"API ชุดข้อมูล","feat_api_codebook":"สมุดรหัส","feat_api_manifest":"รายการไฟล์ / ดาวน์โหลดทั้งหมด","feat_api_delta":"การเปลี่ยนแปลงรายวัน","feat_api_feed":"RSS รายการใหม่","feat_api_history":"ประวัติการแก้ไข / การลบ","feat_api_trace":"การติดตามกระบวนการจัดทำงบประมาณ","feat_api_rs":"ลิงก์โครงการ / ผู้รับเงิน","feat_citation_hit":"{title} {url} (ที่มา: กระทรวงการคลังญี่ปุ่น เข้าถึงเมื่อ {date})"},"he":{"h1":"חיפוש נתוני משרד האוצר של יפן","feat_share":"העתקת קישור שיתוף","feat_embed":"העתקת קוד הטמעה","feat_cite":"העתקת ציטוט","feat_rss":"הורדת RSS של החיפוש השמור","feat_copy_prompt":"נא להעתיק","feat_citation":"{title} \"{query}\" {url} (מקור: משרד האוצר של יפן; נצפה ב-{date})","feat_rss_title":"חיפוש שמור: {query}","feat_rss_desc":"הירשמו ל-api/feed.xml לשינויים יומיים וסננו לפי מילת מפתח","feat_rss_default_query":"משרד האוצר","feat_synonyms_label":"חיפוש במילים נרדפות / מונחים קשורים: ","feat_facet":"פירוט התאמות הקטלוג ({n}) מארח: {hosts} סוג: {types} שנת עדכון: {years}","feat_match_reason":"סיבת ההתאמה: {reasons} *לא מסופק קטע מהטקסט בשל מגבלות גודל (ראו את ה-PDF המקורי)","feat_match_title":"\"{term}\" בכותרת","feat_match_meta":"\"{term}\" בקטגוריה/URL","feat_match_body":"תווי \"{term}\" בטקסט (הסמיכות אינה מובטחת)","feat_match_sep":", ","feat_api_label":"נתונים קריאים למכונה: ","feat_api_series":"API של סדרות","feat_api_codebook":"ספר קודים","feat_api_manifest":"מניפסט / הורדה מרוכזת","feat_api_delta":"שינויים יומיים","feat_api_feed":"RSS של פריטים חדשים","feat_api_history":"היסטוריית תיקונים ומחיקות","feat_api_trace":"מעקב אחר תהליך הכנת התקציב","feat_api_rs":"קישורי תוכניות / מקבלי תשלום","feat_citation_hit":"{title} {url} (מקור: משרד האוצר של יפן; נצפה ב-{date})"}}/*FEAT-I18N-END*/;
function featLang(){
 try{
  const q=new URLSearchParams(location.search).get("lang");
  if(FEAT_I18N[q])return q;
  const saved=localStorage.getItem("mof-lang");
  if(FEAT_I18N[saved])return saved;
 }catch(e){/* file:// or test harness */}
 return "ja";
}
function ft(key,vars){
 if(window.MOF_I18N&&window.MOF_I18N.t)return window.MOF_I18N.t(key,vars);
 const lang=featLang();
 let str=(FEAT_I18N[lang]&&FEAT_I18N[lang][key])||(FEAT_I18N.ja&&FEAT_I18N.ja[key])||key;
 if(vars)for(const k in vars)str=str.split("{"+k+"}").join(vars[k]);
 return str;
}
const $id=id=>document.getElementById(id);
function el(tag,txt,cls){const e=document.createElement(tag);if(txt)e.textContent=txt;if(cls)e.className=cls;return e;}
function relabel(){
 document.querySelectorAll("#feat-box [data-feat-i18n]").forEach(e=>{
  e.textContent=ft(e.getAttribute("data-feat-i18n"));});
}
// --- panel injected into search tab ---
function init(){
 const panel=$id("panel-search"); if(!panel||$id("feat-box"))return;
 const box=el("div",null,"g-card"); box.id="feat-box";
 box.innerHTML='<div id="syn-box" class="note"></div><div id="facet-box" class="note"></div>'+
 '<div class="note" style="margin-top:.5em">'+
 '<button id="feat-share" data-feat-i18n="feat_share">共有リンクをコピー</button> <button id="feat-embed" data-feat-i18n="feat_embed">埋め込みコードをコピー</button> '+
 '<button id="feat-cite" data-feat-i18n="feat_cite">引用をコピー</button> <button id="feat-rss" data-feat-i18n="feat_rss">保存検索RSSをダウンロード</button></div>'+
 '<p class="note"><span data-feat-i18n="feat_api_label">機械可読データ: </span><a href="api/series.json" data-feat-i18n="feat_api_series">系列API</a> / <a href="api/codebook.md" data-feat-i18n="feat_api_codebook">コードブック</a> / '+
 '<a href="api/manifest.json" data-feat-i18n="feat_api_manifest">マニフェスト・一括DL</a> / <a href="api/delta-latest.json" data-feat-i18n="feat_api_delta">日次差分</a> / '+
 '<a href="api/feed.xml" data-feat-i18n="feat_api_feed">新着RSS</a> / <a href="api/history.json" data-feat-i18n="feat_api_history">改定・削除履歴</a> / '+
 '<a href="trace.json.gz.b64" data-feat-i18n="feat_api_trace">編成過程トレース</a> / <a href="rs_links.json" data-feat-i18n="feat_api_rs">事業・支出先リンク</a></p>';
 panel.appendChild(box);
 relabel();
 const copy=async txt=>{try{await navigator.clipboard.writeText(txt);}catch(e){prompt(ft("feat_copy_prompt"),txt);}};
 const today=()=>new Date().toISOString().slice(0,10);
 $id("feat-share").onclick=()=>{saveURL();copy(location.href);};
 $id("feat-embed").onclick=()=>{saveURL();copy('<iframe src="'+location.href+'" width="100%" height="600" loading="lazy"></iframe>');};
 $id("feat-cite").onclick=()=>copy(ft("feat_citation",{title:ft("h1"),query:$id("sq").value||"",url:location.href,date:today()}));
 $id("feat-rss").onclick=()=>{
   const q=$id("sq").value||ft("feat_rss_default_query");
   const rss='<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>'+ft("feat_rss_title",{query:q})+'</title><link>'+location.href.split("?")[0]+"?q="+encodeURIComponent(q)+'</link><description>'+ft("feat_rss_desc")+'</description></channel></rss>';
   const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([rss],{type:"application/rss+xml"}));a.download="saved-search.xml";a.click();};
 const langSel=$id("lang-select");
 if(langSel)langSel.addEventListener("change",()=>{
   relabel(); showSynonyms(); showFacets();
   document.querySelectorAll("#search-results .match-reason,#search-results .cite-btn")
     .forEach(e=>e.remove());
   matchReasons();
 });
 restoreURL();
}
function expansions(q){const out=[];for(const k in SYN)if(q.includes(k))for(const s of SYN[k])if(!out.includes(s))out.push(s);return out;}
function showSynonyms(){
 const q=$id("sq").value, ex=expansions(q), b=$id("syn-box"); if(!b)return;
 b.innerHTML=""; if(!ex.length)return;
 b.appendChild(el("span",ft("feat_synonyms_label")));
 for(const s of ex){const btn=el("button",s);btn.style.marginRight=".3em";
  btn.onclick=()=>{$id("sq").value=s;$id("ssearch").click();};b.appendChild(btn);}
}
function showFacets(){
 const b=$id("facet-box"); if(!b||typeof SEARCH_STATE==="undefined"||!SEARCH_STATE.catalog)return;
 const q=$id("sq").value.trim(); if(!q){b.textContent="";return;}
 const terms=q.split(/\s+/);
 const hits=SEARCH_STATE.catalog.filter(d=>terms.every(t=>(d.t||"").includes(t)||(d.sec||"").includes(t)));
 const byHost={},byTy={},byYear={};
 for(const d of hits){byHost[d.h]=(byHost[d.h]||0)+1;byTy[d.ty]=(byTy[d.ty]||0)+1;
  const y=(d.lm||"").slice(0,4); if(y)byYear[y]=(byYear[y]||0)+1;}
 const top=o=>Object.entries(o).sort((a,b)=>b[1]-a[1]).slice(0,5).map(([k,v])=>k+": "+v).join(" / ");
 b.textContent=ft("feat_facet",{n:hits.length,hosts:top(byHost),types:top(byTy),years:top(byYear)});
}
function matchReasons(){
 const q=$id("sq").value.trim(); if(!q)return;
 const terms=q.split(/\s+/);
 document.querySelectorAll("#search-results .hit").forEach(h=>{
  if(h.querySelector(".match-reason"))return;
  const title=(h.querySelector("a")||{}).textContent||"";
  const meta=(h.querySelector(".meta")||{}).textContent||"";
  const reasons=[];
  for(const t of terms){if(title.includes(t))reasons.push(ft("feat_match_title",{term:t}));
   else if(meta.includes(t))reasons.push(ft("feat_match_meta",{term:t}));
   else reasons.push(ft("feat_match_body",{term:t}));}
  const d=el("div",ft("feat_match_reason",{reasons:reasons.join(ft("feat_match_sep"))}),"note match-reason");
  h.appendChild(d);
  const a=h.querySelector("a");
  if(a&&!h.querySelector(".cite-btn")){const btn=el("button",ft("feat_cite"),"cite-btn");
   btn.onclick=()=>navigator.clipboard&&navigator.clipboard.writeText(ft("feat_citation_hit",{title:title,url:a.href,date:new Date().toISOString().slice(0,10)}));
   h.appendChild(btn);}
 });
}
function saveURL(){
 const p=new URLSearchParams(location.search);
 const set=(k,v)=>v?p.set(k,v):p.delete(k);
 set("q",$id("sq")?$id("sq").value:""); set("ty",$id("sty")?$id("sty").value:"");
 set("host",$id("shost")?$id("shost").value:"");
 const active=document.querySelector(".tabbtn.active,.g-tab.active");
 history.replaceState(null,"","?"+p.toString());
}
function restoreURL(){
 const p=new URLSearchParams(location.search);
 if(p.get("q")&&$id("sq")){$id("sq").value=p.get("q");
  if(p.get("ty"))$id("sty").value=p.get("ty");
  setTimeout(()=>{if($id("ssearch"))$id("ssearch").click();},800);}
}
document.addEventListener("DOMContentLoaded",()=>{
 init();
 const btn=$id("ssearch");
 if(btn)btn.addEventListener("click",()=>{saveURL();showSynonyms();
   setTimeout(()=>{showFacets();matchReasons();},1500);
   setTimeout(matchReasons,4000);});
});
})();
</script>
<!--/FEATURES-2027-01-01-->
</body>
</html>
"""

README = """# 財務省データ検索（静的サイト）

系列推移グラフ（資料別タブ：大分類→系列→区分→会計（特別会計別の
系列のみ）→項目→地域・国（地域別の系列のみ）の段階選択／省庁別タブ：
省庁（現行省庁／旧省庁／その他機関／連結消去（相殺消去等）に分類し、
項目数と収録年度範囲を表示）→部局・外局（すべて／本省・全体／各部局・
外局、項目数表示。部局別項目数の合計は省庁の項目数と一致）
→内訳項目（資料・区分ごとに分類）の選択。内閣・内閣本府等／内閣本府等は
内閣に統一し原表記を項目名に残します。国有財産現在額（月報881号）の
中段省庁名と特別会計項別歳入歳出決算（財政統計第9表）の
会計：歳出：省庁：部局も省庁別タブに取り込んでいます。グラフ形式・
重ね表示・表示年度は資料別タブと共有し、同一データ選択では両タブで
同一のグラフを表示します。予算・概算要求・国債発行・
長期債務残高・
国の財務書類など）と、
財務省サイト文書の統合検索（カタログ＋全文、PDF＋スプレッドシート）を、
サーバー不要の静的サイトとして書き出したものです。

- データ基準日: {as_of}
- 出典：財務省（www.mof.go.jp 等、*.mof.go.jp）
- ライセンス: 財務省ウェブサイトのコンテンツは、特段の注記がない限り
  公共データ利用規約（第1.0版）PDL1.0 の下で利用できます。
  利用時は出典表示（「出典：財務省」）を行ってください。
  https://www.digital.go.jp/resources/open_data/public_data_license_v1.0

## 構成

- `index.html` — 本体（UI・15言語辞書・ラベル用語集・マニフェストのみ埋め込み。
  外部CDN依存なし）
- `data/series_<大分類番号>_<連番>.json.gz.b64` — 系列データ点の大分類別
  gzip圧縮JSONシャード（base64テキスト化。GitHubコネクタの
  スナップショットpushがUTF-8テキストのみ受付のため）
  （{n_points}点、系列・項目・区分の組み合わせ{n_indicators}件。
  重複除去時の値不一致 {disagreements} 件）。展開後約20MB以下に
  系列単位で分割し、大分類選択時に fetch（テキスト）→atob→
  DecompressionStream で展開して遅延読み込みします
  （GitHubの100MB/ファイル制限対策）。
  一覧は `data/manifest.json`（bytes=base64テキスト後、
  gz_bytes=gzip後、raw_bytes=展開後）。
- `category_map.json` — 系列→大分類の対応（{n_series}系列中
  分類表によるもの {cat_mapped} 系列、「その他統計」への振替
  {cat_fallback} 系列。分類表 category_map.tsv の有無：{cat_map_present}）。
  大分類は一般会計／特別会計／政府関係機関／純計・全体／国有財産／
  国債・債務・国庫／国際収支・対外資産／税収・租税／国の財務書類／
  財政投融資・地方財政／その他統計の11分類で、系列ごとにちょうど1つ。
  分類表に無い系列・分類表自体が無い場合は「その他統計」に入ります。
  地域・国（地域別国際収支、地域別証券投資残高・直接投資残高、
  アメリカ合衆国／英国／ドイツ／フランス国際収支）と会計
  （特別会計別・特別会計項別の系列）は項目名から切り分けて
  専用プルダウンで選びます。元の項目名は保持されるため、
  選択できないデータ点は生じません。
- `catalog.json.gz.b64` — 文書カタログ {n_catalog} 件（PDF {n_pdf} 件＋スプレッドシート {n_sheet} 件）の
  gzip圧縮JSON（base64テキスト化）。タイトル・URL・セクション検索用。
- `reference_data.json` — 外部参照データ（名目・実質GDP額面、東京最低賃金、
  厚労省の所定内給与中位数（月額、賞与・残業除く））。
  財務省PDL1.0の対象外で、出典は内閣府・
  厚生労働省（ファイル内にURL・定義・欠落・基準改定の断層を明記）。
  グラフのトグル（名目GDP比・実質GDP比・名目GDP額面・
  実質GDP額面（2020年価格・連鎖価格表示）・実質GDP額面（2020年価格・公表値）・
  実質GDP成長率（前年度比%）・東京最低賃金・
  厚労省の所定内給与中位数（月額、賞与・残業除く）、既定OFF）で
  重ね表示できます。GDP額面は系列を押し潰さないよう右軸に別目盛りで描き
  （実質GDPは内閣府公表の連鎖価格表示（2020年価格）そのものが標準表示。当該年度価格への換算はデフレーターが名目÷実質の価格そのもののため名目GDP額面とほぼ一致し重複するので置かない）。系列は左軸、重ね表示は右軸で、
  種類ごとに専用軸を並べて描きます：GDP額面、対GDP比（%）、実質GDP成長率（前年度比%）、東京最低賃金
  （円/時）、厚労省の所定内給与中位数（円/月、賞与・残業除く）。
  賃金は公表の名目円のままの値で描き（指数化や換算はしません）、
  円/時と円/月は桁が大きく異なるため同じ軸には載せません。賃金の
  右軸はいずれも0から開始します。全て同時表示すると右軸が
  最大5本並び、各軸に単位と目盛りを表示します。
  純債務（負債−資産）の項目は正＝債務超過・負＝資産超過として
  軸・凡例・ホバー・表・CSV（sign_convention列）に明記し、原表記の
  マイナス記号は表示しません。
  グラフ形式（折れ線／棒／積み上げ／対数折れ線、既定は自動判定）も
  切り替えられます。明示選択は自動判定で上書きされません。軸の単位は
  目盛り刻みに応じて兆円・億円・百万円・万円・円を自動で切り替えます
  （0.3兆円は3,000億円と表示）。描画はプロット領域内にクリップします。
- `search/` — 全文検索インデックス（`build_search_index.py` が生成。
  未配置の間、検索タブはカタログ一致のみで動作し、その旨を表示します）。

検索タブは1つの検索窓でカタログと全文を同時に検索し、URLで同一文書を
統合して「カタログ一致」「全文一致」バッジ付きで表示します。
統合ランキングは Reciprocal Rank Fusion（k=60、等重み）:
各文書のスコア = カタログ順位があれば 1/(60+順位) ＋
全文順位があれば 1/(60+順位)。カタログ順位はフィールド重み付き
（タイトル10／セクション3／URL2、タイトル内フレーズ一致+10、
同点は更新日時の新しい順）、全文順位は BM25 です。
統合対象は各ソースの上位100件で、ヒット件数は各ソースの正確な総数です。
種別・ホストの絞り込みは両ソースに適用されます。
各語2文字未満のクエリは全文検索の対象外となり、カタログのみ検索します。

データは `data/*.json.gz.b64` シャードを fetch＋base64復号＋gzip展開で
遅延読み込みするため、
`index.html` を file:// で開いてもグラフ・検索とも動作しません。
http(s) 配信が必要です（ローカル確認は
`python -m http.server` をこのディレクトリで実行し
http://127.0.0.1:8000/ を開く）。省庁別タブは初回表示時に
全シャードを読み込みます。

## GitHub Pages への公開

1. このディレクトリの中身（index.html / data/ / catalog.json.gz.b64 / README.md 等）を
   リポジトリのルート（または docs/）に置いて push する。
   最大ファイルでも数MBで、GitHubの100MB/ファイル制限内です。
   閲覧には gzip展開（DecompressionStream）対応の現行ブラウザが必要です。
2. リポジトリの Settings → Pages で、ブランチとフォルダを指定する。
3. 数分後 `https://<user>.github.io/<repo>/` で公開される。

任意の静的ホスティング（Netlify、Cloudflare Pages、自前サーバー等）でも同様です。

## 再生成

```
python build_static_site.py \
  --series extract_merged.tsv \
  --category-map category_map.tsv \
  --pdf-catalog mof_pdf_metadata.tsv \
  --sheet-catalog mof_sheet_metadata.tsv \
  --out static-site
```

引数を省略するとスクリプトと同じディレクトリの既定ファイル名を使います
（系列TSVの既定は `extract_merged.tsv`）。
日次同期では、財務省サイトの更新を取り込んでTSVを更新し、
このスクリプトを再実行して push する運用を想定しています
（GitHub Actions での自動化も可能）。

## データの由来と限界

- 系列データは財務省PDFから自動抽出し、会計恒等式・系列間照合・
  前年列照合・公表総額照合等の複数経路で検証したものです
  （検証実行時の集計: PASS 248 / FAIL 1（DRM文書）/ WARN 37 / N/A 8）。
  それでも抽出誤りの可能性は残るため、各数値には出典文書への
  リンクを付けています。重要な判断では原典を確認してください。
- 区分（当初・補正後・変更後・実績など）が異なる値は別系列です。
  欠測年度はグラフで線を繋がず、ゼロ埋めもしていません。
- カタログは *.mof.go.jp のリンク巡回とアーカイブ索引から収集した
  生存文書の一覧です。リンクされていない文書は含まれません。
  スプレッドシート側は Wayback 由来の削除済み分が未収集です。
- 全文検索は `build_search_index.py` が生成する分割インデックス
  （`search/` 配下）をブラウザが部分取得して実行します。インデックス生成は
  コーパスDBのあるPCでOCR完了後に実行し、生成物を `search/` ごと
  公開してください。それまでは検索タブはカタログ一致のみを返し、
  全文インデックス未構築である旨を表示します（カタログに無い文書や
  本文のみに語がある文書は、その間ヒットしません）。
  容量が大きい場合は GitHub Pages（リポジトリ1GB目安）ではなく
  Cloudflare R2/Pages 等の静的ホスティングを検討してください。
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--series", default=str(HERE / "extract_merged.tsv"))
    ap.add_argument("--pdf-catalog", default=str(HERE / "mof_pdf_metadata.tsv"))
    ap.add_argument("--sheet-catalog", default=str(HERE / "mof_sheet_metadata.tsv"))
    ap.add_argument("--reference", default=str(HERE / "reference_data.json"))
    ap.add_argument("--category-map", default=str(HERE / "category_map.tsv"),
                    help="series<TAB>大分類 TSV; missing/unmapped series "
                         "fall back to その他統計")
    ap.add_argument("--i18n", default=str(HERE / "i18n.json"))
    ap.add_argument("--label-i18n",
                    default=str(HERE / "label_glossary.json"))
    ap.add_argument("--out", default=str(HERE / "static-site"))
    args = ap.parse_args()

    pts, disagreements, n_rows = load_series(args.series)
    reference = {"series": {}}
    ref_path = Path(args.reference)
    if ref_path.exists():
        reference = json.loads(ref_path.read_text(encoding="utf-8"))
    catalog = load_catalog(args.pdf_catalog, args.sheet_catalog)
    n_pdf = sum(1 for d in catalog if d["ty"] == "pdf")
    n_sheet = len(catalog) - n_pdf
    indicators = {(p["s"], p["k"], p["r"]) for p in pts}
    series_names = sorted({p["s"] for p in pts})
    category_map, category_meta = load_category_map(args.category_map,
                                                    series_names)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    # --- per-category shards (<=~20MB raw each, packed by series,
    # gzip+base64 text .json.gz.b64) ---
    # GitHub rejects files >100MB; the old single series.json /
    # embedded index.html exceeded that. Shards are lazy-loaded.
    SHARD_MAX = 20_000_000
    by_series = {}
    for p in pts:
        by_series.setdefault(p["s"], []).append(p)
    manifest = {"as_of": AS_OF, "categories": {}, "series": {}}
    data_dir = out / "data"
    data_dir.mkdir(exist_ok=True)
    for old_shard in list(data_dir.glob("series_*.json")) + \
            list(data_dir.glob("series_*.json.gz")) + \
            list(data_dir.glob("series_*.json.gz.b64")):
        old_shard.unlink()
    for stale in ("series.json", "catalog.json", "catalog.json.gz"):
        if (out / stale).exists():
            (out / stale).unlink()
    for ci, cat in enumerate(CATEGORIES):
        names = sorted([s for s in series_names
                        if category_map[s] == cat],
                       key=lambda x: x)  # stable; JS re-sorts for display
        # display order in JS comes from manifest series list; sort ja
        # collation approximately by codepoint (JS localeCompare differs
        # only in ordering, not membership).
        cat_pts = [p for s in names for p in by_series[s]]
        files, chunk, chunk_series, chunk_bytes = [], [], [], 2
        def flush():
            nonlocal chunk, chunk_series, chunk_bytes
            if not chunk:
                return
            fname = f"data/series_{ci:02d}_{len(files)}.json.gz.b64"
            blob = json.dumps(chunk, ensure_ascii=False,
                              separators=(",", ":")).encode("utf-8")
            gz = gzip.compress(blob, compresslevel=9, mtime=0)
            b64 = base64.encodebytes(gz)
            (out / fname).write_bytes(b64)
            files.append({"f": fname,
                          "bytes": len(b64), "gz_bytes": len(gz),
                          "raw_bytes": len(blob),
                          "n": len(chunk), "series": chunk_series})
            chunk, chunk_series, chunk_bytes = [], [], 2
        for sname in names:
            spts = by_series[sname]
            est = sum(len(json.dumps(p, ensure_ascii=False,
                                     separators=(",", ":")).encode()) + 1
                      for p in spts)
            if chunk and chunk_bytes + est > SHARD_MAX:
                flush()
            chunk.extend(spts); chunk_series.append(sname)
            chunk_bytes += est
            ys = [p["y"] for p in spts]
            manifest["series"][sname] = {
                "c": cat, "n": len(spts),
                "nInd": len({(p["k"], p["r"]) for p in spts}),
                "y0": min(ys), "y1": max(ys)}
        flush()
        if names:
            ys = [p["y"] for p in cat_pts]
            manifest["categories"][cat] = {
                "files": files, "series": names, "n": len(cat_pts),
                "y0": min(ys), "y1": max(ys)}
    (data_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1),
        encoding="utf-8")
    # full-text index integration point: placeholder until the PC
    # build (build_search_index.py) drops real shards into search/.
    search_dir = out / "search"
    search_dir.mkdir(exist_ok=True)
    if not (search_dir / "manifest.json").exists():
        (search_dir / "README.md").write_text(
            "# search/ — 全文検索インデックス置き場\n\n"
            "`build_search_index.py`（コーパスDBのあるPCでOCR完了後に実行）"
            "が生成する分割インデックス"
            "（manifest.json / terms-*.bin.gz.b64 / docs-*.json.gz.b64 等、"
            "圧縮データはbase64テキスト化して配置）を"
            "ここに配置します。未配置の間、検索タブはカタログ一致のみで"
            "動作し、その旨を表示します。\n", encoding="utf-8")
    (out / "catalog.json.gz.b64").write_bytes(base64.encodebytes(
        gzip.compress(
            json.dumps(catalog, ensure_ascii=False,
                       separators=(",", ":")).encode("utf-8"),
            compresslevel=9, mtime=0)))
    # Embed a trimmed reference payload (values/breaks/labels); the full
    # file with sources and notes is copied alongside as reference_data.json.
    ref_embed = {"retrieved": reference.get("retrieved"), "series": {
        name: {k: s.get(k) for k in ("label", "unit", "year_type", "breaks", "values")}
        for name, s in reference.get("series", {}).items()}}
    (out / "category_map.json").write_text(json.dumps(
        {"categories": CATEGORIES, "series": category_map,
         "meta": category_meta}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    html = (HTML.replace("__MANIFEST_JSON__",
                         json.dumps(manifest, ensure_ascii=False,
                                    separators=(",", ":")))
                .replace("__REFERENCE_JSON__",
                         json.dumps(ref_embed, ensure_ascii=False,
                                    separators=(",", ":")))
                .replace("__CATEGORIES_JSON__",
                         json.dumps(CATEGORIES, ensure_ascii=False))
                .replace("__CATEGORY_MAP_JSON__",
                         json.dumps(category_map, ensure_ascii=False,
                                    separators=(",", ":")))
                .replace("__CATEGORY_META_JSON__",
                         json.dumps(category_meta, ensure_ascii=False))
                .replace("__I18N_JSON__",
                         Path(args.i18n).read_text(encoding="utf-8")
                         if Path(args.i18n).exists() else "{}")
                .replace("__LABEL_I18N_JSON__",
                         Path(args.label_i18n).read_text(encoding="utf-8")
                         if Path(args.label_i18n).exists() else "{}")
                .replace("__AS_OF__", AS_OF))
    if ref_path.exists():
        (out / "reference_data.json").write_text(
            ref_path.read_text(encoding="utf-8"), encoding="utf-8")
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / "README.md").write_text(README.format(
        as_of=AS_OF, n_points=len(pts), n_indicators=len(indicators),
        disagreements=disagreements, n_catalog=len(catalog),
        n_pdf=n_pdf, n_sheet=n_sheet, n_series=len(series_names),
        cat_mapped=category_meta["mapped"],
        cat_fallback=category_meta["unmapped_fallback"],
        cat_map_present="あり" if category_meta["map_present"] else "なし"),
        encoding="utf-8")

    print(f"series rows {n_rows} -> points {len(pts)} "
          f"({len(indicators)} indicators), disagreements {disagreements}")
    print(f"catalog {len(catalog)} (pdf {n_pdf} + sheet {n_sheet})")
    print(f"category_map present={category_meta['map_present']} "
          f"mapped {category_meta['mapped']}/{len(series_names)} series, "
          f"fallback {category_meta['unmapped_fallback']} "
          f"(invalid {category_meta['invalid_category']}, "
          f"unknown-series rows {category_meta['unknown_series']}, "
          f"duplicate rows {category_meta['duplicate_rows']})")
    for f in sorted(out.rglob("*")):
        if f.is_file():
            print(f"  {f.relative_to(out)}: {f.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
