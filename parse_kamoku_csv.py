#!/usr/bin/env python3
"""Parse MOF bb.mof.go.jp '歳出予定経費要求書（科目別内訳）CSV版' into structured hierarchy.

Extracts:
  所管 (agency) -> 組織 (org: 内部部局 / 外局 such as 内閣官房, 金融庁, 国税庁) -> 項 (kou) -> 目 (moku)

Usage:
    python3 parse_kamoku_csv.py --input path/to/kamoku.csv --out-dir kamoku_out
    python3 parse_kamoku_csv.py --from-html sync_state/bb_reiwa8.raw --out-dir kamoku_out
"""
import argparse
import csv
import io
import json
import re
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ORG_HINTS = {
    "内閣官房": "内部部局・官房",
    "金融庁": "外局",
    "国税庁": "外局",
    "消費者庁": "外局",
    "消防庁": "外局",
    "公安調査庁": "外局",
    "出入国在留管理庁": "外局",
    "文化庁": "外局",
    "スポーツ庁": "外局",
    "林野庁": "外局",
    "水産庁": "外局",
    "資源エネルギー庁": "外局",
    "特許庁": "外局",
    "中小企業庁": "外局",
    "観光庁": "外局",
    "気象庁": "外局",
    "海上保安庁": "外局",
    "原子力規制委員会": "外局",
    "防衛装備庁": "外局",
    "こども家庭庁": "外局",
    "警察庁": "特別の機関",
}


def decode_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp932", "shift_jis", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_number(s: str):
    if s is None:
        return None
    cleaned = re.sub(r"[,\s円千円百万円兆円]", "", str(s))
    if cleaned in ("", "-", "－", "―", "…"):
        return None
    cleaned = cleaned.replace("△", "-").replace("▲", "-")
    try:
        return float(cleaned)
    except ValueError:
        return None


def classify_org_type(org_name: str) -> str:
    for k, v in ORG_HINTS.items():
        if k in org_name:
            return v
    if any(t in org_name for t in ("本省", "本府", "大臣官房", "局")):
        return "内部部局"
    if org_name.endswith("庁"):
        return "外局"
    return "その他"


def parse_csv_bytes(raw: bytes, source_label: str) -> list[dict]:
    text = decode_bytes(raw)
    lines = text.splitlines()
    if not lines:
        return []
    header_idx = 0
    for i, ln in enumerate(lines[:15]):
        if any(k in ln for k in ("所管", "主管")) and any(k in ln for k in ("組織", "部局", "項", "目")):
            header_idx = i
            break
    reader = csv.DictReader(io.StringIO("\n".join(lines[header_idx:])))
    records = []
    if not reader.fieldnames:
        return records

    def pick(row, *candidates, exclude=()):
        for c in candidates:
            for k in row.keys():
                if k and c in k and not any(ex in k for ex in exclude):
                    return (row.get(k) or "").strip()
        return ""

    CODE_EX = ("番号", "コード", "CD", "cd", "Code", "code", "Ｎｏ", "No", "NO")
    for row in reader:
        agency = pick(row, "所管名", "所管", "主管", exclude=CODE_EX)
        org = pick(row, "組織名", "組織", "部局名", "部局", exclude=CODE_EX)
        kou_code = pick(row, "項番号", "項コード", "項CD")
        kou = pick(row, "項名", "事項名", "事項", "項", exclude=CODE_EX)
        moku_code = pick(row, "目番号", "目コード", "目CD")
        moku = pick(row, "目名", "目", exclude=CODE_EX + ("細分", "目の細分", "種別"))
        detail = pick(row, "目の細分名", "目の細分", "細分名", "細分", "事業名", "経費名", "摘要", "説明", "名称", exclude=CODE_EX)
        # If kou/moku still got bare numeric codes, swap in detail/fallback labels
        if kou_code and kou == kou_code:
            kou = ""
        if moku_code and moku == moku_code:
            moku = ""
        amt_raw = pick(row, "本年度要求額", "本年度予算額", "要求額", "本年度", "予算額", "金額", "令和", exclude=("前年度", "差引", "増減", "比較", "比率"))
        prev_raw = pick(row, "前年度予算額", "前年度", exclude=("差引", "増減", "比較", "比率"))
        amt = parse_number(amt_raw)
        if not (agency or org or kou or moku or detail):
            continue
        records.append({
            "agency": agency,
            "org": org,
            "org_type": classify_org_type(org),
            "kou": f"{kou_code} {kou}".strip() if (kou_code and kou) else (kou or kou_code),
            "moku": f"{moku_code} {moku}".strip() if (moku_code and moku) else (moku or moku_code),
            "detail": detail,
            "amount_thousand_yen": amt,
            "prev_amount_thousand_yen": parse_number(prev_raw),
            "amount_raw": amt_raw,
            "source": source_label,
        })
    return records


def find_data_links_in_html(html_bytes: bytes, base_url: str = "https://www.bb.mof.go.jp/archive/") -> list[str]:
    html = decode_bytes(html_bytes)
    links = re.findall(r'href=["\']([^"\']*\.(?:csv|zip)[^"\']*)["\']', html, flags=re.I)
    return sorted(set(urllib.parse.urljoin(base_url, ln) for ln in links))


def parse_zip_bytes(raw: bytes, source_label: str) -> list[dict]:
    records = []
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            fname = info.filename
            try:
                if not (info.flag_bits & 0x800):
                    fname = fname.encode("cp437").decode("cp932", errors="replace")
            except Exception:
                pass
            if fname.lower().endswith(".csv"):
                member_raw = zf.read(info)
                recs = parse_csv_bytes(member_raw, f"{source_label}::{fname}")
                records.extend(recs)
    return records



def parse_merged_tsv(path: Path) -> list[dict]:
    """Fallback builder from the repository's own extract_merged.tsv."""
    records = []
    with path.open("r", encoding="utf-8", errors="replace") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            s = (row.get("series") or row.get("s") or "").strip()
            rev = (row.get("revision") or row.get("r") or "").strip()
            kw = (row.get("keyword") or row.get("k") or "").strip()
            y = (row.get("fiscal_year") or row.get("year") or row.get("y") or "").strip()
            v_raw = (row.get("value_yen") or row.get("v") or "").strip()
            amt_raw = (row.get("amount_raw") or row.get("raw") or "").strip()
            title = (row.get("title") or row.get("t") or "").strip()
            url = (row.get("source_url") or row.get("u") or "").strip()
            if not s:
                continue
            v = parse_number(v_raw)
            v_thousand = round(v / 1000.0, 1) if v is not None else None
            # Try splitting "財務省：国税庁" style org names if present
            agency = s
            org = rev or s
            if "：" in kw:
                parts = kw.split("：", 1)
                org = parts[0].strip()
                moku = parts[1].strip()
            else:
                moku = kw
            records.append({
                "agency": agency,
                "org": org,
                "org_type": classify_org_type(f"{agency} {org} {moku}"),
                "kou": f"{y}年度" if y else rev,
                "moku": moku,
                "amount_thousand_yen": v_thousand,
                "prev_amount_thousand_yen": None,
                "amount_raw": amt_raw,
                "source": url or title or str(path),
            })
    return records


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", help="Local kamoku CSV file path")
    ap.add_argument("--from-html", help="Saved bb.mof.go.jp archive HTML to discover & download CSV links")
    ap.add_argument("--url", help="bb.mof.go.jp archive URL to fetch directly (e.g. https://www.bb.mof.go.jp/archive/reiwa7.html)")
    ap.add_argument("--input-dir", help="Directory containing local kamoku .zip/.csv files")
    ap.add_argument("--from-merged", help="Fallback: build searchable records from extract_merged.tsv")
    ap.add_argument("--out-dir", default="kamoku_out")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    all_records = []

    if args.input:
        p = Path(args.input)
        raw = p.read_bytes()
        if p.suffix.lower() == ".zip" or raw[:2] == b"PK":
            all_records.extend(parse_zip_bytes(raw, str(p)))
        else:
            all_records.extend(parse_csv_bytes(raw, str(p)))

    html_sources = []
    if args.from_html:
        html_path = Path(args.from_html)
        if html_path.exists():
            html_sources.append((str(html_path), html_path.read_bytes(), "https://www.bb.mof.go.jp/archive/"))
        else:
            print(f"WARN: --from-html file not found: {html_path}")
    if args.url:
        try:
            req = urllib.request.Request(args.url, headers={"User-Agent": "Mozilla/5.0 mof-data-search-parser/1.0"})
            with urllib.request.urlopen(req, timeout=45) as resp:
                html_sources.append((args.url, resp.read(), args.url))
            print(f"Fetched archive HTML from {args.url}")
        except Exception as e:
            print(f"WARN: failed to fetch archive HTML {args.url}: {e}")

    for src_label, src_bytes, base_url in html_sources:
        if True:
            urls = find_data_links_in_html(src_bytes, base_url=base_url)
            print(f"Found {len(urls)} CSV/ZIP links in {src_label}")
            for url in urls[:40]:
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": "mof-data-search-parser/1.0"})
                    with urllib.request.urlopen(req, timeout=45) as resp:
                        raw = resp.read()
                    if url.lower().split("?")[0].endswith(".zip") or raw[:2] == b"PK":
                        recs = parse_zip_bytes(raw, url)
                    else:
                        recs = parse_csv_bytes(raw, url)
                    all_records.extend(recs)
                    print(f"  Parsed {len(recs)} rows from {url}")
                except Exception as e:
                    print(f"  WARN: skipped {url}: {e}")

    if args.input_dir:
        in_dir = Path(args.input_dir)
        if in_dir.exists():
            for fp in sorted(in_dir.iterdir()):
                if fp.suffix.lower() in (".zip", ".csv"):
                    raw = fp.read_bytes()
                    if fp.suffix.lower() == ".zip" or raw[:2] == b"PK":
                        all_records.extend(parse_zip_bytes(raw, str(fp)))
                    else:
                        all_records.extend(parse_csv_bytes(raw, str(fp)))

    if not all_records and args.from_merged:
        mp = Path(args.from_merged)
        if mp.exists():
            all_records.extend(parse_merged_tsv(mp))
            print(f"Fallback: loaded {len(all_records)} records from {mp}")

    out_json = out_dir / "kamoku_breakdown.json"
    out_tsv = out_dir / "kamoku_breakdown.tsv"
    out_json.write_text(json.dumps(all_records, ensure_ascii=False, indent=2), encoding="utf-8")

    fieldnames = [
        "agency", "org", "org_type", "kou", "moku", "detail",
        "amount_thousand_yen", "prev_amount_thousand_yen", "amount_raw", "source",
    ]
    with out_tsv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t")
        w.writeheader()
        w.writerows(all_records)

    print(f"Wrote {len(all_records)} structured records -> {out_tsv} / {out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
