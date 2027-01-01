#!/usr/bin/env python3
"""Apply Google-product-inspired UI to build_static_site.py without overwriting the original.

Creates: build_static_site_google_ui.py
Usage:
    python3 apply_google_ui.py
    python3 build_static_site_google_ui.py
"""
import re
import sys
from pathlib import Path

SRC = Path("build_static_site.py")
DST = Path("build_static_site_google_ui.py")

GOOGLE_STYLE = r"""<style>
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
"""

GOOGLE_BODY = r"""<body>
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
"""


def main() -> int:
    if not SRC.exists():
        print(f"ERROR: {SRC} not found in {Path.cwd()}", file=sys.stderr)
        return 1

    text = SRC.read_text(encoding="utf-8")

    # Replace <style>...</style>
    new_text, n_style = re.subn(
        r"<style>.*?</style>",
        lambda _: GOOGLE_STYLE,
        text,
        count=1,
        flags=re.S,
    )
    if n_style != 1:
        print(f"ERROR: Expected 1 <style> block, matched {n_style}", file=sys.stderr)
        return 1

    # Replace <body>... up to the first <script>
    new_text, n_body = re.subn(
        r"<body>.*?(?=<script\b)",
        lambda _: GOOGLE_BODY + "\n",
        new_text,
        count=1,
        flags=re.S,
    )
    if n_body != 1:
        print(f"ERROR: Expected 1 <body>...<script> block, matched {n_body}", file=sys.stderr)
        return 1

    # Apply Google Material / Charts color palette inside <script>
    google_palette = (
        'const PALETTE = ["#1a73e8", "#ea4335", "#34a853", "#fbbc04", "#9334e6", '
        '"#12b5cb", "#fa7b17", "#e52592", "#4285f4", "#00897b", "#a142f4", "#188038", '
        '"#c5221f", "#1967d2", "#e37400", "#7627bb", "#007b83", "#b80672", "#3c4043", "#80868b"];'
    )
    new_text, n_pal = re.subn(r"const PALETTE = \[.*?\];", google_palette, new_text, count=1, flags=re.S)

    color_replacements = [
        # Main line & observation dots (Google Blue + crisp Amber dot with white halo)
        ('const LINE_COLOR = "#1f4e79";', 'const LINE_COLOR = "#1a73e8";'),
        ('const POINT_FILL = "#e8590c";', 'const POINT_FILL = "#f29900";'),
        ('const POINT_EDGE = "#5c1a00";', 'const POINT_EDGE = "#ffffff";'),
        # Secondary / overlay series colors
        ('color: "#555",', 'color: "#5f6368",'),
        ('color: "#c60",', 'color: "#fa7b17",'),
        ('color: "#609",', 'color: "#9334e6",'),
        ('color: "#8a6d00",', 'color: "#b06000",'),
        ('color: "#b8860b",', 'color: "#e37400",'),
        ('color: "#4682b4",', 'color: "#12b5cb",'),
        ('color: "#a33",', 'color: "#ea4335",'),
        ('"#282",', '"#34a853",'),
        ('"#088",', '"#00897b",'),
        # Canvas grid, axes, ticks & highlight lines
        ('ctx.strokeStyle = t === 0 ? "#777" : "#ccc";', 'ctx.strokeStyle = t === 0 ? "#9aa0a6" : "#e8eaed";'),
        ('ctx.strokeStyle = "#e3e3e3";', 'ctx.strokeStyle = "#f1f3f4";'),
        ('ctx.strokeStyle = "#555";', 'ctx.strokeStyle = "#9aa0a6";'),
        ('ctx.strokeStyle = "#b00";', 'ctx.strokeStyle = "#d93025";'),
        ('ctx.fillStyle = "#222";', 'ctx.fillStyle = "#3c4043";'),
        ('ctx.fillStyle = "#333";', 'ctx.fillStyle = "#5f6368";'),
        # Font family inside canvas labels
        ('ctx.font = "bold 13px sans-serif";', 'ctx.font = "600 13px Inter, Noto Sans JP, sans-serif";'),
    ]
    n_colors = n_pal
    for old_c, new_c in color_replacements:
        if old_c in new_text:
            n_colors += new_text.count(old_c)
            new_text = new_text.replace(old_c, new_c)

    # Force all non-log monetary axes (main Y-axis and secondary GDP axis) to start at 0
    old_main_zero = (
        '      if (type === "bar" || type === "stacked" || dLo < 0 && dHi > 0 ||\n'
        '          (dLo >= 0 && dLo < 0.25 * dHi) || (dHi <= 0 && dHi > 0.25 * dLo)) {\n'
        '        dLo = Math.min(0, dLo); dHi = Math.max(0, dHi);\n'
        '      }'
    )
    new_main_zero = (
        '      // Always include 0 on non-log monetary axes\n'
        '      dLo = Math.min(0, dLo); dHi = Math.max(0, dHi);'
    )
    n_zero = 0
    if old_main_zero in new_text:
        new_text = new_text.replace(old_main_zero, new_main_zero, 1)
        n_zero += 1

    # Prevent negative padding below 0 when all values are non-negative
    old_pad = '      lo -= pad; hi += pad;'
    new_pad = '      lo = dLo < 0 ? lo - pad : 0; hi += pad;'
    if old_pad in new_text:
        new_text = new_text.replace(old_pad, new_pad, 1)
        n_zero += 1

    # Force secondary GDP monetary axis to include 0 (and start at 0 when non-negative)
    old_gdp_zero = 'includeZero: false, yenTrillion: true'
    new_gdp_zero = 'includeZero: true, min: 0, yenTrillion: true'
    if old_gdp_zero in new_text:
        new_text = new_text.replace(old_gdp_zero, new_gdp_zero)
        n_zero += 1

    # Also update tick filtering for main axis when clamped at 0 so negative ticks aren't shown
    old_main_ticks = (
        '      tickLabels = ticks.map(t => fmtAxisTick(t, nt.step, unit));\n'
        '      lo = Math.min(dLo, ticks[0]); hi = Math.max(dHi, ticks[ticks.length - 1]);'
    )
    new_main_ticks = (
        '      if (dLo >= 0) ticks = ticks.filter(t => t >= 0);\n'
        '      tickLabels = ticks.map(t => fmtAxisTick(t, nt.step, unit));\n'
        '      lo = dLo >= 0 ? 0 : Math.min(dLo, ticks[0]); hi = Math.max(dHi, ticks[ticks.length - 1]);'
    )
    if old_main_ticks in new_text:
        new_text = new_text.replace(old_main_ticks, new_main_ticks, 1)
        n_zero += 1

    print(f"Applied {n_zero} zero-baseline axis rules.")
    # Make canvas grid/text/line colors theme-aware (light vs dark)
    canvas_theme_patches = [
        (
            'ctx.strokeStyle = t === 0 ? "#9aa0a6" : "#e8eaed";',
            'ctx.strokeStyle = document.documentElement.dataset.theme === "dark" ? (t === 0 ? "#5f6368" : "#3c4043") : (t === 0 ? "#9aa0a6" : "#e8eaed");'
        ),
        (
            'ctx.strokeStyle = "#f1f3f4";',
            'ctx.strokeStyle = document.documentElement.dataset.theme === "dark" ? "#2d2e31" : "#f1f3f4";'
        ),
        (
            'ctx.strokeStyle = "#9aa0a6";',
            'ctx.strokeStyle = document.documentElement.dataset.theme === "dark" ? "#80868b" : "#9aa0a6";'
        ),
        (
            'ctx.fillStyle = "#3c4043";',
            'ctx.fillStyle = document.documentElement.dataset.theme === "dark" ? "#e8eaed" : "#3c4043";'
        ),
        (
            'ctx.fillStyle = "#5f6368";',
            'ctx.fillStyle = document.documentElement.dataset.theme === "dark" ? "#9aa0a6" : "#5f6368";'
        ),
        (
            'ctx.strokeStyle = LINE_COLOR;',
            'ctx.strokeStyle = document.documentElement.dataset.theme === "dark" ? "#8ab4f8" : LINE_COLOR;'
        ),
        (
            'ctx.strokeStyle = POINT_EDGE;',
            'ctx.strokeStyle = document.documentElement.dataset.theme === "dark" ? "#202124" : POINT_EDGE;'
        ),
    ]
    for old_p, new_p in canvas_theme_patches:
        new_text = new_text.replace(old_p, new_p)

    # Inject standalone theme toggle script right before </body>
    theme_js = r"""<script>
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
</body>"""
    if "</body>" in new_text:
        new_text = new_text.replace("</body>", theme_js, 1)

    DST.write_text(new_text, encoding="utf-8")
    print(f"Created {DST} successfully (original {SRC} unchanged; updated {n_colors} color rules).")
    print(f"Next step: run `python3 {DST} --out docs` to rebuild docs/index.html with the Google-style UI.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
