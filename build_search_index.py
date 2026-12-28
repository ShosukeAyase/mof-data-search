#!/usr/bin/env python3
"""Build a sharded bigram BM25 full-text search index in docs/search/
100% compatible with build_static_site.py's existing FTS loader.

Generated files under --out (default: docs/search):
  - manifest.json
  - docarrays.bin.gz.b64
  - terms-XXXX.bin.gz.b64
  - docs-XXX.json.gz.b64
  - text-XXX.bin (gzip blocks for Range-based snippet display)

Usage:
    python3 build_search_index.py \
        --pdf-meta mof_pdf_metadata.tsv \
        --sheet-meta mof_sheet_metadata.tsv \
        --series extract_merged.tsv \
        --kamoku docs/kamoku_breakdown.json \
        --out docs/search
"""
import argparse
import base64
import csv
import gzip
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlparse

TF_THRESHOLDS = (1, 2, 3, 4, 6, 9, 14)  # bucket 0..7 matching TF_APPROX = [1,2,3,4,6,9,14,22]
ALLOWED_WS_RE = re.compile(r"\s+")


def is_allowed(cp: int) -> bool:
    return (
        (0x30 <= cp <= 0x39)
        or (0x61 <= cp <= 0x7A)
        or (0x3041 <= cp <= 0x3096)
        or (0x30A1 <= cp <= 0x30FA)
        or cp == 0x30FC
        or (0x3400 <= cp <= 0x4DBF)
        or (0x4E00 <= cp <= 0x9FFF)
        or (0xF900 <= cp <= 0xFAFF)
        or (0x20000 <= cp <= 0x2A6DF)
    )


def normalize_text(t: str) -> str:
    return ALLOWED_WS_RE.sub("", unicodedata.normalize("NFKC", t or "").lower())


def shard_of(cp1: int, cp2: int, n_shards: int) -> int:
    h = (((cp1 * 0x9E3779B1) & 0xFFFFFFFF) ^ ((cp2 * 0x85EBCA6B) & 0xFFFFFFFF)) & 0xFFFFFFFF
    h = (h ^ (h >> 13)) & 0xFFFFFFFF
    h = (h * 0xC2B2AE35) & 0xFFFFFFFF
    h = (h ^ (h >> 16)) & 0xFFFFFFFF
    return h % n_shards


def encode_varint(v: int, out: bytearray) -> None:
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            return


def tf_bucket(tf: int) -> int:
    for i, thr in enumerate(TF_THRESHOLDS):
        if tf <= thr:
            return i
    return 7


def b64_gz(data: bytes) -> str:
    return base64.b64encode(gzip.compress(data, compresslevel=6)).decode("ascii")


def doc_host(url: str) -> str:
    try:
        return urlparse(url).netloc.lower()
    except Exception:
        return ""


def collect_documents(
    pdf_meta: Path | None,
    sheet_meta: Path | None,
    series_tsv: Path | None,
    kamoku_json: Path | None,
) -> list[dict]:
    """Group all available repository metadata & extracted values by URL."""
    docs_by_url: dict[str, dict] = {}

    def ensure_doc(url: str, title: str = "", ty: str = "pdf", sec: str = "", lm: str = "") -> dict | None:
        u = (url or "").strip()
        if not u:
            return None
        d = docs_by_url.get(u)
        if d is None:
            d = {
                "u": u,
                "t": (title or "").strip() or u,
                "ty": ty,
                "h": doc_host(u),
                "sec": (sec or "").strip(),
                "lm": (lm or "").strip(),
                "chunks": [],
                "seen_chunks": set(),
            }
            docs_by_url[u] = d
        else:
            if title and (not d["t"] or d["t"] == u):
                d["t"] = title.strip()
            if sec and not d["sec"]:
                d["sec"] = sec.strip()
            if lm and not d["lm"]:
                d["lm"] = lm.strip()
        return d

    def add_chunk(d: dict | None, text: str) -> None:
        if d is None:
            return
        s = (text or "").strip()
        if not s or s in d["seen_chunks"]:
            return
        d["seen_chunks"].add(s)
        d["chunks"].append(s)

    # 1. PDF metadata
    if pdf_meta and pdf_meta.exists():
        with pdf_meta.open("r", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f, delimiter="\t")
            for row in reader:
                u = row.get("url") or row.get("source_url") or row.get("u") or ""
                title = row.get("title") or row.get("link_text") or row.get("t") or ""
                sec = row.get("section") or row.get("category") or row.get("sec") or ""
                lm = row.get("last_modified") or row.get("lm") or ""
                d = ensure_doc(u, title, "pdf", sec, lm)
                add_chunk(d, title)
                add_chunk(d, sec)

    # 2. Spreadsheet metadata
    if sheet_meta and sheet_meta.exists():
        with sheet_meta.open("r", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f, delimiter="\t")
            for row in reader:
                u = row.get("url") or row.get("source_url") or row.get("u") or ""
                title = row.get("title") or row.get("link_text") or row.get("t") or ""
                sec = row.get("section") or row.get("category") or row.get("sec") or ""
                lm = row.get("last_modified") or row.get("lm") or ""
                d = ensure_doc(u, title, "sheet", sec, lm)
                add_chunk(d, title)
                add_chunk(d, sec)

    # 3. Extracted series values (extract_merged.tsv) — rich keywords, series, raw amounts
    if series_tsv and series_tsv.exists():
        with series_tsv.open("r", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f, delimiter="\t")
            for row in reader:
                u = row.get("source_url") or row.get("u") or ""
                title = row.get("title") or row.get("t") or ""
                s = row.get("series") or row.get("s") or ""
                kw = row.get("keyword") or row.get("k") or ""
                rev = row.get("revision") or row.get("r") or ""
                y = row.get("fiscal_year") or row.get("year") or row.get("y") or ""
                ty = "sheet" if any(u.lower().endswith(ext) for ext in (".xlsx", ".xls", ".csv", ".zip")) else "pdf"
                d = ensure_doc(u, title or s, ty, s, "")
                add_chunk(d, s)
                add_chunk(d, kw)
                if rev:
                    add_chunk(d, rev)
                if y:
                    add_chunk(d, f"{y}年度")

    # 4. Kamoku breakdown rows (if present)
    if kamoku_json and kamoku_json.exists() and kamoku_json.stat().st_size > 2:
        try:
            krows = json.loads(kamoku_json.read_text(encoding="utf-8"))
            if isinstance(krows, list):
                for r in krows:
                    src = str(r.get("source") or "").split("::")[0]
                    if not src.startswith("http"):
                        continue
                    ag = str(r.get("agency") or "")
                    org = str(r.get("org") or "")
                    kou = str(r.get("kou") or "")
                    moku = str(r.get("moku") or "")
                    detail = str(r.get("detail") or "")
                    d = ensure_doc(src, f"歳出予定経費要求書 {ag}", "sheet", ag, "")
                    add_chunk(d, " ".join(x for x in (ag, org, kou, moku, detail) if x))
        except Exception as e:
            print(f"WARN: skipped kamoku_json: {e}")

    docs = []
    for d in docs_by_url.values():
        text = "\n".join(d["chunks"])
        if not text:
            continue
        # Cap per-doc text length so shards stay lightweight
        if len(text) > 12000:
            text = text[:12000]
        docs.append({
            "u": d["u"],
            "t": d["t"],
            "ty": d["ty"],
            "h": d["h"],
            "sec": d["sec"],
            "lm": d["lm"],
            "text": text,
        })
    return docs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf-meta", default="mof_pdf_metadata.tsv")
    ap.add_argument("--sheet-meta", default="mof_sheet_metadata.tsv")
    ap.add_argument("--series", default="extract_merged.tsv")
    ap.add_argument("--kamoku", default="docs/kamoku_breakdown.json")
    ap.add_argument("--out", default="docs/search")
    ap.add_argument("--shards", type=int, default=64)
    ap.add_argument("--meta-per-shard", type=int, default=2000)
    ap.add_argument("--text-block-size", type=int, default=64)
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    docs = collect_documents(
        Path(args.pdf_meta) if args.pdf_meta else None,
        Path(args.sheet_meta) if args.sheet_meta else None,
        Path(args.series) if args.series else None,
        Path(args.kamoku) if args.kamoku else None,
    )
    if not docs:
        print("WARN: no documents collected; nothing written.")
        return 0

    # Clear old generated shard files (keep README.md)
    for p in out_dir.iterdir():
        if p.name != "README.md" and p.is_file():
            p.unlink()

    hosts = sorted({d["h"] for d in docs})
    host_to_id = {h: i for i, h in enumerate(hosts)}

    n_docs = len(docs)
    n_shards = max(1, args.shards)
    lens: list[int] = []
    host_bytes = bytearray()
    type_bytes = bytearray()
    total_chars = 0

    # shard -> {(cp1, cp2): [(docid, tf_b), ...]}
    shard_terms: list[dict[tuple[int, int], list[tuple[int, int]]]] = [defaultdict(list) for _ in range(n_shards)]

    # Build text-000.bin gzipped blocks for Range-based snippet display
    text_bin = bytearray()
    doc_tps: list[list[int]] = []
    blk_size = max(1, args.text_block_size)
    for start in range(0, n_docs, blk_size):
        chunk = docs[start:start + blk_size]
        plain = bytearray()
        inner_meta = []
        for d in chunk:
            norm_txt = normalize_text(d["text"])
            # Keep readable text for snippets (normalized lowercase+NFKC makes indexOf match!)
            snippet_src = unicodedata.normalize("NFKC", d["text"]).lower().replace("\n", " ")
            raw_b = snippet_src.encode("utf-8")
            inner_off = len(plain)
            plain.extend(raw_b)
            inner_meta.append((inner_off, len(snippet_src)))
        comp = gzip.compress(bytes(plain), compresslevel=6)
        off = len(text_bin)
        text_bin.extend(comp)
        comp_len = len(comp)
        for inner_off, char_len in inner_meta:
            doc_tps.append([0, off, comp_len, inner_off, char_len])

    (out_dir / "text-000.bin").write_bytes(bytes(text_bin))

    # Index bigrams for each doc
    for docid, d in enumerate(docs):
        norm = normalize_text(f"{d['t']} {d['sec']} {d['text']}")
        total_chars += len(norm)
        cps = [ord(c) for c in norm]
        counts: Counter[tuple[int, int]] = Counter()
        for i in range(len(cps) - 1):
            a, b = cps[i], cps[i + 1]
            if is_allowed(a) and is_allowed(b):
                counts[(a, b)] += 1
        lens.append(max(1, sum(counts.values())))
        host_bytes.append(min(255, host_to_id[d["h"]]))
        type_bytes.append(1 if d["ty"] == "sheet" else 0)
        for (a, b), tf in counts.items():
            s = shard_of(a, b, n_shards)
            shard_terms[s][(a, b)].append((docid, tf_bucket(tf)))

    # Write docarrays.bin.gz.b64
    da = bytearray()
    encode_varint(n_docs, da)
    for ln in lens:
        encode_varint(ln, da)
    da.extend(host_bytes)
    da.extend(type_bytes)
    (out_dir / "docarrays.bin.gz.b64").write_text(b64_gz(bytes(da)), encoding="ascii")

    # Write terms-XXXX.bin.gz.b64
    for s in range(n_shards):
        tmap = shard_terms[s]
        buf = bytearray()
        encode_varint(len(tmap), buf)
        for (a, b) in sorted(tmap.keys()):
            postings = tmap[(a, b)]
            pbuf = bytearray()
            prev = 0
            for docid, tb in postings:
                delta = docid - prev
                prev = docid
                encode_varint((delta << 3) | tb, pbuf)
            encode_varint(a, buf)
            encode_varint(b, buf)
            encode_varint(len(postings), buf)
            encode_varint(len(pbuf), buf)
            buf.extend(pbuf)
        (out_dir / f"terms-{s:04d}.bin.gz.b64").write_text(b64_gz(bytes(buf)), encoding="ascii")

    # Write docs-XXX.json.gz.b64
    mps = max(1, args.meta_per_shard)
    for m_idx, start in enumerate(range(0, n_docs, mps)):
        chunk = docs[start:start + mps]
        meta_list = [
            {
                "u": d["u"],
                "t": d["t"],
                "ty": d["ty"],
                "h": host_to_id[d["h"]],
                "sec": d["sec"],
                "lm": d["lm"],
                "tp": doc_tps[start + i],
            }
            for i, d in enumerate(chunk)
        ]
        raw = json.dumps(meta_list, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        (out_dir / f"docs-{m_idx:03d}.json.gz.b64").write_text(b64_gz(raw), encoding="ascii")

    # Write manifest.json
    manifest = {
        "docs": n_docs,
        "shards": n_shards,
        "meta_per_shard": mps,
        "avg_doc_len": round(sum(lens) / max(1, n_docs), 2),
        "hosts": hosts,
        "total_chars": total_chars,
        "has_text": True,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    text_mb = len(text_bin) / (1024 * 1024)
    print(f"Built docs/search FTS index: {n_docs:,} docs, {n_shards} shards, text-000.bin={text_mb:.2f} MB -> {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())