"""12개월 상환 부담 점검 — 전환사채·신주인수권부사채·교환사채의 조기상환(Put)·만기가 12개월 안에 얼마나 몰려 있고,
가진 현금으로 감당되는지, 재무상태표의 유동·비유동 분류가 발행조건과 맞는지 본다.

한 회사에서
  ① 가장 최근 정기보고서의 '미상환 사채 발행현황' 표 — 기준일의 회차별 잔액·전환가
  ② 회차마다 발행결정 공시의 조기상환 일정표(지급일·상환율)·만기·만기 상환율
  ③ 기준일 뒤에 나온 전환청구·만기 전 취득·전환가 조정 공시 — 지금 잔액·전환가 (가장 최근 공시의 값)
  ④ 같은 보고서 재무상태표의 현금및현금성자산·단기금융상품, 1년 안에 갚을 차입금, 전환사채가 유동·비유동 어디에 적혔는지
  ⑤ 최근 종가 (야후 파이낸스)
를 읽는다.

  상환 부담   = 오늘부터 12개월 안에 사채권자가 상환을 요구할 수 있는 금액(회차마다 가장 이른 조기상환일·만기의 상환금액) ÷ 현금성 자산.
                주가가 전환가보다 낮으면 주식으로 바꾸기보다 상환을 요구하는 쪽이 유리하다 → 그런 회차의 금액을 따로 센다.
  유동·비유동 = 보고기간 말부터 12개월 안에 상환을 요구받을 수 있으면 만기가 멀어도 유동부채 (K-IFRS 제1001호 문단 69:
                보고기간 말 현재 보고기간 후 적어도 12개월 이상 결제를 연기할 권리가 없으면 유동. 금융감독원 2025.6.23
                '2025년 재무제표 중점심사 회계이슈'의 유의사항·위반 예시). 전환권을 자본으로 분류한 경우에만 전환 조건이
                분류에 영향을 주지 않는다 (문단 76B) — 전환권을 부채로 분류했으면 전환청구가 12개월 안에 가능한지도 본다.

'확인 필요'·'눈여겨볼 것'을 가르는 숫자(현금성 자산의 100%·50%)는 이 화면이 정한 어림 기준이다 — 법규나 기준서의 문턱이 아니다.
"""
import calendar
import datetime as dt
import re

import balance
import dart
import engine
import market
import notes
import screen
from listing import _add_year, _days, _eok, _ev, _mark, _try

WATCH = 0.5
HIST_CAP = 24
PAY_GAP = 120
CARRY_TOL = 1.02
PERP_YEARS = 20
PERIOD = {"CB": "전환청구기간", "BW": "신주인수권 행사기간", "EB": "교환청구기간"}
KIND_NAME = {"CB": "전환사채", "BW": "신주인수권부사채", "EB": "교환사채"}
WORD = {"CB": "전환", "BW": "행사", "EB": "교환"}
TONE = {"good": 0, "na": 1, "info": 2, "warn": 3, "bad": 4}
SKIPPED = ["기한이익상실 — 관리종목 지정·감사의견 거절·채무불이행 등으로 만기 전에 전액 상환을 요구받는 조항 (④ 상장 유지 점검에 걸리는 회사는 사채 인수계약의 이 조항을 같이 보세요)",
           "발행 뒤 바뀐 조건 — 만기 연장, 조기상환 조항을 바꾼 합의 (발행결정 공시와 그 정정 공시, 정기보고서 표의 만기만 봅니다. 정정 공시 없이 맺은 합의는 알 수 없습니다)",
           "사채권자가 실제로 조기상환을 청구했는지 (청구는 지급일 한두 달 전에 하고, 공시는 회사가 사채를 취득할 때 나옵니다)",
           "상환전환우선주(RCPS)의 상환 청구, 은행 차입금·일반 회사채의 만기별 일정 (재무상태표의 1년 안 차입금 합계만 보여 줍니다)",
           "기준일 뒤의 현금 변동 — 현금은 가장 최근 정기보고서 기준일의 금액입니다",
           "종속회사가 발행한 사채 (회사 자신의 발행결정 공시와 별도 재무상태표를 봅니다)"]


def _won(v):
    if v is not None and 0 < abs(v) < 0.05 * 1e8:
        return f"{v / 1e4:,.0f}만원"
    return "-" if v is None else _eok(v) + "원"


def _dates(iso):
    """날짜가 원문에 적혔을 글자 후보 — 2027-04-03 · 2027.04.03 · 2027년 04월 03일 · 2027년 4월 3일 · 2027/04/03 · 2027.4.3."""
    y, m, d = iso.split("-")
    return list(dict.fromkeys([iso, f"{y}.{m}.{d}", f"{y}년 {m}월 {d}일", f"{y}년 {int(m)}월 {int(d)}일", f"{y}/{m}/{d}", f"{y}.{int(m)}.{int(d)}"]))


def _rates(r):
    """상환율이 원문에 적혔을 숫자 후보 (102.3532 · 100.00 · 100 …) — 자릿수만 다르고 값이 같은 것만."""
    p, out = r * 100, []
    for n in (4, 2, 3, 5, 6, 1, 0):
        s = f"{p:.{n}f}"
        if abs(float(s) - p) < 5e-7 and s not in out:
            out.append(s)
    return out


def _written(v):
    """표에 적혔을 금액 글자 (그 표의 단위 그대로, 쉼표)."""
    a = abs(v)
    return f"{a:,.0f}" if float(a).is_integer() else f"{a:,}"


def _pay(it):
    raw = it.get("raw") or {}
    return dart.kdate(raw.get("pymd") or "") or dart.kdate(it.get("bddd") or "")


def _name(kind, seq):
    return (f"제{seq}회 " if seq and len(seq) < 6 else "") + KIND_NAME[kind]


def _join(xs, n=4):
    xs = list(xs)
    return ", ".join(xs[:n]) + (f" 외 {len(xs) - n}건" if len(xs) > n else "")


def fiscal(today, acc_mt, reps):
    """감사 대상 사업연도 말 → (날짜, '지난'|'이번'). 지난 결산의 사업보고서가 아직 안 나왔고 150일이 안 지났으면
    그 결산(결산 감사 중)이고, 아니면 지금 지나가고 있는 사업연도의 말이다."""
    try:
        m = int(acc_mt or 12)
    except (TypeError, ValueError):
        m = 12
    m = m if 1 <= m <= 12 else 12
    y = int(today[:4])
    ends = [dt.date(k, m, calendar.monthrange(k, m)[1]).isoformat() for k in (y - 1, y, y + 1)]
    prev, nxt = max(e for e in ends if e <= today), min(e for e in ends if e > today)
    filed = any(r["type"] == "사업보고서" and r["period"] == prev for r in reps or [])
    return (prev, "지난") if not filed and _days(prev, today) <= 150 else (nxt, "이번")


_OUT_TITLE = re.compile(r"미상환\s*(?:전환사채|신주인수권부사채)")
_SEQ_CODES = ("CB_SEQ", "BW_SEQ", "EB_SEQ")


def cells(rc):
    """'미상환 사채 발행현황' 표 줄의 원문 글자 {(회차, 발행일): {DT, EN, AMN, PR …}} — 형광펜이 그 줄의 그 칸을 찾게 한다."""
    out = {}
    for t in notes.xml_tables(rc):
        for r in t["rows"]:
            pre = next((c["code"][:2] for c in r if c["code"] in _SEQ_CODES), None)
            if not pre:
                continue
            g = {c["code"][3:]: c["t"].strip() for c in r if c["code"] and c["code"].startswith(pre + "_")}
            seq, iss = re.sub(r"\D", "", g.get("SEQ") or "").lstrip("0"), dart.kdate(g.get("DT") or "")
            if seq and iss:
                out.setdefault((seq, iss), g)
    return out


def declared(rc):
    """보고서에 '미상환 사채 발행현황' 자리가 있는가 — 표가 비었어도 제목이나 빈 줄이 있으면 회사가 '없음'이라고 적은 것이다."""
    if any(c["code"] in _SEQ_CODES for t in notes.xml_tables(rc) for r in t["rows"] for c in r):
        return True
    x = dart.document_xml(rc)
    return bool(_OUT_TITLE.search(x) or _OUT_TITLE.search(re.sub(r"<[^>]+>", "", x)))


def amt_unknown(row):
    """미상환 사채 표의 잔액을 원으로 쓸 수 없는 줄인가 — 표에 단위 글이 없거나(단위 모름) 잔액 칸을 읽지 못함."""
    return bool(row) and (("unit" in row and row["unit"] is None and bool(row["balance"])) or bool(row.get("unread")))


def match(allx, table, base, said_none):
    """보고서 기준일에 남아 있던 회차 → (표의 회차 [{it, row, kind, seq}], 표 없이 발행결정으로 짐작한 회차, 쓴 (상품, 회차), 발행결정 묶음).
    표의 줄마다 같은 회차 번호의 발행결정 가운데 납입일이 표의 발행일과 가까운 것(가장 최근 정정본)을 붙인다.
    표가 비었으면: 보고서에 그 자리가 있으면 남은 사채가 없는 것이고, 자리조차 없으면 발행결정 가운데 만기가 남은 회차를 쓴다."""
    groups = {}
    for it in allx or []:
        groups.setdefault((it["kind"], re.sub(r"\D", "", it.get("bd_tm") or "").lstrip("0") or it["rcept_no"]), []).append(it)
    out, used = [], set()
    for row in table or []:
        used.add((row["kind"], row["seq"]))
        if not row["balance"] and not row.get("unread"):
            continue
        pool = []
        for (kind, seq), xs in groups.items():
            for it in xs if seq == row["seq"] else ():
                pay = _pay(it)
                gap = balance._days(pay, row["issue"]) if pay else None
                if (kind == row["kind"] and (gap is None or gap <= PAY_GAP)) or (gap is not None and gap <= 60):
                    pool.append((kind == row["kind"], it))
        it = None
        if pool:
            same = [z for z in pool if z[0]] or pool
            it = max((z[1] for z in same), key=lambda z: z["rcept_no"])
        kind = it["kind"] if it else row["kind"]
        used.add((kind, row["seq"]))
        out.append({"it": it, "row": row, "kind": kind, "seq": row["seq"]})
    guess = []
    if not table and not said_none:
        for (kind, seq), xs in groups.items():
            it = max(xs, key=lambda z: z["rcept_no"])
            mat, pay = dart.kdate((it.get("raw") or {}).get("bd_mtd") or ""), _pay(it)
            if mat and mat > base and pay and pay <= base:
                guess.append({"it": it, "row": None, "kind": kind, "seq": seq})
                used.add((kind, seq))
    return out, guess, used, groups


def fresh(groups, used, base, today):
    """기준일 뒤에 납입된 회차 (발행결정 공시 기준) → (납입된 것, 아직 납입 전인 것)."""
    paid, coming = [], []
    for (kind, seq), xs in groups.items():
        if (kind, seq) in used:
            continue
        it = max(xs, key=lambda z: z["rcept_no"])
        mat, pay = dart.kdate((it.get("raw") or {}).get("bd_mtd") or ""), _pay(it)
        if not pay or pay <= base or not mat or mat <= today:
            continue
        (paid if pay <= today else coming).append({"it": it, "row": None, "kind": kind, "seq": seq, "pay": pay})
    return paid, coming


_WITHDRAW = re.compile(r"철회|취소|미발행|불성립")


def withdrawn(c, items, read=None):
    """기준일 뒤 발행결정이 없던 일이 됐는가 — 최신 정정본이 부결·철회를 알리거나, 그 상품의 철회 공시가 뒤에 나왔다."""
    it = c["it"]
    try:
        if dart._CANCEL.search((read or dart.plain)(it["rcept_no"])[:6000]):
            return True
    except Exception:
        pass
    cut = it["rcept_no"][:8]
    nm = lambda d: re.sub(r"\s", "", d.get("report_nm") or "")
    return any(d["rcept_dt"] >= cut and KIND_NAME[c["kind"]] in nm(d) and "발행" in nm(d) and _WITHDRAW.search(nm(d)) for d in items or [])


def put_unknown(c, f):
    """조기상환 조항이 있는지·언제인지 모르는 회차인가 (발행결정을 못 찾음 · 원문을 못 읽음 · 조항은 있는데 날짜를 못 읽음)."""
    if not c.get("it") or f is None or f.get("_doc_error"):
        return True
    if f.get("Put삭제"):
        return False
    return "Put초일" in f and not f.get("Put초일") and not f.get("Put일정")


def events(f, issue, maturity, changed=False):
    """사채권자가 상환을 요구할 수 있는 날 [{date, what: 조기상환|만기, rate, est}] (날짜순).
    조기상환은 공시의 일정표(지급일·상환율)를 그대로 쓰고, 표가 없으면 시작일·주기와 조기상환수익률로 셈한다(est).
    만기 상환율은 공시의 고정 비율, 없으면 만기보장수익률로 셈한다(est). f가 없으면 만기만 (상환율 모름)."""
    f = f or {}
    c, cf = f.get("표면이자율") or 0, f.get("연간이자지급횟수") or 1
    out = []
    for d, r in f.get("Put일정") or []:
        if d:
            out.append({"date": d, "what": "조기상환", "rate": r, "est": False})
    if not out and f.get("Put초일") and issue:
        y, comp = f.get("YTP") or 0, f.get("YTP복리") or "연복리"
        step = max(1, int(round(12 / float(f.get("Put연회수") or 12))))
        last = f.get("Put말일") or maturity
        for k in range(0, 80):
            d = dart.add_months(f["Put초일"], step * k)
            if (last and d > last) or (maturity and d >= maturity):
                break
            tau = dart.months_between(issue, d) / 12
            rate = engine.accreted(1.0, engine.ratio_for(y, comp, tau), tau, c, cf, y, comp, 1)
            out.append({"date": d, "what": "조기상환", "rate": rate, "est": True})
    if maturity:
        out = [e for e in out if e["date"] < maturity]
        rate, est = None, False
        if f.get("RedemR"):
            rate, est = f["RedemR"], changed
        elif f.get("만기이자율") is not None and issue:
            p = {"ytm": f.get("만기이자율") or 0, "ytm_comp": f.get("상환활증방식") or "연복리"}
            try:
                rate = engine.temp_redemption_ratio(p, issue, f.get("만기일") or maturity, c, cf)
            except Exception:
                rate = None
            est = rate is not None and (changed or abs(rate - 1) > 1e-9)
        out.append({"date": maturity, "what": "만기", "rate": rate, "est": est})
    seen, uniq = set(), []
    for e in sorted(out, key=lambda e: (e["date"], e["what"] != "조기상환")):
        if e["date"] not in seen:
            seen.add(e["date"])
            uniq.append(e)
    return uniq


def first(evs, day, strict=False):
    """day 뒤(strict) 또는 day부터 가장 이른 상환 요구일."""
    return next((e for e in evs if (e["date"] > day if strict else e["date"] >= day)), None)


_HIST = re.compile(r"전환가액|행사가액|교환가액|전환청구권행사|신주인수권행사|교환청구권행사|만기전사채취득|사채취득")
_PUT_WHY = re.compile(r"조기\s*상환|풋|[Pp]ut")
_HIST_WORD = {"conversion": "권리 행사 공시", "buyback": "만기 전 취득 공시", "refix": "가액 조정 공시"}


def later(items, after, memo, what="정기보고서 기준일"):
    """after 뒤에 나온 전환청구·취득·가액 조정 공시 (최신순, HIST_CAP건까지)."""
    cut = after.replace("-", "")
    xs = sorted((d for d in items or [] if d["rcept_dt"] > cut and dart.own(d.get("report_nm") or "") and _HIST.search(d.get("report_nm") or "")),
                key=lambda d: d["rcept_no"], reverse=True)
    if len(xs) > HIST_CAP:
        memo.append(f"{what} 뒤의 전환·취득·가액 조정 공시가 {len(xs)}건이라 최근 {HIST_CAP}건만 읽었습니다 (잔액과 전환가는 가장 최근 공시의 값을 씁니다).")
    return xs[:HIST_CAP]


def state(hist, bal0, price0):
    """기준일 뒤 이력(최신순) → {bal, bal_ev: 잔액을 바꾼 사건, price, price_ev, puts: 조기상환 청구로 취득한 사건들}."""
    b = next((h for h in hist if h.get("balance") is not None), None)
    r = next((h for h in hist if h["type"] == "refix" and h.get("after")), None)
    return {"bal": b["balance"] if b else bal0, "bal_ev": b, "price": r["after"] if r else price0, "price_ev": r,
            "puts": [h for h in hist if h["type"] == "buyback" and _PUT_WHY.search(h.get("reason") or "")]}


def _hist_ev(h, text, label=None):
    """이력 사건의 근거 — 그 공시에서 text(잔액·가액 글자)를 칠한다. 숫자가 아니면 공시 전체가 근거."""
    mark = _mark(label, text) if text and re.search(r"\d{3}", text) else None
    return _ev(h["rcept_no"], f"{h['report_nm']} ({h['date']})", mark)


_HEAD = re.compile(r"(비?유동)(자산|부채)(?:합계|총계|계)?$")
_TOTAL = re.compile(r"(?:자산|부채|자본)(?:의)?(?:총계|합계|총액)|(?:부채|자본)(?:와|및|과|ㆍ|·)?(?:자본|부채)")
_CASH = re.compile(r"^현금및현금성자산|^현금및현금등가물|^현금과예금|^현금및예금|^현금및예치금|^현금성자산$")
_NEAR = re.compile(r"단기금융상품|단기예금|정기예금|금융기관예치금|단기예치금")
_FIN = re.compile(r"금융자산|금융상품|투자자산|투자증권")
_FIN_NOT = re.compile(r"매출채권|대여금|미수|리스|계약자산|파생|보증금|비금융")
_MEZ = re.compile(r"전환사채|신주인수권부사채|교환사채")
_MEZ_NOT = re.compile(r"파생|전환권|신주인수권대가|조정|할증|차금|우선주")
_DEBT = re.compile(r"차입|사채|유동성장기부채")
_DEBT_NOT = re.compile(r"리스|우선주|파생|조정|할증|차금")


def _lines(t):
    k = t["k"]
    line = lambda r: {"label": r["norm"], "v": r["cur"] * k, "raw": _written(r["cur"])}
    o = {"cash": [], "near": [], "fin": [], "debt": [], "ca": None, "cl": None, "split": False}
    mez = {"유동": [], "비유동": [], None: []}
    sub = None
    for r in t["rows"]:
        n, v = r["norm"], r["cur"]
        m = _HEAD.match(n)
        if m:
            sub, o["split"] = m.group(1), True
            key = {("유동", "자산"): "ca", ("유동", "부채"): "cl"}.get(m.groups())
            if key and v and not o[key]:
                o[key] = line(r)
            continue
        if _TOTAL.match(n):
            sub = None
            continue
        if not v:
            continue
        if r["section"] == "자산" and sub != "비유동":
            if _CASH.search(n):
                o["cash"].append(line(r))
            elif _NEAR.search(n) and (sub == "유동" or re.search(r"(?<!장)단기", n)):
                o["near"].append(line(r))
            elif sub == "유동" and _FIN.search(n) and not _FIN_NOT.search(n):
                o["fin"].append(line(r))
        elif r["section"] == "부채":
            if _MEZ.search(n) and not _MEZ_NOT.search(n):
                mez[sub].append(r)
            elif sub == "유동" and _DEBT.search(n) and not _DEBT_NOT.search(n):
                o["debt"].append(line(r))
    o["mez"] = {s: [line(r) for r in balance._drop_children(t["rows"], xs)] for s, xs in mez.items()}
    return o


def sheet_of(tables):
    """재무상태표에서 상환 부담을 볼 때 쓰는 줄 (원). 별도 재무상태표를 쓰고 없으면 연결. 연결이 따로 있으면 그 현금도 참고로 준다.
    → {scope, unit, col, cash, near, fin, debt, ca, cl, mez: {유동, 비유동, None}, split, total, con} / 원화 표가 없으면 None"""
    ts = [t for t in tables or [] if t.get("k")]
    own, con = balance.main_table(ts, "별도"), balance.main_table(ts, "연결")
    pick = own or con
    if not pick:
        return None
    o = _lines(pick)
    o.update(scope=pick["scope"], unit=pick["unit"], col=(pick["cols"] or [None])[0])
    o["total"] = sum(x["v"] for x in o["cash"] + o["near"]) if o["cash"] or o["near"] else None
    if own and con:
        c2 = _lines(con)
        o["con"] = sum(x["v"] for x in c2["cash"] + c2["near"]) if c2["cash"] or c2["near"] else None
    return o


def _sheet_ev(rep, *lines):
    return _ev(rep["rcept_no"], f"{rep['report_nm']} — 재무상태표", *[_mark(x["label"], x["raw"]) for x in lines if x])


def _labels(xs):
    return " · ".join(dict.fromkeys(x["label"] for x in xs))


def sheet_lines(sh, rep, base):
    """재무상태표에서 읽은 줄을 화면 글로 → (글, 근거) 목록."""
    if not sh:
        return [("재무상태표를 읽지 못했습니다 (원화 재무상태표를 찾지 못함).", None)]
    s = sum
    out = []
    cash, near = s(x["v"] for x in sh["cash"]), s(x["v"] for x in sh["near"])
    if sh["total"] is None:
        out.append((f"{sh['scope']} 재무상태표에서 현금및현금성자산 줄을 찾지 못했습니다.", _sheet_ev(rep)))
    else:
        say = f"현금성 자산 {_won(sh['total'])} = 현금및현금성자산 {_won(cash)}" + (f" + {_labels(sh['near'])} {_won(near)}" if sh["near"] else "")
        say += f" ({base} {sh['scope']} 재무상태표" + (f" · 연결로는 {_won(sh['con'])}" if sh.get("con") is not None else "") + ")"
        out.append((say, _sheet_ev(rep, *sh["cash"], *sh["near"])))
    if sh["fin"]:
        out.append((f"그 밖의 유동 금융자산 {_won(s(x['v'] for x in sh['fin']))} ({_labels(sh['fin'])}) — 펀드·대여금처럼 바로 못 쓰는 것이 섞일 수 있어 현금성 자산에 더하지 않았습니다.",
                    _sheet_ev(rep, *sh["fin"])))
    if sh["ca"] and sh["cl"]:
        out.append((f"유동자산 {_won(sh['ca']['v'])} · 유동부채 {_won(sh['cl']['v'])} (유동비율 {sh['ca']['v'] / sh['cl']['v']:.0%})", _sheet_ev(rep, sh["ca"], sh["cl"])))
    if sh["debt"]:
        out.append((f"사채와 별도로 1년 안에 갚거나 연장해야 할 차입금 {_won(s(x['v'] for x in sh['debt']))} ({_labels(sh['debt'])})", _sheet_ev(rep, *sh["debt"])))
    return out


def classify(sh, at_base, base):
    """기준일 재무상태표의 유동·비유동 분류를 발행조건과 견준다 → {tone, text, lines: 견준 재무상태표 줄}.
    기준일부터 12개월 안에 상환을 요구받을 수 있는 회차는 유동이어야 한다. 비유동부채에 적힌 전환사채 등의 장부금액이
    '12개월 뒤에야 상환을 요구받는 회차'의 상환금액 합계보다 많으면 알린다 (조항을 모르는 회차는 비유동일 수 있다고 본다)."""
    if not at_base:
        return None
    if not sh:
        return {"tone": "na", "text": "재무상태표를 읽지 못해 유동·비유동 분류를 견주지 못했습니다.", "lines": []}
    if sh["scope"] != "별도":
        return {"tone": "na", "text": "별도 재무상태표를 찾지 못해 유동·비유동 분류를 견주지 못했습니다 (연결에는 종속회사의 사채가 섞일 수 있습니다).", "lines": []}
    if not sh["split"]:
        return {"tone": "na", "text": "재무상태표가 유동·비유동을 나누지 않아 분류를 견주지 못했습니다.", "lines": []}
    if any(b["bal0"] is None for b in at_base):
        return {"tone": "na", "text": "미상환 사채 표의 잔액 단위를 모르는 회차가 있어 유동·비유동 분류를 견주지 못했습니다.", "lines": []}
    cur, non = sh["mez"]["유동"], sh["mez"]["비유동"]
    lines = cur + non
    if not lines:
        mixed = [x for x in sh["debt"] if "사채" in x["label"] or "장기부채" in x["label"]]
        return {"tone": "na", "lines": [], "text": f"{base} 재무상태표에 전환사채·신주인수권부사채·교환사채 줄이 따로 없어 유동·비유동 분류를 견주지 못했습니다"
                + (f" ({_labels(mixed)} 줄에 합쳐 적었을 수 있습니다)." if mixed else " (다른 줄에 합쳐 적었을 수 있습니다).") + " 주석의 사채 내역에서 확인하세요."}
    v_cur, v_non = sum(x["v"] for x in cur), sum(x["v"] for x in non)
    head = f"{base} 재무상태표의 전환사채 등: 유동부채 {_won(v_cur)} · 비유동부채 {_won(v_non)}"
    full = sum(b["bal0"] * b["top"] for b in at_base)
    if v_cur + v_non > full * CARRY_TOL + 1:
        return {"tone": "na", "lines": lines, "text": f"{head} — 남은 회차의 상환금액 합계({_won(full)})보다 커서 유동·비유동 분류를 견주지 못했습니다 "
                "(공정가치로 측정했거나, 정기보고서 표에 없는 사채가 들어 있을 수 있습니다)."}

    def over(nonx, bonds, word):
        """비유동에 적힌 금액이 '12개월 뒤에야 상환을 요구받는 회차'(조항·날짜를 모르는 회차 포함)의 상환금액보다 많은가 → 까닭 글 또는 None."""
        need = sorted((b for b in bonds if b["base_cur"]), key=lambda b: b["base_next"]["date"])
        may = [b for b in bonds if not b["base_cur"]]
        room = sum(b["bal0"] * b["top"] for b in may)
        if not need or sum(x["v"] for x in nonx) <= room * CARRY_TOL + 1:
            return None
        when = _join(f"{b['name']} {b['base_next']['date']} {b['base_next']['what']}" for b in need)
        if not may:
            return f"공시된 조건으로는 남은 {word} 모두 그날부터 12개월 안에 상환을 요구받을 수 있습니다 ({when})."
        return (f"12개월 뒤에야 상환을 요구받는 회차({_join(b['name'] for b in may)})의 상환금액은 모두 {_won(room)}뿐이고, "
                f"나머지는 12개월 안에 상환을 요구받을 수 있습니다 ({when}).")
    why = over(non, at_base, "회차")
    if not why:
        cb = [x for x in non if "전환사채" in x["label"] and not re.search(r"교환사채|신주인수권부사채", x["label"])]
        w2 = over(cb, [b for b in at_base if b["kind"] == "CB"], "전환사채") if cb else None
        why = w2 and f"이 가운데 비유동부채의 전환사채 {_won(sum(x['v'] for x in cb))}: {w2}"
    if why:
        return {"tone": "bad", "lines": lines, "text": f"{head}. {why} 12개월 넘게 상환을 미룰 권리가 없는 사채는 만기가 멀어도 유동부채입니다 — "
                "조기상환 조항이 바뀌었는지, 비유동으로 둔 근거가 무엇인지 확인하세요."}
    hazy = [b for b in at_base if b.get("cut_late")]
    if hazy:
        return {"tone": "na", "lines": lines, "text": f"{head} — {_join(b['name'] for b in hazy)}의 조기상환청구권 삭제가 기준일 뒤({hazy[0]['cut_late']})에 공시돼, "
                "기준일의 분류를 공시된 조건과 견주지 못했습니다 (삭제 전 조기상환일로 따져야 합니다)."}
    return {"tone": "good", "lines": lines, "text": f"{head} — 공시된 조기상환일·만기와 어긋나는 점을 찾지 못했습니다."}


def blocked(kind, other, px, strike, f, today, when):
    """주가와 전환가를 견줄 수 없는 까닭 (견줄 수 있으면 None) — 이런 회차는 상환 쪽으로 본다."""
    w, f = WORD[kind], f or {}
    if kind == "BW":
        return "신주인수권을 행사해도 사채는 그대로 남을 수 있어(현금으로 납입) 주가와 관계없이 상환 가능액으로 봅니다."
    if other:
        return f"교환 대상이 다른 회사({other}) 주식이라 주가를 견주지 않았습니다 — 상환 쪽으로 보았습니다."
    if not px:
        return "견줄 주가가 없어 상환 쪽으로 보았습니다."
    if not strike:
        return f"{w}가를 읽지 못해 상환 쪽으로 보았습니다."
    start, end = f.get("전환초일"), f.get("전환말일")
    if end and end < today:
        return f"{w}청구기간이 {end}에 끝나 상환만 남았습니다."
    if start and when and start > when:
        return f"{w}청구기간({start}부터)이 그날보다 늦게 시작해 그때는 상환만 요구할 수 있습니다."
    return None


def lean(kind, other, px, strike, rate, f, today, when):
    """→ ('cash' 상환 쪽 | 'conv' 전환 쪽, 글). 주가를 못 견주는 회차는 상환 쪽으로 본다."""
    why = blocked(kind, other, px, strike, f, today, when)
    if why:
        return "cash", why
    w = WORD[kind]
    ratio, need = px["close"] / strike, rate or 1.0
    say = f"주가 {px['close']:,.0f}원({px['date']} 종가)은 {w}가 {strike:,.0f}원의 {ratio:.0%}"
    if ratio >= need:
        return "conv", say + f" — 주식으로 바꾸는 쪽이 유리합니다 (상환금액은 원금의 {need:.1%})."
    return "cash", say + " — 상환을 요구하는 쪽이 유리합니다."


def price_now(co, today, memo):
    """최근 종가 {date, close, url} (장중의 오늘 값은 뺀다). 못 받으면 None.
    지난 날짜로 보는 중이면(dart.asof) 받은 종가가 오늘까지의 병합·분할로 고쳐져 있으므로 그때 종가로 되돌린다."""
    code = co.get("stock_code")
    if not code:
        return None
    try:
        res, suffix = market.yahoo_chart(code, co.get("corp_cls") or "K", today, months=2)
        rows = market.chart_rows(res, today)
        now = dt.datetime.now(dart._KST)
        if rows and rows[0][0] == now.date().isoformat() and now.time() < dt.time(15, 40):
            rows = rows[1:]
        if not rows:
            raise RuntimeError("최근 두 달 시세가 없습니다.")
        unit = dart.price_divisor_after(dart.actions_now(co["corp_code"]), rows[0][0])[0] if dart.asof_date() else 1.0
    except Exception as ex:
        memo.append(f"주가를 받지 못했습니다: {ex}")
        return None
    if _days(rows[0][0], today) > 7:
        memo.append(f"마지막 종가가 {rows[0][0]}입니다 — 거래정지 중일 수 있습니다.")
    return {"date": rows[0][0], "close": rows[0][1] / unit, "url": f"https://finance.yahoo.com/quote/{code}.{suffix}/history"}


_COLS = ("DT", "FDT", "EN", "PR", "AMN")


def _row_ev(rep, g, key):
    """정기보고서 '미상환 사채 발행현황' 표에서 그 회차 줄의 만기일(FDT)·전환가(PR)·잔액(AMN) 칸.
    줄을 찾는 길잡이 = 표 제목 → 그 줄의 발행일 → (그 칸보다 앞에 있으면) 권면총액. 잔액이 권면총액과 같은 숫자여도 뒤 칸이 칠해진다."""
    title = f"{rep['report_nm']} — 미상환 사채 발행현황"
    if not g or not g.get(key):
        return _ev(rep["rcept_no"], title)
    guide = [g[k] for k in ("DT", "EN") if g.get(k) and _COLS.index(k) < _COLS.index(key)]
    return _ev(rep["rcept_no"], title, _mark(None, g[key], sec=["미상환"] + guide))


def _decision_ev(c, e=None, amount=None, price=None, phrase=None):
    """발행결정 공시에서 그 조기상환일·만기와 상환율, 또는 권면총액·전환가, 또는 글귀 하나."""
    it = c["it"]
    title = f"{KIND_NAME[c['kind']]}권 발행결정 ({dart._iso(it['rcept_no'][:8])})"
    if phrase:
        return _ev(it["rcept_no"], title, _mark(None, phrase))
    if amount:
        return _ev(it["rcept_no"], title, _mark(["권면(전자등록)총액", "권면총액"], f"{amount:,.0f}"))
    if price:
        return _ev(it["rcept_no"], title, _mark([dart.LABEL[c["kind"]][0], "가액"], f"{price:,.0f}"))
    if not e:
        return _ev(it["rcept_no"], title)
    ds = _dates(e["date"])
    if e["what"] == "만기":
        marks = [_mark(["사채만기일", "만기일"], *ds)]
        if e["rate"] and not e["est"]:
            marks.append(_mark(["원금상환방법", "만기일에", "만기"], *_rates(e["rate"])))
    elif e["rate"] and not e["est"]:
        marks = [_mark(ds, *_rates(e["rate"]))]
    else:
        marks = [_mark(None, *ds, sec="조기상환")]
    return _ev(it["rcept_no"], title, *marks)


def build(c, f, fraw, st, ctx):
    """회차 하나의 화면 줄. c = {it, row, kind, seq}, f = 발행조건 값, st = state(), ctx = 날짜·주가·보고서."""
    today, h12, fy_end, fy12, base, rep = ctx["today"], ctx["h12"], ctx["fy_end"], ctx["fy12"], ctx["base"], ctx["rep"]
    row, it, kind = c["row"], c["it"], c["kind"]
    f = f or {}
    w = WORD[kind]
    issue = (row and row["issue"]) or f.get("발행일") or (it and _pay(it))
    said = f.get("만기일") or (it and dart.kdate((it.get("raw") or {}).get("bd_mtd") or ""))
    maturity = (row and row["maturity"]) or said
    changed = bool(row and row["maturity"] and said and row["maturity"] != said)
    years = dart.months_between(issue, maturity) / 12 if issue and maturity else 0
    perp = years >= PERP_YEARS
    unk = amt_unknown(row)
    face = (row and not unk and row["face"]) or f.get("발행총액") or (it and dart.num(it.get("bd_fta")))
    evs = events(f if it else None, issue, maturity, changed)
    unknown = put_unknown(c, f if it else None)
    cut = dart._iso(it["rcept_no"][:8]) if it and f.get("Put삭제") else None
    b = {"name": _name(kind, c["seq"]), "kind": kind, "seq": c["seq"], "rc": it and it["rcept_no"], "src": c.get("src") or "table",
         "issue": issue, "maturity": maturity, "face": face, "bal0": None if unk else (row and row["balance"]) or face or 0, "balance": st["bal"], "price": st["price"],
         "events": evs, "put_unknown": unknown, "top": 1.0 if perp else max([e["rate"] or 1.0 for e in evs] + [1.0]), "lines": [], "evs": [], "flags": [],
         "said": said if changed else None,
         "cut_late": cut if cut and cut > base else None}

    def add(text, ev=None):
        b["lines"].append(text)
        b["evs"].append(ev)
    g = row and ctx["cells"].get((row["seq"], row["issue"]))
    if row and unk:
        add(f"{base} 잔액을 원으로 읽지 못했습니다 — 정기보고서 '미상환 사채 발행현황' 표에 "
            + ("잔액 칸을 읽지 못했습니다" if row.get("unread") else "금액 단위가 적혀 있지 않습니다 (단위 모름)")
            + f" · 표에 적힌 잔액 '{row.get('raw_balance') or '-'}'. 원문 표에서 단위와 잔액을 확인하세요.", _row_ev(rep, g, "AMN"))
        if b["balance"] is None:
            b["flags"].append("잔액 단위 모름")
    elif row:
        add(f"{base} 잔액 {_won(row['balance'])}" + (f" (발행 {_won(row['face'])})" if row["face"] and abs(row["face"] - row["balance"]) > 1 else "")
            + " — 정기보고서 '미상환 사채 발행현황' 표", _row_ev(rep, g, "AMN"))
    elif c.get("src") == "new":
        add(f"발행 {_won(face)} · 납입 {c['pay']} — 정기보고서 기준일({base}) 뒤에 발행돼 보고서 표에는 아직 없습니다 (실제 납입은 증권발행결과 공시로 확인).",
            _decision_ev(c, amount=face))
    else:
        add(f"발행 {_won(face)} — 정기보고서에 미상환 사채 표가 없어 발행결정 공시와 그 뒤 공시로 잔액을 셌습니다.", _decision_ev(c, amount=face))
    h = st["bal_ev"]
    if h and (b["bal0"] is None or abs((h["balance"] or 0) - b["bal0"]) > 1):
        add(f"그 뒤 {_HIST_WORD[h['type']]}({h['date']})로 지금 잔액 {_won(h['balance'])}", _hist_ev(h, (h.get("ev_balance") or {}).get("text")))
    for p in st["puts"][:3]:
        add(f"{p['date']} 조기상환 청구로 {_won(p.get('amount'))} 취득 — 취득사유: {(p.get('reason') or '')[:60]}", _hist_ev(p, None))
    nxt = first(evs, today)
    b["base_next"] = first(evs, base, strict=True)
    b["base_cur"] = bool(b["base_next"]) and b["base_next"]["date"] <= _add_year(base, 1)
    if nxt:
        amt = None if b["balance"] is None else b["balance"] * (nxt["rate"] or 1.0)
        b["next"] = {"date": nxt["date"], "what": nxt["what"], "rate": nxt["rate"], "est": nxt["est"], "amount": amt, "days": _days(today, nxt["date"])}
        rate = (f"상환율 {nxt['rate']:.4%}" + (" (공시의 수익률로 셈한 추정)" if nxt["est"] else "")) if nxt["rate"] else "상환율을 읽지 못해 원금으로 계산"
        puts = [e for e in evs if e["what"] == "조기상환"]
        more = [e for e in puts if e["date"] > nxt["date"]]
        if nxt["what"] == "조기상환":
            tail = f" · 그 뒤 조기상환일 {len(more)}번, 만기 {maturity}" if more else f" · 만기 {maturity}"
        elif puts:
            tail = " · 조기상환일은 모두 지났습니다"
        elif cut:
            tail = " · 조기상환청구권은 정정 공시로 삭제"
        elif it and not unknown and "Put초일" not in f and not f.get("Put일정"):
            tail = " · 발행결정 공시에 조기상환 조항 없음"
        else:
            tail = ""
        add(f"가장 이른 상환 요구일 {nxt['date']} {nxt['what']} ({b['next']['days']}일 뒤) · {rate} → "
            + (_won(amt) if amt is not None else "금액 모름 (잔액 단위 모름)") + tail, _decision_ev(c, nxt) if it else None)
    else:
        b["next"] = None
    b["in12"] = bool(nxt) and nxt["date"] <= h12
    if unknown:
        why = ("발행결정 공시를 찾지 못해" if not it else "발행결정 원문을 읽지 못해" if f.get("_doc_error") else "조기상환 조항은 있는데 날짜를 읽지 못해")
        add(f"{why} 조기상환일을 모릅니다 — 만기만 넣었습니다. 사채 인수계약의 조기상환 조항을 확인하세요.", _decision_ev(c) if it else None)
        b["flags"].append("조기상환일 미확인")
    if cut:
        word = re.sub(r"\s+", " ", (((fraw or {}).get("Put삭제") or {}).get("evidence") or [{}])[0].get("text") or "조기상환청구권 삭제")
        add(f"발행결정 정정 공시({cut})에 {dart.quoted(word)} 적혀 있어 조기상환일을 넣지 않았습니다 — 삭제를 정한 합의서와 조건 변경 회계처리를 확인하세요."
            + (f" 삭제 공시가 기준일({base}) 뒤여서, 기준일에는 조기상환청구권이 남아 있었을 수 있습니다." if b["cut_late"] else ""), _decision_ev(c, phrase=word))
        b["flags"].append("조기상환권 삭제")
    note = (fraw or {}).get("Put일정", {}).get("note") or ""
    if "⚠" in note:
        add("조기상환 일정표에 정정 전·후 표가 섞였을 수 있습니다 — 원문의 일정표와 대조하세요.", _decision_ev(c))
        b["flags"].append("일정표 대조")
    if changed:
        pe = [dart.kdate(x) for x in re.findall(r"(?<!\d)20\d\d\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2}", (g or {}).get("PE") or "")]
        pe_end = pe[-1] if len(pe) >= 2 else None
        odd = bool(pe_end and pe_end > row["maturity"])
        add(f"만기가 발행결정 공시({said})와 정기보고서 표({row['maturity']})에서 다릅니다 — 만기를 {'늦춘' if row['maturity'] > said else '앞당긴'} 합의가 있었는지, "
            "표를 잘못 적은 것인지 확인하세요" + (f" (표의 {PERIOD[kind]}이 {pe_end}까지여서 표의 만기일이 잘못 적혔을 수 있습니다)" if odd else "")
            + ". 합의로 바뀌었다면 바뀐 조기상환·이자 조건과 조건 변경 회계처리도 봐야 합니다. 이 화면은 표의 만기를 썼고, 조기상환일은 발행결정 공시의 일정표입니다.",
            _row_ev(rep, g, "FDT"))
        b["flags"].append("만기 불일치")
    if perp:
        add(f"만기가 발행일부터 {years:.0f}년 뒤입니다 — 자본으로 분류하는 영구채(신종자본증권)일 수 있습니다. 그렇다면 부채의 유동·비유동 분류 대상이 아니니, "
            "발행조건(발행회사가 만기를 늦추거나 이자 지급을 미룰 수 있는지)과 자본으로 분류한 근거를 확인하세요.",
            _row_ev(rep, g, "FDT") if row else _decision_ev(c, nxt) if it and nxt else None)
        b["flags"].append("영구채 확인")
    other = None
    if it and kind == "EB":
        try:
            other = dart.exchange_other(it)
        except Exception:
            other = None
    if nxt:
        b["lean"], say = lean(kind, other, ctx["px"], b["price"], nxt["rate"], f, today, nxt["date"])
        seen = not blocked(kind, other, ctx["px"], b["price"], f, today, nxt["date"])
        b["ratio"] = ctx["px"]["close"] / b["price"] if seen else None
        pe = st["price_ev"]
        ev = (_hist_ev(pe, (pe.get("ev_price") or {}).get("text"), ["조정후", "조정 후"]) if pe else _row_ev(rep, g, "PR") if row
              else _decision_ev(c, price=b["price"]) if it else None)
        floor = f.get("Refix최소")
        if kind != "BW" and f.get("상하향조정") in ("하", "상하") and floor and b["price"] and floor < b["price"] - 0.5:
            say += f" 주가가 내리면 {w}가는 {floor:,.0f}원까지 낮아질 수 있습니다(시가하락 조정)."
        add(say, ev if seen else None)
    else:
        b["lean"] = b["ratio"] = None
    fn = first(evs, fy_end, strict=True)
    if fn:
        cur = fn["date"] <= fy12
        b["fy"] = {"date": fn["date"], "what": fn["what"], "cur": cur}
        conv_open = f.get("전환초일") and f["전환초일"] <= fy12 and (not f.get("전환말일") or f["전환말일"] > fy_end)
        if cur:
            b["fy"]["say"] = "유동 대상"
            add(f"사업연도 말({fy_end}) 기준: {fn['date']} {fn['what']} — 12개월 안이라 유동부채로 분류할 회차입니다.")
        elif unknown:
            b["fy"]["say"] = "조항 미확인"
            add(f"사업연도 말({fy_end}) 기준: 만기 {fn['date']}만 보면 12개월 뒤지만 조기상환일을 몰라 분류를 말하기 어렵습니다.")
        elif cut and cut > fy_end:
            b["fy"]["say"] = "삭제 시점 확인"
            add(f"사업연도 말({fy_end}) 기준: 조기상환청구권 삭제가 그 뒤({cut})에 공시됐습니다 — 사업연도 말에 조기상환청구권이 남아 있었다면 "
                "삭제 전 조기상환일로 분류해야 하니, 삭제를 합의한 날을 확인하세요.")
        elif perp:
            b["fy"]["say"] = "영구채 · 자본 분류 확인"
            add(f"사업연도 말({fy_end}) 기준: 가장 이른 상환 요구일이 {fn['date']} {fn['what']} — 부채로 분류했다면 비유동이고, "
                "자본으로 분류한 영구채라면 유동·비유동 분류 대상이 아닙니다.")
        else:
            b["fy"]["conv"] = bool(conv_open and kind != "BW" and f.get("상하향조정") in ("하", "상하"))
            b["fy"]["say"] = "비유동 가능 · 전환권 확인" if b["fy"]["conv"] else "비유동 가능"
            add(f"사업연도 말({fy_end}) 기준: 가장 이른 상환 요구일이 {fn['date']} {fn['what']} — 12개월 뒤라 비유동으로 둘 수 있습니다."
                + (f" 다만 시가하락 조정 조항이 있어 {w}권을 부채로 분류했다면, {w}청구기간({f['전환초일']}~{f.get('전환말일') or ''})이 12개월 안에 열려 있어 유동입니다."
                   if b["fy"]["conv"] else ""))
    else:
        b["fy"] = None
    if not nxt:
        b["tone"], b["status"] = "na", "상환일 미확인"
    elif not b["in12"]:
        b["tone"], b["status"] = ("info", "12개월 뒤 · 조항 미확인") if unknown else ("info", "12개월 뒤") if cut else ("good", "12개월 뒤")
    elif b["lean"] == "conv":
        b["tone"], b["status"] = "info", f"12개월 안 · {w} 쪽 유리"
    else:
        b["tone"], b["status"] = "warn", "12개월 안 · 상환 쪽"
    return b


def judge(live, cash, base):
    """→ (tone, 상태 글, 합계, 알림 글 또는 None). cash = 현금성 자산(없으면 None)."""
    noamt = [b for b in live if b["balance"] is None]
    due = [b for b in live if b["in12"] and b["balance"] is not None]
    tot = {"n": len(live), "balance": sum(b["balance"] or 0 for b in live), "n12": len(due), "due12": sum(b["next"]["amount"] for b in due),
           "hot12": sum(b["next"]["amount"] for b in due if b["lean"] != "conv"), "cash": cash,
           "first": min(({"name": b["name"], **{k: b["next"][k] for k in ("date", "what", "amount")}} for b in due), key=lambda x: x["date"], default=None)}
    tot["cover"] = tot["due12"] / cash if cash else None
    blind = [b for b in live if b["balance"] is not None and (not b.get("next") or (b.get("put_unknown") and not b["in12"]))]
    tot["blind"], tot["blind_balance"] = len(blind), sum(b["balance"] or 0 for b in blind)
    tot["noamt"] = len(noamt)
    notes_ = [(f"상환일을 모르는 회차 {len(blind)}개 · 잔액 {_won(tot['blind_balance'])} ({_join(b['name'] for b in blind)}) — 조기상환일이나 만기를 읽지 못해 "
               "12개월 안 상환 금액에 넣지 못했습니다. 사채 인수계약의 조기상환 조항과 만기를 확인하세요.") if blind else None,
              (f"잔액 단위를 모르는 회차 {len(noamt)}개 ({_join(b['name'] for b in noamt)}) — 정기보고서 '미상환 사채 발행현황' 표에 금액 단위가 없거나 "
               "잔액 칸을 읽지 못해 금액 합계에 넣지 못했습니다. 원문 표에서 단위와 잔액을 확인하세요.") if noamt else None]
    note = " ".join(x for x in notes_ if x) or None
    blind = blind + noamt
    if not live:
        return "na", "미상환 사채 없음", tot, None
    if not due:
        return ("warn", "확인 필요", tot, note) if blind else ("good", "12개월 안 상환 없음", tot, None)
    tone, say, tot, text = _judge_due(due, cash, base, tot)
    if blind:
        if tone == "good":
            tone, say = "warn", "확인 필요"
        text = f"{text} {note}" if text else note
    return tone, say, tot, text


def _judge_due(due, cash, base, tot):
    """12개월 안 상환 금액을 현금과 견준다 → (tone, 상태 글, 합계, 알림 글 또는 None)."""
    names = _join(f"{b['name']} {b['next']['date']}" for b in sorted(due, key=lambda b: b["next"]["date"]))
    if not cash:
        return "warn", "현금 확인 불가", tot, f"12개월 안에 상환을 요구받을 수 있는 금액이 {_won(tot['due12'])}인데({names}) 재무상태표에서 현금을 읽지 못해 견주지 못했습니다."
    pct = f"{tot['cover']:.0%}"
    if tot["hot12"] > cash:
        return "bad", "확인 필요", tot, (f"12개월 안에 상환을 요구받을 수 있는 금액 {_won(tot['due12'])} 가운데 상환을 요구하는 쪽이 유리한 회차가 {_won(tot['hot12'])} — "
                                      f"현금성 자산 {_won(cash)}({base})보다 많습니다 ({names}). 상환 재원(차환·증자·사채권자와의 협의)과 경영진의 자금 계획을 확인하세요. "
                                      "계속기업 평가가 보는 기간(보고기간 말부터 적어도 12개월) 안의 일입니다.")
    if tot["due12"] > cash * WATCH:
        return "warn", "눈여겨볼 것", tot, (f"12개월 안에 상환을 요구받을 수 있는 금액 {_won(tot['due12'])}이 현금성 자산 {_won(cash)}({base})의 {pct}입니다 ({names})."
                                        + (f" 이 가운데 상환 쪽이 유리한 회차는 {_won(tot['hot12'])}입니다." if 0 < tot["hot12"] < tot["due12"] - 1 else
                                           " 지금 주가에서는 주식으로 바꾸는 쪽이 유리한 회차들이지만, 주가가 내리면 상환 요구로 바뀝니다." if not tot["hot12"] else ""))
    return "good", "여유", tot, None


def fy_signals(live, fy_end, which):
    """감사 대상 사업연도 말의 유동 분류 대상과, 전환권 때문에 유동일 수 있는 회차를 알린다."""
    out = []
    lab = f"사업연도 말({fy_end})"
    cur = sorted((b for b in live if b["fy"] and b["fy"]["cur"]), key=lambda b: b["fy"]["date"])
    if cur:
        out.append({"tone": "info", "text": f"{lab} 재무상태표에서 유동부채로 분류할 회차: " + _join(f"{b['name']}({b['fy']['date']} {b['fy']['what']})" for b in cur)
                    + " — 그날부터 12개월 안에 상환을 요구받을 수 있습니다." + (" 그 뒤 전환·상환으로 잔액이 달라졌으면 결산일 잔액으로 다시 보세요." if which == "지난" else "")})
    conv = [b for b in live if b["fy"] and b["fy"].get("conv")]
    if conv:
        out.append({"tone": "info", "text": f"{_join(b['name'] for b in conv)}: 조기상환일·만기는 {lab}부터 12개월 뒤지만 시가하락 조정 조항이 있습니다. "
                    "전환권을 자본이 아니라 부채(파생상품)로 분류했다면 전환청구가 12개월 안에 가능한 것만으로 유동부채입니다 — 주석의 전환권 분류를 확인하세요."})
    return out


def _check(corp_code, today):
    co = _try(("company", corp_code), lambda: dart.company(corp_code), 86400)
    if not co:
        raise RuntimeError("회사 정보를 받지 못했습니다.")
    memo = []
    h12 = _add_year(today, 1)
    items = _try(("disc", corp_code), lambda: dart.disclosures(corp_code), 1800) or []
    if not items:
        memo.append("공시 목록을 받지 못했습니다.")
    elif dart.cut_note(items):
        memo.append(dart.cut_note(items))
    try:
        allx = screen._memo(("cb_list", corp_code), lambda: dart.cb_list(corp_code), ttl=1800)
    except Exception as ex:
        allx = []
        memo.append(f"CB·BW·EB 발행결정 목록을 받지 못했습니다: {ex}")
    reps = balance.reports(corp_code, items)
    fy_end, which = fiscal(today, co.get("acc_mt"), reps)
    fy12 = _add_year(fy_end, 1)
    rep, table, cell, said, sh = None, [], {}, False, None
    for r in reps[:2]:
        try:
            table, cell, said = balance.outstanding(r["rcept_no"]), cells(r["rcept_no"]), declared(r["rcept_no"])
            rep = r
        except Exception as ex:
            memo.append(f"{r['report_nm']} 원문을 읽지 못했습니다: {ex}")
            continue
        try:
            sh = sheet_of(balance.balance_tables(r["rcept_no"]))
        except Exception as ex:
            memo.append(f"{r['report_nm']}의 재무상태표를 읽지 못했습니다: {ex}")
        break
    base = rep["period"] if rep else today
    if not rep:
        memo.append("정기보고서를 찾지 못해 발행결정 공시와 그 뒤 공시만으로 셌습니다 (현금은 견주지 못합니다).")
    cands, guess, used, groups = match(allx, table, base, said)
    paid, coming = fresh(groups, used, base, today)
    if guess and rep:
        memo.append(f"{rep['report_nm']}에 '미상환 사채 발행현황' 자리가 없어 발행결정 공시 가운데 만기가 남은 회차를 넣고 그 뒤 공시로 잔액을 셌습니다 — "
                    "이미 다 갚았거나 주식으로 바뀐 회차가 섞였을 수 있습니다.")
    late = later(items, base, memo) if cands or paid else []
    old = later(items, min(_pay(c["it"]) for c in guess), memo, "발행") if guess else []
    px = price_now(co, today, memo)
    ctx = {"today": today, "h12": h12, "fy_end": fy_end, "fy12": fy12, "base": base, "rep": rep, "cells": cell, "px": px}
    at_base, live, gone = [], [], []
    for c, src in [(c, "table") for c in cands] + [(c, "guess") for c in guess] + [(c, "new") for c in paid]:
        c["src"] = src
        it, row = c["it"], c["row"]
        if src == "new" and withdrawn(c, items):
            memo.append(f"{_name(c['kind'], c['seq'])} 발행결정(납입 예정 {c['pay']})은 철회·취소된 것으로 보여 뺐습니다.")
            continue
        fraw = None
        if it:
            try:
                fraw = dart.parse_cb(it["raw"], c["kind"])
            except Exception as ex:
                fraw = {"_doc_error": {"value": str(ex)}}
        f = {k: v.get("value") for k, v in fraw.items()} if fraw else None
        pool = late if src == "table" else [d for d in (old if src == "guess" else late) if d["rcept_dt"] > (_pay(it) or "").replace("-", "")]
        try:
            hist = dart.history(corp_code, c["seq"], c["kind"], pool) if pool else []
        except Exception as ex:
            hist = []
            memo.append(f"{_name(c['kind'], c['seq'])}의 기준일 뒤 공시를 읽지 못했습니다: {ex}")
        bal0 = None if amt_unknown(row) else row["balance"] if row else (dart.num(it.get("bd_fta")) or 0)
        st = state(hist, bal0, (row and row["price"]) or (f or {}).get("최초전환가격"))
        b = build(c, f, fraw, st, ctx)
        if src == "table":
            at_base.append(b)
        if b["balance"] is not None and b["balance"] < 1:
            gone.append(f"{b['name']} — 기준일 뒤 전환·취득으로 잔액 0")
        elif b["maturity"] and b["maturity"] < today:
            gone.append(f"{b['name']} — 만기 {b['maturity']} 지남 (잔액 {_won(b['balance'])}, 상환·전환 여부는 다음 보고서에서 확인)")
        else:
            live.append(b)
    if gone:
        memo.append("상환 부담에서 뺀 회차: " + " / ".join(gone))
    if coming:
        memo.append("아직 납입 전인 발행결정은 넣지 않았습니다: " + _join(f"{_name(c['kind'], c['seq'])}(납입 예정 {c['pay']})" for c in coming))
    if paid and any(b["src"] == "new" for b in live):
        memo.append("기준일 뒤 발행으로 들어온 돈(" + _join(f"{b['name']} {_won(b['face'])}" for b in live if b["src"] == "new") + ")은 현금성 자산에 들어 있지 않습니다.")
    live.sort(key=lambda b: (b["next"]["date"] if b["next"] else "9999", b["name"]))
    cash = sh and sh["total"]
    tone, status, tot, alert = judge(live, cash, base)
    sig = [{"tone": tone, "text": alert}] if alert else []
    cls = classify(sh, at_base, base)
    if cls and cls["tone"] == "bad":
        sig.append({"tone": "bad", "text": cls["text"]})
    sig += fy_signals(live, fy_end, which)
    moved = [b for b in live if "만기 불일치" in b["flags"]]
    if moved:
        sig.append({"tone": "warn", "text": "발행결정 공시와 정기보고서 표의 만기가 다른 회차: " + _join(f"{b['name']}(공시 {b['said']} · 표 {b['maturity']})" for b in moved)
                    + " — 만기를 바꾼 합의가 있었는지(있었다면 바뀐 조기상환 조건과 조건 변경 회계처리), 표를 잘못 적은 것인지 확인하세요."})
    forever = [b for b in live if "영구채 확인" in b["flags"]]
    if forever:
        sig.append({"tone": "info", "text": f"만기가 발행일부터 {PERP_YEARS}년 넘게 먼 회차: " + _join(f"{b['name']}(만기 {b['maturity']})" for b in forever)
                    + " — 자본으로 분류하는 영구채일 수 있으니 발행조건과 자본 분류 근거를 확인하세요."})
    dropped = [b for b in live if "조기상환권 삭제" in b["flags"]]
    if dropped:
        sig.append({"tone": "warn", "text": "정정 공시로 조기상환청구권이 삭제된 회차: " + _join(b["name"] for b in dropped)
                    + " — 조기상환일을 넣지 않았으니, 삭제를 정한 합의서와 조건 변경 회계처리를 확인하세요."})
    blind = [b for b in live if b["put_unknown"] and b["in12"]]
    if blind:
        sig.append({"tone": "warn", "text": "조기상환일을 읽지 못한 회차: " + _join(b["name"] for b in blind) + " — 만기만 넣었으니 사채 인수계약의 조기상환 조항을 확인하세요."})
    lines = sheet_lines(sh, rep, base) if rep else []
    if cls:
        lines.append((cls["text"], _sheet_ev(rep, *cls["lines"]) if cls["lines"] else None))
    if cls and cls["tone"] == "bad":
        tone, status = "bad", "확인 필요"
    keep = ("name", "kind", "seq", "rc", "src", "issue", "maturity", "face", "balance", "price", "next", "in12", "lean", "ratio", "fy", "tone", "status", "lines", "evs", "flags")
    return {"corp": {"corp_code": corp_code, "corp_name": co.get("corp_name"), "stock_code": co.get("stock_code")}, "asof": today, "h12": h12,
            "fy": {"end": fy_end, "h12": fy12, "which": which},
            "report": rep and {"rc": rep["rcept_no"], "t": rep["report_nm"], "base": base, "table": bool(table), "said_none": bool(said and not table)},
            "price": px, "cash": sh and {"total": sh["total"], "scope": sh["scope"], "con": sh.get("con")},
            "bonds": [{k: b[k] for k in keep} for b in live], "totals": tot,
            "sheet": {"lines": [t for t, _ in lines], "evs": [e for _, e in lines]},
            "signals": sig, "notes": memo, "skipped": SKIPPED, "tone": tone, "status": status,
            "count": {t: sum(1 for b in live if b["tone"] == t) for t in TONE}}


def check(corp_code, today=None):
    if not re.fullmatch(r"\d{8}", str(corp_code or "")):
        raise ValueError("회사 코드 형식 오류")
    today = today or dt.datetime.now(dart._KST).date().isoformat()
    return screen._memo(("repay", corp_code, today), lambda: _check(corp_code, today), ttl=1800)
