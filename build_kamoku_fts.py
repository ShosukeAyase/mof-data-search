#!/usr/bin/env python3
"""Build a lightweight Japanese bigram full-text search index for kamoku_breakdown.json.

Outputs: docs/kamoku_fts_index.json
Contains:
  - doc_count: total indexed rows
  - term_count: unique bigrams
  - meta: summary stats by agency, org_type, source_file
  - index: {bigram: [doc_id, ...]}

Usage:
    python3 build_kamoku_fts.py --input docs/kamoku_breakdown.json --out docs/kamoku_fts_index.json
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path


def bigrams(text: str) -> set[str]:
    s = "".join(ch.lower() for ch in (text or "") if not ch.isspace())
    if not s:
        return set()
    if len(s) == 1:
        return {s}
    return {s[i:i + 2] for i in range(len(s) - 1)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="docs/kamoku_breakdown.json")
    ap.add_argument("--out", default="docs/kamoku_fts_index.json")
    args = ap.parse_args()

    src = Path(args.input)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    if not src.exists():
        print(f"WARN: {src} not found; writing empty index.")
        out.write_text(json.dumps({"doc_count": 0, "term_count": 0, "index": {}, "meta": {}}, ensure_ascii=False), encoding="utf-8")
        return 0

    docs = json.loads(src.read_text(encoding="utf-8"))
    if not isinstance(docs, list):
        docs = []

    inv: dict[str, list[int]] = defaultdict(list)
    by_agency: dict[str, int] = defaultdict(int)
    by_org_type: dict[str, int] = defaultdict(int)
    by_file: dict[str, int] = defaultdict(int)

    for doc_id, r in enumerate(docs):
        ag = r.get("agency") or ""
        org = r.get("org") or ""
        ot = r.get("org_type") or ""
        kou = r.get("kou") or ""
        moku = r.get("moku") or ""
        detail = r.get("detail") or ""
        sf = r.get("source_file") or ""
        by_agency[ag] += 1
        by_org_type[ot] += 1
        if sf:
            by_file[sf] += 1
        text = f"{ag} {org} {ot} {kou} {moku} {detail} {sf}"
        for bg in bigrams(text):
            inv[bg].append(doc_id)

    payload = {
        "doc_count": len(docs),
        "term_count": len(inv),
        "meta": {
            "by_agency": dict(sorted(by_agency.items())),
            "by_org_type": dict(sorted(by_org_type.items())),
            "by_source_file": dict(sorted(by_file.items())),
        },
        "index": dict(sorted(inv.items())),
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Built kamoku FTS index: {len(docs):,} docs, {len(inv):,} bigrams -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
