#!/usr/bin/env python3
"""Audit missing fiscal years (gaps) across every series in extract_merged.tsv.

Usage:
    python3 audit_missing_years.py --series extract_merged.tsv --out reports/missing_years_report.csv
"""
import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path


def parse_year(val: str):
    if not val:
        return None
    m = re.search(r"(18\d{2}|19\d{2}|20\d{2})", str(val))
    return int(m.group(1)) if m else None


def compress_ranges(years: list[int]) -> str:
    if not years:
        return ""
    years = sorted(set(years))
    ranges = []
    start = prev = years[0]
    for y in years[1:]:
        if y == prev + 1:
            prev = y
        else:
            ranges.append(f"{start}" if start == prev else f"{start}-{prev}")
            start = prev = y
    ranges.append(f"{start}" if start == prev else f"{start}-{prev}")
    return ", ".join(ranges)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--series", default="extract_merged.tsv")
    ap.add_argument("--out", default="reports/missing_years_report.csv")
    args = ap.parse_args()

    src = Path(args.series)
    if not src.exists():
        raise SystemExit(f"ERROR: {src} not found")

    years_by_series: dict[str, set[int]] = defaultdict(set)
    rows_by_series: dict[str, int] = defaultdict(int)

    with src.open("r", encoding="utf-8", errors="replace") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            s = (row.get("series") or row.get("s") or "").strip()
            y_raw = row.get("fiscal_year") or row.get("year") or row.get("y") or ""
            y = parse_year(y_raw)
            if not s:
                continue
            rows_by_series[s] += 1
            if y is not None:
                years_by_series[s].add(y)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    summary_rows = []
    total_missing = 0
    for s in sorted(years_by_series.keys()):
        ys = sorted(years_by_series[s])
        if not ys:
            continue
        y_min, y_max = ys[0], ys[-1]
        full_set = set(range(y_min, y_max + 1))
        missing = sorted(full_set - set(ys))
        total_missing += len(missing)
        summary_rows.append({
            "series": s,
            "start_year": y_min,
            "end_year": y_max,
            "span_years": y_max - y_min + 1,
            "observed_years": len(ys),
            "missing_count": len(missing),
            "coverage_pct": round(len(ys) / (y_max - y_min + 1) * 100, 1),
            "missing_ranges": compress_ranges(missing),
            "total_rows": rows_by_series[s],
        })

    summary_rows.sort(key=lambda r: (-r["missing_count"], r["series"]))

    fieldnames = [
        "series", "start_year", "end_year", "span_years",
        "observed_years", "missing_count", "coverage_pct",
        "missing_ranges", "total_rows",
    ]
    with out_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(summary_rows)

    print(f"Audited {len(summary_rows)} series -> {out_path}")
    print(f"Series with gaps: {sum(1 for r in summary_rows if r['missing_count'] > 0)} (total missing year-slots: {total_missing})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())