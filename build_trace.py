#!/usr/bin/env python3
"""予算編成過程トレース (lane B) 生成スクリプト.

extract_merged.tsv から、同一の省庁/科目について
  概算要求 -> 政府案(閣議決定概算) -> 当初 -> 補正後 -> 決算
(+ 要望額/概算要求・要望計/投資枠/修正後/予算現額/支出済歳出額/繰越/不用)
を年度ごとに並べた trace.json (3MB以上なら trace.json.gz.b64) と、
科目 -> 事業 -> 支出先 への入口である rs_links.json を生成する。

原則:
- 分類体系 (scope) が違うものは同一エンティティに混ぜない。
  例: 主要経費別の「社会保障関係費」と目的別の「社会保障関係費」は別scope。
- 「予算現額」は補正後+繰越等を含む現計であり「補正後」とは別段階として保持する。
- 「修正後」(修正済予算説明等) は「当初」と別段階として保持する。
- 同一 entity/year/stage に異なる値がある場合は主値 v と alt[] の両方を
  出典付きで保持し、conflict=true を付ける。黙って捨てない。
- 政府案は extract_merged.tsv 内では一般会計歳入歳出概算 (閣議決定) の
  6項目・FY2023-2027 のみ (億円単位に丸めた値)。省庁別政府案は無い。
- 執行 (支出済歳出額) は財政統計第14表の目的別のみ。決算額と同値になる。

使い方:
  python3 build_trace.py [--input extract_merged.tsv] [--out-dir repo/docs]
                         [--report trace_coverage.md]
既定: スクリプトが files/ にあれば files/extract_merged.tsv -> files/repo/docs/
      repo/ にあれば repo/extract_merged.tsv -> repo/docs/
ネットワークアクセスはしない (RS/JUDGIT の確認結果は定数として記録し、
リンク生成のみ行う。事業・支出先データ自体は取り込まない)。
"""
import argparse
import base64
import csv
import gzip
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote

# ---------------------------------------------------------------- stages
STAGES = [
    ("request", "概算要求", "各省庁の概算要求額 (省庁別、億円単位)。要望額を含まない。"),
    ("request_yobo", "要望額", "概算要求に付随する要望額 (省庁別)。"),
    ("request_total", "概算要求・要望計", "概算要求額+要望額の計 (省庁別)。"),
    ("request_investment", "投資枠要求額", "『強く豊かな日本』投資枠等の要求額 (FY2027のみ)。"),
    ("gov_draft", "政府案（閣議決定概算）",
     "一般会計歳入歳出概算 (閣議決定) の公表値。億円単位に丸められている。"
     "FY2024は変更閣議決定を主値、原案を alt に保持。省庁別は収録なし。"),
    ("initial", "当初", "当初予算額。"),
    ("amended", "修正後", "修正済予算説明等に載る修正後の当初予算額。当初と別に保持する。"),
    ("supplementary", "補正後", "補正予算成立後の予算額。"),
    ("current", "予算現額",
     "補正後額に前年度繰越等を加えた現計。補正後とは別段階であり同値ではない。"),
    ("execution", "支出済歳出額（執行）",
     "財政統計第14表の支出済歳出額 (目的別のみ)。決算額と同値。"),
    ("carryover", "翌年度繰越額", "財政統計第14表 (目的別のみ)。"),
    ("unused", "不用額", "財政統計第14表 (目的別のみ)。"),
    ("settlement", "決算", "決算額 (支出済歳出額)。"),
]
STAGE_ORDER = {s[0]: i for i, s in enumerate(STAGES)}

SCOPES = {
    "general_ministry": "一般会計 省庁・所管別総額",
    "general_major": "一般会計 主要経費別",
    "general_purpose": "一般会計 目的別",
    "general_use": "一般会計 使途別",
    "general_moku": "一般会計 目別",
    "general_revenue": "一般会計 歳入項目別",
    "general_total": "一般会計 歳入・歳出総額",
    "ministry_moku": "一般会計 所管別・目別",
    "ministry_use": "一般会計 所管別・使途別",
    "special_purpose": "特別会計 目的別",
    "special_use": "特別会計 使途別",
    "special_account": "特別会計別 歳入・歳出",
    "special_account_moku": "特別会計別・目別",
    "special_account_use": "特別会計別・使途別",
    "special_ko": "特別会計 項別",
    "agency_use": "政府関係機関 使途別",
    "agency_account_use": "政府関係機関別・使途別",
    "agency_ko": "政府関係機関 項別",
}

# series -> (scope, {revision: stage}, priority)  priority小さい方が主値候補
# entity の決め方は parse_entity() の scope 別分岐。
SERIES_MAP = {
    "一般会計概算要求額（省庁別）": ("general_ministry", {"概算要求": "request"}, 10),
    "一般会計要望額（省庁別）": ("general_ministry", {"概算要求": "request_yobo"}, 10),
    "一般会計概算要求・要望計（省庁別）": ("general_ministry", {"概算要求": "request_total"}, 10),
    "一般会計投資枠要求額（省庁別）": ("general_ministry", {"概算要求": "request_investment"}, 10),
    "一般会計歳出（所管別総額）": ("general_ministry",
        {"当初予算": "initial", "予算現額": "current", "決算": "settlement"}, 10),
    # 省庁別「補正後」は月報864号累年表のみ (FY2020-2024)。当初も同表にあるが
    # 所管別総額が主で、こちらは出典追加として保持 (競合すれば alt)。
    "一般会計歳出所管別累年（月報864号）": ("general_ministry",
        {"当初": "initial", "補正後": "supplementary"}, 20),
    "一般会計歳出(主要経費別)": ("general_major",
        {"当初": "initial", "修正後": "amended", "補正後": "supplementary",
         "予算現額": "current", "決算": "settlement"}, 10),
    "一般会計歳出目的別（財政統計第23表）": ("general_purpose",
        {"当初": "initial", "補正後": "supplementary"}, 10),
    # 目的別「当初」は第23表がFY2026のみのため月報864号でFY2020-2024を補う。
    "一般会計歳出目的別累年（月報864号）": ("general_purpose",
        {"当初": "initial", "補正後": "supplementary"}, 20),
    "一般会計歳出目的別決算（財政統計第24表）": ("general_purpose",
        {"決算": "settlement"}, 10),
    "一般会計歳出目的別支出済・繰越・不用（財政統計第14表）": ("general_purpose",
        {"決算": "__purpose_execution__"}, 10),  # keyword接尾辞で段階を分ける
    "一般会計歳出使途別（財政統計第29表）": ("general_use",
        {"当初": "initial", "補正後": "supplementary"}, 10),
    "一般会計歳出目別（財政統計第27表）": ("general_moku",
        {"当初": "initial", "補正後": "supplementary"}, 10),
    "一般会計歳入(項目別)": ("general_revenue",
        {"当初": "initial", "修正後": "amended", "補正後": "supplementary",
         "決算": "settlement"}, 10),
    "一般会計歳入歳出総額（財政統計第1表）": ("general_total",
        {"当初": "initial", "補正後": "supplementary", "決算": "settlement"}, 10),
    "一般会計歳入歳出概算": ("__gov_draft__",
        {"当初": "gov_draft", "変更について": "gov_draft", "（参考）": "gov_draft"}, 10),
    "一般会計歳出所管別目別（財政統計第28表）": ("ministry_moku", {"当初": "initial"}, 10),
    "一般会計歳出所管別使途別（財政統計第30表）": ("ministry_use", {"当初": "initial"}, 10),
    "特別会計歳出目的別（財政統計第25表）": ("special_purpose",
        {"当初": "initial", "補正後": "supplementary"}, 10),
    "特別会計歳出目的別決算（財政統計第26表）": ("special_purpose",
        {"決算": "settlement"}, 10),
    "特別会計歳出使途別（財政統計第32表）": ("special_use",
        {"当初": "initial", "補正後": "supplementary"}, 10),
    "特別会計別歳入歳出決算（財政統計第8表）": ("special_account", {"決算": "settlement"}, 10),
    "特別会計別歳出目別（財政統計第31表）": ("special_account_moku", {"当初": "initial"}, 10),
    "特別会計別歳出使途別（財政統計第33表）": ("special_account_use", {"当初": "initial"}, 10),
    # 第9表/第11表は当初=FY2026のみ・補正後=FY2025のみ・決算=FY2024以前で、
    # 同一年度に複数段階が揃わない (extract_merged.tsv の収録範囲による)。
    "特別会計項別歳入歳出決算（財政統計第9表）": ("special_ko",
        {"当初": "initial", "補正後": "supplementary", "決算": "settlement"}, 10),
    "政府関係機関支出使途別（財政統計第34表）": ("agency_use",
        {"当初": "initial", "補正後": "supplementary"}, 10),
    "政府関係機関別支出使途別（財政統計第35表）": ("agency_account_use",
        {"当初": "initial"}, 10),
    "政府関係機関項別収入支出決算（財政統計第11表）": ("agency_ko",
        {"当初": "initial", "補正後": "supplementary", "決算": "settlement"}, 10),
}

EXCLUDED = [
    ("一般会計歳出(所管別・一部費目集計)",
     "一部費目の集計であり省庁総額ではない (例: FY2025厚生労働省 3.91兆円 vs 総額34.31兆円)。混ぜると競合する。"),
    ("特別会計歳出主要経費別（財政統計第21表/第22表）",
     "keywordに数値が混入する抽出破損が多数 (例: 'その他の事項経費:12514909') のため科目同定が信頼できない。"),
    ("一般・特別主要経費別純計（財政統計第18表）",
     "revision=決算 の中に '決算見込' が混在し、決算として扱えない。"),
    ("一般会計歳出等の推移（月報864号）ほか月報累年表の重複分",
     "伸額・比率が混在、または財政統計表と重複。省庁別補正後・目的別当初など段階の欠けを埋める分のみ採用。"),
    ("一般・特別・政府関係機関純計/決算純計、剰余金、四半期現計、国債発行予定額、財政投融資計画",
     "省庁/科目単位の編成過程トレースの対象外 (純計・残高・計画体系が別)。"),
    ("国の財務書類、国有財産、国際収支、貿易統計等",
     "予算編成段階 (要求/政府案/当初/補正/決算) を持たない。"),
]

AGGREGATES = {"合計", "小計", "総合計", "総額", "計"}
PURPOSE_PARENT = {
    "1": "国家機関費", "2": "地方財政費", "3": "防衛関係費",
    "4": "国土保全及び開発費", "5": "産業経済費", "6": "教育文化費",
    "7": "社会保障関係費", "8": "恩給費", "9": "国債費", "13": "その他",
    "16": "その他",
}


def norm_purpose(kw):
    """目的別keywordの表記ゆれ (番号・丸数字・読点) を正規化する。"""
    kw = kw.replace(",", "、").strip()
    if "目" in kw and "的" in kw and "費" not in kw:
        return None  # 表頭の混入行
    # 月報864号: '1.:国家機関費' / '1.:(1):皇室費' / '13.:(2):その他'
    m = re.match(r"^(\d+)\.:(?:\((\d+)\):)?(.+)$", kw)
    if m:
        parent = PURPOSE_PARENT.get(m.group(1))
        name = m.group(3)
        # '13.:その他' は親項目、'13.:(2):その他' はその内訳。区別しないと衝突する。
        if parent and (name != parent or m.group(2)):
            return f"{parent}:{name}"
        return name
    # 第24表: '1．国家機関費:⑴:皇室費' / '16．その他:合計'
    kw = re.sub(r"^\d+．", "", kw)
    kw = re.sub(r":[⑴⑵⑶⑷⑸⑹⑺⑻⑼]:", ":", kw)
    if kw in ("その他:合計", "合計"):
        return "総額"
    return kw


def parse_entity(scope, keyword, revision):
    """-> (scope, org, item, stage_override, priority_delta, note) or None"""
    kw = keyword.strip()
    if not kw:
        return None
    if scope == "__gov_draft__":
        # 閣議決定概算の6項目を既存scopeへ接続する。税収=租税及印紙収入は
        # FY2023-2026で当初/修正後値と完全一致することを確認した上での別名接続。
        delta = 20 if revision == "（参考）" else 0
        note = "原案（参考）" if revision == "（参考）" else (
            "変更閣議決定" if revision == "変更について" else None)
        if kw in ("社会保障関係費", "防衛関係費"):
            return ("general_major", None, kw, None, delta, note)
        if kw == "税収":
            return ("general_revenue", None, "租税及印紙収入", None, delta,
                    (note + " " if note else "") + "概算表記「税収」を租税及印紙収入に接続")
        if kw == "公債金":
            return ("general_revenue", None, kw, None, delta, note)
        if kw in ("歳入総額", "歳出総額"):
            return ("general_total", None, kw, None, delta, note)
        return None
    if scope == "general_ministry":
        # 月報864号の '防衛省:合計' は省庁小計ではなく歳出総額行の誤ラベル
        # (値が総額と一致)。合計として扱う。
        if kw.endswith(":合計"):
            return (scope, None, "合計", None, 0, None)
        org = kw
        if org in AGGREGATES or org.startswith("うち"):
            return (scope, None, org, None, 0, None)
        return (scope, org, None, None, 0, None)
    if scope == "general_purpose":
        # 第14表: '<目的>:支出済歳出額' 等。'その他:合計:支出済歳出額' は総額。
        for suffix, stage in ((":支出済歳出額", "execution"),
                              (":翌年度繰越額", "carryover"),
                              (":不用額（別掲行）", "unused"),
                              (":不用額", "unused")):
            if kw.endswith(suffix):
                base = kw[: -len(suffix)]
                item = "総額" if base in ("その他:合計", "合計") else norm_purpose(base)
                if item is None:
                    return None
                delta = 20 if "別掲行" in suffix else 0
                note = "別掲行" if "別掲行" in suffix else None
                return (scope, None, item, stage, delta, note)
        item = norm_purpose(kw)
        if item is None:
            return None
        return (scope, None, item, None, 0, None)
    if scope in ("ministry_moku", "ministry_use", "special_account_moku",
                 "special_account_use", "agency_account_use",
                 "special_ko", "agency_ko", "special_account"):
        if ":" in kw:
            org, item = kw.split(":", 1)
            return (scope, org, item, None, 0, None)
        return (scope, kw, None, None, 0, None)
    # general_major / general_use / general_moku / general_revenue /
    # general_total / special_purpose / special_use / agency_use
    if scope == "general_total" and kw.endswith("（第8期）"):
        return None  # 明治期の会計期区分の重複行
    return (scope, None, kw, None, 0, None)


def source_url(relpath):
    p = re.sub(r"/+", "/", relpath.replace("\\", "/").strip())
    if p.startswith("http://") or p.startswith("https://"):
        return p
    return "https://" + p if p else None


def build(input_path):
    sources = []
    source_index = {}
    # (scope, org, item) -> {fy: {stage: {value: {src:set, prio:int, notes:set}}}}
    entities = {}
    stats = Counter()
    input_rows = 0
    with open(input_path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            input_rows += 1
            mapping = SERIES_MAP.get(row["series"])
            if not mapping:
                continue
            scope0, rev_map, prio = mapping
            stage = rev_map.get(row["revision"])
            if stage is None:
                stats["skipped_revision"] += 1
                continue
            fy = row["fiscal_year"].strip()
            # 月報864号累年表のFY2020「当初」は総額173.9兆円等、補正後水準の値で
            # 当初予算ではない (抽出側の列誤認)。目的別では他に当初源が無く
            # 誤値が主値になるため除外する。FY2024「当初」は総額と一致し正常。
            if row["series"].endswith("（月報864号）") and fy == "2020" \
                    and row["revision"] == "当初":
                stats["skipped_anomaly_864_fy2020_initial"] += 1
                continue
            if not re.fullmatch(r"\d{4}", fy):
                stats["skipped_fy"] += 1
                continue
            try:
                value = int(row["value_yen"])
            except ValueError:
                stats["skipped_value"] += 1
                continue
            parsed = parse_entity(scope0, row["keyword"], row["revision"])
            if parsed is None:
                stats["skipped_keyword"] += 1
                continue
            scope, org, item, stage_override, delta, note = parsed
            if stage_override:
                stage = stage_override
            elif stage == "__purpose_execution__":
                stats["skipped_keyword"] += 1
                continue
            skey = (row["series"], row["revision"], row["title"],
                    row["page"], row["relpath"])
            if skey not in source_index:
                source_index[skey] = len(sources)
                sources.append({
                    "series": row["series"], "revision": row["revision"],
                    "title": row["title"], "page": row["page"] or None,
                    "relpath": row["relpath"], "url": source_url(row["relpath"]),
                })
            src = source_index[skey]
            ent = entities.setdefault((scope, org, item), {})
            cell = ent.setdefault(fy, {}).setdefault(stage, {})
            slot = cell.setdefault(value, {"src": set(), "prio": 999, "notes": set()})
            slot["src"].add(src)
            slot["prio"] = min(slot["prio"], prio + delta)
            if note:
                slot["notes"].add(note)
            stats["used_rows"] += 1

    out_entities = []
    coverage = defaultdict(Counter)          # stage -> fy -> entities
    coverage_scope = defaultdict(Counter)    # scope -> stage -> entity-years
    conflicts = []
    for (scope, org, item), years in sorted(
            entities.items(), key=lambda kv: (kv[0][0], kv[0][1] or "", kv[0][2] or "")):
        label = ":".join(x for x in (org, item) if x) or scope
        eid = f"{scope}|{org or ''}|{item or ''}"
        years_out = {}
        for fy in sorted(years):
            stages_out = {}
            for stage in sorted(years[fy], key=lambda s: STAGE_ORDER[s]):
                cands = years[fy][stage]
                ranked = sorted(cands.items(),
                                  key=lambda kv: (kv[1]["prio"], -len(kv[1]["src"]), kv[0]))
                v0, slot0 = ranked[0]
                obs = {"v": v0, "src": sorted(slot0["src"])}
                if slot0["notes"]:
                    obs["note"] = " ".join(sorted(slot0["notes"]))
                if len(ranked) > 1:
                    obs["conflict"] = True
                    obs["alt"] = [
                        {"v": v, "src": sorted(s["src"]),
                         **({"note": " ".join(sorted(s["notes"]))} if s["notes"] else {})}
                        for v, s in ranked[1:]]
                    conflicts.append({"entity": eid, "fy": fy, "stage": stage,
                                      "values": [v for v, _ in ranked]})
                stages_out[stage] = obs
                coverage[stage][fy] += 1
                coverage_scope[scope][stage] += 1
            years_out[fy] = stages_out
        out_entities.append({
            "id": eid, "scope": scope, "org": org, "item": item,
            "label": label, "years": years_out,
        })

    # 同一年度に何段階揃うか (トレースとしての接続度)
    stage_span = Counter()
    for e in out_entities:
        for fy, stages in e["years"].items():
            core = [s for s in stages if s in
                    ("request", "gov_draft", "initial", "supplementary",
                     "execution", "settlement")]
            stage_span[len(core)] += 1

    meta = {
        "title": "予算編成過程トレース (概算要求→政府案→当初→補正後→決算)",
        "generated_from": "extract_merged.tsv",
        "input_rows": input_rows,
        "used_rows": stats["used_rows"],
        "skipped": {k: v for k, v in sorted(stats.items()) if k != "used_rows"},
        "unit": "yen (value_yen)。概算要求・政府案は億円単位に丸めた公表値",
        "stages": [{"id": s, "label": l, "definition": d} for s, l, d in STAGES],
        "scopes": [{"id": k, "label": v} for k, v in SCOPES.items()],
        "entity_count": len(out_entities),
        "source_count": len(sources),
        "coverage_stage_year": {s: dict(sorted(coverage[s].items()))
                                for s, _, _ in STAGES if coverage[s]},
        "coverage_scope_stage_entity_years": {
            k: dict(sorted(v.items(), key=lambda kv: STAGE_ORDER[kv[0]]))
            for k, v in sorted(coverage_scope.items())},
        "core_stage_span_entity_years": dict(sorted(stage_span.items())),
        "conflict_count": len(conflicts),
        "conflicts_sample": conflicts[:50],
        "excluded_series": [{"series": s, "reason": r} for s, r in EXCLUDED],
        "notes": [
            "政府案(閣議決定概算)は6項目・FY2023-2027のみ。省庁別・科目別の政府案は extract_merged.tsv に無い。",
            "省庁別「補正後」は月報864号累年表のFY2020-2024のみ。それ以外は予算現額(現計)で代替せず別段階として保持。",
            "特別会計項別・政府関係機関項別は当初=FY2026/補正後=FY2025/決算=FY2024以前と年度がずれ、同一年度トレースにならない。",
            "月報864号累年表のFY2020「当初」は補正後水準の値 (総額173.9兆円) で当初予算ではないため除外した。",
            "FY2026主要経費別は当初と補正後が同値の科目が多い (補正で変わらなかった科目と抽出側の写しを区別できない)。値は原資料どおり保持。",
            "一般会計歳入歳出総額 FY2026「当初」は補正後総額と同値で、当初総額(政府案/主要経費別合計)とは異なる。競合として alt ではなく別scope/別段階にそのまま保持し、ここに明記する。",
            "執行(支出済歳出額)は目的別のみで決算額と同値。事業単位の執行・支出先は rs_links.json 参照。",
        ],
    }
    return {"meta": meta, "sources": sources, "entities": out_entities}


# ---------------------------------------------------------------- RS links
# 2027-01-01 に確認した事実のみを記録する。事業・支出先データ自体は取り込まない。
RS_VERIFIED = {
    "checked_at": "2027-01-01",
    "official_rs": {
        "site": "行政事業レビュー見える化サイト (RSシステム)",
        "top": "https://rssystem.go.jp/top",
        "csv_download_index": "https://rssystem.go.jp/download-csv",
        "csv_download_years_verified": [2024, 2025, 2026],
        "csv_download_2024": "https://rssystem.go.jp/download-csv/2024",
        "csv_files_2024": [
            "1-1_基本情報_組織情報", "1-2_基本情報_事業概要等",
            "1-3_基本情報_政策・施策、法令等", "1-4_基本情報_補助率等",
            "1-5_基本情報_関連事業", "2-1_予算・執行_サマリ",
            "2-2_予算・執行_予算種別・歳出予算項目",
            "3-1_効果発現経路_目標・実績", "3-2_効果発現経路_目標のつながり",
            "4-1_点検・評価", "5-1_支出先_支出情報",
            "5-2_支出先_支出ブロックのつながり", "5-3_支出先_費目・使途",
            "5-4_支出先_国庫債務負担行為等による契約", "6-1_その他備考",
        ],
        "csv_note": "ZIP形式。2024年度分は2025-02-14時点。予算・執行の過去データは2021年度以降。"
                    "2-2に会計/所管/項/目等の歳出予算項目、5-1に支出先が入るため、"
                    "科目→事業→支出先の実データ接続はこのCSV取込で可能 (本laneでは未取込)。",
        "api_projects": "https://rssystem.go.jp/api/projects/",
        "api_sample": {
            "count": 36563,
            "fields_seen": ["fiscal_year", "project_number", "name", "ministry_name",
                            "organization", "budget_data", "requested_amount",
                            "finalized_amount_for_initial_budget",
                            "finalized_amount_for_supplementary_budget",
                            "previous_year_execution_amount", "payment_data"],
            "example": {"ministry_name": "外務省", "project_number": "001186",
                        "name": "国際原子力機関（ＩＡＥＡ）分担金",
                        "fiscal_year": 2024},
            "note": "公開APIのサンプル1ページを取得し構造を確認したのみ。全件取込・科目への突合はしていない。",
        },
        "project_url_pattern": "https://rssystem.go.jp/project/<uuid>",
        "search_url": None,
        "search_url_note": "見える化サイトの検索条件をURLクエリで再現できるかは未確認のため、"
                           "RS側はトップ/CSV/APIへのリンクのみとし、検索リンクはJUDGIT!側で生成する。",
    },
    "judgit": {
        "site": "JUDGIT! (構想日本)",
        "about": "https://judgit.net/about",
        "coverage_note": "2014-2026年度の行政事業レビューシート69,895件・支出先115万件超を収録と公表 (2027-01-01確認)。",
        "keyword_url_pattern": "https://judgit.net/projects?keyword=<keyword>&reportYear=<sheet_year>",
        "ministry_url_pattern": "https://judgit.net/projects?ministry=<ministry>&reportYear=<sheet_year>",
        "sheet_year_note": "公開年度はレビューシート公表年で、予算・執行は主に前年度 (公開年度-1) が対象。",
    },
    "connected_vs_link_only": {
        "connected": "RS公式CSVの存在・ファイル構成 (2-2歳出予算項目/5-1支出先) と公開APIの"
                     "サンプル取得・フィールド確認まで。",
        "link_only": "科目→事業→支出先の実データは未取込・未突合。rs_links.json は省庁/科目キーワードから"
                     "JUDGIT!検索へのリンク生成のみで、事業ID・支出先・執行額は含まない。",
        "next_step": "RS CSV (2-2 + 5-1 + 1-1/1-2) を年度ごとに取り込み、歳出予算項目 (会計/所管/項/目) で"
                     "trace の ministry_moku / special_ko と突合すれば事業・支出先まで接続できる。",
    },
}

# 現在の府省庁として RS/JUDGIT 検索に使える org (歴史的所管は除く)
CURRENT_ORGS = {
    "内閣", "内閣府", "内閣本府等", "デジタル庁", "こども家庭庁", "防災庁",
    "総務省", "法務省", "外務省", "財務省", "文部科学省", "厚生労働省",
    "農林水産省", "経済産業省", "国土交通省", "環境省", "防衛省",
    "警察庁", "国会", "裁判所", "会計検査院", "皇室費", "復興庁",
}
GENERIC_MOKU = {"合計", "目計", "職員基本給", "職員諸手当", "超過勤務手当",
                "諸手当", "雑給与", "旅費", "庁費", "交際費", "報償費"}


def rs_keyword(entity):
    item = entity["item"]
    if not item:
        return None, None
    # 目番号プレフィックス (02職員基本給 / 16補助金 等) を除く
    kw = re.sub(r"^\d{2}(～\d{2})?", "", item.split(":")[-1])
    kw = kw.strip()
    if kw in AGGREGATES or kw in ("目計",) or not kw or "小計" in kw \
            or kw.startswith("(") or re.fullmatch(r"[⑴⑵⑶⑷⑸⑹⑺⑻⑼]", kw):
        return None, None
    strength = "generic" if kw in GENERIC_MOKU else "specific"
    return kw, strength


def build_rs_links(trace, sheet_year=2026):
    links = []
    ministries = sorted({e["org"] for e in trace["entities"]
                         if e["scope"] == "general_ministry" and e["org"] in CURRENT_ORGS})
    for e in trace["entities"]:
        if e["scope"] not in ("ministry_moku", "ministry_use",
                              "general_major", "general_purpose"):
            continue
        if e["org"] and e["org"] not in CURRENT_ORGS:
            continue
        kw, strength = rs_keyword(e)
        if not kw:
            continue
        entry = {
            "entity_id": e["id"], "scope": e["scope"],
            "ministry": e["org"], "item": e["item"], "keyword": kw,
            "keyword_strength": strength,
            "judgit_keyword_url":
                f"https://judgit.net/projects?keyword={quote(kw)}&reportYear={sheet_year}",
            "match_type": "keyword_search_only_not_project_join",
        }
        if e["org"]:
            entry["judgit_ministry_url"] = (
                f"https://judgit.net/projects?ministry={quote(e['org'])}"
                f"&reportYear={sheet_year}")
        links.append(entry)
    return {
        "meta": {
            "title": "科目→事業→支出先 (行政事業レビュー) リンク",
            "sheet_year": sheet_year,
            "link_count": len(links),
            "verified_access": RS_VERIFIED,
        },
        "ministries": [{
            "ministry": m,
            "judgit_url": f"https://judgit.net/projects?ministry={quote(m)}&reportYear={sheet_year}",
            "rs_csv_download": RS_VERIFIED["official_rs"]["csv_download_index"],
            "rs_api_projects": RS_VERIFIED["official_rs"]["api_projects"],
        } for m in ministries],
        "links": links,
    }


def coverage_md(trace, rs):
    m = trace["meta"]
    lines = ["# 予算編成過程トレース カバレッジ", "",
             f"- 入力行 {m['input_rows']:,} / 使用行 {m['used_rows']:,} / "
             f"エンティティ {m['entity_count']:,} / 出典 {m['source_count']:,} / "
             f"値競合 {m['conflict_count']:,} 件", "",
             "## 段階×年度 (エンティティ数)", "",
             "| 段階 | 合計(entity-year) | 年度範囲 | 年度別 |",
             "|---|---:|---|---|"]
    for s in m["stages"]:
        cov = m["coverage_stage_year"].get(s["id"], {})
        if not cov:
            continue
        per = " ".join(f"{y}:{n}" for y, n in cov.items())
        lines.append(f"| {s['label']} ({s['id']}) | {sum(cov.values()):,} | "
                     f"{min(cov)}-{max(cov)} | {per} |")
    lines += ["", "## scope×段階 (entity-year)", "",
              "| scope | " + " | ".join(s["id"] for s in m["stages"]) + " |",
              "|---|" + "---:|" * len(m["stages"])]
    for scope, cov in m["coverage_scope_stage_entity_years"].items():
        lines.append(f"| {scope} | " + " | ".join(
            str(cov.get(s["id"], "")) for s in m["stages"]) + " |")
    lines += ["", f"同一年度に揃う中核段階数 (要求/政府案/当初/補正後/執行/決算) の分布: "
              f"{m['core_stage_span_entity_years']}", "",
              "## 注意", ""] + [f"- {n}" for n in m["notes"]] + [
              "", "## 除外した系列", ""] + [
              f"- {e['series']}: {e['reason']}" for e in m["excluded_series"]] + [
              "", "## RS/JUDGIT 接続状況", "",
              f"- リンク {rs['meta']['link_count']:,} 件 / 省庁 {len(rs['ministries'])} 件 "
              f"(sheet_year={rs['meta']['sheet_year']})",
              f"- 接続済み: {RS_VERIFIED['connected_vs_link_only']['connected']}",
              f"- リンクのみ: {RS_VERIFIED['connected_vs_link_only']['link_only']}",
              f"- 次手: {RS_VERIFIED['connected_vs_link_only']['next_step']}", ""]
    return "\n".join(lines)


def main():
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default=None)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--report", default=None)
    ap.add_argument("--sheet-year", type=int, default=2026)
    args = ap.parse_args()

    input_path = Path(args.input) if args.input else here / "extract_merged.tsv"
    if args.out_dir:
        out_dir = Path(args.out_dir)
    elif (here / "repo" / "docs").is_dir():
        out_dir = here / "repo" / "docs"
    else:
        out_dir = here / "docs"
    out_dir.mkdir(parents=True, exist_ok=True)

    trace = build(input_path)
    payload = json.dumps(trace, ensure_ascii=False, separators=(",", ":")).encode()
    sha = hashlib.sha256(payload).hexdigest()
    if len(payload) < 3_000_000:
        (out_dir / "trace.json").write_bytes(payload)
        stale = out_dir / "trace.json.gz.b64"
        if stale.exists():
            stale.unlink()
        trace_file, trace_size = "trace.json", len(payload)
    else:
        b64 = base64.encodebytes(gzip.compress(payload, compresslevel=9, mtime=0))
        (out_dir / "trace.json.gz.b64").write_bytes(b64)
        stale = out_dir / "trace.json"
        if stale.exists():
            stale.unlink()
        trace_file, trace_size = "trace.json.gz.b64", len(b64)

    rs = build_rs_links(trace, sheet_year=args.sheet_year)
    rs_payload = json.dumps(rs, ensure_ascii=False, indent=1).encode()
    (out_dir / "rs_links.json").write_bytes(rs_payload)

    if args.report:
        Path(args.report).write_text(coverage_md(trace, rs), encoding="utf-8")

    m = trace["meta"]
    print(f"input={input_path} rows={m['input_rows']} used={m['used_rows']} "
          f"entities={m['entity_count']} sources={m['source_count']} "
          f"conflicts={m['conflict_count']}")
    print(f"trace: {out_dir / trace_file} ({trace_size:,} bytes, "
          f"json {len(payload):,} bytes, sha256 {sha})")
    print(f"rs_links: {out_dir / 'rs_links.json'} ({len(rs_payload):,} bytes, "
          f"links={rs['meta']['link_count']}, ministries={len(rs['ministries'])})")
    for s in m["stages"]:
        cov = m["coverage_stage_year"].get(s["id"], {})
        if cov:
            print(f"  {s['id']}: entity-years={sum(cov.values())} "
                  f"FY{min(cov)}-{max(cov)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
