"""자금 흐름 추적 — 조달한 돈을 어디에 쓰겠다고 했고, 회사가 어떻게 썼다고 밝혔으며, 그 뒤 어떤 지출 공시가 나왔는지 시간 순서로 잇는다
(감사인의 부정위험 평가·자금 거래 확인 참고).

조달: CB·BW·EB 발행결정(DART 구조화 자료의 '자금조달의 목적')과 유상증자결정 원문(표준 양식 칸).
회사가 밝힌 사용: 가장 최근 정기보고서 '증권의 발행을 통해 조달된 자금의 사용실적' 표 (공모·사모 사용내역, 미사용자금 운용내역).
그 뒤 지출: 타법인 출자·금전대여·유형자산 취득·영업양수·사채 만기 전 취득 공시 원문.

돈에는 꼬리표가 없다 — '이 조달로 저 지출을 했다'고 단정하지 않고, 나란히 놓아 확인할 자리를 찾는다. 공시 의무에 못 미치는 지출은 보이지 않는다.

상태(tone): bad = 확인 필요 · warn = 눈여겨볼 것 · info = 진행 중 · good = 계획대로 · na = 자료 없음
"""
import datetime as dt
import html
import re

import dart
import notes
import screen
from listing import _add_year, _days, _eok, _ev, _mark, _try

YEARS = 3
LINK_DAYS = 365
AHEAD_DAYS = 90
SOON_DAYS = 180
STALE_DAYS = 365
TABLE_DAYS = 730
BIG = 0.10
DOC_CAP = 24
RI_CAP = 16
RESULT_CAP = 10

PURPOSE = (("fclt", "시설자금"), ("bsninh", "영업양수자금"), ("op", "운영자금"), ("dtrp", "채무상환자금"), ("ocsa", "타법인 증권 취득자금"), ("etc", "기타자금"))
USES = PURPOSE + (("loan", "대여"), ("own", "자기주식 취득"), ("fin", "금융상품·펀드"))
PNAME = dict(USES)
RI_CODE = {"fclt": "FND_USE1", "bsninh": "FND_USE_SQ", "op": "FND_USE2", "dtrp": "FND_USE_RD", "ocsa": "ANC_ACQ_AMT", "etc": "FND_USE3"}
KIND_NAME = {"CB": "전환사채", "BW": "신주인수권부사채", "EB": "교환사채", "RI": "유상증자", "IPO": "상장 공모", "ETC": "기타 조달"}
TONE = {"good": 0, "na": 1, "info": 2, "warn": 3, "bad": 4}
STATE = {"diff": ("bad", "계획과 다르게 사용"), "stale": ("warn", "1년 넘게 미사용"), "unused": ("info", "미사용"), "part": ("info", "일부 미사용"),
         "ok": ("good", "계획대로 사용"), "future": ("info", "납입 전"), "nopay": ("info", "납입일 미정"), "cancel": ("na", "철회"),
         "after": ("info", "보고서 기준일 뒤 납입"), "missing": ("warn", "사용내역 표에 없음"), "old": ("na", "표에 없음 (오래된 조달)"),
         "notable": ("na", "사용내역 표 없음"), "unread": ("na", "표를 읽지 못함"),
         "noplan": ("warn", "계획금액을 읽지 못함")}
_CAT = (("ocsa", r"타\s*법인|증권\s*취득|지분\s*(?:취득|인수|투자)|출자|(?<!자기)(?<!자기\s)주식\s*(?:취득|인수)|인수\s*자금|M\s*&\s*A"),
        ("bsninh", r"영업\s*양수"),
        ("dtrp", r"채무|상환|차입금|대출금"),
        ("fclt", r"시설|설비|공장|건물|토지|부지|유형\s*자산|증설|건설|기계"),
        ("op", r"운영|운전|원재료|원자재|(?<!기)자재|인건비|급여|연구|개발|R\s*&\s*D|임상|마케팅|경상|판관비|구입\s*대금|(?<!자사주)(?<!자사주\s)(?<!자기주식)(?<!자기주식\s)매입|유동성"),
        ("loan", r"대여(?!금?\s*(?:상환|회수))"),
        ("own", r"자기\s*주식|자사주"),
        ("fin", r"금융\s*상품|펀드|수익\s*증권|투자\s*조합|가상\s*자산|암호\s*화폐|비트코인"))
OUT = (("타법인 출자", r"타법인주식및출자증권(?:취득|양수)결정|주권관련사채권(?:의)?(?:취득|양수)결정"),
       ("금전대여", r"금전대여결정"),
       ("유형자산 취득", r"유형자산(?:취득|양수)결정|신규시설투자"),
       ("영업양수", r"영업양수결정"),
       ("선급금 지급", r"선급금지급결정"),
       ("사채 만기 전 취득", r"발행후만기전사채취득"))
OUT_PURPOSE = {"타법인 출자": "ocsa", "유형자산 취득": "fclt", "영업양수": "bsninh", "사채 만기 전 취득": "dtrp"}
WHO_LABEL = {"타법인 출자": "회사명", "금전대여": "성명(법인명)", "유형자산 취득": "거래상대방", "영업양수": "회사명", "선급금 지급": "상대방"}
_OWNER_SIDE = r"최대\s*주주|특수\s*관계|특별\s*관계|임원|대표\s*이사|주요\s*주주|등기\s*이사|사내\s*이사|감사"
_GROUP_SIDE = r"계열|관계\s*회사|관계\s*기업|종속\s*회사|자회사|관련\s*회사|손자\s*회사|피투자"
_IDLE_RISK = r"전환사채|신주인수권|교환사채|사모|펀드|조합|대여|출자|주식|지분|파생|ELS|DLS|수익증권"
_BORROWED = r"사채\s*발행|차입|대출|증자|조달"
_NONE = re.compile(r"(?:해당|차이|변동|특이)?(?:사항)?(?:이|은|가)?(?:없음|없습니다|미해당|해당없음|N/?A|미정)?", re.I)
_SUMS = {"합계", "계", "소계", "총계", "누계"}
SKIPPED = ["공시 기준에 못 미치는 지출 (자기자본·자산총액의 일정 비율 미만인 출자·대여·자산 취득)", "은행 차입·회사채 등 다른 조달과 영업으로 번 돈의 사용",
           "실제 계좌의 입출금 (이 화면은 공시와 보고서에 적힌 것만 봅니다)", "채무보증·담보제공, 자기주식 취득, 종속회사 안에서의 자금 이동"]


def _sq(s):
    return re.sub(r"\s+", "", s or "")


def _has(s):
    """칸에 뜻 있는 글이 있는가 ('-', '해당사항 없음' 같은 빈 표시는 없는 것으로)."""
    return not _NONE.fullmatch(re.sub(r"[-–—ㆍ·.,()]", "", _sq(s)))


def _text(s, n=60):
    s = re.sub(r"\s+", " ", s or "").strip()
    return None if not _has(s) else (s if len(s) <= n else s[:n - 1] + "…")


def _amt(v):
    if v is None:
        return "금액 없음"
    if abs(v) < 1:
        return "0원"
    return _eok(v) + "원" if abs(v) >= 1e7 else f"{v / 1e4:,.0f}만원"


def _cats(text):
    """표의 글 → 목적 갈래 묶음 (아무 낱말도 없으면 기타)."""
    if not _has(text):
        return set()
    return {k for k, pat in _CAT if re.search(pat, text, re.I)} or {"etc"}


def _lab(text, n=10):
    """형광펜이 그 줄을 찾을 때 쓰는 이름표 — 칸 글의 앞머리."""
    return _sq(text)[:n] if _has(text) else None


def _kind_of(po_type):
    s = _sq(po_type)
    if re.search(r"신주인수권부|BW", s):
        return "BW"
    if re.search(r"교환사채|EB", s):
        return "EB"
    if re.search(r"전환사채|CB", s):
        return "CB"
    if re.search(r"증자|우선주|보통주|배정|일반공모", s):
        return "RI"
    return "IPO" if re.search(r"상장|기업공개|IPO|공모", s, re.I) else "ETC"


def _no(s):
    m = re.search(r"\d+", s or "")
    return int(m.group()) if m else None


def _tone(*ts):
    return max((t for t in ts if t), key=lambda t: TONE[t], default="na")


def _dates(raw, iso):
    """날짜가 원문에 적혔을 글자 후보 — 적힌 그대로 · 2026-01-06 · 2026.01.06 · 2026년 01월 06일."""
    if not iso:
        return [raw] if raw else []
    y, m, d = iso.split("-")
    return [x for x in dict.fromkeys([raw, iso, f"{y}.{m}.{d}", f"{y}년 {m}월 {d}일", f"{y}년 {int(m)}월 {int(d)}일"]) if x]


def bond_raises(corp_code, since, memo, names=None):
    """(상품, 회차)마다 가장 최근 정정본. 정정 횟수와 납입일이 바뀐 흐름도 같이 적는다.
    names = {접수번호: 공시 제목} — 같은 회차 번호로 새로 낸 발행결정(제목에 [정정] 머리가 없음)은 다른 조달로 센다."""
    names = names or {}
    try:
        allx = screen._memo(("cb_list", corp_code), lambda: dart.cb_list(corp_code), ttl=1800)
    except Exception as ex:
        memo.append(f"CB·BW·EB 발행결정 목록을 받지 못했습니다: {ex}")
        return []
    memo += [dart.skip_note(allx)] if dart.skip_note(allx) else []
    groups = {}
    for it in allx:
        groups.setdefault((it["kind"], (it.get("bd_tm") or "").lstrip("0") or it["rcept_no"]), []).append(it)
    out = []
    for (kind, tm), xs in groups.items():
        xs.sort(key=lambda x: x["rcept_no"])
        runs = []
        for x in xs:
            nm = names.get(x["rcept_no"])
            if not runs or (nm is not None and not re.match(r"\s*\[", nm)):
                runs.append([])
            runs[-1].append(x)
        for run in runs:
            last, raw = run[-1], run[-1].get("raw") or {}
            pay, first = dart.kdate(raw.get("pymd")), dart._iso(run[0]["rcept_no"][:8])
            if (pay or first) < since:
                continue
            pays = []
            for x in run:
                p = dart.kdate((x.get("raw") or {}).get("pymd"))
                if p and (not pays or pays[-1] != p):
                    pays.append(p)
            no = _no(tm) if len(tm) < 6 else None
            uses = [[(k, name, dart.num((x.get("raw") or {}).get("fdpp_" + k)) or 0) for k, name in PURPOSE] for x in run]
            i = len(run) - 1
            while i > 0 and _set(uses[i - 1]) == _set(uses[-1]):
                i -= 1
            r = {"kind": kind, "tm_no": no, "name": (f"제{no}회 " if no else "") + KIND_NAME[kind], "rc": last["rcept_no"],
                 "doc": f"{KIND_NAME[kind]}권 발행결정", "filed": dart._iso(last["rcept_no"][:8]), "decided": dart.kdate(raw.get("bddd")) or first,
                 "first": first, "pay": pay, "pay_raw": raw.get("pymd"), "pays": pays, "fixes": len(run) - 1, "amount": dart.num(raw.get("bd_fta")),
                 "method": _text(raw.get("bdis_mthn"), 20), "purpose": uses[-1],
                 "fixed": len(run) > 1 or bool(re.match(r"\s*\[", names.get(last["rcept_no"]) or ""))}
            if i > 0:
                r["was"] = {"purpose": uses[i - 1], "rc": run[i - 1]["rcept_no"], "filed": dart._iso(run[i - 1]["rcept_no"][:8])}
                r["changed_at"] = dart._iso(run[i]["rcept_no"][:8])
            out.append(r)
    return out


_RI = re.compile(r"유\s*(?:무\s*)?상\s*증자\s*결정")


def rights_raises(items, since, memo, codes=None):
    """유상증자결정 원문의 표준 양식 칸 → 조달 (items는 최신순). 같은 이사회결의·증자방식의 공시들은 한 결정의 정정본으로 합친다 —
    정정으로 주식 수·금액이 바뀌어도 같은 결정이다. 처음 공시가 둘 이상이면(같은 날 따로 결의한 증자) 정정본을 그때 가장 닮은 쪽에 붙인다."""
    codes = codes or (lambda rc: notes._codes(rc)[0])
    floor = _add_year(since, -1).replace("-", "")
    docs = [d for d in items if _RI.search(d.get("report_nm") or "") and dart.own(d["report_nm"]) and not dart.attach_only(d["report_nm"]) and d["rcept_dt"] >= floor]
    vers, later, left, failed = [], [], RI_CAP, []

    def load(d):
        nonlocal left
        left -= 1
        try:
            K = codes(d["rcept_no"])
        except Exception:
            failed.append(d)
            return None
        purpose = [(k, name, dart.num(K.get(RI_CODE[k])) or 0) for k, name in PURPOSE]
        shares = sum(dart.num(K.get(c)) or 0 for c in ("CST_CNT", "PST_CNT"))
        amount = sum(a for _, _, a in purpose) or sum((dart.num(K.get(c)) or 0) * (dart.num(K.get(p)) or 0)
                                                      for c, p in (("CST_CNT", "CST_ISS_VAL"), ("PST_CNT", "PST_ISS_VAL")))
        v = {"rc": d["rcept_no"], "filed": dart._iso(d["rcept_dt"]), "fixed": bool(re.match(r"\s*\[", d["report_nm"])), "board": dart.kdate(K.get("DRC_DT")),
             "pay": dart.kdate(K.get("PYM_DT")), "pay_raw": K.get("PYM_DT"), "method": _text(K.get("CI_MTH"), 24), "purpose": purpose, "shares": shares,
             "amount": amount or None}
        vers.append(v)
        return v

    hold = None
    for d in docs:
        fixed = bool(re.match(r"\s*\[", d["report_nm"]))
        if left <= 0 or (fixed and hold and d["rcept_dt"] >= hold):
            later.append(d)
            continue
        v = load(d)
        hold = ((v["board"] or "").replace("-", "") or None) if v and fixed else None
    while later and left > 0:
        load(later.pop(0))
    if later:
        memo.append(f"유상증자결정 공시가 많아 {RI_CAP}건만 읽었습니다 (읽지 않은 것 {len(later)}건 — 납입일·목적이 바뀐 흐름 일부가 빠질 수 있음).")
    if failed:
        memo.append(f"유상증자결정 공시 {len(failed)}건의 원문을 읽지 못해 조달 목록에서 빠졌습니다 ("
                    + ", ".join(f"{dart._iso(d['rcept_dt'])} {_sq(d['report_nm'])}" for d in failed[:3]) + (" 외" if len(failed) > 3 else "")
                    + ") — 다시 점검하세요.")
    groups = {}
    for v in sorted(vers, key=lambda v: v["rc"]):
        groups.setdefault((v["board"], v["method"]) if v["board"] else (v["rc"],), []).append(v)
    out = []
    for vs in groups.values():
        heads = [v for v in vs if not v["fixed"]]
        runs = [vs]
        if len(heads) > 1:
            runs = [[h] for h in heads]
            for v in vs:
                if v["fixed"]:
                    min(runs, key=lambda run: _far(run[-1], v)).append(v)
        for run in runs:
            run.sort(key=lambda v: v["rc"])
            last, pays = run[-1], []
            for v in run:
                if v["pay"] and (not pays or pays[-1] != v["pay"]):
                    pays.append(v["pay"])
            i = len(run) - 1
            while i > 0 and _set(run[i - 1]["purpose"]) == _set(last["purpose"]):
                i -= 1
            r = {"kind": "RI", "tm_no": None, "name": "유상증자" + (f" ({last['method']})" if last["method"] else ""), "rc": last["rc"], "doc": "유상증자결정",
                 "filed": last["filed"], "decided": last["board"] or run[0]["filed"], "first": run[0]["filed"], "pay": last["pay"], "pay_raw": last["pay_raw"],
                 "pays": pays, "fixes": len(run) - 1, "fixed": last["fixed"], "amount": last["amount"], "shares": last["shares"], "method": last["method"],
                 "purpose": last["purpose"]}
            if i > 0:
                r["was"] = {"purpose": run[i - 1]["purpose"], "rc": run[i - 1]["rc"], "filed": run[i - 1]["filed"]}
                r["changed_at"] = run[i]["filed"]
                r["unsure"] = any(run[i - 1]["rc"] < d["rcept_no"] < run[i]["rc"] for d in later)
            out.append(r)
    out.sort(key=lambda r: r["rc"], reverse=True)
    return [r for r in out if (r["pay"] or r["decided"]) >= since]


def _set(purpose):
    return frozenset(k for k, _, a in purpose if a)


def _far(a, v):
    """두 판이 얼마나 다른가 — 주식 수가 같으면 0, 아니면 금액 차이의 비율 (둘 다 못 재면 납입일이 같은지)."""
    if a["shares"] and v["shares"] and a["shares"] == v["shares"]:
        return 0.0
    if a["amount"] and v["amount"]:
        return abs(a["amount"] - v["amount"]) / max(a["amount"], v["amount"])
    return 0.5 if a["pay"] and a["pay"] == v["pay"] else 1.0


_GROUP = re.compile(r'<TABLE-GROUP\b[^>]*ACLASS="(FUND|FUND_SA|UNS_HIY)"[^>]*>(.*?)</TABLE-GROUP>', re.S)
_TABLE = re.compile(r"<table\b.*?</table>", re.S | re.I)
_TR = re.compile(r"<TR\b.*?</TR>", re.S | re.I)
_TC = re.compile(r"<(TD|TE|TU|TH)\b([^>]*)>(.*?)</\1>", re.S | re.I)
_UNITS = (("백만원", 1e6), ("천원", 1e3), ("억원", 1e8), ("원", 1.0))


def _unit(text, code):
    for word, v in _UNITS:
        if word in (text or ""):
            return v
    return {"1": 1.0, "2": 1e3, "3": 1e6}.get(code or "", 1.0)


def _won(raw, unit):
    v = dart.num(raw) if re.search(r"\d", raw or "") else None
    return None if v is None else v * unit


def parse_uses(x):
    """정기보고서 원문 XML → {'found', 'base', 'rows': [사용내역 행], 'idle': [미사용자금 운용 행], 'idle_sum', 'foot', 'notes': {표: [주석]}, 'unread'(있을 때)}.
    표준 양식이라 칸마다 꼬리표가 있다: FUND(공모)·FUND_SA(사모) — PO_TYPE 구분 · MO_SEQ 회차 · PYM_DT 납입일 · PLA_USE/PLA_AMT 계획 ·
    BRK_CON/BRK_AMT 실제 사용 · PS_MNY_PL 금액 차이 사유 · PS_USE_PL 용도 차이 사유. UNS_HIY(미사용자금) — UNS_KND 종류 · UNS_NAM 상품 · UNS_MNY 원금.
    꼬리표 없이 회사가 칸을 직접 그린 표는 `_free_uses`가 머리글로 읽는다."""
    out = {"found": False, "base": None, "rows": [], "idle": [], "idle_sum": None, "foot": [], "notes": {}}
    for g in _GROUP.finditer(x):
        kind, unit, prev = g.group(1), 1.0, None
        out["found"] = True
        for tr in _TR.findall(g.group(2)):
            d = {}
            for _, attrs, inner in _TC.findall(tr):
                code = re.search(r'A(?:CODE|UNIT)="([^"]+)"', attrs)
                if code and code.group(1) not in d:
                    val = re.search(r'AUNITVALUE="([^"]*)"', attrs)
                    d[code.group(1)] = (notes._cell(inner), val.group(1) if val else None)
            t = lambda k: (d.get(k) or ("", None))[0]
            if "WON" in d:
                unit = _unit(*d["WON"])
            if "BASE_DT" in d:
                out["base"] = dart.kdate(d["BASE_DT"][1] or d["BASE_DT"][0]) or out["base"]
            if kind != "UNS_HIY" and any(k in d for k in ("PO_TYPE", "PLA_AMT", "BRK_AMT")):
                typ, seq, pay_raw = t("PO_TYPE"), t("MO_SEQ"), t("PYM_DT")
                pay = dart.kdate((d.get("PYM_DT") or ("", None))[1]) or dart.kdate(pay_raw)
                money = _has(t("PLA_AMT")) or _has(t("BRK_AMT"))
                if not _has(typ) and not pay and prev and money:
                    typ, seq, pay_raw, pay = prev
                if not _has(typ) or _sq(typ) in _SUMS or not (money or _has(t("PLA_USE"))):
                    continue
                prev = (typ, seq, pay_raw, pay)
                out["rows"].append({"where": "pub" if kind == "FUND" else "priv", "type": typ, "seq": seq, "pay": pay, "pay_raw": pay_raw,
                                    "plan_use": t("PLA_USE"), "plan_raw": t("PLA_AMT"), "plan": _won(t("PLA_AMT"), unit),
                                    "use": t("BRK_CON"), "use_raw": t("BRK_AMT"), "used": _won(t("BRK_AMT"), unit),
                                    "why_amt": _text(t("PS_MNY_PL"), 120), "why_use": _text(t("PS_USE_PL"), 120), "unit": unit})
            elif kind == "UNS_HIY" and "UNS_MNY_SUM" in d:
                out["idle_sum"] = _won(t("UNS_MNY_SUM"), unit)
            elif kind == "UNS_HIY" and ("UNS_NAM" in d or "UNS_MNY" in d) and (_has(t("UNS_NAM")) or _has(t("UNS_MNY"))):
                out["idle"].append({"kind": t("UNS_KND"), "name": t("UNS_NAM"), "raw": t("UNS_MNY"), "amt": _won(t("UNS_MNY"), unit),
                                    "term": _text(t("UNS_PER"), 30), "held": _text(t("UNS_TRM"), 20)})
        sec = re.split(r"<TABLE-GROUP\b|<TITLE\b", x[g.end():g.end() + 12000], maxsplit=1)[0]
        _notes_after(sec, 0, [(m.start(), m.end(), m.group(0)) for m in _TBL.finditer(sec)], 0, out, {"FUND": "pub", "FUND_SA": "priv"}.get(kind, "idle"))
    _free_uses(x, out)
    return out


_USE_TITLE = re.compile(r"<TITLE\b[^>]*>[^<]*자금의\s*사용\s*실적[^<]*</TITLE>", re.I)
_TBL = re.compile(r"<TABLE(?=[\s>]).*?</TABLE>", re.S | re.I)
_STD = re.compile(r"<TABLE-GROUP\b.*?</TABLE-GROUP>", re.S | re.I)
_DATEISH = re.compile(r"\d{4}\s*[.\-/년]\s*\d{1,2}")
_MONEYISH = re.compile(r"\d{1,3}(?:,\d{3})+")
_PLAN_HEAD = re.compile(r"계획|주요사항보고서|증권신고서")
_NOTE = re.compile(r"\(?\s*주\s*[\d*)]|※|\*")


def _span(attrs, name):
    m = re.search(name + r'\s*=\s*"?(\d+)', attrs, re.I)
    return max(int(m.group(1)), 1) if m else 1


def _grid(tx):
    """표 XML → 줄마다 [(칸 글, 그 칸이 시작된 자리인가)]. ROWSPAN·COLSPAN을 펴서 같은 칸 번호에 같은 칸이 오게 한다."""
    rows, carry = [], {}
    for i, tr in enumerate(_TR.findall(tx)):
        row = []
        for _, attrs, inner in _TC.findall(tr) + [(None, None, None)]:
            while (i, len(row)) in carry:
                row.append((carry.pop((i, len(row))), False))
            if attrs is None:
                break
            text, rs, cs = notes._cell(inner), _span(attrs, "ROWSPAN"), _span(attrs, "COLSPAN")
            for k in range(cs):
                for d in range(1, rs):
                    carry[(i + d, len(row))] = text
                row.append((text, k == 0))
        rows.append(row)
    return rows


def _head_role(lab):
    """머리글 글자(빈칸 뺀 것, 위아래 머리글을 이은 것) → 칸의 뜻."""
    if "미사용" in lab:
        return None
    if re.search(r"납입기?일", lab):
        return "pay"
    if "회차" in lab:
        return "seq"
    if "차이" in lab and "사유" in lab:
        return "why_use" if "용도" in lab and "금액" not in lab else "why_amt"
    plan, real = _PLAN_HEAD.search(lab), "실제" in lab
    if real and "금액" in lab:
        return "used"
    if real and re.search(r"내용|용도", lab):
        return "use"
    if "조달금액" in lab or (plan and "금액" in lab):
        return "plan"
    if "사용용도" in lab or (plan and re.search(r"용도|내용|목적", lab)):
        return "plan_use"
    if "사용금액" in lab:
        return "used"
    if "사용내용" in lab:
        return "use"
    if "구분" in lab or "종류" in lab:
        return "type"
    return None


def _unit_only(tx):
    t = notes._cell(tx)
    return "단위" in t and "납입" not in t and len(_TR.findall(tx)) <= 2


def _free_uses(x, out):
    """'자금의 사용실적' 절에서 표준 묶음(FUND·FUND_SA·UNS_HIY) 밖의 표 → out['rows']에 더한다.
    머리글에 납입일과 금액이 있는 표를 사용내역 표로 보고, 칸은 머리글 글자로 찾는다 (구분 · 회차 · 납입일 · 계획의 용도·조달금액 ·
    실제 사용의 내용·금액 · 차이 사유). 금액 단위·기준일·공모/사모는 바로 앞 표가 끝난 뒤의 글(단위만 적은 작은 표 포함)과 머리글에서만 읽고,
    표 바로 아래의 주석(글이든 주석만 적은 작은 표든)은 out['foot']에 더한다.
    읽지 않은 사용내역 표는 out['unread']에 까닭을 적는다 — 그 표에 있을 조달을 '표에 없음'으로 단정하지 않으려고.
    읽지 않는 표: 구분·납입일·실제 사용금액 칸이나 금액 단위를 알아보지 못한 표, 표준 양식 표에 이미 줄이 있는데 더 있는 표 (같은 조달을 두 번 셀 수 있어서)."""
    heads = list(_USE_TITLE.finditer(x))
    if not heads:
        return
    a = heads[-1].end()
    b = x.find("<TITLE", a)
    sec = x[a:b if b > 0 else len(x)]
    std = [(m.start(), m.end()) for m in _STD.finditer(sec)]
    tables = [(m.start(), m.end(), m.group(0)) for m in _TBL.finditer(sec)]
    had, seen, why = bool(out["rows"]), set(), []
    for i, (s, e, tx) in enumerate(tables):
        if any(p <= s < q for p, q in std):
            continue
        grid = _grid(tx)
        lines = [" ".join(t for t, _ in r) for r in grid]
        top = 0
        while top < len(lines) and re.search(r"기준일|단위\s*[:：]", lines[top]):
            top += 1
        end = top
        while end < len(lines) and not (_DATEISH.search(lines[end]) or _MONEYISH.search(lines[end])):
            end += 1
        width = max((len(r) for r in grid[top:end]), default=0)
        labs = [_sq("".join(r[c][0] for r in grid[top:end] if c < len(r))) for c in range(width)]
        if not (any(re.search(r"납입기?일", lb) for lb in labs) and any("금액" in lb for lb in labs)):
            continue
        out["found"] = True
        if had:
            why.append("표준 양식 표 밖에 사용내역 표가 더 있음")
            continue
        col = {}
        for c, lb in enumerate(labs):
            role = _head_role(lb)
            if role and role not in col:
                col[role] = c
        if not {"type", "pay", "used"} <= set(col):
            why.append("표준 양식이 아닌 표의 칸 제목을 알아보지 못함")
            continue
        j = i - 1
        while j >= 0 and _unit_only(tables[j][2]):
            j -= 1
        lead = notes._cell(sec[tables[j][1] if j >= 0 else 0:s]) + " " + " ".join(lines[:top])
        units = re.findall(r"단위\s*[:：]?\s*(백만원|천원|억원|원)", lead)
        named = {u for k in ("plan", "used") if k in col for u in re.findall(r"\((백만원|천원|억원|원)\)", labs[col[k]])}
        if not units and len(named) != 1:
            why.append("표준 양식이 아닌 표의 금액 단위를 찾지 못함")
            continue
        unit = dict(_UNITS)[units[-1] if units else named.pop()]
        base = re.findall(r"기준일\s*[:：]?\s*(\d{4}[^)]*?)\s*\)", lead)
        if base and not out["base"]:
            out["base"] = dart.kdate(base[-1])
        side = re.findall(r"(공모|사모)\s*자금의?\s*사용\s*내역", lead)
        where = ({"공모": "pub", "사모": "priv"}[side[-1]] if side else "priv" if any("주요사항보고서" in lb for lb in labs)
                 else "pub" if any("증권신고서" in lb for lb in labs) else "")
        keys = []
        for r in grid[end:]:
            def v(role, ident=False):
                c = col.get(role)
                return r[c][0] if c is not None and c < len(r) and (ident or r[c][1]) else ""
            typ, seq, pay_raw = v("type", True), v("seq", True), v("pay", True)
            if _NOTE.match(typ):
                _foot(out, " ".join(t for t, org in r if org and t), where)
                continue
            money = _has(v("plan")) or _has(v("used"))
            if not _has(typ) or _sq(typ) in _SUMS or {_sq(v("plan_use")), _sq(v("use"))} & _SUMS or not (money or _has(v("plan_use"))):
                continue
            merged = "plan" in col and col["plan"] < len(r) and not r[col["plan"]][1]
            row = {"where": where, "type": typ, "seq": seq, "pay": dart.kdate(pay_raw), "pay_raw": pay_raw,
                   "plan_use": v("plan_use", merged), "plan_raw": v("plan"), "plan": _won(v("plan"), unit),
                   "use": v("use"), "use_raw": v("used"), "used": _won(v("used"), unit),
                   "why_amt": _text(v("why_amt"), 120), "why_use": _text(v("why_use"), 120), "unit": unit, "merged": merged}
            key = (_sq(typ), _sq(seq), row["pay"], _sq(row["plan_use"]), row["plan"], _sq(row["use"]), row["used"])
            if key not in seen:
                keys.append(key)
                out["rows"].append(row)
        seen.update(keys)
        _notes_after(sec, e, tables, i + 1, out, where)
    if why:
        out["unread"] = " · ".join(dict.fromkeys(why))


def _foot(out, s, where=""):
    """주석 하나 → out['foot'](화면용, 앞 200자)와 out['notes'][표](전체 글 — 공모·사모 표가 같은 번호를 다시 쓰므로 표마다 따로)."""
    full, s = re.sub(r"\s+", " ", s or "").strip(), _text(s, 200)
    if full and full not in out["notes"].setdefault(where, []):
        out["notes"][where].append(full)
    if s and s not in out["foot"]:
        out["foot"].append(s)


def _foot_for(table, where):
    """그 표(where = pub·priv) 아래의 주석들 — 없으면 다른 표 아래의 것."""
    n = (table or {}).get("notes") or {}
    return n.get(where) or [x for xs in n.values() for x in xs] or (table or {}).get("foot") or []


def _notes_after(sec, e, tables, k, out, where=""):
    """표 바로 아래의 주석 — 글로 적었든, 주석만 적은 작은 표로 적었든 → out['foot']·out['notes']. 주석이 아닌 글이나 표가 나오면 멈춘다."""
    while True:
        nxt = tables[k] if k < len(tables) else None
        for para in re.split(r"</P>", sec[e:nxt[0] if nxt else len(sec)], flags=re.I):
            s = notes._cell(para)
            if s and not _NOTE.match(s):
                return
            _foot(out, s, where)
        if not nxt:
            return
        rows = [r for r in (" ".join(t for t, org in r if org and t) for r in _grid(nxt[2])) if r]
        if not rows or not all(_NOTE.match(r) for r in rows):
            return
        for r in rows:
            _foot(out, r, where)
        e, k = nxt[1], k + 1


def report_table(items, memo, read=None):
    """가장 최근 정기보고서의 사용실적 표 → (보고서, 표). 그 보고서에 표가 없으면 바로 앞 보고서까지 본다."""
    read = read or dart.document_xml
    reps = sorted((r for r in notes.periodic_reports(items) if r["type"] != "감사보고서"), key=lambda r: (r["period"], r["rcept_no"]), reverse=True)
    seen, tried = set(), []
    for r in reps:
        if r["period"] in seen:
            continue
        seen.add(r["period"])
        try:
            t = parse_uses(read(r["rcept_no"]))
        except Exception as ex:
            memo.append(f"{r['report_nm']} 원문을 읽지 못했습니다: {ex}")
            t = None
        if t and t["found"]:
            if tried:
                memo.append(f"{tried[0]}에는 '자금의 사용실적' 표가 없어 {r['report_nm']}의 표를 썼습니다.")
            if t.get("unread"):
                memo.append(f"{r['report_nm']}의 '자금의 사용실적' 표 가운데 읽지 못한 표가 있습니다 ({t['unread']}) — "
                            "표에서 찾지 못한 조달은 '표에 없음' 대신 '표를 읽지 못함'으로 둡니다.")
            return r, t
        tried.append(r["report_nm"])
        if len(tried) >= 2:
            break
    if not reps:
        memo.append("정기보고서(사업·반기·분기)를 찾지 못했습니다.")
    elif tried:
        memo.append(f"{' · '.join(tried)}에서 '자금의 사용실적' 표를 찾지 못했습니다 — 회사가 밝힌 사용내역 없이 공시만으로 이었습니다.")
    return (reps[0] if reps else None), None


def table_groups(rows):
    """사용내역 행을 조달 한 건씩 묶는다 (같은 구분·회차·납입일)."""
    out = {}
    for r in rows:
        key = (r["where"], _sq(r["type"]), _sq(r["seq"]), r["pay"] or _sq(r["pay_raw"]))
        kind = _kind_of(r["type"])
        g = out.setdefault(key, {"where": r["where"], "type": r["type"], "seq": r["seq"], "pay": r["pay"], "kind": kind,
                                 "seq_no": _no(r["seq"]) if _has(r["seq"]) else _no(r["type"]) if kind in ("CB", "BW", "EB") else None, "rows": []})
        g["rows"].append(r)
    for g in out.values():
        g["plan"] = sum(r["plan"] or 0 for r in g["rows"])
        g["used"] = sum(r["used"] or 0 for r in g["rows"])
    return list(out.values())


def match_group(g, raises, loose=False):
    """표의 조달 한 건 ↔ 공시로 찾은 조달. 사채는 종류·회차, 증자는 종류·납입일(열흘 안)로 맞춘다.
    loose = 그래도 남은 것 — 종류 표기가 달라도 납입일이 가깝고 금액이 같으면 같은 조달로 본다."""
    near = lambda r: r["pay"] and g["pay"] and abs(_days(r["pay"], g["pay"])) <= 10
    same = lambda r: r["amount"] and g["plan"] and abs(r["amount"] - g["plan"]) <= r["amount"] * 0.02
    if loose:
        hit = [r for r in raises if "table" not in r and "groups" not in r and near(r) and (same(r) or r["kind"] == g["kind"])]
    else:
        cands = [r for r in raises if r["kind"] == g["kind"] and "table" not in r]
        hit = [r for r in cands if r["tm_no"] is not None and r["tm_no"] == g["seq_no"]] if g["kind"] in ("CB", "BW", "EB") else []
        hit = hit or [r for r in cands if near(r) and (g["kind"] not in ("CB", "BW", "EB") or r["tm_no"] is None or g["seq_no"] is None)]
    if not hit:
        return None
    return min(hit, key=lambda r: (abs(_days(r["pay"] or r["decided"], g["pay"])) if g["pay"] else 0, abs((r["amount"] or 0) - g["plan"])))


def _merge_paid(raises):
    """셋째 잇기 — 앞의 두 번(종류·회차·납입일 / 납입일·결정 금액)으로 못 이은 표의 줄 ↔ 공시로 찾은 조달.
    구분 칸에 증권 종류 없이 시장 이름만 적은 줄('코스닥시장' 등)은 종류로 못 잇고, 결정 금액의 일부만 납입된 조달은 결정 금액으로도 못 잇는다.
    납입일이 열흘 안이고 표의 조달금액이 발행결과 공시의 실제 발행금액과 같을 때(2% 안), 그런 조달이 하나뿐일 때만 잇는다
    (증자 공시에는 회차가 없어 회차로는 가를 수 없다). 발행결과 공시가 표의 줄 쪽에 먼저 붙었으면, 그 공시가 이 조달의 것인지 다시 따진 뒤 옮긴다."""
    for t in [r for r in raises if r.get("table")]:
        g = t["groups"][0][0]
        if not (g["pay"] and g["plan"]):
            continue
        hit = []
        for r in raises:
            if r.get("table") or r.get("groups") or g["kind"] not in ("ETC", r["kind"]) or not r["pay"] or abs(_days(r["pay"], g["pay"])) > 10:
                continue
            for res in (r.get("result"), t.get("result")):
                p = res and res[1]
                if p and p["amount"] and (res is r.get("result") or _fits(r, p)) and abs(p["amount"] - g["plan"]) <= p["amount"] * 0.02:
                    hit.append((r, res))
                    break
        if len(hit) == 1:
            r, res = hit[0]
            r["groups"], r["result"] = t["groups"], res
            raises.remove(t)


_PAIR = re.compile(r"([^\d:：]{2,20}?)\s*[:：]\s*([\d,]+(?:\.\d+)?)")


def _split(text, total, unit):
    """'시설자금 : 4,000 운영자금 : 6,217'처럼 한 칸에 목적별 금액을 적은 글 → {갈래: 금액}. 둘 이상이고 합이 그 줄의 금액과 맞을 때만 믿는다."""
    got = {}
    for name, num in _PAIR.findall(text or ""):
        cats = _cats(name)
        k = next(iter(cats)) if len(cats) == 1 else "etc"
        got[k] = got.get(k, 0.0) + (dart.num(num) or 0) * unit
    return got if len(got) >= 2 and total and abs(sum(got.values()) - total) <= total * 0.02 else None


_MARK = re.compile(r"[(\[]?\s*주\s*(?:\d+(?:\s*[,·~∼]\s*\d+)*|\*+)?\s*[)\]]|[※*]\s*\d*\)?")


def _nums(mark):
    ns = [int(n) for n in re.findall(r"\d+", mark)]
    return set(range(ns[0], ns[1] + 1)) if len(ns) == 2 and re.search(r"[~∼]", mark) and ns[0] < ns[1] < ns[0] + 20 else set(ns)


def _split_notes(s):
    """표 아래 주석 글 → [(번호 묶음, 그 번호부터의 글)]. 한 문단에 '(주1) … (주2) …'로 이어 적은 것을 번호마다 뗀다 (번호가 커질 때만 — 글 속에서 앞 번호를
    다시 부른 자리에서는 자르지 않는다). '주1)주2) …'처럼 붙은 번호는 같은 글을 나눠 갖고, 번호 없는 '주)'·'(주*)'·'※'는 빈 묶음이다."""
    cuts = []
    for m in _MARK.finditer(s):
        k = _nums(m.group(0))
        if cuts and k and not s[cuts[-1][2]:m.start()].strip():
            cuts[-1][1] |= k
            cuts[-1][2] = m.end()
        elif not cuts and m.start() == 0 or cuts and k and min(k) > max(cuts[-1][1] or {0}):
            cuts.append([m.start(), k, m.end()])
    return [(k, s[a:cuts[i + 1][0] if i + 1 < len(cuts) else len(s)].strip()) for i, (a, k, _) in enumerate(cuts)]


def _why(text, foot, n=110):
    """사유 칸의 글 — '(주1)'·'(주4,5)'처럼 주석 번호만 적었으면 표 아래 주석의 글로 바꾸고, 글과 번호를 같이 적었으면 뒤에 붙인다. 주석을 못 찾으면 적힌 그대로."""
    if not text:
        return text
    marks = _MARK.findall(text)
    want, bare = set().union(*map(_nums, marks)) if marks else set(), not re.sub(r"[\s,·.]", "", _MARK.sub("", text))
    if not marks or not (want or bare):
        return text
    xs = [x for f in foot or [] for x in _split_notes(f)]
    hit = [next((t for k, t in xs if w in k), None) for w in sorted(want)] if want else [next((t for k, t in xs if not k), None)]
    got = " ".join(dict.fromkeys(t for t in hit if t))
    return text if not got else _text(got, n) if bare else f"{text} · {_text(got, n)}"


_STAY = re.compile(r"미사용|미집행|미도래|미지급|잔액|잔여|예치|운용|보관|보유|향후|예정(?!이었)|계획(?:입니다|임)|차이[^.]{0,14}(?:없|않|아니)")
_DID = re.compile(r"(?:사용|집행|상환|취득|대여|지출|투자|출자|매입|신축|충당|지급|투입)(?:[^.]{0,14}(?:하였|했|되었|됐|함|됨|하게)|\s*$)")
_INTO = re.compile(r"([가-힣A-Za-z&·\s]{2,20}?)(?:으로|로|에)\s*[^.,]{0,8}?(?:사용|집행|충당|전용|지출|투입)")


def _swapped(why, plan, use=True):
    """사유 글이 '계획과 다른 데 썼다'고 말하는 문장 (없으면 None). 다른 갈래의 '…으로 사용', 또는 '… 대신 …'. use = 용도 차이 칸의 글인가(금액 차이 칸이면 '대신'은 보지 않는다)."""
    for p in re.split(r"(?<=[가-힣])\s*\.\s*|;", _MARK.sub(" ", why or "")):
        p = re.sub(r"\s+", " ", p).strip()
        if not p or _STAY.search(p) or not _DID.search(p):
            continue
        if any(_cats(m.group(1)) - plan - {"etc"} for m in _INTO.finditer(p)) or (use and "대신" in p):
            return p
    return None


_OPEN = re.compile(r"자금\s*외(?![가-힣])|\S\s+외\s*$")
_PLAIN = re.compile(r"(?:운영|운전|기타|일반|회사)*(?:자금)?(?:등|사용)?")


def _vague(row):
    """표만으로 알 수 없는 것을 그 줄에 적는 말 — 실제 사용을 '운영자금'이라고만 적은 줄, 계획이 '기타자금'·'… 외'였던 줄 (없으면 빈 글)."""
    if not (row["used"] or 0) > 0 or not _has(row["use"]):
        return ""
    if _PLAIN.fullmatch(_sq(row["use"])):
        return "구체적인 사용처는 적혀 있지 않음"
    if _cats(row["plan_use"]) == {"etc"}:
        return "계획이 '기타자금'이어서 계획한 용도인지는 표로 알 수 없음"
    return "계획에 '외'가 있어 계획한 용도인지는 표로 알 수 없음" if _OPEN.search(row["plan_use"] or "") else ""


def table_state(g, base, foot=None):
    """표에 적힌 계획·실제 사용 → (상태, 남은 돈, 용도가 달라 보이는 행 설명들). foot = 그 표 아래의 주석들.
    '다르게 사용'은 실제로 쓴 용도가 다를 때만이다 — 사유 칸에 글이 있다는 것만으로는 아니다 (안 쓴 돈의 '사용 예정', '차이 없음', 쓴 내용을 풀어 적은 글이 많다)."""
    plan, used = g["plan"], g["used"]
    left = max(plan - used, 0.0)
    if left < max(plan * 0.005, 1.0):
        left = 0.0
    diff = []
    allplan, alluse = (set().union(*(_cats(r[k]) for r in g["rows"])) for k in ("plan_use", "use"))
    for r in g["rows"]:
        a, b = _cats(r["plan_use"]), _cats(r["use"])
        extra, lost = b - a - {"etc"}, a - alluse - {"etc"}
        if _OPEN.search(r["plan_use"] or "") and a & b:
            extra = set()
        spent = (r["used"] or 0) > 0
        bar = max((r["plan"] or 0) * 0.1, 1e8)
        why = _why(r["why_use"], foot, 160)
        new = b - allplan - {"etc"} if allplan and not a and not r.get("merged") else set()
        if spent and extra and a - {"etc"}:
            x = f"계획 '{_text(r['plan_use'], 30)}'에 없던 용도({' · '.join(PNAME[k] for k in sorted(extra))})가 실제 사용 '{_text(r['use'], 30)}'에 있습니다"
        elif spent and new:
            x = f"계획에 없던 용도({' · '.join(PNAME[k] for k in sorted(new))})로 {_amt(r['used'])}을 썼습니다 ('{_text(r['use'], 30)}')"
        elif lost and b - {"etc"} and spent and (r["used"] or 0) >= (r["plan"] or 0) * 0.995:
            x = f"계획에 있던 용도({' · '.join(PNAME[k] for k in sorted(lost))})가 실제 사용 '{_text(r['use'], 30)}'에는 보이지 않습니다"
        elif r["plan"] == 0 and (r["used"] or 0) >= (1e8 if why else max(plan * 0.1, 1e8)):
            x = f"계획이 0원이던 '{_text(r['plan_use'], 30) or _text(r['use'], 30)}'에 {_amt(r['used'])}을 썼습니다"
        else:
            x = None
            pa, pb = _split(r["plan_use"], r["plan"], r.get("unit") or 1.0), _split(r["use"], r["used"], r.get("unit") or 1.0)
            more = [k for k, _ in USES if pa and pb and pb.get(k, 0.0) - pa.get(k, 0.0) >= bar]
            less = [k for k, _ in USES if more and (r["used"] or 0) >= (r["plan"] or 0) * 0.995 and pa.get(k, 0.0) - pb.get(k, 0.0) >= bar]
            if more:
                x = "목적별 금액이 계획과 다릅니다: " + " · ".join(f"{PNAME[k]} {_amt(pa.get(k, 0.0))} → {_amt(pb.get(k, 0.0))}" for k in more + less)
        if x:
            diff.append(x + (f" — 회사가 적은 사유: {why}" if why else ""))
        elif spent and a - {"etc"}:
            say = _swapped(_why(r["why_use"], foot, 900), a) or _swapped(_why(r.get("why_amt"), foot, 900), a, use=False)
            if say:
                diff.append(f"회사가 적은 용도 차이 사유: {_text(say, 160)}")
    if diff:
        return "diff", left, list(dict.fromkeys(diff))
    if not plan or any(r["plan"] is None and not r.get("merged") for r in g["rows"]):
        return "noplan", None, []
    if left and g["pay"] and base and _days(g["pay"], base) > STALE_DAYS:
        return "stale", left, []
    return ("unused" if not used else "part") if left else "ok", left, []


_NUM = r"([\d,]{4,})"
_CORR = re.compile(r"정정관련공시서류|정정사항|정정전.{0,30}정정후")
_PARTY = re.compile(r"\[\s*상대방에\s*관한\s*사항\s*\]")
_SUBCO = re.compile(r"\[\s*종속회사에\s*관한\s*사항\s*\]")


def _plain(x):
    x = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", x, flags=re.S | re.I).replace("&cr;", " ")
    x = html.unescape(re.sub(r"<[^>]+>", " ", x))
    x = re.sub(r"\.xforms[^{}]*\{[^}]*\}", " ", x)
    return re.sub(r"\s+", " ", x)


def doc_parts(x):
    """결정 공시 원문 XML → {'head': 정정 표까지의 글, 'main': 본문, 'party': '상대방에 관한 사항'의 글, 'names': 상대방 이름들}.
    정정 공시는 앞에 '정정 전·후' 표가 있고 그 뒤에 본문이 다시 실린다 — 값이 정정 전 것과 섞이지 않게 본문만 뗀다."""
    cut = 0
    for m in _TABLE.finditer(x):
        if _CORR.search(_sq(_plain(m.group(0)))[:300]):
            cut = m.end()
    rest = x[cut:]
    pm = _PARTY.search(rest)
    main = _SUBCO.split(_plain(rest[:pm.start()] if pm else rest))[0]
    party, names = "", []
    if pm:
        seg = rest[pm.end():]
        party = _SUBCO.split(_plain(seg))[0]
        rows = [[notes._cell(c) for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", tr, re.S | re.I)] for tr in _TR.findall(seg)]
        for i, r in enumerate(rows[:-1]):
            if r and _sq(r[0]).startswith("성명(명칭)") and rows[i + 1] and _has(rows[i + 1][0]):
                names.append(rows[i + 1][0])
    return {"head": _plain(x[:cut]), "main": main, "party": party, "names": names}


def parse_out(cat, x):
    """지출 결정 공시 원문 XML → {amount, amt_label, amt_raw, who, rel, seller, rel_party, rel_exec, ratio, ratio_of, why, decided, cash, src, orig …}."""
    p = doc_parts(x)
    t = p["main"]
    F = lambda pat: re.search(pat, t)
    G = lambda m, i=1, n=40: _text(m.group(i), n) if m else None
    o = {"cash": True}
    m = F(r"(사채\s*취득\s*금액)\s*\(\s*통화\s*단위\s*\)\s*" + _NUM) if cat == "사채 만기 전 취득" else \
        F(r"((?:취득|양수|대여|투자|지급)\s*(?:예정\s*)?(?:금액|가액))\s*\(\s*원\s*\)\s*(?:\(\s*[A-Z]\s*\)\s*)?" + _NUM)
    if m:
        o.update(amount=dart.num(m.group(2)), amt_label=_sq(m.group(1)), amt_raw=m.group(2))
        cur = re.match(r"\s*\(?\s*(?:([A-Z]{3})\b|(미\s*달러|달러|유로|엔화|위안))", t[m.end():m.end() + 30])
        code = cur and (cur.group(1) or {"달러": "USD", "유로": "EUR", "엔화": "JPY", "위안": "CNY"}[re.sub(r"\s|미", "", cur.group(2))])
        if cat == "사채 만기 전 취득" and code and code != "KRW":
            o.update(amount=None, cur=code)
    r = F(r"(자기자본)\s*대비\s*\(\s*%\s*\)\s*(?:\(\s*[A-Z/]+\s*\)\s*)?([\d.]+)") or F(r"(자산총액|총자산)\s*대비\s*\(\s*%\s*\)\s*(?:\(\s*[A-Z/]+\s*\)\s*)?([\d.]+)")
    if r:
        o.update(ratio=float(r.group(2)), ratio_of=r.group(1))
    b = F(r"이사회\s*결의일\s*\(\s*결정일\s*\)\s*(\d{4}\s*[-.년]\s*\d{1,2}\s*[-.월]\s*\d{1,2})")
    o["decided"] = dart.kdate(b.group(1)) if b else None
    og = re.search(r"(?:정정\s*관련\s*공시\s*서류\s*제출일|최초\s*제출일)\s*:?\s*(\d{4})\s*[-.년]\s*(\d{1,2})\s*[-.월]\s*(\d{1,2})", p["head"])
    o["orig"] = f"{og.group(1)}-{int(og.group(2)):02d}-{int(og.group(3)):02d}" if og else None
    if cat == "타법인 출자":
        w = F(r"회사명\s*(?:\(\s*국적\s*\))?\s*(.{1,40}?)\s*(?:대표\s*이사|대표자|자본금|국적)")
        rel = F(r"회사와\s*(?:의\s*)?관계\s*(.{1,30}?)\s*(?:발행\s*주식\s*총수|주요\s*사업|\d+\.\s)")
        how = F(r"취득\s*방법\s+(.+?)\s*\d+\.\s*취득\s*목적") or F(r"대금\s*지급\s*방법\s*:?\s*(.+?)\s*(?:2\s*\)|\d+\.\s)")
        why = F(r"\d+\.\s*(?:취득|양수)\s*목적\s+(.+?)\s*\d+\.\s*(?:취득|양수)\s*예정")
        src = F(r"자금\s*조달\s*방법\s*:?\s*(.+?)\s*(?:\d\s*\)|\d+\.\s)")
        o.update(who=G(w), rel=G(rel, 1, 30), how=G(how), why=G(why, 1, 60), src=G(src, 1, 30))
        sell = F(r"거래\s*상대방\s*회사명\s*\(\s*성명\s*\)\s*(.{1,40}?)\s*자본금.{0,160}?회사와의\s*관계\s*(.{1,30}?)\s*\d+\.\s")
        if sell:
            o.update(seller=G(sell, 1, 30), rel_party=G(sell, 2, 30))
        if o["how"] and re.search(r"전환권|전환\s*청구|전환\s*행사|주식\s*교환|교환\s*청구|현물\s*출자|상계|출자\s*전환|무상|주식\s*배당", o["how"]) \
                and not re.search(r"현금", o["how"]):
            o["cash"] = False
    elif cat == "금전대여":
        w = F(r"성명\s*\(\s*법인명\s*\)\s*(.{1,40}?)\s*\(\s*회사와의\s*관계\s*\)\s*(.{1,30}?)\s*-\s*최근")
        why = F(r"금전\s*대여\s*목적\s+(.+?)\s*\d+\.\s*금전\s*대여\s*총")
        rate = F(r"이율\s*\(\s*%\s*\)\s*([\d.]+)")
        term = F(r"대여\s*기간\s*시작일\s*(\d{4}-\d{2}-\d{2})\s*종료일\s*(\d{4}-\d{2}-\d{2})")
        day = F(r"거래\s*일자\s*(\d{4}-\d{2}-\d{2})")
        o.update(who=G(w), rel=G(w, 2, 30), why=G(why, 1, 60), rate=float(rate.group(1)) if rate else None,
                 term=f"{term.group(1)}~{term.group(2)}" if term else None, start=term.group(1) if term else None, end=term.group(2) if term else None,
                 decided=o["decided"] or (day.group(1) if day else None))
    elif cat == "유형자산 취득":
        what = F(r"1\.\s*(?:취득\s*목적물|투자\s*구분)\s+(.+?)\s*(?:-\s*투자\s*대상|2\.\s*(?:취득|투자)\s*내역)")
        w = F(r"거래\s*상대방?\s+(.{1,40}?)\s*-\s*회사와의\s*관계\s*(.{1,30}?)\s*\d+\.\s")
        why = F(r"\d+\.\s*(?:취득|투자)\s*목적\s+(.+?)\s*\d+\.\s*(?:취득\s*예정|투자\s*기간)")
        o.update(what=G(what), who=G(w), rel=G(w, 2, 30), why=G(why, 1, 60))
    elif cat == "영업양수":
        what = F(r"1\.\s*양수\s*영업\s+(.+?)\s*2\.\s*양수\s*영업\s*주요")
        w = F(r"양도\s*법인\s*내역\s*회사명\s*(.{1,40}?)\s*자본금")
        rel = F(r"본점\s*소재지.{0,160}?회사와\s*(?:의\s*)?관계\s*(.{1,30}?)\s*\d+\.\s")
        o.update(what=G(what), who=G(w), rel=G(rel, 1, 30))
    elif cat == "선급금 지급":
        w = F(r"상대방\s+(.{1,40}?)\s*-?\s*회사와의\s*관계\s*(.{1,30}?)\s*(?:-|\d+\.\s)")
        why = F(r"지급\s*목적\s+(.+?)\s*\d+\.\s")
        o.update(who=G(w), rel=G(w, 2, 30), why=G(why, 1, 60))
    elif cat == "사채 만기 전 취득":
        tm = F(r"(\d+)\s*회차")
        why = F(r"취득\s*사유\s*및\s*향후\s*처리\s*방법\s*(.+?)\s*\d+\.\s*취득\s*자금의\s*원천")
        src = F(r"취득\s*자금의\s*원천\s+(.+?)\s*\d+\.\s*사채의\s*취득\s*방법")
        day = F(r"취득\s*일자\s*(\d{4}-\d{2}-\d{2})")
        say = re.split(r"\s*-\s*(?:향후\s*)?처리\s*방법", re.sub(r"^[-\s]*취득\s*사유\s*:?\s*", "", why.group(1)))[0] if why else None
        o.update(what=f"제{tm.group(1)}회" if tm else None, why=_text(say, 50), src=G(src, 1, 30), decided=day.group(1) if day else o["decided"])
    if p["party"]:
        rp = re.search(r"회사와\s*상대방과의\s*관계\s*(.{1,60}?)\s*2\.\s*회사의\s*최대\s*주주", p["party"])
        rx = re.search(r"임원과\s*상대방과의\s*관계\s*성명\s*상대방과의\s*관계\s*(.{1,80}?)\s*3\.\s*최근", p["party"])
        o.update(rel_party=G(rp, 1, 40) or o.get("rel_party"), rel_exec=G(rx, 1, 60))
        names =[n for n in p["names"] if not o.get("who") or (_sq(n) not in _sq(o["who"]) and _sq(o["who"]) not in _sq(n))]
        if names:
            o["seller"] = _text(names[0], 30) + (f" 외 {len(names) - 1}" if len(names) > 1 else "")
    return o


def _tie(o):
    """지출 상대방이 회사 쪽과 이어져 있는가 → 'owner'(최대주주·임원 쪽) · 'group'(계열·종속회사) · None."""
    rels = " ".join(x for x in (o.get("rel"), o.get("rel_party")) if x)
    if o.get("rel_exec") or re.search(_OWNER_SIDE, rels):
        return "owner"
    return "group" if re.search(_GROUP_SIDE, rels) else None


def _rel_say(o):
    bits = [o.get("rel") and f"회사와의 관계: {o['rel']}", o.get("rel_party") and o.get("rel_party") != o.get("rel") and f"상대방과의 관계: {o['rel_party']}",
            o.get("rel_exec") and f"최대주주·임원과의 관계: {o['rel_exec']}"]
    return " · ".join(b for b in bits if b)


def _same_party(a, b):
    return not (a.get("who") and b.get("who") and _sq(a["who"]) != _sq(b["who"]))


def _rich(o):
    return sum(1 for k in ("who", "rel", "seller", "rel_party", "rel_exec", "how", "why", "ratio") if o.get(k))


def outflows(items, since, memo, read=None):
    """조달한 돈이 나갈 수 있는 결정 공시 (최신순 items → 결정일 최신순 목록). 정정 전 공시는 가장 최근 정정본에 합친다."""
    read = read or dart.document_xml
    floor = since.replace("-", "")
    cands = []
    for d in items:
        nm = re.sub(r"\s+", " ", d.get("report_nm") or "").strip()
        bare = re.sub(r"^(?:\[[^\]]*\]\s*)+", "", nm)
        cat = next((c for c, pat in OUT if re.search(pat, _sq(bare))), None)
        if cat and d["rcept_dt"] >= floor:
            cands.append((d, cat, nm, bare))
    cands.sort(key=lambda c: c[1] == "사채 만기 전 취득")
    first_days = {}
    for d, cat, nm, bare in cands:
        if not nm.startswith("["):
            first_days.setdefault((cat, not dart.own(nm)), []).append(dart._iso(d["rcept_dt"]))
    out, later, n, unread, failed = [], {}, 0, 0, 0
    for d, cat, nm, bare in cands:
        fixed, sub, filed = nm.startswith("["), not dart.own(nm), dart._iso(d["rcept_dt"])
        days = first_days.get((cat, sub), [])
        alone = days.count(filed) == 1
        chain = later.get((cat, sub, filed)) or []
        if len(chain) == 1 and not fixed and alone:
            chain[0]["fixes"] += 1
            continue
        if fixed:
            span = [p for p in out if p["cat"] == cat and p["sub"] == sub and p.get("orig") and p["orig"] <= filed <= p["filed"]]
            if len(span) == 1 and days.count(span[0]["orig"]) <= 1 and not any(span[0]["orig"] < x <= filed for x in days):
                span[0]["fixes"] += 1
                continue
        o = {"cat": cat, "title": bare, "rc": d["rcept_no"], "filed": filed, "date": filed, "sub": sub, "fixed": fixed, "fixes": 0, "read": False, "cash": True}
        if n < DOC_CAP:
            n += 1
            try:
                o.update(parse_out(cat, read(d["rcept_no"])), read=True)
            except Exception:
                failed += 1
        else:
            unread += 1
        newer = next((p for p in chain if _same_party(p, o)), None) if o["read"] or alone or fixed else None
        if newer is None and o.get("orig"):
            lst = later.setdefault((cat, sub, o["orig"]), [])
            newer = next((p for p in lst if _same_party(p, o)), None)
            if newer is None:
                lst.append(o)
        if newer is not None:
            newer["fixes"] += 1
            continue
        o["date"] = o.get("decided") or filed
        twin = next((p for p in out if p["cat"] == cat and p["sub"] == sub and o.get("amount") and p.get("amount") == o["amount"]
                     and abs(_days(p["date"], o["date"])) <= 7 and _same_party(p, o)), None)
        if twin is not None:
            if _rich(o) > _rich(twin):
                o["fixes"] += twin["fixes"]
                out[out.index(twin)] = o
            continue
        out.append(o)
    if unread:
        memo.append(f"지출 공시가 많아 {DOC_CAP}건만 원문을 읽었습니다 (나머지 {unread}건은 제목만 — 금액은 원문에서 확인).")
    if failed:
        memo.append(f"지출 공시 {failed}건의 원문을 읽지 못했습니다 — 그 공시는 금액·상대방 없이 제목만 실었습니다 (원문에서 확인).")
    out = [o for o in out if o["date"] >= since]
    out.sort(key=lambda o: (o["date"], o["rc"]), reverse=True)
    _rolls(out)
    return out


def _rolls(outs):
    """금전대여의 만기 연장·재대여를 가린다 (o['roll']) — 새로 나간 돈이 아니므로 지출 합계·알림에서 빼고, 처음 대여에 연장 횟수를 적는다 (o['rolls']).
    연장 = 대여 시작일이 결정일보다 이레 넘게 앞이거나, 같은 상대방의 앞선 대여가 끝나는 날에 그 금액 이하로 다시 빌려준 것."""
    last = {}
    for o in sorted((o for o in outs if o["cat"] == "금전대여" and o.get("who")), key=lambda o: (o["date"], o["rc"])):
        key = (o["sub"], _sq(o["who"]))
        p, start = last.get(key), o.get("start")
        old = bool(start) and _days(start, o["date"]) > 7
        again = bool(p and p.get("end") and start and abs(_days(p["end"], start)) <= 7 and o.get("amount") and p.get("amount") and o["amount"] <= p["amount"] * 1.02)
        if old or again:
            o["roll"] = True
            head = (p.get("head") or p) if p else None
            if head is not None:
                o["head"] = head
                head.setdefault("rolls", []).append(o)
        last[key] = o


def _out_say(o):
    who = o.get("who") and (o["who"] + (f" ({o['rel']})" if o.get("rel") else ""))
    head = (f"{o['cat']} {o['cur']} {o['amt_raw']}(환산 안 함)" if o.get("cur") else
            f"{o['cat']} {_amt(o['amount']) if o.get('amount') is not None else '(금액은 원문 확인)'}")
    bits = [o.get("what"), who]
    tail = [f"파는 쪽 {o['seller']}" if o.get("seller") else None,
            f"상대방과의 관계: {o['rel_party']}" if o.get("rel_party") and o.get("rel_party") != o.get("rel") else None,
            f"최대주주·임원과의 관계: {o['rel_exec']}" if o.get("rel_exec") else None,
            f"{o['ratio_of']}의 {o['ratio']:g}%" if o.get("ratio") else None,
            f"이율 {o['rate']:g}%" if o.get("rate") is not None else None, f"기간 {o['term']}" if o.get("term") else None,
            "종속회사의 결정" if o["sub"] else None, None if o["cash"] else f"돈이 나가지 않는 취득 ({o.get('how')})",
            f"자금 원천: {o['src']}" if o.get("src") else None,
            f"사유: {o['why']}" if o.get("why") and o["cat"] in ("사채 만기 전 취득", "금전대여") else None, f"정정 {o['fixes']}회" if o["fixes"] else None,
            "앞서 나간 대여의 만기 연장 (새로 나간 돈이 아님)" if o.get("roll") else None, _roll_say(o) if o.get("rolls") else None]
    return head + (": " + " · ".join(b for b in bits if b) if any(bits) else "") + "".join(f" · {x}" for x in tail if x)


def _roll_say(o):
    last = o["rolls"][-1]
    less = last.get("amount") and o.get("amount") and last["amount"] < o["amount"] * 0.995
    more = ", ".join(x for x in (f"지금 만기 {last['end']}" if last.get("end") else None, f"남은 대여 {_amt(last['amount'])}" if less else None) if x)
    return f"그 뒤 {len(o['rolls'])}번 연장" + (f" ({more})" if more else "")


def _out_ev(o):
    marks = [_mark(o.get("amt_label"), o.get("amt_raw")) if o.get("amt_raw") else None,
             _mark(WHO_LABEL.get(o["cat"]), o["who"]) if o.get("who") and not o["who"].endswith("…") else None]
    return _ev(o["rc"], f"{o['title']} ({o['filed']})", *marks)


def _decision_ev(r):
    marks = [_mark(name, f"{a:,.0f}") for _, name, a in r["purpose"] if a]
    if r["kind"] != "RI" and r["amount"]:
        marks.append(_mark(["권면(전자등록)총액", "권면총액"], f"{r['amount']:,.0f}"))
    return _ev(r["rc"], f"{r['doc']} ({r['filed']})", *marks)


def _row_ev(rep, r):
    side = {"priv": ["사모자금의 사용내역"], "pub": ["공모자금의 사용내역"]}.get(r["where"], [])
    sec = ["자금의 사용실적"] + side + ([r["pay_raw"]] if _has(r["pay_raw"]) else [])
    m1 = _mark(_lab(r["plan_use"]), r["plan_raw"], sec=sec) if r["plan"] is not None else None
    m2 = _mark(_lab(r["use"]), r["use_raw"], sec=sec + ([r["plan_raw"]] if m1 else [])) if r["used"] is not None else None
    return _ev(rep["rcept_no"], f"{rep['report_nm']} — 자금의 사용실적", m1, m2)


def _purpose_say(purpose):
    return " · ".join(f"{name} {_amt(a)}" for _, name, a in purpose if a) or "목적별 금액이 적혀 있지 않음"


def _names(purpose):
    return " · ".join(name for _, name, a in purpose if a) or "목적 없음"


def _line(r, text, ev=None):
    r["lines"].append(text)
    r["evs"].append(ev)


def _cancelled(r, read=None):
    try:
        return bool(dart._CANCEL.search(_plain((read or dart.document_xml)(r["rc"]))[:6000]))
    except Exception:
        return False


_RESULT = re.compile(r"증권발행결과|증권발행실적보고서")
_MONEY = {"RI", "IPO", "ETC"}


def parse_result(x):
    """증권 발행결과 원문 → {kind, no(회차), plan(발행예정금액), amount(실제발행금액), amt_raw, pay, pay_raw}. 못 읽은 칸은 None."""
    t = _plain(x)
    m = re.search(r"증권의\s*종류\s*(.{1,80}?)\s*2\.\s*발행\s*방법\s*(.{0,60}?)\s*3\.\s*발행\s*내역", t)
    kind = _kind_of(f"{m.group(1)} {m.group(2)}") if m else None
    tm = re.search(r"제\s*(\d+)\s*회|(\d+)\s*회차", m.group(1)) if kind in ("CB", "BW", "EB") else None
    plan = re.search(r"발행\s*예정\s*금액\s*\(\s*원\s*\)\s*" + _NUM, t)
    amt = re.search(r"실제\s*발행\s*금액\s*\(\s*원\s*\)\s*" + _NUM, t)
    pay = re.search(r"납입일\s*(\d{4}\s*[-.년]\s*\d{1,2}\s*[-.월]\s*\d{1,2}(?:\s*일)?)", t)
    return {"kind": kind, "no": int(tm.group(1) or tm.group(2)) if tm else None, "plan": dart.num(plan.group(1)) if plan else None,
            "amount": dart.num(amt.group(1)) if amt else None, "amt_raw": amt.group(1) if amt else None,
            "pay": dart.kdate(pay.group(1)) if pay else None, "pay_raw": pay.group(1) if pay else None}


def _fits(r, p):
    """발행결과 공시 p가 조달 r의 것인가 → 점수 (0 = 아님). 종류가 같고, 회차나 금액이 같아야 한다."""
    if p["kind"] and p["kind"] != r["kind"] and not (p["kind"] in _MONEY and r["kind"] in _MONEY):
        return 0
    same_no = p["no"] is not None and p["no"] == r.get("tm_no")
    if p["no"] is not None and r.get("tm_no") is not None and not same_no:
        return 0
    near = lambda v: bool(v and r["amount"] and abs(v - r["amount"]) <= r["amount"] * 0.02)
    same_amt = near(p["amount"]) or near(p["plan"])
    return 4 * same_no + 2 * same_amt + (p["pay"] == r["pay"]) if same_no or same_amt else 0


def match_results(raises, items, today, memo, read=None):
    """증권 발행결과 공시(납입 뒤 20일 안)를 조달과 짝지어 r['result'] = (공시, 읽은 내용 또는 None)에 둔다.
    같은 날 여러 회차를 납입하면 결과 공시도 여러 건이라, 원문에 적힌 종류·회차·금액으로 가른다."""
    read = read or dart.document_xml
    docs = [d for d in items if _RESULT.search(_sq(d.get("report_nm")))]
    near = {id(r): [d for d in docs if 0 <= _days(r["pay"], dart._iso(d["rcept_dt"])) <= 20] for r in raises if r["pay"] and r["pay"] <= today}
    want = sorted({d["rcept_no"] for ds in near.values() for d in ds}, reverse=True)
    parsed = {}
    for rc in want[:RESULT_CAP]:
        try:
            p = parse_result(read(rc))
        except Exception:
            continue
        if p["kind"] or p["amount"] or p["plan"]:
            parsed[rc] = p
    if len(want) > RESULT_CAP:
        memo.append(f"증권 발행결과 공시가 많아 최근 {RESULT_CAP}건만 원문을 읽었습니다.")
    pairs = [(_fits(r, parsed[d["rcept_no"]]), d["rcept_no"], r, d) for r in raises for d in near.get(id(r), []) if d["rcept_no"] in parsed]
    used = set()
    for score, rc, r, d in sorted((x for x in pairs if x[0]), key=lambda x: (-x[0], x[1])):
        if "result" not in r and rc not in used:
            r["result"] = (d, parsed[rc])
            used.add(rc)
    for r in raises:
        rest = [d for d in near.get(id(r), []) if d["rcept_no"] not in parsed and d["rcept_no"] not in used]
        if "result" not in r and rest:
            d = min(rest, key=lambda d: d["rcept_no"])
            r["result"] = (d, None)
            used.add(d["rcept_no"])


def build(raises, table, rep, outs, items, today, since, read=None, memo=None):
    """조달마다 줄(설명)·근거·상태·알림을 붙인다 → (조달 목록(최신순), 표에서 뺀 오래된 조달 수)."""
    groups = table_groups(table["rows"]) if table else []
    base = (table or {}).get("base") or (rep or {}).get("period")
    older, pairs = 0, []
    for g in groups:
        r = match_group(g, raises)
        pairs.append((g, r))
        if r is not None:
            r.setdefault("groups", [])
    for i, (g, r) in enumerate(pairs):
        if r is None:
            pairs[i] = (g, match_group(g, raises, loose=True))
    for g, r in pairs:
        state, left, diff = table_state(g, base, _foot_for(table, g["where"]))
        if r is None:
            if (g["pay"] or "") < since and not left:
                older += 1
                continue
            seq = _sq(g["seq"])
            r = {"kind": g["kind"], "tm_no": g["seq_no"], "rc": None, "doc": None, "filed": None, "decided": None, "first": None, "pay": g["pay"],
                 "name": re.sub(r"\s+", " ", g["type"]).strip() + ("" if not _has(seq) or re.search(r"\d", g["type"]) else f" {seq}회" if seq.isdigit() else f" {seq}"),
                 "pay_raw": None, "pays": [], "fixes": 0, "amount": g["plan"] or None, "method": None, "purpose": [], "table": True}
            raises.append(r)
        r.setdefault("groups", []).append((g, state, left, diff))
    match_results(raises, items, today, memo if memo is not None else [], read)
    _merge_paid(raises)
    for r in raises:
        r["lines"], r["evs"], r["flags"], r["out"] = [], [], [], []
        r["cats"] = ({k for k, _, a in r["purpose"] if a} | {k for g, *_ in r.get("groups") or [] for row in g["rows"] for k in _cats(row["plan_use"])}) - {"etc"}
        if r["rc"]:
            _line(r, f"{r['doc']} 공시 ({r['decided']}): {_amt(r['amount']) if r['amount'] else '금액 없음'} — {_purpose_say(r['purpose'])}"
                  + (f" · 정정 {r['fixes']}회 (가장 최근 {r['filed']})" if r["fixes"] else ""), _decision_ev(r))
            if r.get("was"):
                w, late = r["was"], bool(r["pay"]) and r["changed_at"] > r["pay"] and not r.get("unsure")
                _line(r, f"정정 전({w['filed']} 공시)에 적은 목적은 {_purpose_say(w['purpose'])} — {r['changed_at']} 정정으로 지금의 목적이 됐습니다"
                      + (f" (납입 {_days(r['pay'], r['changed_at'])}일 뒤)" if late else "")
                      + (" (그 사이에 읽지 않은 정정 공시가 있어 바뀐 날은 더 앞일 수 있음)" if r.get("unsure") else "") + ".",
                      _ev(w["rc"], f"{r['doc']} ({w['filed']}, 정정 전)", *[_mark(name, f"{a:,.0f}") for _, name, a in w["purpose"] if a]))
                r["flags"].append(("bad" if late else "warn",
                                   f"{'납입 뒤에 낸' if late else '납입 전'} 정정 공시({r['changed_at']})로 자금 사용 목적이 바뀌었습니다"
                                   f" ({_names(w['purpose'])} → {_names(r['purpose'])}) — 바꾼 사유와 이사회 결의, 실제 사용처를 확인하세요."))
        else:
            _line(r, "발행결정 공시는 찾지 못했습니다 (상장 공모·회사채이거나 살펴보는 기간보다 앞선 결정) — 아래는 정기보고서 표의 내용입니다.")
        if r["pay"]:
            moved = len(r["pays"]) - 1
            _line(r, f"납입일 {r['pay']}" + (" (예정)" if r["pay"] > today else "") + (f" — 처음 공시한 {r['pays'][0]}에서 {moved}번 바뀜" if moved > 0 else ""),
                  _ev(r["rc"], f"{r['doc']} ({r['filed']})", _mark("납입일", *_dates(r.get("pay_raw"), r["pay"]))) if r["rc"] else None)
            if moved >= 2:
                r["flags"].append(("warn", f"납입일이 {moved}번 바뀌었습니다 ({r['pays'][0]} → {r['pay']}) — 실제 납입 여부와 납입 자금의 출처를 확인하세요."))
            if r.get("result"):
                d, p = r["result"]
                day, nm = dart._iso(d["rcept_dt"]), re.sub(r"\s+", " ", d["report_nm"]).strip()
                r["paid"] = day
                if p is None:
                    _line(r, f"{nm} ({day}) — 이 무렵에 낸 발행 결과 보고 (금액 칸을 읽지 못함 — 이 조달의 것인지와 금액은 원문에서 확인)", _ev(d["rcept_no"], f"{nm} ({day})"))
                else:
                    _line(r, f"{nm} ({day}) — 납입을 마쳤다는 회사 공시" + (f": 실제 발행금액 {_amt(p['amount'])}" if p["amount"] else ""),
                          _ev(d["rcept_no"], f"{nm} ({day})", _mark("실제발행금액", p["amt_raw"]) if p["amt_raw"] else None,
                              _mark("납입일", *_dates(p["pay_raw"], p["pay"] or r["pay"]))))
                    if p["amount"] and r["amount"] and p["amount"] < r["amount"] * 0.98:
                        r["short"] = p["amount"]
                        _line(r, f"발행결정 금액 {_amt(r['amount'])} 가운데 {_amt(p['amount'])}만 납입됐습니다 — 나머지가 들어오지 않은 까닭(청약 미달·일부 철회)을 확인하세요.")
        if r.get("groups"):
            states = []
            for g, state, left, diff in r["groups"]:
                states.append(state)
                for row in g["rows"]:
                    real = f"실제 '{_text(row['use'], 40) or '-'}' {_amt(row['used'])}" if row["used"] is not None else "실제 사용은 아직 없음 (표의 금액 칸이 비어 있음)"
                    foot = _foot_for(table, g["where"])
                    why, use = _why(row["why_amt"], foot), _why(row["why_use"], foot)
                    lone = use and use == row["why_use"] and not re.sub(r"[\s,·.]", "", _MARK.sub("", use))
                    plan, vague = "(윗줄과 같은 계획)" if row.get("merged") else _amt(row["plan"]), _vague(row)
                    _line(r, f"회사가 밝힌 사용 ({base} 기준): 계획 '{_text(row['plan_use'], 40) or '-'}' {plan} → {real}" + (f" ({vague})" if vague else "")
                          + (f" · 금액 차이 사유: {why}" if why else "")
                          + (f" · 용도 차이 사유: {use}" + (" (표 아래에서 이 주석을 찾지 못함 — 원문 확인)" if lone else "") if use else ""), _row_ev(rep, row))
                for x in diff:
                    _line(r, x)
                if left:
                    months = _days(g["pay"], base) // 30 if g["pay"] and base else None
                    _line(r, f"기준일({base})에 {_amt(left)}이 남아 있습니다" + (f" — 납입 뒤 약 {months}개월" if months is not None and months >= 0 else "") + ".")
                if r["amount"] and r["rc"] and g["plan"] and abs(g["plan"] - r["amount"]) > max(r["amount"] * 0.02, 1.5e6) and len(r["groups"]) == 1 \
                        and not (r.get("short") and abs(g["plan"] - r["short"]) <= max(r["short"] * 0.02, 1.5e6)):
                    _line(r, f"보고서 표의 조달금액 {_amt(g['plan'])}이 발행결정 금액 {_amt(r['amount'])}과 다릅니다 — 일부만 납입됐는지, 발행비용을 뺀 금액인지 확인하세요.")
            r["state"] = max(states, key=lambda s: TONE[STATE[s][0]] * 10 + (s == "diff"))
            known = [x[2] for x in r["groups"] if x[2] is not None]
            r["left"] = sum(known) if len(known) == len(r["groups"]) else None
            r["used"] = sum(x[0]["used"] for x in r["groups"])
            if r["state"] == "diff":
                r["flags"].append(("bad", "회사가 밝힌 실제 사용이 조달 때 계획과 다릅니다 — 바뀐 사유와 이사회 승인, 실제 지출 증빙을 확인하세요."))
            elif r["state"] == "noplan":
                r["flags"].append(("warn", "사용내역 표의 계획(조달) 금액 칸을 읽지 못해 계획대로 썼는지, 남은 돈이 있는지 판단하지 못했습니다 — 보고서 원문의 표를 확인하세요."))
            elif r["state"] == "stale":
                r["flags"].append(("warn", f"납입 뒤 1년이 넘도록 {_amt(sum(known))}이 남아 있습니다 — 예치 계좌의 잔액(은행조회)과 담보·사용 제한 여부를 확인하세요."))
        elif r["rc"] and (r["fixes"] or r.get("fixed")) and not r.get("paid") and _cancelled(r, read):
            r["state"] = "cancel"
            _line(r, "가장 최근 정정 공시에 철회·취소가 적혀 있습니다 — 돈이 들어오지 않은 조달로 봅니다.")
        elif not r["pay"]:
            r["state"] = "nopay"
            _line(r, "납입일이 적혀 있지 않습니다 (미정이거나 원문에서 읽지 못함).")
        elif r["pay"] > today:
            r["state"] = "future"
        elif not table or not table["found"]:
            r["state"] = "notable"
        elif base and r["pay"] > base:
            r["state"] = "after"
            _line(r, f"가장 최근 정기보고서의 기준일({base}) 뒤에 납입된 조달 — 사용내역은 다음 보고서에 나옵니다.")
        elif base and _days(r["pay"], base) > TABLE_DAYS:
            r["state"] = "old"
            _line(r, f"보고서 기준일({base})의 '자금의 사용실적' 표에 이 조달이 없습니다 — 납입한 지 2년이 넘어 표에서 빠졌을 수 있습니다.")
        elif table.get("unread"):
            r["state"] = "unread"
            _line(r, f"'자금의 사용실적' 표 가운데 읽지 못한 표가 있습니다 ({table['unread']}) — 이 조달이 그 표에 있는지 원문에서 확인하세요.")
        else:
            r["state"] = "missing"
            sure = bool(r.get("result") and r["result"][1])
            _line(r, f"납입일이 보고서 기준일({base}) 앞인데 '자금의 사용실적' 표에 이 조달이 보이지 않습니다 — "
                  + ("발행결과 공시로는 납입됐습니다. 표에서 빠진 까닭을 확인하세요." if sure else
                     "실제로 납입됐는지, 표에서 빠진 까닭을 확인하세요." + ("" if r.get("paid") else " (증권 발행결과 공시도 찾지 못함)")))
            r["flags"].append(("warn", "납입일이 지났는데 정기보고서의 사용내역 표에 없습니다 — "
                               + ("발행결과 공시로는 납입됐으니, 표에서 빠진 까닭을 확인하세요." if sure else "납입 여부와 빠진 까닭을 확인하세요.")))
    live = [r for r in raises if r["state"] != "cancel" and (r["pay"] or r["decided"])]
    day = lambda r: r["pay"] or r["decided"]
    for o in outs:
        if o.get("roll"):
            continue
        want = OUT_PURPOSE.get(o["cat"])
        prev = [r for r in live if r["state"] != "future" and 0 <= _days(day(r), o["date"]) <= LINK_DAYS]
        fit = [r for r in prev if want in r["cats"]]
        ahead = [r for r in live if want in r["cats"] and 0 < _days(o["date"], day(r)) <= AHEAD_DAYS]
        early = [r for r in live if r["pay"] and r["decided"] and r["decided"] <= o["date"] < r["pay"]]
        r = max(fit, key=day) if fit else min(ahead, key=day) if ahead else max(prev, key=day) if prev else min(early, key=day) if early else None
        if r is not None:
            o["raise"], o["gap"] = r["name"], _days(day(r), o["date"])
            r["out"].append(o)
    for r in raises:
        back = [o for o in r["out"] if o["cat"] == "사채 만기 전 취득" and o.get("amount") and "dtrp" not in r["cats"]]
        for o in sorted(r["out"], key=lambda o: (o["date"], o["rc"])):
            word = "납입" if r["pay"] else "발행결정"
            when = f"{word} {o['gap']}일 뒤" if o["gap"] > 0 else f"{word}일" if o["gap"] == 0 else f"{word} {-o['gap']}일 전"
            o["when"] = when
            _line(r, f"{when} ({o['date']}) — {_out_say(o)}", _out_ev(o))
            if not o["cash"] or o["sub"]:
                continue
            amt, tie, want = o.get("amount") or 0, _tie(o), OUT_PURPOSE.get(o["cat"])
            big = bool(r["amount"]) and amt >= r["amount"] * BIG
            unk = o.get("amount") is None
            amt_say = "(금액을 읽지 못함 — 원문 확인)" if unk else _amt(amt)
            who = f" (상대방 {o['who']}" + (f", {_rel_say(o)}" if _rel_say(o) else "") + ")" if o.get("who") else ""
            if o["cat"] == "금전대여":
                n = len(o.get("rolls") or [])
                r["flags"].append(("bad" if tie == "owner" or big or n >= 2 else "warn",
                                   f"{when} 금전대여 {_amt(o.get('amount'))}{who}" + (f" — {_roll_say(o)}" if n else "")
                                   + " — 대여 목적과 회수 가능성(담보·상환 능력" + (", 연장한 까닭과 이자를 실제로 받았는지" if n else "")
                                   + "), 상대방이 최대주주·임원과 이어져 있는지 확인하세요."))
            elif o["cat"] in ("타법인 출자", "영업양수", "유형자산 취득") and r["cats"] and want not in r["cats"] and (big or unk) and -30 <= o["gap"] <= SOON_DAYS:
                r["flags"].append(("warn" if o["cat"] == "유형자산 취득" or unk else "bad",
                                   f"조달 목적({' · '.join(PNAME[k] for k, _ in PURPOSE if k in r['cats'])})에 없던 {o['cat']} {amt_say}이 {when} 공시됐습니다{who}"
                                   " — 이 조달금이 쓰였는지, 대상의 실체와 가격 산정 근거를 확인하세요."))
            elif tie and (big or unk) and o["cat"] != "사채 만기 전 취득":
                r["flags"].append(("bad" if tie == "owner" and not unk else "warn",
                                   f"{when} {o['cat']} {amt_say}의 상대방이 회사 쪽과 이어져 있습니다{who} — 거래 조건이 제3자와 같은지 확인하세요."))
        if len(back) >= 2 or (back and r["amount"] and sum(o["amount"] for o in back) >= r["amount"] * 0.3):
            total = sum(o["amount"] for o in back)
            r["flags"].append(("warn", f"이 조달 뒤 1년 안에 앞선 사채를 만기 전에 {len(back)}번, 모두 {_amt(total)} 되샀습니다 (조기상환 청구 등) — 조달금이 옛 사채를 갚는 데 쓰였는지 보세요."))
        r["tone"] = _tone(STATE[r["state"]][0], *[t for t, _ in r["flags"]])
        r["status"] = STATE[r["state"]][1]
    raises.sort(key=lambda r: (r["pay"] or r["decided"] or "", r["tm_no"] or 0, r["name"]), reverse=True)
    return raises, older


def idle_lines(table, rep):
    """미사용자금 운용내역 → (줄, 근거, 위험해 보이는 운용처)."""
    lines, evs, risky = [], [], []
    for x in (table or {}).get("idle") or []:
        if x["amt"] is None:
            continue
        name = " ".join(s for s in (_text(x["kind"], 20), f"'{_text(x['name'], 30)}'" if _has(x["name"]) else None) if s)
        lines.append(f"{name} {_amt(x['amt'])}" + (f" · 계약기간 {x['term']}" if x["term"] else "") + (f" · 실투자 {x['held']}" if x["held"] else ""))
        evs.append(_ev(rep["rcept_no"], f"{rep['report_nm']} — 미사용자금의 운용내역", _mark(_lab(x["name"]) or _lab(x["kind"]), x["raw"], sec=["미사용자금의 운용내역"])))
        if re.search(_IDLE_RISK, f"{x['kind']} {x['name']}") and (x["amt"] or 0) > 0:
            risky.append(f"{_text(x['name'], 20) or _text(x['kind'], 20)} {_amt(x['amt'])}")
    return lines, evs, risky


_OWNER = re.compile(r"최대주주변경|경영권변경|최대주주의변경")
_CRIME = re.compile(r"횡령|배임")


def signals(raises, outs, risky, items, since):
    """감사에서 살펴볼 점 — 조달마다의 알림을 앞에(확인 필요 → 눈여겨볼 것), 회사 전체의 흐름을 뒤에."""
    out = []
    for want in ("bad", "warn"):
        for r in raises:
            for tone, text in r["flags"]:
                if tone == want:
                    out.append({"tone": tone, "text": f"[{r['name']} · {r['pay'] or r['decided'] or '날짜 없음'}] {text}"})
    k = len(out)
    add = lambda tone, text: out.append({"tone": tone, "text": text})
    if risky:
        add("warn", "미사용 자금을 예금이 아닌 곳(" + ", ".join(risky[:4]) + ")으로 운용한다고 적혀 있습니다 — 실재성과 평가, 회수 가능성을 확인하세요.")
    live = [r for r in raises if r["state"] != "cancel" and r["amount"]]
    total = sum(r["amount"] for r in live)
    op = sum(a for r in live for k, _, a in r["purpose"] if k == "op")
    known = sum(a for r in live for _, _, a in r["purpose"])
    if len(live) >= 3 and known and op / known >= 0.7:
        add("warn", f"최근 {YEARS}년 조달 {len(live)}건 {_amt(total)} 가운데 목적이 적힌 금액의 {op / known * 100:.0f}%가 운영자금입니다"
                    " — 영업으로 버는 돈 없이 조달로 버티는 구조인지(계속기업) 보세요.")
    roll = [o for o in outs if o["cat"] == "사채 만기 전 취득" and o.get("src") and re.search(_BORROWED, o["src"])]
    if roll:
        add("warn", f"사채를 만기 전에 되사는 돈의 원천을 새 조달로 적은 공시가 {len(roll)}건 있습니다 (가장 최근 {roll[0]['date']}, '{roll[0]['src']}')"
                    " — 새 사채로 옛 사채를 갚는 구조인지, 조건이 나빠졌는지 보세요.")
    floor = since.replace("-", "")
    own = [d for d in items if d["rcept_dt"] >= floor and _OWNER.search(_sq(d.get("report_nm"))) and dart.own(d.get("report_nm") or "")]
    if own and live:
        days = sorted({dart._iso(d["rcept_dt"])[:7] for d in own})
        add("warn", f"조달이 있던 기간에 최대주주·경영권 변경 공시가 {len(own)}건 있습니다 ({', '.join(days[:4])}{' …' if len(days) > 4 else ''})"
                    " — 인수 자금의 출처와, 인수 뒤 회사 돈이 출자·대여로 빠져나갔는지 확인하세요.")
    crime = [d for d in items if d["rcept_dt"] >= floor and _CRIME.search(_sq(d.get("report_nm")))]
    if crime:
        add("bad", f"횡령·배임 관련 공시가 {len(crime)}건 있습니다 (가장 최근 {dart._iso(crime[0]['rcept_dt'])}) — 관련 금액이 어느 조달에서 나왔는지 확인하세요.")
    loose = [o for o in outs if "raise" not in o and o["cash"] and not o["sub"] and not o.get("roll") and o["cat"] in ("금전대여", "타법인 출자")
             and (o.get("amount") or 0) > 0]
    heavy = [o for o in loose if o["cat"] == "금전대여" and ((o.get("ratio") or 0) >= 10 or o.get("rolls"))][:3]
    for o in heavy:
        add("warn", f"조달과 이어지지 않는 시기({o['date']})의 금전대여 {_amt(o['amount'])}" + (f" — 상대방 {o['who']}" if o.get("who") else "")
                    + (f", {o['ratio_of']}의 {o['ratio']:g}%" if o.get("ratio") else "") + (f", {_roll_say(o)}" if o.get("rolls") else "")
                    + " — 대여 목적과 회수 가능성, 자금의 원천을 확인하세요.")
    old = [o for o in outs if o.get("roll") and "head" not in o and not o["sub"]]
    if old:
        add("warn", f"살펴보는 기간보다 앞서 나간 대여의 만기를 늦춘 공시가 {len(old)}건 있습니다 (가장 최근 {old[0]['date']}, 상대방 {old[0]['who']} {_amt(old[0].get('amount'))})"
                    " — 회수가 미뤄지는 까닭과 회수 가능성을 확인하세요.")
    if len(loose) > len(heavy):
        add("info", f"조달과 이어지지 않는 시기의 금전대여·타법인 출자가 {len(loose) - len(heavy)}건 있습니다 (아래 지출 공시 목록) — 자금의 원천을 따로 확인하세요.")
    per, comp = out[:k], out[k:]
    room = max(14 - len(comp), 4)
    if len(per) > room:
        per = per[:room - 1] + [{"tone": "info", "text": f"조달마다의 알림이 {len(per) - room + 1}건 더 있습니다 — 아래 조달 목록의 각 줄에 모두 있습니다."}]
    return per + comp


def _check(corp_code, today):
    co = _try(("company", corp_code), lambda: dart.company(corp_code), 86400)
    if not co:
        raise RuntimeError("회사 정보를 받지 못했습니다.")
    since, memo = _add_year(today, -YEARS), []
    items = _try(("disc", corp_code), lambda: dart.disclosures(corp_code), 1800) or []
    if not items:
        memo.append("공시 목록을 받지 못했습니다.")
    elif dart.cut_note(items):
        memo.append(dart.cut_note(items))
    names = {d["rcept_no"]: d.get("report_nm") or "" for d in items}
    raises = bond_raises(corp_code, since, memo, names) + rights_raises(items, since, memo)
    rep, table = report_table(items, memo)
    outs = outflows(items, since, memo)
    raises, older = build(raises, table, rep, outs, items, today, since, memo=memo)
    if older:
        memo.append(f"{YEARS}년보다 앞서 납입됐고 표에 다 쓴 것으로 적힌 조달 {older}건은 싣지 않았습니다.")
    idle, idle_evs, risky = idle_lines(table, rep) if table else ([], [], [])
    live = [r for r in raises if r["state"] != "cancel"]
    by = {k: sum(a for r in live for kk, _, a in r["purpose"] if kk == k) for k, _ in PURPOSE}
    spent = {}
    for o in outs:
        if o["cash"] and not o["sub"] and not o.get("roll"):
            s = spent.setdefault(o["cat"], {"name": o["cat"], "n": 0, "amt": 0.0})
            s["n"] += 1
            s["amt"] += o.get("amount") or 0
    sig = signals(raises, outs, risky, items, since)
    return {"corp": {"corp_code": corp_code, "corp_name": co.get("corp_name"), "stock_code": co.get("stock_code")}, "asof": today, "since": since,
            "report": rep and {"rc": rep["rcept_no"], "t": rep["report_nm"], "base": (table or {}).get("base") or rep["period"], "table": bool(table)},
            "raises": [{"name": r["name"], "kind": r["kind"], "decided": r["decided"], "pay": r["pay"], "amount": r["amount"], "method": r.get("method"),
                        "state": r["state"], "status": r["status"], "tone": r["tone"], "purpose": [{"name": n, "amt": a} for _, n, a in r["purpose"] if a],
                        "used": r.get("used"), "left": r.get("left"), "fixes": r["fixes"], "lines": r["lines"], "evs": r["evs"],
                        "flags": [{"tone": t, "text": x} for t, x in r["flags"]], "rc": r["rc"], "outs": len(r["out"])} for r in raises],
            "outflows": [{"date": o["date"], "cat": o["cat"], "title": o["title"], "rc": o["rc"], "filed": o["filed"], "amount": o.get("amount"), "who": o.get("who"),
                          "sub": o["sub"], "cash": o["cash"], "roll": bool(o.get("roll")), "raise": o.get("raise"), "when": o.get("when"), "say": _out_say(o), "ev": _out_ev(o)}
                         for o in outs],
            "idle": {"lines": idle, "evs": idle_evs, "sum": (table or {}).get("idle_sum"), "foot": (table or {}).get("foot") or []},
            "signals": sig, "notes": memo, "skipped": SKIPPED,
            "totals": {"n": len(live), "amount": sum(r["amount"] or 0 for r in live), "left": sum(r.get("left") or 0 for r in live),
                       "by": [{"name": PNAME[k], "amt": v} for k, v in by.items() if v], "spent": list(spent.values())},
            "tone": _tone(*[r["tone"] for r in raises], *[s["tone"] for s in sig]) if raises or sig else "na",
            "count": {t: sum(1 for r in raises if r["tone"] == t) for t in TONE}}


def check(corp_code, today=None):
    if not re.fullmatch(r"\d{8}", str(corp_code or "")):
        raise ValueError("회사 코드 형식 오류")
    today = today or dt.datetime.now(dart._KST).date().isoformat()
    return screen._memo(("funds", corp_code, today), lambda: _check(corp_code, today), ttl=1800)
