#!/usr/bin/env python3
"""Parse MOF bb.mof.go.jp '歳出予定経費要求書（科目別内訳）CSV版' into structured, deduplicated hierarchy.

Key fixes for inflated totals & missing Japanese labels:
  1. Deduplicates identical ZIPs across directories (e.g. 2025/csv/DL202511001.zip vs 2025_teishutsu/csv/DL202511001.zip).
  2. Detects monetary unit from CSV preamble/headers (円 / 千円 / 百万円 / 億円) and normalizes all amounts to 千円.
  3. Separates table granularity (a.csv = 所管集計 / b.csv = 組織・項・目明細) and flags summary rows (is_summary).
  4. Extracts Japanese names for kou / moku / detail (excluding bare code columns like 番号/コード/CD).

Usage:
    python3 parse_kamoku_csv.py --input path/to/kamoku.csv --out-dir kamoku_out
    python3 parse_kamoku_csv.py --input-dir kamoku_raw --from-merged extract_merged.tsv --out-dir kamoku_out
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

UNIT_FACTORS_TO_THOUSAND_YEN = {
    "億円": 100_000.0,
    "百万円": 1_000.0,
    "千円": 1.0,
    "円": 0.001,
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


def detect_unit_factor(preamble: str, header_line: str) -> tuple[float, str]:
    """Detect currency unit from CSV preamble/header and return multiplier to convert to 千円."""
    blob = f"{preamble}\n{header_line}"
    # Check explicit "単位：..." first
    m = re.search(r"単位\s*[:：]?\s*(億円|百万円|千円|円)", blob)
    if m:
        unit = m.group(1)
        return UNIT_FACTORS_TO_THOUSAND_YEN[unit], unit
    # Check parenthesized unit in headers
    for unit in ("億円", "百万円", "千円"):
        if f"（{unit}）" in blob or f"({unit})" in blob:
            return UNIT_FACTORS_TO_THOUSAND_YEN[unit], unit
    if "（円）" in blob or "(円)" in blob:
        return UNIT_FACTORS_TO_THOUSAND_YEN["円"], "円"
    return 1.0, "千円"


def detect_table_meta(source_label: str) -> tuple[str, str]:
    """Return (source_file_id, table_level: 'summary'|'detail'|'other')."""
    member = source_label.split("::")[-1]
    base = Path(member.replace("\\", "/")).name
    low = base.lower()
    if re.search(r"a\.csv$", low):
        return base, "summary"
    if re.search(r"b\.csv$", low):
        return base, "detail"
    return base, "other"


def is_summary_row(agency: str, org: str, kou: str, moku: str, detail: str, table_level: str) -> bool:
    if table_level == "summary":
        return True
    if not org:
        return True
    joined = " ".join((agency, org, kou, moku, detail))
    if any(k in joined for k in ("、", "及び")) and len(agency) > 18:
        return True
    for label in (org, kou, moku, detail):
        s = (label or "").strip()
        if s in ("計", "合計", "小計", "総計"):
            return True
    return False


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
    preamble = "\n".join(lines[:header_idx])
    header_line = lines[header_idx]
    unit_factor, unit_name = detect_unit_factor(preamble, header_line)
    source_file, table_level = detect_table_meta(source_label)

    # Heuristic fallback for MOF 77001/78001 CSVs that often store raw yen without explicit header marker
    if unit_name == "千円" and re.search(r"(?:77|78)\d{3}[ab]?\.csv$", source_file.lower()):
        unit_factor = 0.001
        unit_name = "円(推定→千円換算)"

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
        detail = pick(
            row,
            "目の細分名", "目の細分", "細分名", "細分", "事業名", "経費名", "摘要", "説明", "名称",
            exclude=CODE_EX,
        )
        if kou_code and kou == kou_code:
            kou = ""
        if moku_code and moku == moku_code:
            moku = ""

        amt_raw = pick(
            row,
            "本年度要求額", "本年度予算額", "要求額", "本年度", "予算額", "金額", "令和",
            exclude=("前年度", "差引", "増減", "比較", "比率"),
        )
        prev_raw = pick(row, "前年度予算額", "前年度", exclude=("差引", "増減", "比較", "比率"))
        amt_num = parse_number(amt_raw)
        prev_num = parse_number(prev_raw)
        if amt_num is not None:
            amt_num = round(amt_num * unit_factor, 1)
        if prev_num is not None:
            prev_num = round(prev_num * unit_factor, 1)

        if not (agency or org or kou or moku or detail):
            continue

        kou_label = f"{kou_code} {kou}".strip() if (kou_code and kou) else (kou or kou_code)
        moku_label = f"{moku_code} {moku}".strip() if (moku_code and moku) else (moku or moku_code)
        summary_flag = is_summary_row(agency, org, kou_label, moku_label, detail, table_level)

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
            "table_level": table_level,
            "is_summary": summary_flag,
            "source": source_label,
        })
    return records


def deduplicate_urls(urls: list[str]) -> list[str]:
    """Deduplicate ZIP/CSV URLs by basename, preferring non-'_teishutsu' canonical URLs."""
    by_base: dict[str, str] = {}
    for u in sorted(urls):
        base = Path(urllib.parse.urlparse(u).path).name.lower()
        if base not in by_base:
            by_base[base] = u
        else:
            prev = by_base[base]
            # Prefer canonical path without '_teishutsu'
            if "_teishutsu" in prev.lower() and "_teishutsu" not in u.lower():
                by_base[base] = u
    return sorted(by_base.values())


def deduplicate_records(records: list[dict]) -> tuple[list[dict], int]:
    """Remove exact duplicate rows across directories/re-runs."""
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


def parse_zip_bytes(raw: bytes, source_label: str, seen_members: set[str] | None = None) -> list[dict]:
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
                "detail": "",
                "amount_thousand_yen": v_thousand,
                "prev_amount_thousand_yen": None,
                "amount_raw": amt_raw,
                "unit_detected": "円→千円換算",
                "source_file": "extract_merged.tsv",
                "table_level": "detail",
                "is_summary": False,
                "source": url or title or str(path),
            })
    return records


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", help="Local kamoku CSV or ZIP file path")
    ap.add_argument("--from-html", help="Saved bb.mof.go.jp archive HTML to discover & download CSV/ZIP links")
    ap.add_argument("--url", help="bb.mof.go.jp archive URL to fetch directly")
    ap.add_argument("--input-dir", help="Directory containing local kamoku .zip/.csv files")
    ap.add_argument("--from-merged", help="Fallback: build searchable records from extract_merged.tsv")
    ap.add_argument("--reclean-json", help="Re-clean, deduplicate & normalize units on an existing kamoku_breakdown.json")
    ap.add_argument("--out-dir", default="kamoku_out")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    all_records = []
    seen_members: set[str] = set()

    if args.input:
        p = Path(args.input)
        raw = p.read_bytes()
        if p.suffix.lower() == ".zip" or raw[:2] == b"PK":
            all_records.extend(parse_zip_bytes(raw, str(p), seen_members=seen_members))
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
        urls = find_data_links_in_html(src_bytes, base_url=base_url)
        print(f"Found {len(urls)} deduplicated CSV/ZIP links in {src_label}")
        for url in urls[:40]:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "mof-data-search-parser/1.0"})
                with urllib.request.urlopen(req, timeout=45) as resp:
                    raw = resp.read()
                if url.lower().split("?")[0].endswith(".zip") or raw[:2] == b"PK":
                    recs = parse_zip_bytes(raw, url, seen_members=seen_members)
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
                        all_records.extend(parse_zip_bytes(raw, str(fp), seen_members=seen_members))
                    else:
                        all_records.extend(parse_csv_bytes(raw, str(fp)))

    if not all_records and args.reclean_json:
        rj = Path(args.reclean_json)
        if rj.exists() and rj.stat().st_size > 2:
            raw_docs = json.loads(rj.read_text(encoding="utf-8"))
            if isinstance(raw_docs, list):
                for r in raw_docs:
                    src = str(r.get("source") or "")
                    sf, tl = detect_table_meta(src)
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
                        unit_det = "円(推定→千円換算)"
                    ag = str(r.get("agency") or "")
                    org = str(r.get("org") or "")
                    kou = str(r.get("kou") or "")
                    moku = str(r.get("moku") or "")
                    detail = str(r.get("detail") or "")
                    all_records.append({
                        "agency": ag,
                        "org": org,
                        "org_type": r.get("org_type") or classify_org_type(org),
                        "kou": kou,
                        "moku": moku,
                        "detail": detail,
                        "amount_thousand_yen": amt,
                        "prev_amount_thousand_yen": prev,
                        "amount_raw": r.get("amount_raw") or "",
                        "unit_detected": unit_det or "千円",
                        "source_file": sf,
                        "table_level": r.get("table_level") or tl,
                        "is_summary": bool(r.get("is_summary")) if "is_summary" in r else is_summary_row(ag, org, kou, moku, detail, tl),
                        "source": src,
                    })
                print(f"Re-cleaned {len(all_records):,} rows from {rj}")

    if not all_records and args.from_merged:
        mp = Path(args.from_merged)
        if mp.exists():
            all_records.extend(parse_merged_tsv(mp))
            print(f"Fallback: loaded {len(all_records)} records from {mp}")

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
