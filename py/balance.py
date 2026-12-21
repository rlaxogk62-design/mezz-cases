"""파생상품 장부 점검 — 공시만으로 계산한 CB·BW·EB 파생상품 공정가치를 재무상태표의 파생상품 금액과 맞대 본다.

한 회사의 정기보고서 하나(분기·반기·사업보고서)에서
  ① 재무상태표의 파생상품부채·파생상품자산 (별도 재무상태표, 없으면 연결. 줄이 없으면 주석 금액)
  ② '미상환 사채 발행현황' 표의 회차별 잔액 (보고기간 말)
  ③ 주석에서 전환권을 자본으로 봤는지 부채로 봤는지, 파생상품 내역(회차별·종류별), 회차별 사채 금액
을 읽는다. 그다음 보고기간 말 주가·변동성·금리로 회차마다 계산해 합계를 ①과 비교한다.

파생상품부채(사채권자 권리) = 조기상환청구권(Put) + 전환권(부채로 분류한 회차만)
파생상품자산(회사 권리)     = 매도청구권(Call)
"""
import datetime as dt
import re

import dart
import engine
import notes
import screen

_TITLE = re.compile(r"요약(?:연결|별도)?재무정보|연결(?:요약|중간|반기|분기|기말|기|별도)*재무상태표|재무상태표")
_UNIT_RE = re.compile(r"단위\s*[:：]?\s*(백만\s*원|천\s*원|억\s*원|원|[A-Z]{3}|천\s*달러|달러|천\s*위안|백만\s*위안|위안|엔)")
_UNIT_K = {"원": 1, "천원": 1e3, "백만원": 1e6, "억원": 1e8, "KRW": 1}
_HEAD = re.compile(r"제\s*\d+|당\s*(?:기|분기|반기|3분기)|전\s*기|20\d\d|기\s*말|분기말|반기말")
_MONEY = re.compile(r"^[(\-△▲]?\s*([\d,]+(?:\.\d+)?)\s*\)?$")


def _money(t):
    """'(1,234)'·'△1,234' → 숫자, '-' → 0, 빈칸·글자 → None."""
    t = re.sub(r"\s", "", t or "")
    if t in ("-", "–", "―"):
        return 0.0
    m = _MONEY.match(t)
    if not m or not re.search(r"\d", m.group(1)):
        return None
    v = float(m.group(1).replace(",", ""))
    return -v if t[0] in "(-△▲" else v


def _norm(label):
    """과목 이름 다듬기: 공백·주석 번호·머리 번호를 뺀다 ('Ⅲ. 유동파생상품부채 (주4,5)' → '유동파생상품부채')."""
    s = re.sub(r"\s", "", label or "")
    s = re.sub(r"[(\[](?:주석?|註|\*)[^)\]]*[)\]]", "", s)
    s = re.sub(r"^[·ㆍ•\-–∙*]+", "", s)
    s = re.sub(r"^(?:\(?\d{1,2}\)|\d{1,2}\.|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅰⅱⅲⅳⅴ]+\.?|[IVX]{1,4}\.|[가-하]\.)", "", s)
    return s.strip("·ㆍ.")


def _strip(x):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x.replace("&cr;", " ")))


def _colpos(cells):
    """행의 칸마다 (시작 열, 끝 열) — 병합 칸(COLSPAN)을 펼친 위치."""
    out, p = [], 0
    for c in cells:
        out.append((p, p + c["span"] - 1))
        p += c["span"]
    return out


def _amount_columns(rows):
    """머리 행에서 당기말·전기말 열의 위치 [(시작, 끝, 이름)] (왼쪽이 당기말)."""
    for r in rows[:4]:
        cols = [(a, b, c["t"].strip()) for (a, b), c in list(zip(_colpos(r), r))[1:] if _HEAD.search(c["t"]) and len(c["t"]) < 60]
        if cols:
            return cols
    return []


def _sections(labels):
    """행마다 자산·부채·자본 구분 — 아래로 처음 만나는 '자산총계·부채총계·자본총계'가 그 행의 구분."""
    out, cur = [None] * len(labels), None
    for i in range(len(labels) - 1, -1, -1):
        if re.match(r"(?:부채|자본)(?:와|및|과|ㆍ|·)?(?:자본|부채)", labels[i]):
            cur = None
        else:
            m = re.match(r"(자산|부채|자본)(?:의)?(?:총계|합계|총액)", labels[i])
            if m:
                cur = m.group(1)
        out[i] = cur
    return out


_BARE = ("자산", "부채", "자본")


def _bare_totals(rows, labels):
    """합계 줄을 '총계' 없이 '자산'·'부채'·'자본'이라고만 적은 재무상태표 → 금액이 적힌 그 줄의 이름을 '…총계'로 고친 이름들
    (같은 이름의 머리 줄에는 금액이 없다). 현금 줄이 없는 표 — 주석에 실린 종속기업 요약표 따위 — 는 그대로 둔다."""
    if not any(s.startswith("현금") for s in labels):
        return labels
    return [s + "총계" if s in _BARE and any(_money(c["t"]) for c in r[1:]) else s for r, s in zip(rows, labels)]


def balance_tables(rc):
    """정기보고서 원문의 재무상태표 [{scope: 별도·연결, unit, k, cols, rows, pos}] (요약재무정보 표는 뺀다)."""
    x = dart.document_xml(rc)
    out = []
    for t in notes.xml_tables(rc):
        labels = _bare_totals(t["rows"], [_norm(r[0]["t"]) if r else "" for r in t["rows"]])
        if not (any(re.match(r"자산총계", s) for s in labels) and any(re.match(r"부채총계", s) for s in labels)):
            continue
        before = _strip(x[max(0, t["pos"] - 2500):t["pos"]])
        ts = list(_TITLE.finditer(re.sub(r"\s", "", before)))
        title = ts[-1].group(0) if ts else ""
        if "재무정보" in title or not title:
            continue
        cols = _amount_columns(t["rows"])
        units = _UNIT_RE.findall(before) or _UNIT_RE.findall(" ".join(c["t"] for r in t["rows"][:3] for c in r))
        unit = re.sub(r"\s", "", units[-1]) if units else None
        rows = []
        for r, lab, s in zip(t["rows"], labels, _sections(labels)):
            if not r or not lab:
                continue
            vals = []
            if cols:
                pos = _colpos(r)
                for a, b, _ in cols[:2]:
                    v = None
                    for (p, q), c in zip(pos, r):
                        mv = _money(c["t"]) if p >= a and q <= b and p > 0 else None
                        if mv is not None and (v is None or v == 0):
                            v = mv
                    vals.append(v)
            else:
                vals = [v for v in (_money(c["t"]) for c in r[1:]) if v is not None][:2]
            vals += [None] * (2 - len(vals))
            rows.append({"label": r[0]["t"].strip(), "norm": lab, "section": s, "cur": vals[0], "prior": vals[1]})
        out.append({"scope": "연결" if title.startswith("연결") else "별도", "unit": unit, "k": _UNIT_K.get(unit),
                    "cols": [c[2] for c in cols[:2]], "rows": rows, "pos": t["pos"]})
    return out


_LINES = [
    ("파생상품부채", "부채", re.compile(r"파생")),
    ("공정가치측정부채", "부채", re.compile(r"당기손익.*부채")),
    ("사채", "부채", re.compile(r"전환사채|신주인수권부사채|교환사채|유동성?사채|^사채|사채$")),
    ("우선주부채", "부채", re.compile(r"전환상환우선주|상환전환우선주|상환우선주|전환우선주|종류주식부채")),
    ("파생상품자산", "자산", re.compile(r"파생")),
    ("자본의전환권", "자본", re.compile(r"전환권|신주인수권대가|교환권")),
]


def _drop_parents(xs):
    """상위 과목과 하위 과목이 함께 있으면(상위 = 하위 합) 상위를 뺀다."""
    for x in xs:
        rest = [y for y in xs if y is not x]
        if len(rest) >= 2 and x["cur"] and abs(sum(y["cur"] or 0 for y in rest) - x["cur"]) < 1:
            return rest
    return xs


def _drop_children(rows, xs):
    """사채 순액 줄 바로 아래에 액면·조정 줄이 이어지면(아래 줄들의 합 = 순액) 아래 줄을 뺀다."""
    at = {id(r): i for i, r in enumerate(rows)}
    kids = set()
    for r in xs:
        for n in range(2, 6):
            below = rows[at[id(r)] + 1:at[id(r)] + 1 + n]
            if r["cur"] and len(below) == n and abs(sum(b["cur"] or 0 for b in below) - r["cur"]) < 1:
                kids |= {id(b) for b in below}
                break
    return [r for r in xs if id(r) not in kids]


_CASH_ROW = re.compile(r"현금(?:및|과|$|성)")


def main_table(ts, scope):
    """그 범위(별도·연결)의 진짜 재무상태표 하나. 보고서에는 '재무상태표'라고 적힌 작은 표(요약, 오류를 고치기 전과 뒤, 종속기업 처분)가 같이 있다 —
    당기·전기 칸과 현금 줄이 있는 표 가운데 줄이 가장 많은 것. 그런 표가 없으면 유동자산·유동부채 줄이 있는 첫 표, 그다음 칸이 있는 첫 표."""
    xs = [t for t in ts if t["scope"] == scope]
    real = [t for t in xs if t["cols"] and any(r["section"] == "자산" and r["cur"] and _CASH_ROW.match(r["norm"]) for r in t["rows"])]
    if real:
        return max(real, key=lambda t: len(t["rows"]))
    return (next((t for t in xs if t["cols"] and any(re.match(r"비?유동(?:자산|부채)", r["norm"]) for r in t["rows"])), None)
            or next((t for t in xs if t["cols"]), None) or (xs[0] if xs else None))


def balance_sheet(rc):
    """재무상태표의 파생상품 관련 줄 (원). 별도 재무상태표를 쓰고 없으면 연결을 쓴다.
    → {scope, unit, foreign, cols, lines: {구분: [{label, cur, prior}]}, total: {구분: (당기말, 전기말)}, assets, pos} / 표가 없으면 None"""
    ts = balance_tables(rc)
    if not ts:
        return None
    pick = main_table(ts, "별도") or main_table(ts, "연결")
    kk = pick["k"] or 1
    out = {"scope": pick["scope"], "unit": pick["unit"], "cols": pick["cols"], "pos": pick["pos"], "lines": {}, "total": {},
           "foreign": pick["k"] is None and pick["unit"] is not None}
    for name, sec, pat in _LINES:
        xs = [r for r in pick["rows"] if r["section"] == sec and pat.search(r["norm"]) and (r["cur"] or r["prior"])]
        if name in ("사채", "우선주부채"):
            xs = [r for r in xs if not re.search(r"파생|당기손익|차입", r["norm"])]
        xs = _drop_children(pick["rows"], xs) if name == "사채" else _drop_parents(xs)
        out["lines"][name] = [{"label": r["label"], "cur": None if r["cur"] is None else r["cur"] * kk,
                               "prior": None if r["prior"] is None else r["prior"] * kk} for r in xs]
        out["total"][name] = (sum((r["cur"] or 0) for r in xs) * kk, sum((r["prior"] or 0) for r in xs) * kk)
    asset = next((r for r in pick["rows"] if re.match(r"자산총계", r["norm"])), None)
    out["assets"] = asset["cur"] * kk if asset and asset["cur"] else None
    return out


_NOTE_LAB = {
    "파생상품부채": re.compile(r"^(?:유동성?|비유동성?|기타)*파생(?:상품|금융)?(?:상품)?(?:금융)?부채(?:\((?:비?유동|합계)\))?$"),
    "공정가치측정부채": re.compile(r"^(?:유동성?|비유동성?)*당기손익[-–·]?(?:공정가치)?(?:측정|인식)?(?:항목|지정)?(?:금융)?부채(?:\((?:비?유동|합계)\))?$"),
    "파생상품자산": re.compile(r"^(?:유동성?|비유동성?|기타)*파생(?:상품|금융)?(?:상품)?(?:금융)?자산(?:\((?:비?유동|합계)\))?$"),
}


def _table_unit(x, t):
    """표의 금액 단위: 표 첫 줄들의 '(단위 : 천원)' → 표 바로 앞 글."""
    u = _UNIT_RE.findall(" ".join(c["t"] for r in t["rows"][:2] for c in r))
    if not u:
        u = _UNIT_RE.findall(_strip(x[max(0, t["pos"] - 900):t["pos"]]))[-1:]
    return _UNIT_K.get(re.sub(r"\s", "", u[-1])) if u else None


def _is_prior(x, t):
    """전기말 표인가 (표 바로 앞 제목이나 머리칸이 '전기말')."""
    before = re.sub(r"\s", "", _strip(x[max(0, t["pos"] - 500):t["pos"]]))[-120:]
    heads = re.sub(r"\s", "", " ".join(c["t"] for c in (t["rows"][0] if t["rows"] else [])))
    return bool(re.search(r"전(?:기|분기|반기)말?[^가-힣]{0,30}(?:단위[:：]?(?:원|천원|백만원)\)?)?[^가-힣]{0,10}$", before)
                or re.match(r"(?:구분)?전(?:기|분기|반기)말", heads) and "당" not in heads)


def note_amount(rc, name, after=0):
    """주석의 '파생상품부채' 같은 과목의 당기말 합계 (원): 범주별·서열체계 표에 가장 많이 나온 값.
    '당기말 | 전기말' 비교표를 더 믿고, 변동표(기초→기말)와 전기말 표는 뺀다. → (금액, 과목) 또는 None"""
    x = dart.document_xml(rc)
    pat = _NOTE_LAB[name]
    seen = {}
    for t in notes.xml_tables(rc):
        if t["pos"] < after:
            continue
        heads = re.sub(r"\s", "", " ".join(c["t"] for r in t["rows"][:2] for c in r))
        if re.search(r"기초|기중|전환등|취득|발행일|이자율|평가손익|상각", heads) or _is_prior(x, t):
            continue
        w = 3 if re.search(r"당(?:분기|반기|기)말", heads) and re.search(r"전기말", heads) else 1
        k = None
        for r in t["rows"]:
            if not r or len(r) < 2 or not pat.match(re.sub(r"\s|\((?:주|\*)[^)]*\)", "", r[0]["t"])):
                continue
            am = [v for v in (_money(c["t"]) for c in r[1:]) if v is not None]
            if not am:
                continue
            k = k or _table_unit(x, t) or 1
            level = re.search(r"수준", heads)
            v = (am[-1] if level else next((a for a in am if a), 0) if w == 1 else am[0]) * k
            if v >= 0:
                z = seen.setdefault(round(v, -3), [0, v, r[0]["t"].strip()])
                z[0] += w
    if not seen:
        return None
    _, v, lab = max(seen.values(), key=lambda z: (z[0], z[1]))
    return v, lab


_CONV_W = r"전환권|전환청구권|교환권|교환청구권|신주인수권(?!부)|지분전환"
_PUT_W = r"조기상환|상환청구권|상환권|풋\s*옵션|[Pp]ut"
_CALL_W = r"매도청구권|콜\s*옵션|[Cc]all|매수청구권"
_BRK = re.compile(rf"파생|{_CONV_W}|{_PUT_W}|{_CALL_W}|선도|스왑|선물")
_BRK_NOT = re.compile(r"합\s*계|소\s*계|^계$|손익|이익|손실|처분|거래|환입|증가|감소|행사|조정|할증|장부금액|액면|발행가")
_SEQ = re.compile(r"제?\s*(\d{1,3})\s*(?:회|차)")


def _brk_row(label):
    """주석 내역 한 줄이 무엇인지: 회차 · 전환권/Put/Call 여부 · 우선주(RCPS) · 사채와 무관한 파생."""
    s = re.sub(r"\s", "", label)
    bond = re.search(r"사채|CB|BW|EB", s) or re.search(_CONV_W, s) or "조기상환" in s
    m = _SEQ.search(label)
    out = {"label": label[:60], "seq": m.group(1).lstrip("0") if m else None, "conv": bool(re.search(_CONV_W, s)),
           "put": bool(re.search(_PUT_W, s)), "call": bool(re.search(_CALL_W, s)), "pref": "우선주" in s or "RCPS" in s.upper()}
    out["other"] = not out["pref"] and not m and bool(re.search(r"선도|스왑|선물|통화|환율", s) or
                                                      (re.search(r"풋옵션|콜옵션|[Pp]ut-?[Oo]ption|[Cc]all-?[Oo]ption|주식", s) and not bond))
    return out


def breakdown(rc, after, target, asset=False):
    """재무상태표 파생상품 금액의 내역: 주석 표에서 (같은 열의 줄 합계 × 단위)가 그 금액과 같은 표를 찾는다.
    합계가 맞는 표만 쓰므로 전기말·변동 열이나 단위를 잘못 읽을 일이 없다. → [{label, amount, seq, conv, put, call, pref, other}]"""
    if not target or target <= 0:
        return []
    best = []
    for t in notes.xml_tables(rc):
        if t["pos"] < after:
            continue
        rows, head = [], ""
        for r in t["rows"]:
            n0 = next((i for i, c in enumerate(r) if _money(c["t"]) is not None), len(r))
            label = " ".join(c["t"].strip() for c in r[:n0] if c["t"].strip())
            am = [v for v in (_money(c["t"]) for c in r) if v is not None]
            if not am:
                head = label if label else head
                continue
            lab = re.sub(r"\s", "", label)
            if not lab or not _BRK.search(lab) or _BRK_NOT.search(lab) or len(lab) > 70:
                continue
            if ("부채" in lab) if asset else ("자산" in lab):
                continue
            rows.append((label, am))
        if not rows:
            continue
        for call in ((None,) if asset else (None, False)):
            rs = [z for z in rows if call is None or not re.search(_CALL_W, z[0])]
            for j in range(1, 7):
                xs = [(lab, am[-j]) for lab, am in rs if len(am) >= j and am[-j]]
                s = sum(v for _, v in xs)
                if not xs or s <= 0:
                    continue
                k = next((k for k in (1, 1e3, 1e6) if abs(s * k - target) <= max(target * 1e-5, k * (len(xs) + 1))), None)
                if not k:
                    continue
                got = [dict(_brk_row(lab), amount=v * k) for lab, v in xs]
                info = sum(1 for g in got if g["seq"] or g["conv"] or g["put"] or g["call"] or g["pref"] or g["other"])
                score = (info, sum(1 for g in got if g["seq"]))
                if info and (not best or score > best[0]):
                    best = (score, got)
    return best[1] if best else []


_FOOT = re.compile(r"\(\s*(?:주석?|註|\*)\s*[\d,~\-\s]*\)|\*+\s*\d*\s*$")


def _nofoot(t):
    return _FOOT.sub("", t or "")


def outstanding(rc):
    """'미상환 전환사채·신주인수권부사채 발행현황' 표준 표 → [{kind, seq, issue, maturity, face, balance, price, shares, name, unit, unread, raw_balance}] (원).
    unit = 표의 금액 단위 (단위 글이 없으면 None — 이때 face·balance는 표에 적힌 수 그대로이니 원으로 쓰지 말 것).
    unread = 잔액 칸에 숫자가 있는데 읽지 못함 (balance 0으로 둠). 금액 뒤 각주 표시 '(주1)'은 떼고 읽는다."""
    x = dart.document_xml(rc)
    out, seen = [], set()
    for t in notes.xml_tables(rc):
        for pre in ("CB", "BW", "EB"):
            rows = [r for r in t["rows"] if any(c["code"] == pre + "_SEQ" for c in r)]
            if not rows:
                continue
            unit = _table_unit(x, t)
            k = unit or 1
            for r in rows:
                g = {c["code"][len(pre) + 1:]: c["t"].strip() for c in r if c["code"] and c["code"].startswith(pre + "_")}
                seq = re.sub(r"\D", "", g.get("SEQ") or "").lstrip("0")
                iss = dart.kdate(g.get("DT") or "")
                if not seq or not iss:
                    continue
                name = g.get("KND") or ""
                kind = "EB" if "교환" in name else ("BW" if "신주인수권" in name or pre == "BW" else pre)
                amt = lambda c: (_money(_nofoot(g.get(c))) or 0)
                if (kind, seq, iss) in seen:
                    continue
                seen.add((kind, seq, iss))
                raw = (g.get("AMN") or "").strip()
                out.append({"kind": kind, "seq": seq, "name": name, "issue": iss, "maturity": dart.kdate(g.get("FDT") or ""),
                            "face": amt("EN") * k, "balance": amt("AMN") * k, "price": amt("PR") or None, "shares": amt("CN") or None,
                            "unit": unit, "unread": bool(re.search(r"\d", raw)) and _money(_nofoot(raw)) is None, "raw_balance": raw})
    return out


_KIND_W = (("BW", re.compile(r"신주인수권부|BW")), ("EB", re.compile(r"교환\s*사채|EB")), ("CB", re.compile(r"전환\s*사채|CB")))
_SUM_W = re.compile(r"합\s*계|소\s*계|차감|장부\s*(?:금액|가액)|^\s*계\s*$|총\s*계|잔\s*액")
_FACE_W = re.compile(r"액면|권면|발행\s*(?:금액|가액)|사채\s*금액")


def _kind_in(s):
    return next((k for k, p in _KIND_W if p.search(s)), None)


def _col_head(rows, p):
    """열 p 위의 머리 글자 (첫 3줄, 금액이 아닌 칸)."""
    out = []
    for r in rows[:3]:
        for (a, b), c in zip(_colpos(r), r):
            if a <= p <= b and _money(c["t"]) is None and c["t"].strip():
                out.append(re.sub(r"\s", "", c["t"]))
    return " ".join(out)


def _bond_rows(t, k0, targets, totals):
    """회차가 줄에 있는 표 → [(맞춘 방식 점수, 빠짐없음, {(상품, 회차): 원}, 단위)]."""
    rows, out = [], []
    for r in t["rows"]:
        pos = _colpos(r)
        n0 = next((i for i, c in enumerate(r) if _money(c["t"]) is not None), len(r))
        label = " ".join(c["t"].strip() for c in r[:n0] if c["t"].strip())
        rows.append((label, {p[0]: _money(c["t"]) for p, c in zip(pos, r) if _money(c["t"]) is not None}))
    cols = sorted({p for lab, am in rows if _SEQ.search(lab) for p in am})
    for n, p in enumerate(cols):
        head = _col_head(t["rows"], p)
        if re.search(r"전(?:기|분기|반기)", head) and "당" not in head:
            continue
        xs = [(lab, am[p]) for lab, am in rows if p in am]
        first = next(i for i, (lab, _) in enumerate(xs) if _SEQ.search(lab))
        run, total, full, got = 0.0, None, False, {}
        for lab, v in xs[first:]:
            m = _SEQ.search(lab)
            if not m and _SUM_W.search(lab):
                if abs(run - v) <= max(2, abs(v) * 1e-5):
                    total, full = v, True
                continue
            if full and not m:
                break
            run += v
            if m:
                key = (_kind_in(lab), m.group(1).lstrip("0"))
                got[key] = got.get(key, 0.0) + v
        if not got:
            continue
        for k in ([k0] if k0 else []) + [z for z in (1, 1e3, 1e6) if z != k0]:
            hit = any(abs(v * k - g) <= max(k * 1.5, g * 1e-6) for _, v in xs for g in targets if g)
            whole = any(abs(run * k - g) <= max(k * (len(xs) + 1), g * 1e-6) for g in targets if g)
            if hit or whole:
                tot = any(abs(v * k - g) <= max(k * (len(xs) + 1), g * 1e-6) for v in [z for _, z in xs] + [run] for g in totals)
                out.append((3 if hit and (full or whole) else 2, (full or whole) and tot, {a: b * k for a, b in got.items()}, k))
                break
        else:
            if full and total and k0 and ("당" in head or (n == 0 and not head)):
                out.append((1, False, {a: b * k0 for a, b in got.items()}, k0))
    return out


def _bond_cols(t, k0, targets, totals):
    """회차가 머리 열에 있는 표 (줄: 액면금액 · 전환권조정 · 장부금액)."""
    head = {}
    for r in t["rows"][:3]:
        for (a, b), c in zip(_colpos(r), r):
            m = _SEQ.search(c["t"])
            if m and a > 0 and _money(c["t"]) is None:
                head[a] = (_kind_in(c["t"]), m.group(1).lstrip("0"))
    if not head:
        return []
    face, out = {}, []
    for r in t["rows"]:
        lab = r[0]["t"].strip() if r else ""
        am = {p[0]: _money(c["t"]) for p, c in zip(_colpos(r), r)}
        vals = {head[p]: am.get(p) or 0.0 for p in head if am.get(p) is not None}
        if not vals:
            continue
        if _FACE_W.search(lab) and not face:
            face = vals
        s = sum(vals.values())
        for k in ([k0] if k0 else []) + [z for z in (1, 1e3, 1e6) if z != k0]:
            if s and _SUM_W.search(lab) and any(abs(s * k - g) <= max(k * (len(vals) + 1), g * 1e-6) for g in targets if g):
                use = face or vals
                out.append((3, any(abs(s * k - g) <= max(k * (len(vals) + 1), g * 1e-6) for g in totals), {a: b * k for a, b in use.items()}, k))
                break
    return out


def bond_table(rc, after, lines):
    """주석의 회차별 사채 표 (당기말, 원). 합계가 재무상태표 사채 금액과 같은 열만 쓰고, 재무상태표에 사채 줄이 없으면 줄 합계가 표 안의 합계와 맞는 당기말 열을 쓴다.
    → {상품: {"rows": {회차: 금액(액면 또는 장부)}, "full": 빠짐없이 적힌 표인지}} — 못 찾으면 {}"""
    x = dart.document_xml(rc)
    cur = [z["cur"] for z in lines if z["cur"]]
    totals = {sum(cur)} if cur else set()
    for kind, pat in _KIND_W:
        s = sum(z["cur"] for z in lines if z["cur"] and pat.search(z["label"]))
        if s:
            totals.add(s)
    targets = set(cur) | totals
    best = {}
    for t in notes.xml_tables(rc):
        if t["pos"] < after or not t["rows"]:
            continue
        txt = " ".join(c["t"] for r in t["rows"] for c in r)
        if not _SEQ.search(txt) or re.search(r"권면\(전자등록\)총액|전환가능주식수|자금사용|담보|조달금액", txt):
            continue
        before = _strip(x[max(0, t["pos"] - 600):t["pos"]])[-260:]
        if not (_kind_in(txt) or _kind_in(before)) or _is_prior(x, t):
            continue
        tk = _kind_in(txt) or _kind_in(before)
        k0 = _table_unit(x, t)
        for score, full, got, k in _bond_rows(t, k0, targets, totals) + _bond_cols(t, k0, targets, totals):
            if re.search(r"당기손익|기타포괄|지분증권|취득원가", txt):
                continue
            by = {}
            for (kind, seq), v in got.items():
                by.setdefault(kind or tk, {})[seq] = v
            for kind, xs in by.items():
                key = (score, full, len(xs))
                if kind not in best or key > best[kind][0]:
                    best[kind] = (key, {"rows": xs, "full": full, "score": score, "k": k})
    return {k: v for k, (_, v) in best.items()}


_GRADE = re.compile(r"^(AAA|AA|A|BBB|BB|B|CCC|CC|C|D)([+\-0]?)$")
_AGENCY = re.compile(r"이크레더블|디앤비|기업데이터|평가데이터|평가정보|(?:한국|나이스)신용평가|한국기업평가|서울평가|NICE|나이스", re.I)
_ANYDATE = re.compile(r"(20\d\d)\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})")


def report_rating(rc, upto=None):
    """정기보고서 ‘신용평가’ 표의 가장 최근 회사 신용등급 → {date, grade, agency} 또는 None.
    등급 뜻풀이 표(AAA … D)는 날짜와 평가회사가 없어 걸러지고, 보고서 제출 뒤 날짜(유효기간 끝)는 쓰지 않는다. upto 이전 등급이 있으면 그중 최근 것."""
    filed = dart._iso(rc[:8])
    best = old = None
    for t in notes.xml_tables(rc):
        if len(t["rows"]) > 60:
            continue
        txt = " ".join(c["t"] for r in t["rows"] for c in r)
        if not re.search(r"신용|평가", txt) or re.search(r"회사채|기업어음|전자단기사채", txt[:400]):
            continue
        for r in t["rows"]:
            cells = [c["t"].strip() for c in r]
            g = next((m for m in (_GRADE.match(re.sub(r"\s", "", c).upper()) for c in cells) if m), None)
            ag = next((c for c in cells if _AGENCY.search(c) and not _GRADE.match(c)), None)
            ds = ["%s-%02d-%02d" % (a, int(b), int(d)) for a, b, d in _ANYDATE.findall(" ".join(cells)) if 1 <= int(b) <= 12 and 1 <= int(d) <= 31]
            ds = [d for d in ds if d <= filed]
            if not g or not ag or not ds:
                continue
            key = (max(ds), bool(re.search(r"나이스|NICE", ag, re.I)))
            z = (key, {"date": max(ds), "grade": g.group(0), "agency": re.sub(r"\s*\(.*?\)\s*|주식회사|㈜", " ", ag).strip()[:20]})
            if best is None or key > best[0]:
                best = z
            if upto and max(ds) <= upto and (old is None or key > old[0]):
                old = z
    return (old or best)[1] if best else None


_RIGHT = r"(?:전환권|전환청구권|신주인수권(?!부)|교환권|지분전환(?:옵션|권)|전환옵션)"
_SENT = re.compile(r"[^.。]{0,160}" + _RIGHT + r"[^.。]{0,160}(?:분류|인식|회계\s*처리|계상|표시|분리)[^.。]{0,40}")
_CLS = re.compile(r"(?P<eq>자본\s*(?:으로|항목|요소|잉여금|조정)|지분\s*상품(?:으로|의)?|기타\s*자본)|"
                  r"(?P<li>파생\s*(?:상품|금융)?\s*(?:금융)?\s*(?:상품)?\s*부채|(?<!유동)부채로|파생\s*(?:금융)?\s*상품으로|당기손익[^.。]{0,20}부채|내재\s*파생\s*상품|별도의\s*파생)")
_NEG = re.compile(r"충족하지|해당하지|해당되지|아니|않|못하")
_SKIP_SENT = re.compile(r"판단[,이을에은 ]|검토가\s*필요|주식\s*선택권|유동\s*부채로\s*(?:분류|재분류|계상)|현금\s*유입|현금\s*유출")


def _class_of(s):
    """문장에서 전환권 낱말 뒤 가장 가까운 '자본·부채' 낱말로 분류를 정한다 ('자본요소에 해당하지 않으므로'는 건너뛴다)."""
    rights = list(re.finditer(_RIGHT, s))
    for i, r in enumerate(rights):
        end = rights[i + 1].start() if i + 1 < len(rights) else len(s)
        seg = s[r.end():]
        for c in _CLS.finditer(seg):
            if r.end() + c.start() > end and not re.match(r"[\s,·및과와()]{0,6}$", s[r.end():end]):
                break
            if c.start() > 110:
                break
            after = seg[c.end():c.end() + 28]
            if c.group("eq"):
                if _NEG.search(after):
                    continue
                return "자본", r.start()
            return "부채", r.start()
    return None, None


def conv_sentences(rc, after=0):
    """주석에서 전환권(신주인수권·교환권)을 자본·부채 중 무엇으로 봤는지 적은 문장
    → [{class: 부채·자본, seqs: [회차], pref: 우선주 문장인지, text}]"""
    x = _strip(dart.document_xml(rc)[after:])
    out, seen = [], set()
    for m in _SENT.finditer(x):
        s = m.group(0).strip()
        cls, at = _class_of(s)
        if not cls:
            continue
        tail = s[max(0, at - 60):]
        if _SKIP_SENT.search(tail) or len(re.findall(r"\d{1,3}(?:,\d{3})+", tail)) >= 4:
            continue
        key = re.sub(r"\W", "", tail)[:60]
        if key in seen:
            continue
        seen.add(key)
        out.append({"class": cls, "seqs": sorted({z.lstrip("0") for z in re.findall(r"제?\s*(\d{1,2})\s*(?:회|차)", tail)}),
                    "pref": "우선주" in tail and "사채" not in tail, "text": tail[:240]})
    return out


def equity_rows(rc, after=0):
    """주석의 자본 내역 표에 남은 '전환권대가·신주인수권대가·교환권대가' (당기말 금액, 원) → [{label, amount}]"""
    x = dart.document_xml(rc)
    out = []
    for t in notes.xml_tables(rc):
        if t["pos"] < after:
            continue
        labs = " ".join(re.sub(r"\s", "", r[0]["t"]) for r in t["rows"] if r)
        if not re.search(r"자기주식|주식선택권|기타자본|주식발행초과금|자본잉여금|감자차익|주식매수선택권", labs) or _is_prior(x, t):
            continue
        for r in t["rows"]:
            lab = re.sub(r"\s|\([^)]*\)", "", r[0]["t"]) if r else ""
            if re.match(r"^[\-·]*(?:기타)?(?:전환권|신주인수권|교환권)(?:대가)?$", lab):
                am = [v for v in (_money(c["t"]) for c in r[1:]) if v is not None]
                if am and am[0] > 0:
                    out.append({"label": r[0]["t"].strip(), "amount": am[0] * (_table_unit(x, t) or 1)})
    return out


_EQ_WORD = {"CB": "전환", "BW": "신주인수", "EB": "교환"}


def classify(seq, refix, book, kind="CB"):
    """회차의 전환권을 부채로 볼지 자본으로 볼지 → (부채·자본, 근거). 근거가 구체적인 것부터 본다."""
    brk, ss = book["liab_rows"], [s for s in book["sents"] if not s["pref"]]

    def rows(xs, how):
        if any(b["conv"] for b in xs):
            return "부채", how + " “" + next(b["label"] for b in xs if b["conv"])[:34] + "”"
        if xs and any(b["put"] for b in xs):
            return "자본", how + "에 조기상환권만 있음 “" + next(b["label"] for b in xs if b["put"])[:34] + "”"

    def sents(xs, how):
        if xs and len({s["class"] for s in xs}) == 1:
            return xs[0]["class"], how + " “" + _quote(xs[0]["text"]) + "”"

    got = (rows([b for b in brk if b["seq"] == seq], f"주석 내역(제{seq}회)")
           or sents([s for s in ss if seq in s["seqs"]], f"주석 문장(제{seq}회)")
           or sents([s for s in ss if not s["seqs"]], "주석 문장")
           or rows([b for b in brk if not b["seq"] and not b["pref"] and not b["other"]], "주석 내역"))
    if got:
        return got
    eqs = [r["label"] for r in book["equity_rows"] + [z for z in book["sheet"]["lines"]["자본의전환권"] if z["cur"]] if _EQ_WORD.get(kind, "전환") in r["label"]]
    if eqs:
        return "자본", "자본에 ‘" + eqs[0] + "’ 금액이 있음"
    if refix and refix != "일반":
        return "부채", "전환가 조정(리픽싱)이 있어 부채로 봄 (주석 문장 없음)"
    return "자본", "주가에 따른 전환가 조정이 없어 자본으로 봄 (주석 문장 없음)"


def _quote(s):
    m = re.search(_RIGHT, s)
    a = max(0, (m.start() if m else 0) - 12)
    return s[a:a + 70].strip()


_VOL = re.compile(r"(?<!금리)(?<!금리 )(?<!이자율)(?<!이자율 )변동성(?:\([^)]*\))?[^0-9%]{0,25}?(\d{1,3}(?:\.\d+)?)\s*%(?:\s*[~∼～–-]\s*(\d{1,3}(?:\.\d+)?)\s*%)?")
_RDN = re.compile(r"(?:(?<!무)위험\s*(?:이자율|할인율|조정할인율)|할인율|신용\s*위험[^0-9%]{0,8})(?:\([^)]*\))?[^0-9%]{0,25}?(\d{1,2}(?:\.\d+)?)\s*%(?:\s*[~∼～–-]\s*(\d{1,2}(?:\.\d+)?)\s*%)?")
_RFN = re.compile(r"무위험[^0-9%]{0,25}?(\d{1,2}(?:\.\d+)?)\s*%(?:\s*[~∼～–-]\s*(\d{1,2}(?:\.\d+)?)\s*%)?")


def note_assumptions(rc, after=0):
    """주석의 파생상품 평가 가정(변동성·할인율·무위험, %) — 전환·교환·신주인수권 파생 줄만. → {변동성: (낮음, 높음), …}"""
    x = dart.document_xml(rc)
    out = {}
    for t in notes.xml_tables(rc):
        if t["pos"] < after or _is_prior(x, t):
            continue
        txt = " ".join(c["t"] for r in t["rows"] for c in r)
        if "변동성" not in txt or not re.search(r"파생|전환권|교환권|신주인수권|조기상환", txt) or re.search(r"기대권리소멸|부여일|기대행사기간", txt):
            continue
        block = re.search(r"파생|전환권|교환권|신주인수권|조기상환|내재", _strip(x[max(0, t["pos"] - 900):t["pos"]])[-300:]) is not None
        for r in t["rows"]:
            cells = [c["t"].strip() for c in r]
            lab = cells[0] if cells else ""
            if len(cells) >= 3 and any((_money(c) or 0) >= 1000 or "모형" in c or "이항" in c for c in cells[1:]):
                block = bool(re.search(r"파생.{0,4}부채|전환권|교환권|신주인수권|조기상환|내재파생|전환사채|당기손익.{0,14}부채", re.sub(r"\s", "", lab)))
            line = " ".join(cells)
            if not block or re.search(r"증가|감소|상승|하락|민감도|10\s*%씩|\+\s*/|±", line):
                continue
            for key, pat in (("변동성", _VOL), ("할인율", _RDN), ("무위험", _RFN)):
                m = pat.search(line)
                if m and key not in out:
                    a, b = float(m.group(1)), float(m.group(2) or m.group(1))
                    if (key == "변동성" and 5 <= a <= 250) or (key != "변동성" and 0.3 <= a <= 45):
                        out[key] = (min(a, b), max(a, b))
        if "변동성" in out:
            break
    return out


_DAY1 = re.compile(r"거래일\s*손익|최초\s*인식\s*시점\s*손익|이연\s*(?:거래일|평가)?\s*손익|손실\s*이연|이연\s*손실|Day\s*1", re.I)


def book_side(rc, period=None):
    """장부 쪽 자료 한 번에: 재무상태표 금액 + 주석 내역 + 전환권 분류 근거 + 가정."""
    sheet = balance_sheet(rc)
    if not sheet:
        raise ValueError("이 보고서에서 재무상태표를 찾지 못했습니다.")
    after = sheet["pos"]
    out = {"sheet": sheet, "scope": sheet["scope"], "foreign": sheet["foreign"], "unit": sheet["unit"]}

    def amount(names):
        for nm in names:
            if sheet["lines"][nm]:
                c, p = sheet["total"][nm]
                return {"name": nm, "cur": c, "prior": p, "lines": sheet["lines"][nm], "src": "재무상태표"}
        for nm in names:
            z = note_amount(rc, nm, after)
            if z and z[0] > 0:
                return {"name": nm, "cur": z[0], "prior": None, "lines": [{"label": z[1], "cur": z[0], "prior": None}], "src": "주석"}
        return {"name": names[0], "cur": 0.0, "prior": None, "lines": [], "src": "없음"}

    out["liab"] = amount(("파생상품부채", "공정가치측정부채"))
    out["asset"] = amount(("파생상품자산",))
    out["liab_rows"] = breakdown(rc, after, out["liab"]["cur"])
    out["asset_rows"] = breakdown(rc, after, out["asset"]["cur"], asset=True)
    out["sents"] = conv_sentences(rc, after)
    out["equity_rows"] = equity_rows(rc, after)
    out["assume"] = note_assumptions(rc, after)
    out["day1"] = bool(_DAY1.search(_strip(dart.document_xml(rc)[after:])))
    out["bond"] = sheet["total"]["사채"][0]
    out["pref"] = sheet["total"]["우선주부채"][0]
    out["fvpl"] = sheet["total"]["공정가치측정부채"][0]
    out["bonds"] = bond_table(rc, after, sheet["lines"]["사채"])
    out["rating"] = report_rating(rc, period)
    out["whole_line"] = out["liab"]["name"] == "공정가치측정부채" and out["liab"]["cur"] > 0
    return out


GAP_OK = 0.15
SMALL = 5e7
RD_SHIFT = 5.0
VOL_SHIFT = 0.10
PERPETUAL = 15
GONE = ("잔액 0", "기준일 뒤 발행", "만기 지남", "주석 사채 표에 없음")


def reports(corp_code, items=None):
    """고를 수 있는 정기보고서 (기준일마다 최신 정정본 하나, 최신순)."""
    items = items if items is not None else screen._memo(("disc", corp_code), lambda: dart.disclosures(corp_code), ttl=1800)
    best = {}
    for r in notes.periodic_reports(items):
        if r["type"] == "감사보고서":
            continue
        if r["period"] not in best or r["rcept_no"] > best[r["period"]]["rcept_no"]:
            best[r["period"]] = r
    return sorted(best.values(), key=lambda r: r["period"], reverse=True)


def _days(a, b):
    try:
        return abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days)
    except Exception:
        return 9999


def _candidates(corp, per, rc, bonds):
    """보고기간 말에 남아 있던 회차: 미상환 표의 회차. 표가 아예 없는 보고서만 발행공시 중 만기가 남은 회차를 쓴다.
    → [{it: 발행공시 또는 None, row: 미상환 표 줄 또는 None, kind, seq}], 미상환 표, 뺀 회차 이름"""
    allx = screen._memo(("cb_list", corp["corp_code"]), lambda: dart.cb_list(corp["corp_code"]), ttl=1800)
    groups = {}
    for it in allx:
        groups.setdefault((it["kind"], re.sub(r"\D", "", it["bd_tm"] or "").lstrip("0") or it["rcept_no"]), []).append(it)
    table = outstanding(rc)
    out, used, dropped = [], set(), []
    for row in table:
        used.add((row["kind"], row["seq"]))
        if not row["balance"]:
            continue
        pool = []
        for (kind, seq), xs in groups.items():
            for it in xs if seq == row["seq"] else ():
                pay = dart.kdate((it["raw"] or {}).get("pymd") or "") or dart.kdate(it.get("bddd") or "")
                if kind == row["kind"] or not pay or _days(pay, row["issue"]) <= 60:
                    pool.append((kind == row["kind"], _days(pay, row["issue"]) if pay else 9999, it))
        it = None
        if pool:
            same = [z for z in pool if z[0]] or pool
            near = [z for z in same if z[1] <= 120] or same
            it = max((z[2] for z in near), key=lambda z: z["rcept_no"])
        kind = it["kind"] if it else row["kind"]
        used.add((kind, row["seq"]))
        out.append({"it": it, "row": row, "kind": kind, "seq": row["seq"]})
    has = {r["kind"] for r in table}
    for (kind, seq), xs in groups.items():
        if (kind, seq) in used or kind in has:
            continue
        it = max(xs, key=lambda z: z["rcept_no"])
        mat, pay = dart.kdate((it["raw"] or {}).get("bd_mtd") or ""), dart.kdate((it["raw"] or {}).get("pymd") or "")
        if not mat or mat <= per or (pay and pay > per):
            continue
        noted = (bonds.get(kind) or {}).get("rows", {}).get(seq)
        if table and not noted:
            dropped.append(f"{kind} {seq}회")
            continue
        out.append({"it": it, "row": None, "kind": kind, "seq": seq})
    return out, table, dropped


def _shift_rd(rd, rf, d):
    """Rd 곡선을 d %p 옮긴다 (Rf 아래로는 내리지 않는다)."""
    out = []
    for T, v in zip(engine.RD_TENORS, rd):
        if v in (None, ""):
            out.append(v)
        else:
            out.append(round(max(float(v) + d, screen._par(engine.RF_TENORS, rf, T) or 0), 6))
    return out


def _parts(res, cls):
    """평가 결과 → (파생상품부채 몫 = Put + 부채로 분류한 전환권, 파생상품자산 몫 = Call, 전체가치)."""
    put, conv, call = res.get("Put") or 0, res.get("전환권") or 0, res.get("Call") or 0
    return max(put, 0) + (conv if cls == "부채" else 0), max(-call, 0), res.get("전체가치") or 0


def _pick_balance(t_bal, hist, noted, full, book):
    """잔액 고르기 → (잔액, 근거 문장 또는 None). t_bal 미상환 표 · hist 공시 이력 · noted 주석 사채 표의 그 회차 금액(없으면 None)."""
    zero_book = not book["bond"] and not book["fvpl"]
    if noted is not None and noted <= 0 and noted >= -1:
        return 0.0, "주석 사채 표의 잔액이 0"
    base = t_bal if t_bal is not None else hist
    if noted is None and full and not book["fvpl"]:
        return 0.0, "주석 사채 표에 없음"
    if t_bal is not None and hist is not None and abs(hist - t_bal) > max(t_bal, hist, 1) * 0.01:
        if not hist and zero_book:
            return 0.0, "공시 이력 잔액 0 · 재무상태표에 사채 없음"
        if noted:
            for v, how in ((t_bal, "보고서 표"), (hist, "공시 이력")):
                if v and abs(noted - v) <= v * 0.01:
                    return v, f"{how}(주석 액면과 같음)"
            fits = [v for v in (t_bal, hist) if v >= noted * 0.85]
            if fits and min(fits) != t_bal:
                return min(fits), "공시 이력(주석 금액과 맞음)"
        return t_bal, None
    return base, None


def _rates_for(ras, cv, corp, per, private, credit, book):
    """회차의 Rf·Rd. 곡선을 화면에서 받았으면(cv.ras 없음) 그 곡선, 아니면 나이스 등급 → 정기보고서에 적힌 등급 → 일괄 가정."""
    if cv.ras is None:
        ras = None
    rt, cred = book["rating"], dict(credit)
    cg = screen._curve_grade(rt["grade"])[0] if rt else None
    if cg and ras is not None:
        cred["fallback"] = cg
    rf, rd, grade, src = screen._rates(ras, cv, corp, per, private, cred, None)
    if cg and ras is not None and not (src.startswith("나이스 ") and "→" not in src):
        src = f"정기보고서 신용등급 {rt['grade']} ({rt['date']} {rt['agency']})"
    if credit.get("src"):
        src = credit["src"]
    a = book["assume"].get("할인율")
    if credit.get("note") and a and a[1] - a[0] <= 8:
        rd = [round(sum(a) / 2, 4)] * len(engine.RD_TENORS)
        src = "회사 주석 할인율 " + (f"{a[0]:g}%" if a[0] == a[1] else f"{a[0]:g}~{a[1]:g}%의 가운데")
    return rf, rd, grade, src


def _pick_price(corp, it, items, acts, rep_date, hp, t, bal):
    """전환가 고르기 → (가격, 바꾼 이유). 보고서 표와 공시 이력이 다를 때만 따진다."""
    tp = t["price"] if t else None
    if not tp or not hp or abs(tp / hp - 1) <= 0.005:
        return hp, None
    later = (screen._series_fields(corp, it, items, rep_date, acts).get("현조정행사가격") or {}).get("value")
    if later and abs(tp / later - 1) <= 0.005:
        return hp, None
    if t["shares"] and bal and abs(tp * t["shares"] / bal - 1) <= 0.03:
        return tp, "보고서 표의 전환가 × 주식수가 잔액과 맞음"
    return hp, "표와 다름"


def _value_series(corp, c, per, rep_date, acts, items, S, mk, mk_err, book, credit, cv, ras):
    """회차 하나를 보고기간 말로 평가해 표 한 줄을 만든다."""
    it, t = c["it"], c["row"]
    row = {"kind": c["kind"], "seq": c["seq"], "name": f"{c['kind']} {c['seq']}회", "status": "ok", "rcept_no": it["rcept_no"] if it else None,
           "issue": t["issue"] if t else None, "maturity": t["maturity"] if t else None, "balance": t["balance"] if t else None,
           "table_price": t["price"] if t else None, "in_sum": False}
    b = book["bonds"].get(c["kind"]) or {}
    noted = b.get("rows", {}).get(c["seq"])
    sure = b.get("score", 0) >= 2
    if not it:
        row["status"] = "잔액 0" if sure and noted == 0 else "발행공시 없음"
        return row
    f = screen._series_fields(corp, it, items, per, acts)
    v = {k: (x or {}).get("value") for k, x in f.items()}
    hist, t_bal = v.get("잔여총액"), None
    if t:
        k = next((k for k in (1, 1e3, 1e6, 1e-3, 1e-6) if v.get("발행총액") and t["face"] and 0.5 <= t["face"] * k / v["발행총액"] <= 2), 1)
        t_bal = t["balance"] * k
    if sure and noted and b.get("k", 1e6) < 1e6 and noted % 1e6 == 0 and t_bal and 0.1 * t_bal <= noted < t_bal * 0.99:
        bal, how = noted, "주석 사채 표의 액면"
    elif sure or (noted and t_bal and abs(noted - t_bal) <= t_bal * 0.01):
        bal, how = _pick_balance(t_bal, hist, noted, b.get("full") and sure, book)
    else:
        bal, how = _pick_balance(t_bal, hist, None, False, book)
    if how == "주석 사채 표에 없음" and v.get("만기일") and _days(v["만기일"], per) > PERPETUAL * 365:
        bal, how = (t_bal if t_bal is not None else hist), None
    if how or (t_bal is not None and hist is not None and abs(hist - t_bal) > max(t_bal, hist, 1) * 0.01):
        row.update({"hist_balance": hist, "table_balance": t_bal, "balance_how": how})
    price, price_how = _pick_price(corp, it, items, acts, rep_date, v.get("현조정행사가격"), t, bal)
    if price_how:
        row["price_how"], row["hist_price"] = price_how, v.get("현조정행사가격")
        if price != v.get("현조정행사가격"):
            f["현조정행사가격"] = dict(f["현조정행사가격"], value=price)
            fl = v.get("Refix최소")
            if fl and fl > price:
                v["Refix최소"] = fl * price / v["현조정행사가격"]
                f["Refix최소"] = dict(f["Refix최소"], value=v["Refix최소"])
    row.update({"issue": v.get("발행일") or row["issue"], "maturity": v.get("만기일") or row["maturity"], "balance": bal,
                "face": v.get("발행총액"), "price": price, "refix": v.get("상하향조정"), "floor": v.get("Refix최소"),
                "coupon": v.get("표면이자율"), "ytm": v.get("만기이자율"), "put_start": v.get("Put초일"), "ytp": v.get("YTP"),
                "call_ratio": v.get("Call한도") if v.get("Call초일") else None, "private": v.get("사모여부"),
                "call_guess": bool(v.get("Call초일") and (f.get("Call한도") or {}).get("conf") == "low")})
    other = dart.exchange_other(it)
    stop = (("주석 사채 표에 없음" if how == "주석 사채 표에 없음" else "잔액 0") if not bal else
            "기준일 뒤 발행" if v.get("발행일") and v["발행일"] > per else
            "만기 지남" if not v.get("만기일") or v["만기일"] <= per else
            f"교환대상이 다른 회사({other}) 주식" if other else None if mk else mk_err)
    if stop:
        row["status"] = stop
        return row
    f["잔여총액"] = {"value": bal}
    T = engine.yf(dt.date.fromisoformat(per), dt.date.fromisoformat(v["만기일"]))
    if T > PERPETUAL:
        row.update({"status": "영구채", "T": T})
        return row
    cls, why = classify(c["seq"], v.get("상하향조정"), book, c["kind"])
    rf, rd, grade, gsrc = _rates_for(ras, cv, corp, per, (v.get("사모여부") or "사모") != "공모", credit, book)
    st = screen._state(f, per, c["kind"], S, mk["vol"], rf, rd)
    res = screen.value_state(st)
    row.update({"class": cls, "class_why": why, "T": T, "grade": grade, "grade_src": gsrc, "in_sum": True,
                "rf": screen._par(engine.RF_TENORS, rf, min(T, 20)), "rd": screen._par(engine.RD_TENORS, rd, min(T, 10)),
                "total": res.get("전체가치"), "bond": res.get("일반사채"), "put": res.get("Put") or 0, "conv": res.get("전환권") or 0,
                "call": res.get("Call") or 0})
    row["liab"], row["asset"], _ = _parts(res, cls)
    if c["kind"] == "BW" and re.search(r"^\s*분리", (it["raw"] or {}).get("bdwt_div_atn") or ""):
        row["detach"] = True

    def run(dr=0.0, vol=None):
        if not dr and vol is None:
            return _parts(res, cls)
        return _parts(screen.value_state(dict(st, market={"S": S, "sigma": max(vol or mk["vol"], 0.05)}, curves={"rf": rf, "rd": _shift_rd(rd, rf, dr)})), cls)
    row["_run"] = run
    return row


def _vols(mk):
    """변동성 범위 (낮음, 기준, 높음): ±10%p, 이상값을 뺀 변동성(IQR·MAD)이 더 벗어나면 그 값까지."""
    xs = [mk["vol"]] + [z["vol"] for z in (mk.get("vol_iqr"), mk.get("vol_mad")) if isinstance(z, dict) and z.get("vol")]
    return max(min(xs + [mk["vol"] - VOL_SHIFT]), 0.05), mk["vol"], max(xs + [mk["vol"] + VOL_SHIFT])


def _implied(ok, target, mk, i):
    """장부금액과 같아지는 할인율(%)·변동성(%) — 설명용. 한쪽만 바꿔 맞춘다. 맞출 수 없으면 None."""
    n = sum(r["balance"] for r in ok)
    rd0 = sum(r["rd"] * r["balance"] for r in ok) / n
    rf0 = sum(r["rf"] * r["balance"] for r in ok) / n
    tol = target * 2e-3
    lo, hi = rf0 - rd0, 20.0
    grid = [lo + (hi - lo) * k / 6 for k in range(7)]
    d = screen.first_root(lambda z: sum(r["_run"](dr=z)[i] for r in ok) - target, grid, tol)
    s = screen.first_root(lambda z: sum(r["_run"](vol=z)[i] for r in ok) - target, [0.05, 0.2, 0.4, 0.6, 0.8, 1.1, 1.5], tol)
    if d is not None and not rf0 + 1 <= rd0 + d <= 35:
        d = None
    return {"rd": None if d is None else rd0 + d, "rd0": rd0, "vol": None if s is None else s * 100, "vol0": mk["vol"] * 100}


def _book_cmp(b, rows):
    """장부금액에서 사채와 무관한 파생(주식 풋옵션·통화선도 …)과 우선주 파생을 뺀 비교 대상 금액."""
    oth, pref = sum(r["amount"] for r in rows if r["other"]), sum(r["amount"] for r in rows if r["pref"])
    return {"total": b["cur"], "prior": b["prior"], "src": b["src"], "name": b["name"], "lines": b["lines"], "rows": rows,
            "other": oth, "pref": pref, "cmp": max(b["cur"] - oth - pref, 0.0)}


def _eok(v):
    return f"{v / 1e8:,.1f}억"


def _book_notes(book, liab, asset):
    """장부 쪽에서 알아 둘 점 (사람이 읽는 문장)."""
    why = []
    for s, what in ((liab, "파생상품부채"), (asset, "파생상품자산")):
        for key, nm in (("other", "사채와 무관한 파생상품"), ("pref", "상환전환우선주의 파생상품")):
            if s[key]:
                labs = ", ".join(r["label"][:24] for r in s["rows"] if r[key])
                why.append(f"장부 {what} 중 {_eok(s[key])}은 {nm}({labs})이라 비교에서 뺐습니다.")
    if book["foreign"]:
        why.append(f"재무상태표가 외화({book['unit']})라 원화 계산값과 바로 비교할 수 없습니다.")
    if book["scope"] == "연결":
        why.append("별도 재무상태표를 찾지 못해 연결 재무상태표를 썼습니다.")
    if liab["src"] == "주석" and liab["total"]:
        why.append(f"재무상태표에는 파생상품 줄이 따로 없어 주석의 ‘{liab['lines'][0]['label'][:24]}’ 금액을 썼습니다.")
    if liab["prior"] is not None and liab["total"] > SMALL and abs(liab["total"] - liab["prior"]) < 1:
        why.append("장부금액이 전기말과 똑같습니다 — 이번 기간에 다시 평가하지 않은 것으로 보입니다.")
    if book["pref"] > 0 and not liab["pref"] and liab["total"]:
        why.append(f"상환전환우선주 부채({_eok(book['pref'])})가 있어 장부 파생상품에 우선주 몫이 섞여 있을 수 있습니다.")
    if book["day1"]:
        why.append("주석에 ‘최초 인식 손익 이연’이 있습니다 — 장부금액은 공정가치에서 이연손익을 뺀 값일 수 있습니다.")
    return why


def _row_notes(rows):
    why = []
    for r in rows:
        if r.get("balance_how") or r.get("hist_balance") is not None:
            parts = [f"{nm} {_eok(r[k])}" for k, nm in (("table_balance", "보고서 표"), ("hist_balance", "공시 이력")) if r.get(k) is not None]
            why.append(f"{r['name']} 잔액: {', '.join(parts)} → {_eok(r['balance'] or 0)}으로 계산" + (f" ({r['balance_how']})." if r.get("balance_how") else " (보고서 표)."))
        if r.get("price_how") and r["in_sum"]:
            used = "보고서 표" if r["price"] != r["hist_price"] else "공시 이력"
            why.append(f"{r['name']} 전환가: 보고서 표 {r['table_price']:,.0f}원, 공시 이력 {r['hist_price']:,.0f}원 → {used} 값을 씀. 원문을 확인하세요.")
        if r.get("call_guess") and r["in_sum"] and r["asset"] > SMALL:
            why.append(f"{r['name']} 매도청구권: 한도 비율을 공시에서 못 찾아 100%로 계산했습니다 — 매도청구권(자산)이 크게 나올 수 있습니다.")
        if r["status"] == "영구채":
            why.append(f"{r['name']}은 만기가 {r['T']:.0f}년 남은 영구채라 자본으로 보고 뺐습니다.")
        elif r["status"] not in ("ok",) + GONE:
            why.append(f"{r['name']}은 계산에 없습니다 — {r['status']}.")
        if r.get("detach"):
            why.append(f"{r['name']}은 분리형 BW — 신주인수권만 따로 남아 있을 수 있어 사채 잔액과 다를 수 있습니다.")
    return why


def compare_corp(corp, upto=None, credit=None, curves=None, ras=None):
    """회사 하나: 재무상태표 파생상품 금액 ↔ 공시로 계산한 금액."""
    credit = credit or {}
    cv = curves or screen.Curves(ras)
    code = corp["corp_code"]
    items = screen._memo(("disc", code), lambda: dart.disclosures(code), ttl=1800)
    upto = upto or dt.date.today().isoformat()
    rep = next((r for r in reports(code, items) if r["period"] <= upto), None)
    if not rep:
        raise ValueError("기준일 이전의 정기보고서(사업·반기·분기)가 없습니다.")
    per, rc = rep["period"], rep["rcept_no"]
    book = screen._memo(("bookside", rc), lambda: book_side(rc, per), ttl=6 * 3600)
    if not corp.get("stock_code") or not corp.get("corp_cls"):
        co = dart.company(code)
        corp = dict(corp, stock_code=corp.get("stock_code") or (co.get("stock_code") or "").strip() or None, corp_cls=co.get("corp_cls"))
    liab, asset = _book_cmp(book["liab"], book["liab_rows"]), _book_cmp(book["asset"], book["asset_rows"])
    why = _book_notes(book, liab, asset)
    if dart.cut_note(items):
        why.append(dart.cut_note(items))
    if _days(per, upto) > 200:
        why.insert(0, f"기준일에 가장 가까운 보고서가 {per} 것입니다 (그 뒤 보고서를 찾지 못함).")

    cands, table, dropped = _candidates(corp, per, rc, book["bonds"])
    if dropped:
        why.append(f"{', '.join(dropped)}은 보고서의 미상환 표에 없어 다 갚은 것으로 보고 뺐습니다.")
    acts = dart.corporate_actions(code, items) if any(c["it"] for c in cands) else []
    mk, mk_err, S = None, None, None
    if not corp.get("stock_code"):
        mk_err = "비상장이라 주가가 없습니다"
    elif cands:
        try:
            mk = screen._stock(ras, corp["stock_code"], per, corp.get("corp_cls"))
        except Exception as ex:
            mk_err = "주가를 받지 못했습니다: " + str(ex)[:60]
    if mk and not mk["vol"] >= 0.01:
        mk, mk_err = None, "거래정지 등으로 변동성을 구할 수 없습니다"
    if mk:
        div, _ = dart.price_divisor_after(acts, mk["price_date"]) if acts else (1.0, [])
        S = mk["price"] / div
        if abs(div - 1) > 1e-9:
            why.append(f"보고기간 말 뒤에 주식 병합·분할이 있어 주가를 {div:g}로 나눠 당시 값으로 되돌렸습니다.")
        if _days(mk["price_date"], per) > 10:
            why.append(f"마지막 주가가 {mk['price_date']} 것입니다 (거래정지 등) — 계산값을 믿기 어렵습니다.")
    rows = []
    for c in cands:
        try:
            row = _value_series(corp, c, per, dart._iso(rc[:8]), acts, items, S, mk, mk_err, book, credit, cv, ras)
        except Exception as ex:
            row = {"kind": c["kind"], "seq": c["seq"], "name": f"{c['kind']} {c['seq']}회", "in_sum": False,
                   "status": "계산 못함: " + str(ex)[:90], "balance": c["row"]["balance"] if c["row"] else None}
        for nm, src in (("book_liab", liab["rows"]), ("book_asset", asset["rows"])):
            xs = [r["amount"] for r in src if r["seq"] == c["seq"]]
            if xs:
                row[nm] = sum(xs)
        rows.append(row)
    rows.sort(key=lambda r: (r["kind"], int(r["seq"]) if str(r["seq"]).isdigit() and len(str(r["seq"])) < 6 else 0))
    why += _row_notes(rows)

    ok = [r for r in rows if r["in_sum"]]
    calc = {"liab": sum(r["liab"] for r in ok), "asset": sum(r["asset"] for r in ok), "whole": sum(r["total"] for r in ok),
            "put_only": sum(max(r["put"], 0) for r in ok), "with_conv": sum(max(r["put"], 0) + r["conv"] for r in ok)}
    whole = bool(book["whole_line"] and not book["bond"] and ok and liab["cmp"] >= 0.6 * sum(r["balance"] for r in ok)
                 and not any(b["conv"] or b["put"] for b in liab["rows"]))
    if whole:
        calc["liab"] = calc["whole"]
        why.append("재무상태표에 사채 줄이 없고 공정가치측정부채만 있어, 사채 전체를 공정가치로 잰 것으로 보고 전체가치와 비교했습니다.")
    li = 2 if whole else 0
    grid = [[0.0, 0.0]]
    if ok:
        vs = _vols(mk)
        grid = []
        for dr in (-RD_SHIFT, 0.0, RD_SHIFT):
            for s in vs:
                xs = [r["_run"](dr, None if s == mk["vol"] else s) for r in ok]
                grid.append([sum(x[li] for x in xs), sum(x[1] for x in xs)])
        a = book["assume"].get("변동성")
        if a and a[1] - a[0] <= 20:
            xs = [r["_run"](0.0, sum(a) / 200) for r in ok]
            calc["liab_note"], calc["asset_note"] = sum(x[li] for x in xs), sum(x[1] for x in xs)
    for j, nm in enumerate(("liab", "asset")):
        calc[nm + "_lo"], calc[nm + "_hi"] = min(g[j] for g in grid), max(g[j] for g in grid)
    if mk and "변동성" in book["assume"]:
        a = book["assume"]["변동성"]
        if abs(sum(a) / 200 - mk["vol"]) >= 0.08:
            why.append(f"변동성: 회사 주석 {a[0]:g}%" + (f"~{a[1]:g}%" if a[1] != a[0] else "") + f", 계산 {mk['vol'] * 100:.1f}% (최근 1년 일간).")
    implied = None
    if ok and liab["cmp"] > SMALL and calc["liab"] > SMALL and abs(calc["liab"] / liab["cmp"] - 1) > GAP_OK and not book["foreign"]:
        implied = _implied(ok, liab["cmp"], mk, li)
    out = {"corp": {k: corp.get(k) for k in ("corp_code", "corp_name", "stock_code", "corp_cls")}, "report": rep, "period": per,
           "scope": book["scope"], "foreign": book["foreign"], "unit": book["unit"], "liab": liab, "asset": asset, "calc": calc, "whole": whole,
           "rows": rows, "assume": book["assume"], "rating": book["rating"], "implied": implied, "n_table": len(table), "bond": book["bond"],
           "assets": book["sheet"]["assets"], "equity_rows": book["equity_rows"][:4],
           "sents": [{"class": s["class"], "seqs": s["seqs"], "pref": s["pref"], "text": _quote(s["text"])} for s in book["sents"][:6]],
           "market": {"S": S, "vol": mk["vol"], "vols": list(_vols(mk)), "price_date": mk["price_date"], "source": mk["source"]} if mk else {"error": mk_err},
           "missing": sum(1 for r in rows if not r["in_sum"] and r["status"] not in GONE + ("영구채",)), "why": why}
    for r in rows:
        r.pop("_run", None)
    out["verdict"] = verdict(out)
    return out


def _judge(book, calc, lo, hi):
    """(코드, 차이율). same 비슷 · range 가정 범위 안 · gap 차이 큼 · nobook 장부에 없음 · nocalc 계산값 없음 · none 둘 다 없음."""
    if book <= SMALL and calc <= SMALL:
        return "none", None
    if book <= SMALL:
        return "nobook", None
    if calc <= SMALL:
        return ("range" if hi >= book else "nocalc"), None
    g = (calc - book) / book
    if abs(g) <= GAP_OK:
        return "same", g
    return ("range" if lo <= book <= hi else "gap"), g


VERDICT = {"same": "비슷함", "range": "가정 차이 범위", "gap": "차이 큼", "nobook": "장부에 없음", "nocalc": "계산값 없음", "none": "파생 없음",
           "foreign": "외화라 비교 못함", "fail": "계산 못함", "part": "일부 회차 계산 못함", "perp": "영구채만 남음", "nobond": "남은 사채 없음"}


def verdict(o):
    """회사 판정. 파생상품부채와 파생상품자산 중 부채를 먼저 보고, 부채가 둘 다 없으면 자산을 본다."""
    c = o["calc"]
    lc, lg = _judge(o["liab"]["cmp"], c["liab"], c["liab_lo"], c["liab_hi"])
    ac, ag = _judge(o["asset"]["cmp"], c["asset"], c["asset_lo"], c["asset_hi"])
    ok = [r for r in o["rows"] if r["in_sum"]]
    live = [r for r in o["rows"] if r["status"] not in GONE]
    if o["foreign"]:
        code = "foreign"
    elif not live:
        code = "nobond"
    elif not ok:
        code = "perp" if all(r["status"] == "영구채" for r in live) else "fail"
    else:
        code = lc if lc != "none" else ac
        if o["missing"] and code in ("gap", "nobook", "nocalc"):
            code = "part"
    return {"code": code, "text": VERDICT[code], "liab": lc, "liab_gap": lg, "asset": ac, "asset_gap": ag}
