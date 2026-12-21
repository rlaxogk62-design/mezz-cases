"""㉓ 부문별 매출 — 사업보고서 주석(영업부문·수익)에서 매출을 나눈 표를 찾아 부문·품목·지역별로 크기·비중·변화를 본다.

읽는 법: 주석의 표마다 '매출을 나눈 줄(또는 칸)'을 후보로 모으고, 나눈 금액의 합이 손익계산서의 매출과 맞는 것만 쓴다.
  · 손익계산서의 당기·전기 매출을 먼저 알고 있으므로, 어느 해 표인지도 합이 어느 쪽과 맞는지로 정한다 (표 제목의 '당기'·'전기'와 어긋나면 쓰지 않는다).
  · 합계·소계 줄은 빼고 더한다. 내부거래·연결조정 줄은 '조정'으로 따로 두고 함께 더한다.
  · 합계 칸은 매출과 맞는데 적힌 항목의 합이 모자라는 표(큰 품목만 적은 회사)는, 합계에서 뺀 금액을 '이름 없이 남은 금액'으로 따로 적고 쓴다.
  · 맞는 표가 없으면 '읽지 못함'이라 하고 가장 가까운 표가 얼마나 다른지만 알린다. 차이를 '기타'로 채우지 않는다.
부문 이익은 같은 표에 줄이 있을 때만 옮기고, 그 합이 손익계산서 영업이익과 다르면 다르다고 적는다 (나누지 않은 본사 비용이 있는 회사가 많다).
"""

import datetime as dt
import json
import re
from urllib.parse import quote

import balance
import dart
import focus
import kfin
import listing
import notes
import onboard
import screen

JSON = "application/json; charset=utf-8"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

KIND = {"seg": "부문", "item": "품목·수익 종류", "geo": "지역", "when": "수익 인식 시기"}
ORDER = ["seg", "item", "geo", "when"]
_sq = focus._sq
_lab = focus._lab

_NOTE_SEG = re.compile(r"부문")
_NOTE_REV = re.compile(r"^(?:매출|수익|영업\s*수익|고객)|고객과의\s*계약")
_NOTE_NOT = re.compile(r"금융|영업\s*외|이자|배당|임대|법인세|^매출\s*원가|채권|채무|비용")
_REV = re.compile(r"매출|영업수익|^수익|수익합계|고객과의계약")
_REV_NOT = re.compile(r"원가|총이익|채권|이익|손익|손실|비율|비중|이자|금융|기타수익|배당|임차|충당|계약자산|계약부채|미수|선수")
_OP = re.compile(r"^(?:보고부문|부문|조정후|계속)?(?:별)?영업(?:이익|손익|손실)|^부문(?:별)?(?:이익|손익|손실|성과)|^(?:당기)?영업이익\(손실\)")
_TOT = re.compile(r"^(?:합계|총계|계|합|총합계|소계|중계|부문계|부문합계|총부문|.{0,12}(?:합계|소계|총계))$|^(?:보고부문|영업부문|전체|연결|총)(?:의)?(?:총)?(?:합계|계)|"
                  r"^(?:조정후|조정후금액|조정후매출액|연결금액|연결재무제표금액|연결후금액|차감후금액|총매출액?|매출액?|수익|영업수익|순매출액?|외부고객(?:으로부터의)?(?:매출|수익)액?|고객과의계약에서생기는수익)$")
_ADJ = re.compile(r"조정|제거|상계|내부거래|부문간|내부매출|연결회사간")
_INNER = re.compile(r"부문간|내부거래|내부매출|내부수익|연결회사간|계열회사간")
_OUTER = re.compile(r"외부|고객으로부터|순매출|조정후")
_PCT = re.compile(r"%|비율|비중|구성비|점유율|증감")
_GEO = re.compile(r"국내|내수|해외|수출|대한민국|한국|중국|일본|미국|미주|북미|남미|중남미|유럽|아시아|아프리카|중동|오세아니아|베트남|인도|독일|러시아|동남아|기타지역|기타국가|아메리카|대만|홍콩|태국|멕시코|브라질|말레이|싱가포르|영국|프랑스|터키|호주|캐나다")
_WHEN = re.compile(r"한시점|기간에걸쳐|일정기간|시점에이(?:전|행)|기간동안")
_CUST = re.compile(r"고객|거래처|매출처")
_WHO = re.compile(r"^.?[A-Z가-힣].?(?:고객|사\(社\)|社)$|^(?:주요)?(?:고객|거래처|매출처)|^[A-Z]{1,2}사$|^[A-Z]$|^주식회사")
_ITEM = re.compile(r"(?:매출액?|수익|판매|용역|수수료|보수|제공|임대료?|임대|환입)(?:\(.*\))?$|^(?:제품|상품|용역|재화|기타원천)")
_NOTPART = re.compile(r"원가|이익|손익|손실|상각|자산|부채|비용|총부문|부문간|관리비")
MAXCOL = 40


def _near(a, b, unit, n):
    """반올림 차이까지 같은가 — 표 단위로 줄마다 1씩, 합계 줄까지."""
    return abs(a - b) <= unit * (n + 1) + 0.5 if unit > 1 else abs(a - b) <= n + 1


def _prune(items):
    """소계 빼기 — 어떤 줄이 바로 뒤(또는 바로 앞)에 이어진 둘 이상 줄의 합과 같으면 그 줄은 소계다. items = [(이름, 값, 칸)]"""
    xs = list(items)
    again = True
    while again and len(xs) > 2:
        again = False
        for i, (_, v, *_r) in enumerate(xs):
            if not v:
                continue
            for step in (1, -1):
                s, k, j = 0.0, 0, i + step
                while 0 <= j < len(xs):
                    s += xs[j][1]
                    k += 1
                    if k >= 2 and abs(s - v) <= k + 1 and len(xs) - 1 >= k:
                        del xs[i]
                        again = True
                        break
                    j += step
                if again:
                    break
            if again:
                break
    return xs


def _clean(label):
    """'해외 매출:' · '- 유럽' · '제품매출(주1)' → 화면 이름"""
    s = re.sub(r"\(\s*\*\s*\d*\s*\)|\(\s*주\s*\d+\s*\)|[*※]\d*", "", label or "")
    s = re.sub(r"^(?:[\s\-–—·ㆍ•①-⑳]|\(?\d{1,2}[.)])+(?=[\s\d가-힣A-Za-z(])", "", s)
    return re.sub(r"\s+", " ", s).strip(" :：")


def _names(paths):
    """머리 줄 경로들 → 칸 이름들. 기간·단위는 빼고, 칸마다 이름이 모두 달라지는 가장 위 줄을 쓴다
    ('보고부문/갑사업부/주요 제품 설명' → '갑사업부' · '반도체/메모리'와 '반도체/비메모리' → '메모리'와 '비메모리')."""
    segs = [[t for t in p.split("/") if t.strip() and focus._when(t) is None and not re.match(r"^\(?단위", t.strip())] for p in paths]
    live = [q for q in segs if q]
    for d in range(max((len(q) for q in live), default=0)):
        at = [_sq(q[min(d, len(q) - 1)]) for q in live]
        if len(set(at)) == len(at):
            return [_clean(q[min(d, len(q) - 1)]) if q else "" for q in segs]
    return [_clean(q[-1]) if q else "" for q in segs]


def _split_items(pairs):
    """[(이름, 값, 글)] → 부문들, 조정들, 합계들"""
    parts, adj, tot = [], [], []
    for nm, v, tx in pairs:
        k = _sq(nm)
        if not k:
            continue
        if _TOT.search(k):
            tot.append((nm, v, tx))
        elif _ADJ.search(k):
            adj.append((nm, v, tx))
        else:
            parts.append((nm, v, tx))
    return parts, adj, tot


def _kind_of(names, title, corner, before):
    ks = [_sq(n) for n in names]
    if sum(bool(_WHEN.search(k)) for k in ks) >= max(1, len(ks) - 1):
        return "when"
    if sum(bool(_GEO.search(k)) for k in ks) * 2 >= len(ks):
        return "geo"
    if sum(bool(_WHO.search(k)) for k in ks) * 2 > len(ks) or _CUST.search(_sq(corner)):
        return "cust"
    if sum(bool(_ITEM.search(k)) for k in ks) * 2 >= len(ks) and "부문" not in _sq(corner):
        return "item"
    near = [(m.start(), "seg" if m.group(0) == "부문" else "item") for m in re.finditer(r"부문|제품|품목|상품|용역|서비스", before)]
    if near and max(near)[1] == "item" and "부문" not in _sq(corner) and not any("부문" in k for k in ks):
        return "item"
    return "seg" if "부문" in _sq(corner + before + title) or any(re.search(r"부문|사업", k) for k in ks) else "item"


def _try_sum(pairs, rev, units, want):
    """나눈 금액들이 당기 또는 전기 매출과 맞는가 → {per, unit, parts, adj} 또는 None. want = 표가 적은 기간(0·1·None)"""
    parts, adj, tot = _split_items(pairs)
    parts = [p for p in parts if p[1] is not None]
    adj = [p for p in adj if p[1]]
    if len({_sq(p[0]) for p in pairs} - {_sq(t[0]) for t in tot}) < 2 or not any(p[1] for p in parts):
        return None
    for unit in units:
        for per, R in rev.items():
            if want is not None and per != want:
                continue
            for ps in (parts, _prune(parts)):
                for ad in ((adj, []) if adj else ([],)):
                    total = sum(p[1] for p in ps) + sum(a[1] for a in ad)
                    n = len(ps) + len(ad)
                    if any(p[1] for p in ps) and _near(total * unit, R, unit, n) and (len(f"{abs(R) / unit:.0f}") >= 5 or unit == units[0]):
                        if any(abs(p[1]) * unit > abs(R) * 3 for p in ps):
                            continue
                        return {"per": per, "unit": unit, "parts": ps, "adj": ad, "total": total * unit, "rest": 0.0}
            whole = [t[1] for t in tot if t[1]]
            ps = _prune(parts)
            if len([p for p in ps if p[1] > 0]) >= 2 and whole and _near(whole[-1] * unit, R, unit, 1) and (len(f"{abs(R) / unit:.0f}") >= 5 or unit == units[0]) \
                    and all(p[1] >= 0 for p in ps) and not any(_NOTPART.search(_sq(p[0])) for p in pairs):
                total = sum(p[1] for p in ps) + sum(a[1] for a in adj)
                if 0.5 * whole[-1] <= total < whole[-1]:
                    return {"per": per, "unit": unit, "parts": ps, "adj": adj, "total": whole[-1] * unit, "rest": (whole[-1] - total) * unit}
    return None


def _gap(pairs, rev, unit):
    """맞지 않은 표가 매출과 얼마나 다른지 (가장 가까운 기간) → (차이 비율, 합, 매출)"""
    parts, adj, _ = _split_items(pairs)
    s = sum(p[1] for p in _prune([p for p in parts if p[1] is not None])) * unit
    per, R = min(rev.items(), key=lambda kv: abs(s - kv[1]))
    return abs(s - R) / abs(R) if R else 9, s, R


def _tables(x, hs, end):
    """매출을 나눈 표가 있을 주석들의 표 → (주석 제목 dict, 시작, 표 자리, 표 글)"""
    for k, h in enumerate(hs):
        t = h["title"]
        if not (_NOTE_SEG.search(t) or (_NOTE_REV.search(t) and not _NOTE_NOT.search(t))):
            continue
        b = hs[k + 1]["pos"] if k + 1 < len(hs) else end
        for m in onboard._TABLE.finditer(x, h["pos"], b):
            yield h, h["pos"], m.start(), m.group(0)


def scan(x, hs, end, rev, op=None):
    """주석 표들에서 매출과 맞는 나눔을 모두 찾는다 → ([{kind, per, unit, parts, adj, profit, hd, ...}], 가장 가까운 실패, 전기라고 적혔지만 합이 다른 나눔들)"""
    out, miss, loose = [], None, []
    for hd, a, pos, tb in _tables(x, hs, end):
        g = focus._grid(tb)
        if len(g) < 2 or len(g) > 200:
            continue
        nh = focus._split(g)
        if nh >= len(g):
            continue
        paths = focus._paths(g, nh)
        if not 2 <= len(paths) <= MAXCOL:
            continue
        u = focus._unit(x, a, pos, tb)
        units = [u] if u else [1.0, 1e3, 1e6]
        cap = focus._caption(x, a, pos)[0]
        corner = paths[0]
        before = re.sub(r"\s+", "", notes._cell(x[max(a, pos - 500):pos]))[-60:]
        body = [r for r in g[nh:] if r and r[0]]
        nl = 1
        while nl < min(3, len(paths) - 1) and not any(focus._cellv(r, nl) for r in body):
            nl += 1
        rows = []
        for r in body:
            ts = [re.sub(r"\s+", " ", (r[q] or {}).get("t", "") if q < len(r) else "").strip() for q in range(nl)]
            rows.append((next((t for t in reversed(ts) if t), ""), r, ts[0] if nl > 1 else ""))
        cands = []
        for i, (lab, r, _g) in enumerate(rows):
            k = _lab(lab)
            if not _REV.search(k) or _REV_NOT.search(k) or _PCT.search(lab) or _INNER.search(k):
                continue
            groups = {}
            for j in range(nl, min(len(r), len(paths))):
                if not _PCT.search(paths[j]):
                    groups.setdefault(focus._when(paths[j]), []).append(j)
            for w, js in groups.items():
                up = [j for j in js if any(_ADJ.search(_sq(t)) for t in paths[j].split("/")[:-1])]
                ad = [(j, focus._cellv(r, j)) for j in up]
                ad = [(j, cv) for j, cv in ad if cv and _TOT.search(_sq(paths[j].split("/")[-1]))] or [(j, cv) for j, cv in ad if cv]
                js = [j for j in js if j not in up]
                groups[w] = [(nm, cv[1] if cv else None, cv[0] if cv else "", j) for nm, cv, j in zip(_names([paths[j] for j in js]), [focus._cellv(r, j) for j in js], js)] \
                    + [(f"내부거래 조정{i + 1 if len(ad) > 1 else ''}", cv[1], cv[0], j) for i, (j, cv) in enumerate(ad)]
            for w, ps in groups.items():
                pr = None
                for lab2, r2, _g2 in rows[i + 1:]:
                    if _OP.search(_lab(lab2)):
                        pr = {p[0]: focus._cellv(r2, p[3]) for p in ps}
                        break
                cands.append((ps, w if w is not None else cap, lab, "col", pr, bool(_OUTER.search(k))))
        for j in range(nl, len(paths)):
            p = paths[j]
            if _PCT.search(p) or _INNER.search(_sq(p)):
                continue
            segs = [_sq(s) for s in p.split("/") if s.strip()]
            isrev = any(_REV.search(s) and not _REV_NOT.search(s) for s in segs)
            plain = bool(segs) and all(focus._when(s) is not None or re.match(r"^\(?단위|^(?:공시|장부)?금액$|^제\d+|^\d{4}", s) or _TOT.search(s) for s in segs)
            if not (isrev or plain):
                continue
            def down(rs):
                ps = []
                for lab, r, _g in rs:
                    cv = focus._cellv(r, j)
                    if not _PCT.search(lab) and _clean(lab):
                        ps.append((_clean(lab), cv[1] if cv else None, cv[0] if cv else "", j))
                return ps
            pr = None
            for j2 in range(nl, len(paths)):
                if focus._when(paths[j2]) == focus._when(p) and any(_OP.search(_sq(s)) for s in paths[j2].split("/")):
                    pr = {_clean(lab): focus._cellv(r, j2) for lab, r, _g in rows}
                    break
            w = focus._when(p)
            w = w if w is not None else cap
            cands.append((down(rows), w, p, "row", pr, bool(_OUTER.search(_sq(p)))))
            cuts = [i for i, q in enumerate(rows) if _TOT.search(_sq(_clean(q[0])))]
            if len(cuts) > 1:
                for a0, b0 in zip([-1] + cuts, cuts):
                    if b0 - a0 > 2:
                        cands.append((down(rows[a0 + 1:b0 + 1]), w, p, "row", None, False))
            for gname in dict.fromkeys(q[2] for q in rows if q[2]):
                if _REV.search(_lab(gname)) and not _REV_NOT.search(_lab(gname)):
                    cands.append((down([q for q in rows if q[2] == gname and q[0] != gname]), w, p, "row", None, False))
        for ps, want, name, way, pr, outer in cands:
            tri = [(n, v, t) for n, v, t, _ in ps]
            got = _try_sum(tri, rev, units, want)
            if not got:
                if u and want == 1:
                    q = [t for t in _split_items(tri)[0] if t[1] is not None]
                    loose.append({"per": 1, "unit": u, "parts": _prune(q), "adj": [t for t in _split_items(tri)[1] if t[1]], "hd": hd, "name": name, "profit": None, "unitsaid": True, "pos": pos, "way": way})
                if u and len([1 for _, v, _ in tri if v]) >= 2:
                    d = _gap(tri, rev, u)
                    if d[0] < 0.3 and (miss is None or d[0] < miss["gap"]):
                        miss = {"gap": d[0], "sum": d[1], "rev": d[2], "hd": hd, "name": name}
                continue
            names = [p[0] for p in got["parts"]]
            if len(set(map(_sq, names))) < len(names):
                continue
            kind = _kind_of(names, hd["title"], corner, before)
            if kind == "cust":
                continue
            prof = None
            if pr and op and any(pr.get(n) for n in names):
                pv = {n: pr[n][1] * got["unit"] for n in names if pr.get(n)}
                pa = sum(pr[a[0]][1] * got["unit"] for a in got["adj"] if pr.get(a[0]))
                pt = sum(pv.values()) + pa
                R = op.get(got["per"])
                prof = {"vals": pv, "texts": {n: pr[n][0] for n in names if pr.get(n)}, "adj": pa, "sum": pt, "is": R,
                        "ok": R is not None and _near(pt, R, got["unit"], len(pv) + 1)}
            out.append(dict(got, kind=kind, hd=hd, name=re.sub(r"\s+", " ", name), outer=outer, profit=prof, unitsaid=bool(u), pos=pos, way=way))
    return out, miss, loose


def _rank(b):
    """같은 종류가 여럿이면: 남은 금액이 없는 것 → 조정이 없는 것(외부 매출) → 부문 이익이 있는 것 → 나눈 수가 많은 것 → 먼저 나온 것"""
    return (bool(b.get("rest")), bool(b["adj"]), not b["profit"], -len([p for p in b["parts"] if p[1]]), b["pos"])


def _twin(c, loose):
    """당기 표와 짝이 되는 '전기' 표인데 합이 손익계산서와 다른 것 — 같은 주석, 이름이 거의 같은(둘 다에서 3분의 2 이상) 가장 가까운 표."""
    names, best = {_sq(p[0]) for p in c["parts"]}, None
    for b in loose:
        mine = {_sq(p[0]) for p in b["parts"]}
        same = len(names & mine)
        if b["hd"]["pos"] == c["hd"]["pos"] and b["way"] == c["way"] and mine and same * 3 >= 2 * max(len(names), len(mine)):
            key = (abs(b["pos"] - c["pos"]), b["pos"] < c["pos"])
            if best is None or key < best[0]:
                best = (key, dict(b, off=True, total=(sum(p[1] for p in b["parts"]) + sum(a[1] for a in b["adj"])) * b["unit"]))
    return best and best[1]


def pair(found, loose=()):
    """찾은 나눔들 → 종류마다 당기·전기 한 쌍 {kind: {0: …, 1: …}}. 전기는 당기와 이름이 가장 많이 겹치는 것을 고르고,
    합이 맞는 전기가 없으면 합이 다른 짝 표를 off 표시로 준다 (화면이 얼마나 다른지 적는다)."""
    out = {}
    for kind in ORDER:
        mine = [b for b in found if b["kind"] == kind]
        cur = sorted((b for b in mine if b["per"] == 0), key=_rank)
        prev = [b for b in found if b["per"] == 1]
        best = None
        for c in cur:
            names = {_sq(p[0]) for p in c["parts"]}
            alike = lambda b: len(names & {_sq(p[0]) for p in b["parts"]}) * 3 >= 2 * max(len(names), len(b["parts"]))
            ps = sorted((b for b in prev if b["kind"] == kind or alike(b)), key=lambda b: (-len(names & {_sq(p[0]) for p in b["parts"]}), _rank(b)))
            hit = ps[0] if ps and names & {_sq(p[0]) for p in ps[0]["parts"]} else None
            score = (hit is None,) + _rank(c)
            if best is None or score < best[0]:
                best = (score, c, hit)
        if best:
            out[kind] = {0: best[1], 1: best[2] or _twin(best[1], loose)}
    return out


def read(x):
    """사업보고서 원문 → {basis, rev, op, years, kinds, miss, why}"""
    st = onboard.statements(x) if x else {}
    basis = "C" if (st.get("C") or {}).get("rows", {}).get("assets") else "S" if (st.get("S") or {}).get("rows", {}).get("assets") else None
    if not basis:
        return {"why": "사업보고서에서 재무제표 본문 표(XBRL)를 찾지 못했습니다"}
    s = st[basis]
    r = focus.revenue(x, basis, s["full"].get("IS", []), True)
    if not r or not r.get(0):
        return {"basis": basis, "why": "손익계산서에서 매출 줄을 찾지 못했습니다 (은행·보험·증권사는 매출 줄이 없는 일이 많습니다)"}
    rev = {k: r[k][1] for k in (0, 1) if r.get(k) and r[k][1]}
    o = s["rows"].get("op") or {}
    op = {k: v for k, v in enumerate((o.get("vals") or [])[:2]) if v is not None}
    ends = [y.get("end") for y in s.get("years") or []][:2]
    out = {"basis": basis, "rev": rev, "revtext": {k: r[k][0] for k in rev}, "revlab": r["label"], "op": op, "ends": ends, "kinds": {}, "miss": None, "why": None}
    sec = onboard.note_section(x, basis == "S")
    hs = onboard.note_heads(x, sec[0], sec[1]) if sec else []
    if not hs:
        return dict(out, why="주석 절이나 주석 제목을 찾지 못했습니다")
    heads = [h for h in hs if _NOTE_SEG.search(h["title"]) or (_NOTE_REV.search(h["title"]) and not _NOTE_NOT.search(h["title"]))]
    if not heads:
        return dict(out, why="영업부문·수익 주석을 제목으로 찾지 못했습니다")
    found, miss, loose = scan(x, hs, sec[1], rev, op)
    out["kinds"], out["miss"], out["heads"] = pair(found, loose), miss, heads
    if not out["kinds"]:
        txt = notes._cell(x[heads[0]["pos"]:heads[0]["pos"] + 6000])
        single = re.search(r"(?:단일|하나의|1\s*개의?)\s*(?:보고|영업)?\s*(?:부문|사업)", txt)
        out["why"] = ("회사가 주석에 영업부문이 하나라고 적었습니다" if single else "합이 손익계산서 매출과 맞는 표를 찾지 못했습니다")
    return out


def _mil(v, sign=False):
    """원 → '1,234백만원' (백만원보다 작은 차이는 원으로)"""
    return f"{v:{'+' if sign else ''},.0f}원" if abs(v) < 1e7 else f"{v / 1e6:{'+' if sign else ''},.0f}백만원"


def _ev(rc, title, x, b, names=None):
    sec = onboard._anchor(x, b["hd"]["pos"], f"{b['hd']['no']}. {b['hd']['title']}")
    marks = [onboard._mark(None if names is None else p[0], p[2], sec=sec) for p in b["parts"] + b["adj"] if (names is None or p[0] in names) and p[2] and p[1]]
    return listing._ev(rc, title, *marks[:30])


def view(x, rc, title, got):
    """read 결과 → 화면 표 (종류마다 부문 × [전기, 당기])"""
    rev, out = got["rev"], []
    for kind in ORDER:
        if kind not in got["kinds"]:
            continue
        c, p = got["kinds"][kind][0], got["kinds"][kind][1]
        base = [p["total"] if p and p.get("off") else rev.get(1), rev[0]]
        names = [q[0] for q in c["parts"]]
        pv = {_sq(q[0]): q for q in p["parts"]} if p else {}
        rows = []
        for nm, v, tx in c["parts"]:
            q = pv.pop(_sq(nm), None)
            cur, old = v * c["unit"], q[1] * p["unit"] if q else None
            rows.append({"name": nm, "v": [old, cur], "share": [old / base[0] if old is not None and base[0] else None, cur / base[1]],
                         "gr": cur / old - 1 if old and old > 0 else None, "d": cur - old if old is not None else None,
                         "ev": [_ev(rc, title, x, p, {q[0]}) if q else None, _ev(rc, title, x, c, {nm})],
                         "op": [p["profit"]["vals"].get(q[0]) if p and p["profit"] and q else None, c["profit"]["vals"].get(nm) if c["profit"] else None]})
        for q in pv.values():
            rows.append({"name": q[0], "v": [q[1] * p["unit"], None], "share": [q[1] * p["unit"] / base[0] if base[0] else None, None], "gr": None, "d": None, "ev": [_ev(rc, title, x, p, {q[0]}), None],
                         "op": [p["profit"]["vals"].get(q[0]) if p["profit"] else None, None]})
        adj = [sum(a[1] for a in p["adj"]) * p["unit"] if p else None, sum(a[1] for a in c["adj"]) * c["unit"]]
        rest = [p.get("rest", 0) if p else None, c.get("rest", 0)]
        memo, warn = [], None
        if not p:
            memo.append("전기 표는 매출과 합이 맞는 것을 찾지 못해 비워 두었습니다.")
        elif p.get("off") and rev.get(1):
            d = p["total"] - rev[1]
            warn = (f"전기 표의 합({_mil(p['total'])})이 손익계산서 전기 매출({_mil(rev[1])})과 {_mil(d, True)} 다릅니다 ({d / rev[1] * 100:+.2f}%). "
                    "전기 손익계산서만 다시 작성했거나(중단영업 등) 주석의 전기 숫자가 다른 경우입니다 — 원문을 확인하세요. 전기 비중은 이 표의 합으로 나눴습니다.")
        elif p["adj"] and not c["adj"] or c["adj"] and not p["adj"]:
            memo.append("당기와 전기 표의 한쪽에만 내부거래 조정이 있습니다 — 부문 금액의 뜻(조정 앞·뒤)이 다를 수 있습니다.")
        if any(rest):
            memo.append("표의 합계는 손익계산서 매출과 맞지만 적힌 항목의 합은 모자랍니다 — 회사가 이름을 적지 않은 금액을 합계에서 빼서 따로 적었습니다.")
        if c["adj"]:
            memo.append("부문 금액은 내부거래를 빼기 전이라 비중의 합이 100%를 넘을 수 있습니다.")
        if not c["unitsaid"]:
            memo.append("표에 단위 글이 없어 손익계산서 매출과 합이 맞는 단위로 읽었습니다.")
        pf = c["profit"]
        if pf and not pf["ok"]:
            memo.append("부문 이익의 합이 손익계산서 영업이익과 다릅니다 — 부문에 나누지 않은 비용이 있거나 부문 이익의 정의가 다를 수 있습니다"
                        + (f" (부문 합 {_mil(pf['sum'])} · 손익계산서 {_mil(pf['is'])})." if pf["is"] is not None else "."))
        hd = c["hd"]
        out.append({"k": kind, "name": KIND[kind], "note": f"주석 {hd['no']}. {hd['title'][:40]}", "rows": rows, "warn": warn, "adj": adj, "rest": rest, "hasop": bool(pf), "memo": memo,
                    "sum": [p["total"] if p else None, c["total"]], "ev": [_ev(rc, title, x, p) if p else None, _ev(rc, title, x, c)], "names": names})
    return out


def analyze(co, rep, x):
    """기업개황·고른 사업보고서·원문 → 결과 (DART를 부르지 않는다 — 시험은 여기를 부른다)"""
    rc, title = rep["rcept_no"], f"{rep['report_nm']} — 접수 {rep['date']}"
    got = read(x)
    out = {"corp": co, "report": {"rc": rc, "t": title, "period": rep["period"]}, "basis": {"C": "연결", "S": "별도"}.get(got.get("basis")), "why": got.get("why"), "kinds": [], "memo": [], "rev": None, "ev": None}
    if got.get("rev"):
        ends = (got["ends"] + [None, None])[:2]
        out["ends"] = [ends[1], ends[0]]
        out["rev"] = [got["rev"].get(1), got["rev"][0]]
        out["op"] = [got["op"].get(1), got["op"].get(0)]
        out["revev"] = listing._ev(rc, title, *[onboard._mark(got["revlab"], got["revtext"][k]) for k in sorted(got["revtext"])])
        out["kinds"] = view(x, rc, title, got)
    m = got.get("miss")
    if not out["kinds"] and got.get("heads"):
        hd = got["heads"][0]
        out["ev"] = listing._ev(rc, title, onboard._head_mark(x, hd))
        if m:
            out["memo"].append(f"가장 가까운 표: 주석 {m['hd']['no']}의 '{m['name'][:30]}' — 나눈 금액의 합 {m['sum'] / 1e8:,.1f}억, 손익계산서 매출 {m['rev'] / 1e8:,.1f}억 ({m['gap'] * 100:.1f}% 차이).")
    return out


def _reports(corp_code):
    at = kfin.today().isoformat()
    items = screen._memo(("seg_list", corp_code, at), lambda: dart._json("list.json", corp_code=corp_code, bgn_de=(dt.date.fromisoformat(at) - dt.timedelta(days=6 * 366)).strftime("%Y%m%d"),
                                                                          end_de=at.replace("-", ""), pblntf_ty="A", page_count=100).get("list") or [], ttl=1800)
    return [r for r in balance.reports(corp_code, items) if r["type"] == "사업보고서"] if items else []


def run(corp_code, back=0):
    """back번째 사업보고서(0 = 가장 최근). 화면은 0을 먼저, 더 보기를 누르면 2(두 해 앞)를 부른다."""
    co = kfin.corp(corp_code)
    reps = _reports(corp_code)
    if not reps:
        raise RuntimeError("최근 6년 정기공시에 사업보고서가 없습니다.")
    if back >= len(reps):
        raise ValueError("그만큼 앞선 사업보고서가 최근 6년 안에 없습니다.")
    rep = reps[back]
    x = dart.document_xml(rep["rcept_no"])
    return dict(analyze({"corp_code": corp_code, "corp_name": co.get("corp_name"), "stock_code": (co.get("stock_code") or "").strip()}, rep, x), more=len(reps) > back + 2, back=back)


def xlsx(corp_code, backs):
    res = [run(corp_code, b) for b in backs]
    if not any(r["kinds"] for r in res):
        raise ValueError("내려받을 결과가 없습니다.")
    X, name = kfin.Sheets(), res[0]["corp"]["corp_name"]
    for r in res:
        for K in r["kinds"]:
            ws = X.sheet(f"{K['name'].split('·')[0]} {(r['ends'][1] or '')[:4]}", [34, 18, 18, 12, 12, 18, 12] + [18, 18, 12, 12], "B5")
            X.put(ws, "A1", f"{K['name']}별 매출", bold=True, size=14)
            X.text(ws, "A2", f"{name} · {r['basis']} · {r['report']['t']} · {K['note']} · 파란 글씨는 공시 금액(원), 검은 글씨는 수식")
            head = [K["name"], f"전기 {r['ends'][0] or ''}", f"당기 {r['ends'][1] or ''}", "전기 비중", "당기 비중", "증감", "증감률"] + (["전기 부문 이익", "당기 부문 이익", "전기 이익률", "당기 이익률"] if K["hasop"] else [])
            for j, h in enumerate(head):
                X.put(ws, f"{chr(65 + j)}4", h, head=True)
            n, a = len(K["rows"]), 5
            t = a + n + 3
            for i, q in enumerate(K["rows"] + [{"name": "내부거래 등 조정", "v": K["adj"], "op": [None, None]}, {"name": "이름 없이 남은 금액 (표의 합계 − 적힌 항목)", "v": K["rest"], "op": [None, None]}]):
                row = a + i
                X.text(ws, f"A{row}", q["name"])
                for c, v in zip("BC", q["v"]):
                    if v is not None and (v or i < n):
                        X.put(ws, f"{c}{row}", v, "num", inp=True)
                if i < n:
                    for c, s in zip("DE", "BC"):
                        if ws[f"{s}{row}"].value is not None:
                            X.put(ws, f"{c}{row}", f"={s}{row}/{s}${t - 1 if s == 'B' and K['warn'] else t}", "pct")
                    if None not in q["v"]:
                        X.put(ws, f"F{row}", f"=C{row}-B{row}", "num")
                        if q["v"][0] > 0:
                            X.put(ws, f"G{row}", f"=C{row}/B{row}-1", "pct")
                    if K["hasop"]:
                        for c, s, v in (("H", "B", q["op"][0]), ("I", "C", q["op"][1])):
                            if v is not None:
                                X.put(ws, f"{c}{row}", v, "num", inp=True)
                                if ws[f"{s}{row}"].value:
                                    X.put(ws, f"{'J' if c == 'H' else 'K'}{row}", f"={c}{row}/{s}{row}", "pct")
            X.put(ws, f"A{t - 1}", "나눈 금액의 합", bold=True)
            X.put(ws, f"A{t}", "손익계산서 매출", bold=True)
            X.put(ws, f"A{t + 1}", "차이 (반올림)")
            for c, v in zip("BC", r["rev"]):
                if v is not None and any(ws[f"{c}{q}"].value is not None for q in range(a, a + n)):
                    X.put(ws, f"{c}{t - 1}", f"=SUM({c}{a}:{c}{a + n + 1})", "num", bold=True)
                    X.put(ws, f"{c}{t}", v, "num", bold=True, inp=True)
                    X.put(ws, f"{c}{t + 1}", f"={c}{t - 1}-{c}{t}", "num")
            for i, s in enumerate(([K["warn"]] if K["warn"] else []) + K["memo"]):
                X.text(ws, f"A{t + 3 + i}", "· " + s, color="6B6C65", size=9)
    return X.bytes(), kfin.fname("부문별매출", name)


def criteria():
    return {"how": ["주석 제목에 '부문'이 있거나 매출·수익·고객과의 계약으로 시작하는 주석의 표만 봅니다.",
                    "나눈 금액(합계·소계는 빼고, 내부거래·연결조정은 넣어서)의 합이 손익계산서의 당기 또는 전기 매출과 맞는 표만 씁니다. 맞는 정도는 표 단위로 줄마다 1까지입니다 (반올림).",
                    "표가 당기인지 전기인지는 합이 어느 쪽 매출과 맞는지로 정하고, 표에 적힌 '당기'·'전기'와 어긋나면 쓰지 않습니다.",
                    "당기 표는 맞는데 같은 주석의 전기 짝 표만 합이 다르면, 얼마나 다른지 적고 그 표를 보여 줍니다 (전기 손익계산서를 다시 작성한 회사에서 흔합니다).",
                    "합계 칸은 매출과 맞는데 적힌 항목의 합이 모자라는 표는, 합계에서 뺀 금액을 '이름 없이 남은 금액'으로 따로 적습니다 (큰 품목만 적는 회사).",
                    "맞는 표가 없으면 '읽지 못함'이라 적고 가장 가까운 표의 차이만 알립니다. 차이를 '기타'로 채우지 않습니다.",
                    "부문 이익은 같은 표에 줄이 있을 때만 옮깁니다. 합이 손익계산서 영업이익과 다르면 그렇게 적습니다.",
                    "주요 고객별 매출 표는 넣지 않습니다 (한 곳이 매출의 10% 이상인 곳만 적은 표라 합이 매출이 아님)."],
            "read": "DART 사업보고서 원문 1건 (연결 주석, 연결이 없으면 별도) — 공시 목록·기업개황까지 3회 조회. '앞 두 해 더 보기'는 1건 더.",
            "skip": ["부문 구분이 바뀐 해를 같은 기준으로 다시 나누는 일 (이름이 같은 부문만 잇습니다)", "사업보고서 '사업의 내용'의 매출 비중 표 (감사받지 않은 숫자)", "분기·반기보고서"]}


def route(method, path, q, body):
    if path == "/api/segment/rules":
        return 200, criteria(), JSON, None
    if method != "POST":
        return 404, {"error": "not found"}, JSON, None
    st = json.loads(body or "{}")
    cc = str(st.get("corp_code") or "")
    if not re.fullmatch(r"\d{8}", cc):
        raise ValueError("회사를 먼저 찾아 주세요.")
    if path == "/api/segment/run":
        return 200, run(cc, 2 if st.get("back") else 0), JSON, None
    if path == "/api/segment/xlsx":
        data, name = xlsx(cc, [0, 2] if st.get("back") else [0])
        return 200, data, XLSX, {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"}
    return 404, {"error": "not found"}, JSON, None
