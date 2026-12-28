#!/usr/bin/env python3
"""Parse MOF bb.mof.go.jp budget/settlement CSVs ('科目別内訳') using verified column specifications.

Verified facts (bb.mof.go.jp FY2020-FY2026):
  - Encoding: UTF-8 without BOM (fallback to cp932/shift_jis for older years)
  - Files inside ZIP: *a.csv = 歳入 (revenue), *b.csv = 歳出 (expenditure)
  - Expenditure (*b.csv) columns:
      所管, 組織, 項コード, 主要経費別分類コード, 目的別分類コード,
      財政法公債金対象非対象別分類コード, 経済性質別分類コード, 使途別分類コード,
      目番号, 項名, 目名, <monetary columns...>
  - FY2025 has both /server/2025_teishutsu/ (提出版) and /server/2025/ (成立版); prefer 成立版.
  - Budget CSVs (DL*11001 / *21001) are in 千円; Settlement CSVs (DL*77001 / *78001) are in 円.
  - Supplementary budget CSVs use: 成立予算額 / 補正要求追加額 / 補正要求修正減少額 / 補正要求差引額 / 改令和N年度予算額.

Usage:
    python3 parse_kamoku_csv.py --input-dir kamoku_raw --inspect --out-dir kamoku_out
    python3 parse_kamoku_csv.py --direct-url https://www.bb.mof.go.jp/server/2025/csv/DL202511001.zip --out-dir kamoku_out
"""
import argparse
import csv
import io
import json
import re
import unicodedata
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

UNIT_FACTORS_TO_THOUSAND_YEN = {
    "億円": 100_000.0,
    "百万円": 1_000.0,
    "千円": 1.0,
    "円": 0.001,
}


def norm_col(name: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", name or ""))


def decode_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp932", "shift_jis"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_number(s: str):
    if s is None:
        return None
    cleaned = unicodedata.normalize("NFKC", str(s))
    cleaned = re.sub(r"[,\s円千円百万円兆円]", "", cleaned)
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


def detect_table_meta(source_label: str) -> tuple[str, str]:
    """Return (source_file_id, entry_type: 'revenue'|'expenditure'|'other')."""
    member = source_label.split("::")[-1]
    base = Path(member.replace("\\", "/")).name
    low = base.lower()
    if re.search(r"a\.csv$", low):
        return base, "revenue"
    if re.search(r"b\.csv$", low):
        return base, "expenditure"
    return base, "other"


def detect_unit_factor(preamble: str, header_line: str, source_file: str) -> tuple[float, str]:
    blob = unicodedata.normalize("NFKC", f"{preamble}\n{header_line}")
    m = re.search(r"単位\s*[:：]?\s*(億円|百万円|千円|円)", blob)
    if m:
        unit = m.group(1)
        return UNIT_FACTORS_TO_THOUSAND_YEN[unit], unit
    for unit in ("億円", "百万円", "千円"):
        if f"({unit})" in blob:
            return UNIT_FACTORS_TO_THOUSAND_YEN[unit], unit
    if "(円)" in blob:
        return UNIT_FACTORS_TO_THOUSAND_YEN["円"], "円"
    # Verified: settlement CSVs (77xxx / 78xxx) are in raw yen
    if re.search(r"(?:77|78)\d{3}[ab]?\.csv$", source_file.lower()):
        return 0.001, "円(決算標準→千円換算)"
    return 1.0, "千円"


def parse_csv_bytes(raw: bytes, source_label: str, inspect: bool = False) -> list[dict]:
    text = decode_bytes(raw)
    lines = text.splitlines()
    if not lines:
        return []
    header_idx = 0
    for i, ln in enumerate(lines[:15]):
        if any(k in ln for k in ("所管", "主管")) and any(k in ln for k in ("組織", "部局", "項", "目")):
            header_idx = i
            break

    preamble = "\n".join(lines[:header_idx])
    header_line = lines[header_idx]
    source_file, entry_type = detect_table_meta(source_label)
    unit_factor, unit_name = detect_unit_factor(preamble, header_line, source_file)

    reader = csv.DictReader(io.StringIO("\n".join(lines[header_idx:])))
    if not reader.fieldnames:
        return []

    norm_map = {norm_col(k): k for k in reader.fieldnames if k}
    if inspect:
        print(f"INSPECT [{source_label}] header_idx={header_idx} type={entry_type} unit={unit_name} cols={reader.fieldnames}")

    def pick_exact(row: dict, *exact_names: str) -> str:
        for name in exact_names:
            orig_k = norm_map.get(norm_col(name))
            if orig_k is not None:
                val = (row.get(orig_k) or "").strip()
                if val != "":
                    return val
        return ""

    def pick_substr(row: dict, *candidates: str, exclude: tuple[str, ...] = ()) -> str:
        for c in candidates:
            cn = norm_col(c)
            for nk, orig_k in norm_map.items():
                if cn in nk and not any(norm_col(ex) in nk for ex in exclude):
                    val = (row.get(orig_k) or "").strip()
                    if val != "":
                        return val
        return ""

    CODE_EX = ("番号", "コード", "CD", "cd", "Code", "code", "No", "NO", "分類")
    MONEY_EX = ("前年度", "差引", "増△減", "増減", "比較", "比率", "追加", "修正減少")
    records = []

    for ri, row in enumerate(reader):
        if inspect and ri < 2:
            print(f"  SAMPLE[{ri}]: {dict(row)}")

        agency = pick_exact(row, "所管", "所管名", "主管", "主管名") or pick_substr(row, "所管", "主管", exclude=CODE_EX)
        org = pick_exact(row, "組織", "組織名", "部局", "部局名") or pick_substr(row, "組織", "部局", exclude=CODE_EX)

        kou_code = pick_exact(row, "項コード", "項番号", "項CD") or pick_substr(row, "項コード", "項番号", "項CD")
        kou_name = pick_exact(row, "項名", "事項名") or pick_substr(row, "項名", "事項名", exclude=CODE_EX)

        moku_code = pick_exact(row, "目番号", "目コード", "目CD") or pick_substr(row, "目番号", "目コード", "目CD")
        moku_name = pick_exact(row, "目名") or pick_substr(row, "目名", exclude=CODE_EX + ("細分", "目の細分"))

        detail = (
            pick_exact(row, "目の細分名", "目の細分", "細分名", "事業名", "経費名", "摘要", "備考")
            or pick_substr(row, "目の細分", "細分", "事業名", "経費名", "摘要", "備考", exclude=CODE_EX)
        )

        # Current-year monetary amount: handle 改令和N年度予算額 / 要求額 / 支出済歳出額 / 歳出予算額 / 収納済歳入額
        amt_raw = (
            pick_substr(row, "改令和", "改平成", "改予算額", exclude=MONEY_EX)
            or pick_substr(row, "支出済歳出額", "収納済歳入額", exclude=MONEY_EX)
            or pick_substr(row, "本年度要求額", "本年度予算額", "要求額", "歳出予算額", "歳入予算額", "予算額", exclude=MONEY_EX)
        )
        prev_raw = pick_substr(row, "前年度予算額", "前年度", exclude=("差引", "増△減", "増減", "比較", "比率"))

        amt_num = parse_number(amt_raw)
        prev_num = parse_number(prev_raw)
        if amt_num is not None:
            amt_num = round(amt_num * unit_factor, 1)
        if prev_num is not None:
            prev_num = round(prev_num * unit_factor, 1)

        if not (agency or org or kou_name or kou_code or moku_name or moku_code or detail):
            continue

        kou_label = f"{kou_code} {kou_name}".strip() if (kou_code and kou_name) else (kou_name or kou_code)
        moku_label = f"{moku_code} {moku_name}".strip() if (moku_code and moku_name) else (moku_name or moku_code)

        # Revenue (*a.csv) or blank-org / multi-agency / total rows marked as summary so expenditure totals stay clean
        is_summary = (
            entry_type == "revenue"
            or not org
            or (len(agency) > 18 and ("、" in agency or "及び" in agency))
            or org in ("計", "合計", "小計", "総計")
            or kou_name in ("計", "合計", "小計", "総計")
            or moku_name in ("計", "合計", "小計", "総計")
        )

        records.append({
            "agency": agency,
            "org": org,
            "org_type": classify_org_type(org),
            "kou": kou_label,
            "moku": moku_label,
            "detail": detail,
            "amount_thousand_yen": amt_num,
            "prev_amount_thousand_yen": prev_num,
            "amount_raw": amt_raw,
            "unit_detected": unit_name,
            "source_file": source_file,
            "table_level": entry_type,
            "is_summary": is_summary,
            "source": source_label,
        })
    return records


def deduplicate_urls(urls: list[str]) -> list[str]:
    """Deduplicate ZIP/CSV URLs by basename, preferring canonical path over '_teishutsu'."""
    by_base: dict[str, str] = {}
    for u in sorted(urls):
        base = Path(urllib.parse.urlparse(u).path).name.lower()
        if base not in by_base:
            by_base[base] = u
        else:
            prev = by_base[base]
            if "_teishutsu" in prev.lower() and "_teishutsu" not in u.lower():
                by_base[base] = u
    return sorted(by_base.values())


def deduplicate_records(records: list[dict]) -> tuple[list[dict], int]:
    seen = set()
    out = []
    dropped = 0
    for r in records:
        key = (
            r.get("source_file", ""),
            r.get("agency", ""),
            r.get("org", ""),
            r.get("kou", ""),
            r.get("moku", ""),
            r.get("detail", ""),
            r.get("amount_thousand_yen"),
            r.get("prev_amount_thousand_yen"),
        )
        if key in seen:
            dropped += 1
            continue
        seen.add(key)
        out.append(r)
    return out, dropped


def find_data_links_in_html(html_bytes: bytes, base_url: str = "https://www.bb.mof.go.jp/archive/") -> list[str]:
    html = decode_bytes(html_bytes)
    links = re.findall(r'href=["\']([^"\']*\.(?:csv|zip)[^"\']*)["\']', html, flags=re.I)
    return deduplicate_urls(list({urllib.parse.urljoin(base_url, ln) for ln in links}))


def parse_zip_bytes(raw: bytes, source_label: str, seen_members: set[str] | None = None, inspect: bool = False) -> list[dict]:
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
                member_base = Path(fname.replace("\\", "/")).name.lower()
                if seen_members is not None:
                    if member_base in seen_members:
                        print(f"  Skipped duplicate ZIP member: {fname} (from {source_label})")
                        continue
                    seen_members.add(member_base)
                member_raw = zf.read(info)
                records.extend(parse_csv_bytes(member_raw, f"{source_label}::{fname}", inspect=inspect))
    return records


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", help="Local kamoku CSV or ZIP file path")
    ap.add_argument("--from-html", help="Saved bb.mof.go.jp archive HTML to discover & download CSV/ZIP links")
    ap.add_argument("--url", help="bb.mof.go.jp archive URL to fetch directly")
    ap.add_argument("--direct-url", help="Direct ZIP/CSV URL to fetch (e.g. https://www.bb.mof.go.jp/server/2025/csv/DL202511001.zip)")
    ap.add_argument("--input-dir", help="Directory containing local kamoku .zip/.csv files")
    ap.add_argument("--reclean-json", help="Re-clean, deduplicate & normalize units on an existing kamoku_breakdown.json")
    ap.add_argument("--inspect", action="store_true", help="Print detected CSV headers and sample rows")
    ap.add_argument("--out-dir", default="kamoku_out")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    all_records = []
    seen_members: set[str] = set()

    if args.direct_url:
        try:
            req = urllib.request.Request(args.direct_url, headers={"User-Agent": "Mozilla/5.0 mof-data-search-parser/1.0"})
            with urllib.request.urlopen(req, timeout=45) as resp:
                raw = resp.read()
            if args.direct_url.lower().split("?")[0].endswith(".zip") or raw[:2] == b"PK":
                recs = parse_zip_bytes(raw, args.direct_url, seen_members=seen_members, inspect=args.inspect)
            else:
                recs = parse_csv_bytes(raw, args.direct_url, inspect=args.inspect)
            all_records.extend(recs)
            print(f"Direct URL parsed {len(recs):,} rows from {args.direct_url}")
        except Exception as e:
            print(f"WARN: failed direct URL {args.direct_url}: {e}")

    if args.input:
        p = Path(args.input)
        raw = p.read_bytes()
        if p.suffix.lower() == ".zip" or raw[:2] == b"PK":
            all_records.extend(parse_zip_bytes(raw, str(p), seen_members=seen_members, inspect=args.inspect))
        else:
            all_records.extend(parse_csv_bytes(raw, str(p), inspect=args.inspect))

    html_sources = []
    if args.from_html:
        html_path = Path(args.from_html)
        if html_path.exists():
            html_sources.append((str(html_path), html_path.read_bytes(), "https://www.bb.mof.go.jp/archive/"))
    if args.url:
        try:
            req = urllib.request.Request(args.url, headers={"User-Agent": "Mozilla/5.0 mof-data-search-parser/1.0"})
            with urllib.request.urlopen(req, timeout=45) as resp:
                html_sources.append((args.url, resp.read(), args.url))
        except Exception as e:
            print(f"WARN: failed to fetch archive HTML {args.url}: {e}")

    for src_label, src_bytes, base_url in html_sources:
        urls = find_data_links_in_html(src_bytes, base_url=base_url)
        print(f"Found {len(urls)} deduplicated CSV/ZIP links in {src_label}")
        for url in urls[:40]:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "mof-data-search-parser/1.0"})
                with urllib.request.urlopen(req, timeout=45) as resp:
                    raw = resp.read()
                if url.lower().split("?")[0].endswith(".zip") or raw[:2] == b"PK":
                    recs = parse_zip_bytes(raw, url, seen_members=seen_members, inspect=args.inspect)
                else:
                    recs = parse_csv_bytes(raw, url, inspect=args.inspect)
                all_records.extend(recs)
            except Exception as e:
                print(f"  WARN: skipped {url}: {e}")

    if args.input_dir:
        in_dir = Path(args.input_dir)
        if in_dir.exists():
            for fp in sorted(in_dir.iterdir()):
                if fp.suffix.lower() in (".zip", ".csv"):
                    raw = fp.read_bytes()
                    if fp.suffix.lower() == ".zip" or raw[:2] == b"PK":
                        all_records.extend(parse_zip_bytes(raw, str(fp), seen_members=seen_members, inspect=args.inspect))
                    else:
                        all_records.extend(parse_csv_bytes(raw, str(fp), inspect=args.inspect))

    if not all_records and args.reclean_json:
        rj = Path(args.reclean_json)
        if rj.exists() and rj.stat().st_size > 2:
            raw_docs = json.loads(rj.read_text(encoding="utf-8"))
            if isinstance(raw_docs, list):
                for r in raw_docs:
                    src = str(r.get("source") or "")
                    sf, entry_type = detect_table_meta(src)
                    if r.get("source_file"):
                        sf = str(r["source_file"])
                    amt = r.get("amount_thousand_yen")
                    prev = r.get("prev_amount_thousand_yen")
                    unit_det = str(r.get("unit_detected") or "")
                    if not unit_det and re.search(r"(?:77|78)\d{3}[ab]?\.csv$", sf.lower()):
                        if isinstance(amt, (int, float)):
                            amt = round(amt * 0.001, 1)
                        if isinstance(prev, (int, float)):
                            prev = round(prev * 0.001, 1)
                        unit_det = "円(決算標準→千円換算)"
                    ag = str(r.get("agency") or "")
                    org = str(r.get("org") or "")
                    is_sum = bool(r.get("is_summary")) if "is_summary" in r else (entry_type == "revenue" or not org)
                    all_records.append({
                        "agency": ag,
                        "org": org,
                        "org_type": r.get("org_type") or classify_org_type(org),
                        "kou": str(r.get("kou") or ""),
                        "moku": str(r.get("moku") or ""),
                        "detail": str(r.get("detail") or ""),
                        "amount_thousand_yen": amt,
                        "prev_amount_thousand_yen": prev,
                        "amount_raw": r.get("amount_raw") or "",
                        "unit_detected": unit_det or "千円",
                        "source_file": sf,
                        "table_level": r.get("table_level") or entry_type,
                        "is_summary": is_sum,
                        "source": src,
                    })

    all_records, dropped = deduplicate_records(all_records)
    if dropped:
        print(f"Deduplicated {dropped:,} duplicate rows.")

    out_json = out_dir / "kamoku_breakdown.json"
    out_tsv = out_dir / "kamoku_breakdown.tsv"
    out_json.write_text(json.dumps(all_records, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    fieldnames = [
        "agency", "org", "org_type", "kou", "moku", "detail",
        "amount_thousand_yen", "prev_amount_thousand_yen", "amount_raw",
        "unit_detected", "source_file", "table_level", "is_summary", "source",
    ]
    with out_tsv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t")
        w.writeheader()
        w.writerows(all_records)

    print(f"Wrote {len(all_records)} deduplicated records -> {out_tsv} / {out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
