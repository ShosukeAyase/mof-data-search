#!/usr/bin/env python3
"""Build kamoku_breakdown FY1971-FY2026: PDF FY1971-2010 + CSV FY2011-2026."""
import csv, io, json, re, sys, zipfile, gzip, base64
from pathlib import Path
from extract_kamoku_pdf import parse

HERE = Path(__file__).resolve().parent
YEARS = list(range(1971, 2027))
CLEAN = [(re.compile(r"^目(平成|昭和)\d+年度"), ""),
         (re.compile(r"目(平成|昭和)\d+年度$"), ""),
         (re.compile(r"^費合計"), "")]


def clean(n):
    n = (n or "").strip()
    for rx, rep in CLEAN:
        n = rx.sub(rep, n)
    return n


def main():
    org_type = {}
    ot = HERE / "kamoku_org_type.json"
    if ot.exists():
        org_type = json.loads(ot.read_text(encoding="utf-8"))
    items = {}

    def put(key, year, amount, **meta):
        if amount is None:
            return
        it = items.get(key)
        if it is None:
            it = items[key] = {**meta, "amounts": [None] * len(YEARS)}
        else:
            it.update({k: v for k, v in meta.items()
                       if k not in ("source",) and v})
        i = YEARS.index(year)
        it["amounts"][i] = (it["amounts"][i] or 0) + amount \
            if it.get("_y") == year else amount
        it["_y"] = year

    validation = []
    for y in range(1971, 2011):
        r = parse(str(HERE / f"kamoku_pdf/DL{y}11001.pdf"), y)
        src = f"https://www.bb.mof.go.jp/server/{y}/dlpdf/DL{y}11001.pdf"
        rev_sum = 0
        for x in r["rev"]:
            if x["code"].endswith("-00") or x["amount"] is None:
                continue
            rev_sum += x["amount"]
            c = x["code"]
            kou_nm = clean(r["kou_names"].get(c[:4], ""))
            put(("a", x["agency"], c[0], c[1], c[2:4], c[5:7]), y,
                x["amount"], agency=x["agency"], org="",
                org_type="その他",
                kou=f"{c[2:4]} {kou_nm}", moku=f"{c[5:7]} {clean(x['name'])}",
                detail="", table_level="revenue", is_summary=True,
                source=src)
        exp_sum = 0
        for k in r["exp"]:
            moku = [m for m in k["moku"] if m["amount"] is not None]
            if not moku and k["amount"] is not None:
                moku = [{"name": f"({clean(k['name'])})",
                         "amount": k["amount"]}]
            for m in moku:
                exp_sum += m["amount"]
                put(("b", k["shokan"], k["org"] or "", k["code"],
                     clean(m["name"])), y, m["amount"],
                    agency=k["shokan"], org=k["org"] or "",
                    org_type=org_type.get(k["org"] or "", "その他"),
                    kou=f"{k['code']} {clean(k['name'])}",
                    moku=clean(m["name"]), detail="",
                    table_level="expenditure", is_summary=False,
                    source=src)
        validation.append((y, rev_sum, exp_sum))
        print(y, "rev", rev_sum, "exp", exp_sum, flush=True)

    for y in range(2011, 2027):
        z = zipfile.ZipFile(HERE / f"kamoku_raw/DL{y}11001.zip")
        src = f"https://www.bb.mof.go.jp/server/{y}/csv/DL{y}11001.zip"
        for suffix in ("a", "b"):
            rows = list(csv.DictReader(io.TextIOWrapper(
                z.open(f"DL{y}11001{suffix}.csv"), encoding="utf-8-sig")))
            amt_col = [c for c in rows[0]
                       if "年度" in c and "前年度" not in c][0]
            for row in rows:
                v = int(row[amt_col].replace(",", ""))
                if suffix == "a":
                    put(("a", row["主管"], row["部コード"], row["款コード"],
                         row["項コード"], row["目コード"]), y, v,
                        agency=row["主管"], org="", org_type="その他",
                        kou=f"{row['項コード']} {row['項名']}",
                        moku=f"{row['目コード']} {row['目名']}",
                        detail="", table_level="revenue",
                        is_summary=True, source=src)
                else:
                    put(("b", row["所管"], row["組織"], row["項コード"],
                         row["目名"]), y, v,
                        agency=row["所管"], org=row["組織"],
                        org_type=org_type.get(row["組織"], "その他"),
                        kou=f"{row['項コード']} {row['項名']}",
                        moku=row["目名"], detail="",
                        table_level="expenditure", is_summary=False,
                        source=src)

    out_items = []
    for it in items.values():
        it.pop("_y", None)
        out_items.append(it)
    out_items.sort(key=lambda r: (r["table_level"], r["agency"], r["org"],
                                  r["kou"], r["moku"]))
    data = {"years": YEARS, "unit": "千円",
            "note": "歳入=予算額、歳出=要求額。FY1971-2010はbb予算書PDF"
                    "（DL{年度}11001.pdf）抽出、FY2011-2026はCSV",
            "items": out_items}
    raw = json.dumps(data, ensure_ascii=False,
                     separators=(",", ":")).encode()
    out = HERE / "repo/docs/kamoku_breakdown.json.gz.b64"
    out.write_bytes(base64.b64encode(gzip.compress(raw, 9)))
    n_pts = sum(v is not None for it in out_items for v in it["amounts"])
    print(f"items={len(out_items)} points={n_pts} "
          f"years={YEARS[0]}-{YEARS[-1]} json={len(raw)} b64={out.stat().st_size}")
    (HERE / "kamoku_validation.json").write_text(
        json.dumps(validation), encoding="utf-8")


if __name__ == "__main__":
    main()
