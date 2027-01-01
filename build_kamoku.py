#!/usr/bin/env python3
"""Build multi-year kamoku_breakdown.json from bb budget-book CSV zips.

Source: https://www.bb.mof.go.jp/server/{YYYY}/csv/DL{YYYY}11001.zip
(CSV exists FY2011-FY2026; FY1969-FY2010 checked 404, PDF only.
Each zip: a.csv=歳入（予算額）, b.csv=歳出（要求額）, both 千円 with
前年度予算額 column, so FY2010 value comes from FY2011 prev column.)
Output years FY2010-FY2026, one item per （所管/主管，組織，項，目） key
with amounts array aligned to years (null = not present that year).
"""
import csv, io, json, sys, urllib.request, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "kamoku_raw"
YEARS = list(range(2010, 2027))  # FY2010 from FY2011 prev column


def fetch(y):
    p = RAW / f"DL{y}11001.zip"
    if not p.exists():
        RAW.mkdir(exist_ok=True)
        url = f"https://www.bb.mof.go.jp/server/{y}/csv/DL{y}11001.zip"
        p.write_bytes(urllib.request.urlopen(url, timeout=60).read())
    return zipfile.ZipFile(p)


def num(s):
    try:
        return int(str(s).replace(",", "").strip())
    except Exception:
        return None


def main(out):
    # org_type from previous single-year file if available
    org_type = {}
    ot_file = HERE / "kamoku_org_type.json"
    if ot_file.exists():
        org_type = json.loads(ot_file.read_text(encoding="utf-8"))
    items = {}
    for y in range(2011, 2027):
        z = fetch(y)
        for suffix in ("a", "b"):
            name = f"DL{y}11001{suffix}.csv"
            rows = list(csv.DictReader(io.TextIOWrapper(
                z.open(name), encoding="utf-8-sig")))
            amt_col = [c for c in rows[0] if "年度" in c and "前年度" not in c][0]
            prev_col = [c for c in rows[0] if c.startswith("前年度")][0]
            for r in rows:
                if suffix == "a":
                    key = ("a", r["主管"], r["部コード"], r["款コード"],
                           r["項コード"], r["目コード"])
                    agency, org = r["主管"], ""
                    kou = f"{r['項コード']} {r['項名']}"
                    moku = f"{r['目コード']} {r['目名']}"
                    level, summary = "revenue", True
                else:
                    key = ("b", r["所管"], r["組織"], r["項コード"], r["目名"])
                    agency, org = r["所管"], r["組織"]
                    kou = f"{r['項コード']} {r['項名']}"
                    moku = r["目名"]
                    level, summary = "expenditure", False
                it = items.get(key)
                if it is None:
                    it = items[key] = {
                        "agency": agency, "org": org,
                        "org_type": org_type.get(org, "その他"),
                        "kou": kou, "moku": moku, "detail": "",
                        "table_level": level, "is_summary": summary,
                        "amounts": [None] * len(YEARS),
                        "source": f"https://www.bb.mof.go.jp/server/{y}/csv/DL{y}11001.zip",
                    }
                # latest labels win
                it.update(agency=agency, org=org, kou=kou, moku=moku)
                for yr, col in ((y, amt_col), (y - 1, prev_col)):
                    v = num(r[col])
                    if v is None:
                        continue
                    i = YEARS.index(yr)
                    if yr == y:  # current-year column authoritative; sum dups
                        it["amounts"][i] = (it["amounts"][i] or 0) + v \
                            if it.get("_dup_year") == y else v
                        it["_dup_year"] = y
                    elif it["amounts"][i] is None:
                        it["amounts"][i] = v
    out_items = []
    for it in items.values():
        it.pop("_dup_year", None)
        out_items.append(it)
    out_items.sort(key=lambda r: (r["table_level"], r["agency"], r["org"],
                                  r["kou"], r["moku"]))
    data = {"years": YEARS, "unit": "千円",
            "note": "歳入=予算額、歳出=要求額（bb予算書CSV DL{年度}11001）",
            "items": out_items}
    Path(out).write_text(json.dumps(data, ensure_ascii=False,
                                     separators=(",", ":")), encoding="utf-8")
    n_pts = sum(v is not None for it in out_items for v in it["amounts"])
    print(f"items={len(out_items)} points={n_pts} years={YEARS[0]}-{YEARS[-1]} "
          f"bytes={Path(out).stat().st_size}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1
         else HERE / "repo/docs/kamoku_breakdown.json")
