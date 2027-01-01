#!/usr/bin/env python3
"""Extract 科目別内訳 from bb budget-book PDFs DL{YYYY}11001.pdf.

Revenue: 主管別歳入予算明細書 rows (code 部款項-目).
Expenditure: 甲号予定経費要求書 科目別内訳 rows （項 / 目コード).
Amounts 千円, current-year column. Returns items + validation totals.
"""
import re, sys, json
import pymupdf

NUM = re.compile(r"^△?[\d,]+$")
REV_CODE = re.compile(r"^(\d)(\d)(\d{2})-(\d{2})$")
EXP_MOKU = re.compile(r"^\(?(\d{5})-(\d{3,4})-([\d･・.‥]+)\)?$")
EXP_KOU = re.compile(r"^\d{3}$")


def rows_of(page, split):
    """Yield (half, y, [(x0,x1,text)...]) clustered by y."""
    words = page.get_text("words")
    halves = [(0, words)] if not split else [
        (0, [w for w in words if w[0] < 421]),
        (1, [w for w in words if w[0] >= 421])]
    for half, ws in halves:
        clusters = []
        for w in sorted(ws, key=lambda w: (w[1], w[0])):
            yc = (w[1] + w[3]) / 2
            if clusters and abs(clusters[-1][0] - yc) < 6:
                clusters[-1][1].append(w)
            else:
                clusters.append([yc, [w]])
        for yc, ws2 in clusters:
            off = 362 if half else 0
            yield half, yc, sorted(
                [(w[0] - off, w[2] - off, w[4]) for w in ws2])


def amt(toks, lo, hi):
    for x0, x1, t in toks:
        if lo < x1 <= hi and NUM.match(t):
            return int(t.replace(",", "").replace("△", "-"))
    return None


def name_of(toks, lo, hi):
    return "".join(t for x0, x1, t in toks if lo <= x0 < hi
                   and not NUM.match(t) and t != "△")


def parse(path, year):
    d = pymupdf.open(path)
    rev, exp = [], []
    kou_names = {}          # rev code4 -> name (national table)
    mode = None             # rev_nat, rev, exp_kamoku, other
    shukan = shokan = org = None
    cur_kou = None          # (code, name, amount)
    last = None             # last item dict for name continuation
    pending = []            # name lines above a code row (wrap)
    totals = {}
    for pi, page in enumerate(d):
        text = page.get_text().replace("\n", "").replace(" ", "")
        # footer org (expenditure): top-right tokens
        foot = [w[4] for w in page.get_text("words")
                if w[1] < 60 and w[0] > 600 and not w[4].isdigit()]
        m = re.search(r"年度(.{2,10}?)主管歳入予算明細書", text)
        m2 = re.search(r"年度(.{2,10}?)甲号予定経費要求書", text)
        if "歳入予算部款項目別表" in text and "目録" not in text[:40]:
            mode = "rev_nat"
        elif m and "部・款・項・目" in text or (m and mode in ("rev_nat", "rev")):
            if m:
                shukan = m.group(1)
            mode = "rev"
        if m2:
            shokan = m2.group(1).replace("所管", "")
            mode = "other"
        if "予定経費要求書等" in text or "主要経費別表" in text:
            mode = "other"
        # expenditure: page is 科目別内訳 iff it contains 目 codes
        if mode in ("exp_kamoku", "other") and shokan:
            has_moku = any(EXP_MOKU.match(w[4])
                           for w in page.get_text("words"))
            mode = "exp_kamoku" if has_moku else "other"
            if not has_moku:
                last = None
        split = mode not in ("rev", "rev_nat")
        page_rows = list(rows_of(page, split))
        if split and shokan:
            heads = [(h, y, "kamoku" if "科目別内訳" in j else "jiko")
                     for h, y, toks in page_rows
                     for j in ["".join(t for _, _, t in toks)]
                     if "科目別内訳" in j or "組織別事項別内訳" in j]
            if any(t == "kamoku" for _, _, t in heads):
                mode = "other"; pending = []
        else:
            heads = []
        for half, yc, toks in page_rows:
            for hh, hy, ht in heads:
                if hh == half and abs(hy - yc) < 1:
                    mode = "exp_kamoku" if ht == "kamoku" else "other"
                    pending = []; last = None
            if yc < 60:
                continue
            joined = "".join(t for _, _, t in toks)
            if "要求額(千円)" in joined or "予算額(千円)" in joined:
                continue
            if "科目別内訳" in joined:
                mode = "exp_kamoku"; last = None; continue
            if "組織別事項別内訳" in joined or "丙号" in joined \
                    or "丁号" in joined or "主要経費別内訳" in joined:
                if mode == "exp_kamoku":
                    mode = "other"
                last = None; continue
            if mode in ("rev", "rev_nat"):
                code = next((t for x0, x1, t in toks
                             if x0 < 140 and REV_CODE.match(t)), None)
                cur = amt(toks, 240, 320)
                if code:
                    nm = name_of(toks, 135, 240)
                    if mode == "rev_nat":
                        if code.endswith("-00"):
                            kou_names[code[:4]] = nm
                        last = ("nat", code)
                        if "歳入合計" in joined:
                            pass
                        continue
                    it = {"agency": shukan, "code": code,
                          "name": "".join(pending) + nm,
                          "amount": cur, "page": pi}
                    rev.append(it); last = it; pending = []
                elif last and isinstance(last, dict):
                    cont = name_of(toks, 135, 240)
                    if cont and cur is None and "予算額" not in cont \
                            and "明細書" not in cont and "事由" not in cont:
                        pending.append(cont)
                if "歳入合計" in joined and cur:
                    totals["rev_total"] = cur
            elif mode == "exp_kamoku":
                if foot:
                    org = foot[-1]
                kou = next((t for x0, x1, t in toks
                            if x0 < 82 and EXP_KOU.match(t)), None)
                moku = next((t for x0, x1, t in toks
                             if x0 < 145 and EXP_MOKU.match(t)), None)
                cur = amt(toks, 235, 300)
                if kou:
                    nm = name_of(toks, 82, 235)
                    cur_kou = {"code": kou,
                               "name": "".join(pending) + nm,
                               "amount": cur,
                               "shokan": shokan, "org": org, "page": pi,
                               "moku": []}
                    exp.append(cur_kou); last = cur_kou; pending = []
                elif moku and cur_kou is not None:
                    nm = name_of(toks, 145, 235)
                    it = {"code": moku, "name": "".join(pending) + nm,
                          "amount": cur,
                          "page": pi}
                    cur_kou["moku"].append(it); last = it; pending = []
                elif last is not None:
                    if cur is not None and last is cur_kou \
                            and not cur_kou["moku"] \
                            and last.get("amount") is None:
                        last["amount"] = cur
                    cont = name_of(toks, 145, 235) or \
                        (name_of(toks, 82, 235) if last is cur_kou else "")
                    if cont and cur is None and "要求額" not in cont \
                            and "予算額" not in cont:
                        pending.append(cont)
    return {"year": year, "rev": rev, "exp": exp,
            "kou_names": kou_names, "totals": totals}


if __name__ == "__main__":
    r = parse(sys.argv[1], int(sys.argv[2]))
    rev_moku = [x for x in r["rev"] if not x["code"].endswith("-00")]
    print("rev rows", len(r["rev"]), "moku", len(rev_moku),
          "sum", sum(x["amount"] or 0 for x in rev_moku))
    print("exp kou", len(r["exp"]),
          "moku", sum(len(k["moku"]) for k in r["exp"]),
          "kou sum", sum(k["amount"] or 0 for k in r["exp"]),
          "moku sum", sum(m["amount"] or 0 for k in r["exp"]
                          for m in k["moku"]))
    bad = [(k["shokan"], k["code"], k["name"], k["amount"],
            sum(m["amount"] or 0 for m in k["moku"]))
           for k in r["exp"] if k["moku"] and k["amount"] is not None
           and sum(m["amount"] or 0 for m in k["moku"]) != k["amount"]]
    print("kou!=sum moku:", len(bad), bad[:10])
    print(r["totals"])
