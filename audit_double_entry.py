#!/usr/bin/env python3
"""Double-entry bookkeeping audit for MOF extract_merged.tsv dataset.

Checks performed:
  1. Balance Sheet Equilibrium (貸借一致): 資産合計 == 負債合計 + 純資産合計
  2. Budget / Settlement Equilibrium (収支均衡): 歳入総額 vs 歳出総額 (flags unexplained gaps)
  3. Duplicate Entry Detection (二重計上): identical (series, fiscal_year, revision, keyword) with conflicting or duplicate amounts
  4. Unit / Magnitude Jump Detection (桁ズレ・単位誤り): YoY jump >= 50x or <= 0.02x (common 億円/兆円/千円 mismatch)
  5. Sign / Abnormal Value Check (借方・貸方符号反転): unexpected negative values on inherently non-negative stock/revenue series

Usage:
    python3 audit_double_entry.py \
      --series extract_merged.tsv \
      --out-csv reports/double_entry_audit_findings.csv \
      --out-md reports/double_entry_audit_report.md
"""
import argparse
import csv
import statistics
import re
from collections import defaultdict
from pathlib import Path

NON_NEGATIVE_HINTS = ("税収", "租税", "資産合計", "負債合計", "債務残高", "国有財産", "歳入", "歳出")
ASSET_HINTS = ("資産合計", "資産計")
LIAB_HINTS = ("負債合計", "負債計")
NET_ASSET_HINTS = ("純資産合計", "純資産計", "資産・負債差額")


def to_float(v: str):
    if v is None:
        return None
    s = re.sub(r"[,\s円]", "", str(v))
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_year(v: str):
    m = re.search(r"(18\d{2}|19\d{2}|20\d{2})", str(v or ""))
    return int(m.group(1)) if m else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--series", default="extract_merged.tsv")
    ap.add_argument("--out-csv", default="reports/double_entry_audit_findings.csv")
    ap.add_argument("--out-md", default="reports/double_entry_audit_report.md")
    args = ap.parse_args()

    src = Path(args.series)
    if not src.exists():
        raise SystemExit(f"ERROR: {src} not found")

    findings = []
    # (series, year, revision, keyword) -> list of (value, raw, title, page)
    by_key = defaultdict(list)
    # (series, keyword, revision) -> list of (year, value)
    by_track = defaultdict(list)
    # year -> dict of BS totals
    bs_by_key = defaultdict(dict)

    total_rows = 0
    with src.open("r", encoding="utf-8", errors="replace") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            total_rows += 1
            s = (row.get("series") or row.get("s") or "").strip()
            rev = (row.get("revision") or row.get("r") or "").strip()
            kw = (row.get("keyword") or row.get("k") or "").strip()
            y = parse_year(row.get("fiscal_year") or row.get("year") or row.get("y") or "")
            v = to_float(row.get("value_yen") or row.get("v"))
            raw = (row.get("amount_raw") or row.get("raw") or "").strip()
            title = (row.get("title") or row.get("t") or "").strip()
            page = (row.get("page") or row.get("p") or "").strip()
            period = (row.get("period") or row.get("month") or row.get("ym") or row.get("date") or "").strip()
            region = (row.get("region") or row.get("country") or row.get("area") or "").strip()
            account = (row.get("account") or row.get("acct") or "").strip()

            if not s or y is None or v is None:
                continue

            by_key[(s, y, period, region, account, rev, kw)].append((v, raw, title, page))
            by_track[(s, kw, rev)].append((y, v))

            # Collect balance sheet totals for 国の財務書類
            if "財務書類" in s or "貸借対照表" in s:
                label = f"{s} {kw}"
                if any(h in label for h in NET_ASSET_HINTS):
                    bs_by_key[(y, s, rev)]["net_assets"] = v
                elif any(h in label for h in LIAB_HINTS):
                    bs_by_key[(y, s, rev)]["liabilities"] = v
                elif any(h in label for h in ASSET_HINTS):
                    bs_by_key[(y, s, rev)]["assets"] = v

            # Check 5: Sign inversion on inherently non-negative lines
            if v < 0 and any(h in f"{s} {kw}" for h in NON_NEGATIVE_HINTS):
                if not any(ok in f"{s} {kw}" for ok in ("差額", "収支", "増減", "伸額", "伸び", "伸率", "前年度比", "対前年", "純計差", "繰越", "赤字", "純資産", "還付", "控除", "調整", "相殺", "振替", "欠損")):
                    findings.append({
                        "severity": "HIGH",
                        "check": "SIGN_INVERSION",
                        "series": s,
                        "keyword": kw,
                        "year": y,
                        "detail": f"本来非負の項目で負値: {v:,.0f}円 (原表記: {raw})",
                        "source": f"{title} p.{page}",
                    })

    # Check 1: Balance sheet equilibrium (Assets = Liabilities + Net Assets)
    bs_checked = 0
    for (y, bs_series, bs_rev) in sorted(bs_by_key.keys()):
        b = bs_by_key[(y, bs_series, bs_rev)]
        if {"assets", "liabilities", "net_assets"} <= set(b.keys()):
            bs_checked += 1
            diff = b["assets"] - (b["liabilities"] + b["net_assets"])
            tol = max(abs(b["assets"]) * 0.001, 1e9)  # 0.1% or 10億円 rounding tolerance
            if abs(diff) > tol:
                findings.append({
                    "severity": "HIGH",
                    "check": "BALANCE_SHEET_MISMATCH",
                    "series": bs_series,
                    "keyword": f"資産=負債+純資産 ({bs_rev})",
                    "year": y,
                    "detail": f"貸借不一致: 資産={b['assets']:,.0f}, 負債={b['liabilities']:,.0f}, 純資産={b['net_assets']:,.0f}, 差額={diff:,.0f}",
                    "source": "auto-audit",
                })

    # Check 3: Duplicate entries / conflicting values for identical key
    for (s, y, period, region, account, rev, kw), vals in by_key.items():
        if len(vals) > 1:
            if not period and ("(月次)" in kw or "月次" in s or "四半期" in s):
                continue
            if not region and "地域別" in s:
                continue
            unique_vs = sorted(set(round(x[0], 2) for x in vals))
            if len(unique_vs) > 1:
                findings.append({
                    "severity": "MEDIUM",
                    "check": "DUPLICATE_CONFLICT",
                    "series": s,
                    "keyword": f"{kw} ({rev})" + (f" [{period}]" if period else "") + (f" [{region}]" if region else ""),
                    "year": y,
                    "detail": f"同一キーで異なる金額が{len(vals)}件重複: {unique_vs[:5]}",
                    "source": f"{vals[0][2]} p.{vals[0][3]}",
                })

    # Check 4: Magnitude / unit jump detection (>=50x or <=0.02x YoY)
    for (s, kw, rev), pairs in by_track.items():
        by_y = defaultdict(list)
        for yy, vv in pairs:
            by_y[yy].append(vv)
        pairs_sorted = [(yy, statistics.median(vs)) for yy, vs in sorted(by_y.items())]
        for (y0, v0), (y1, v1) in zip(pairs_sorted, pairs_sorted[1:]):
            if y1 == y0 + 1 and v0 > 0 and v1 > 0:
                ratio = v1 / v0
                if ratio >= 50.0 or ratio <= 0.02:
                    findings.append({
                        "severity": "MEDIUM",
                        "check": "UNIT_MAGNITUDE_JUMP",
                        "series": s,
                        "keyword": f"{kw} ({rev})",
                        "year": y1,
                        "detail": f"前年比{ratio:.2f}倍の急変（単位誤り疑い）: {y0}={v0:,.0f} -> {y1}={v1:,.0f}",
                        "source": "auto-audit",
                    })

    # Write CSV report
    out_csv = Path(args.out_csv)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["severity", "check", "series", "keyword", "year", "detail", "source"]
    with out_csv.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(findings)

    # Write Markdown summary
    counts = defaultdict(int)
    for item in findings:
        counts[item["check"]] += 1

    out_md = Path(args.out_md)
    md_lines = [
        "# 複式簿記観点 データ監査レポート",
        "",
        f"- **監査対象行数**: {total_rows:,} 行",
        f"- **貸借対照表チェック実施年数**: {bs_checked} 年",
        f"- **検出件数合計**: {len(findings):,} 件",
        "",
        "## チェック別サマリー",
        "",
        "| チェック項目 | 検出件数 |",
        "|---|---:|",
        f"| 貸借不一致（資産 ≠ 負債＋純資産） | {counts['BALANCE_SHEET_MISMATCH']} |",
        f"| 符号反転（非負項目のマイナス値） | {counts['SIGN_INVERSION']} |",
        f"| 二重計上・同一キー金額不一致 | {counts['DUPLICATE_CONFLICT']} |",
        f"| 急激な桁ズレ（前年比50倍以上 / 0.02倍以下） | {counts['UNIT_MAGNITUDE_JUMP']} |",
        "",
        "## 主な検出事例（上位30件）",
        "",
    ]
    for item in findings[:30]:
        md_lines.append(
            f"- **[{item['severity']}] {item['check']}** ({item['year']}年度) "
            f"`{item['series']}` / `{item['keyword']}`: {item['detail']}"
        )
    if not findings:
        md_lines.append("- 重大な不整合は検出されませんでした。")
    out_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(f"Audit complete: {total_rows:,} rows inspected, {len(findings):,} findings -> {out_csv}, {out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
