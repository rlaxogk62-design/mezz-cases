"""상장 유지 점검 — 코스닥 관리종목 지정·퇴출 요건까지 얼마나 남았는지 공개 자료로 본다 (감사인의 부정위험·계속기업 평가 참고).

기준: 한국거래소 상장 안내 '코스닥시장 관리종목 지정 사유 및 퇴출 요건' 표 (RULE_URL, RULE_CHECKED에 읽은 내용).
자료: 거래소 '감사보고서 제출' 공시(회사가 요건 판정용으로 낸 숫자), DART 주요계정·감사의견·주식의 총수·공시 목록, 야후 일별 종가.
거래소의 판정이 아니라 공개 숫자로 본 추정이다. 기술성장기업 특례·거래량·지분분산·지배구조 요건은 계산하지 않는다.

상태: hit = 최근 확정 자료로 요건에 해당 · risk = 진행 중인 숫자가 이대로 가면 해당 · near = 기준에 가까움 · ok = 여유 · na = 확인 불가
"""
import datetime as dt
import html
import re

import dart
import market
import screen

RULE_URL = "https://listing.krx.co.kr/contents/LST/04/04020500/LST04020500.jsp"
RULE_CHECKED = "2026-12-07"
STATUS_URL = "https://kind.krx.co.kr/investwarn/adminissue.do?method=searchAdminIssueList"
EOK = 1e8
REV_STEPS = [("2000-01-01", 30 * EOK), ("2027-01-01", 50 * EOK), ("2028-01-01", 75 * EOK), ("2029-01-01", 100 * EOK)]
CAP_STEPS = [("2000-01-01", 40 * EOK), ("2026-01-01", 150 * EOK), ("2026-07-01", 200 * EOK), ("2027-01-01", 300 * EOK)]
REV_EXEMPT_CAP = 600 * EOK
PRICE_MIN, PRICE_FROM = 1000, "2026-07-01"
LOSS_RATIO, LOSS_MIN = 0.5, 10 * EOK
EQUITY_MIN = 10 * EOK
PEN_STEPS = [("2000-01-01", 15), ("2026-07-01", 10)]
PEN_CUT, PEN_RATE = "2026-07-01", 2 / 3
HALF_FROM = "2026-06-01"
RUN, CURE_RUN, CURE_SPAN = 30, 45, 90
CURE_FROM = "2026-07-01"
NEAR = 1.3
SOON = 90
ST = {"ok": 0, "na": 1, "near": 2, "risk": 3, "hit": 4}
REPORT = {"11013": "1분기", "11012": "반기", "11014": "3분기", "11011": "사업연도"}
_Q = {"11013": 3, "11012": 6, "11014": 9}
REV, PRETAX, EQUITY, CAPITAL = ("매출액", "영업수익", "수익(매출액)"), ("법인세차감전 순이익", "법인세비용차감전순이익"), ("자본총계",), ("자본금",)
SKIPPED = ["거래량 (분기 월평균 거래량이 유동주식 수의 1% 미만)", "지분분산 (소액주주 200인 미만 또는 지분 20% 미만)",
           "지배구조 (사외이사·감사위원회 요건)", "기술성장기업·이익미실현기업의 매출·손실 요건 유예 (상장 뒤 3~5개 사업연도)",
           "회생절차·파산 신청, 최종 부도, 재무관리 기준 위반 (아래 사건 공시 목록에서 확인)"]


def _eok(v):
    if v is None:
        return "-"
    s = f"{v / EOK:,.0f}" if abs(v) >= 100 * EOK else f"{v / EOK:,.1f}".rstrip("0").rstrip(".")
    return ("0" if s in ("-0", "") else s) + "억"


def _pct(x):
    return "-" if x is None else f"{x * 100:.1f}%"


def _ym(iso):
    return f"{iso[:4]}.{int(iso[5:7])}월"


def _fy(end):
    return f"{end[:4]} 사업연도" if end[5:7] == "12" else f"{end[:4]}.{end[5:7]} 결산 사업연도"


def _add_year(iso, n):
    return market.edate(iso, 12 * n).isoformat()


def _days(a, b):
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def _judge_day(fy_end):
    """그 사업연도를 판정하는 날 (사업보고서 제출 기한 = 결산 뒤 90일)."""
    return (dt.date.fromisoformat(fy_end) + dt.timedelta(days=90)).isoformat()


def _step(steps, day):
    """day에 시행 중인 (기준, 시행일)과 다음 단계 (시행일, 기준) 또는 None."""
    cur, nxt = steps[0], None
    for s in steps:
        if s[0] <= day:
            cur = s
        elif nxt is None:
            nxt = s
    return cur[1], cur[0], nxt


def _cure(day, what="기준 이상"):
    """관리종목 지정 뒤 채워야 하는 요건을 글로 (그날 시행 중인 것)."""
    return f"'{CURE_RUN}일 연속 {what}'" if day >= CURE_FROM else f"'연속 10일 이상이면서 누적 30일 이상 {what}'"


def _pt(v):
    """벌점 글자 — 환산한 벌점은 소수 첫째 자리까지."""
    return f"{round(v, 1):g}"


def _worst(*ss):
    return max((s for s in ss if s), key=lambda s: ST[s], default="na")


def _room(v, thr):
    if v is None:
        return "-"
    return f"{_eok(v - thr)} 여유" if v >= thr else f"{_eok(thr - v)} 부족"


def _row(key, name, basis, status, value, limit, room, lines, refs=None):
    """lines의 원소는 글자 또는 (글자, 근거). 근거 = _ev()가 만든 '어느 공시의 어느 자리' — 화면이 그 자리를 형광펜으로 칠한다."""
    items = [x if isinstance(x, tuple) else (x, None) for x in lines if x]
    return {"key": key, "name": name, "basis": basis, "status": status, "value": value, "limit": limit, "room": room,
            "lines": [t for t, _ in items], "evs": [e for _, e in items], "refs": refs or []}


def _add(row, text, ev=None):
    """만든 뒤의 요건 행에 설명 한 줄을 더한다 (근거 줄과 어긋나지 않게)."""
    row["lines"].append(text)
    row.setdefault("evs", []).extend([None] * (len(row["lines"]) - 1 - len(row.get("evs") or [])) + [ev])


def _mark(label, *texts, sec=None):
    """원문에서 형광펜을 칠할 자리 — sec(구간 제목) 뒤에서, label(항목 이름. 여럿이면 앞에서부터) 다음에 오는 texts(값 글자, 앞에서부터)."""
    texts = [t for t in texts if t]
    return {"label": label, "texts": texts, "sec": sec} if texts else None


def _ev(rc, title, *marks):
    """근거 한 건 = 공시(접수번호·제목) + 칠할 자리들. 접수번호가 없으면 None."""
    return {"rc": rc, "t": title, "marks": [m for m in marks if m]} if rc else None


def _evj(src, *keys):
    """사업연도·분기 자료(src)에 적어 둔 근거들을 한 공시로 묶는다 (keys = 숫자 이름, 첫 근거와 같은 공시에 있는 것만)."""
    got = [g for g in ((src.get("ev") or {}).get(k) for k in keys) if g]
    return _ev(got[0][0], got[0][1], *[m for rc, _, m in got if rc == got[0][0]]) if got else None


def _won(v):
    """거래소 공시에 적힌 금액 글자 (원 단위, 쉼표)."""
    return None if v is None else f"{v:,.0f}"


def _written(t, a, b):
    """본문 t의 a~b 글자를 적힌 그대로 — 앞에 숫자가 이어져 있으면 거기부터 ('2026.11.27'에서 '26.11.27'만 떼면 형광펜이 찾지 못한다)."""
    while a > 0 and t[a - 1].isdigit():
        a -= 1
    return t[a:b]


def _amounts(v):
    """정기보고서 본문에 적혔을 금액 글자 후보 — 원 · 천원 · 백만원 (부호·괄호 없이 숫자만. 단위는 보고서마다 다르다)."""
    if v is None:
        return []
    a = abs(v)
    out = [f"{a:,.0f}"]
    for unit in (1e3, 1e6):
        for s in (f"{round(a / unit):,}", f"{int(a // unit):,}"):
            if len(s) >= 3 and s not in out:
                out.append(s)
    return out


def _try(key, fn, ttl=3 * 3600):
    """조회 실패는 기억하지 않는다 (다음에 다시 묻는다)."""
    try:
        return screen._memo(key, fn, ttl=ttl)
    except Exception:
        return None


def _date_in(s):
    ds = re.findall(r"(\d{4})\.(\d{2})\.(\d{2})", s or "")
    return "-".join(ds[-1]) if ds else None


def _accounts(corp_code, year, reprt):
    """DART 주요계정 한 보고서 → {'rcept_no', 'end', 'CFS': {계정: 행}, 'OFS': {...}} (자료 없으면 None)."""
    def run():
        rows = dart._json("fnlttSinglAcnt.json", corp_code=corp_code, bsns_year=str(year), reprt_code=reprt).get("list") or []
        if not rows:
            return None
        out = {"rcept_no": rows[0].get("rcept_no"), "end": None, "CFS": {}, "OFS": {}, "year": year, "reprt": reprt}
        for r in rows:
            d = out.get(r.get("fs_div")) if r.get("fs_div") in ("CFS", "OFS") else None
            if d is None or r.get("account_nm") in d:
                continue
            d[r["account_nm"]] = r
            if r.get("sj_div") == "BS" and not out["end"]:
                out["end"] = _date_in(r.get("thstrm_dt"))
        return out if out["end"] else None
    return _try(("lst_fin", corp_code, year, reprt), run)


def _amt(fs, names, field="thstrm_amount"):
    for n in names:
        r = fs.get(n)
        v = dart.num(r.get(field)) if r else None
        if v is not None:
            return v
    return None


def _cum(fs, names, prev=False):
    """손익 누적 금액 (분기·반기 보고서는 3개월 금액과 누적 금액이 따로 있다)."""
    a, b = ("frmtrm_add_amount", "frmtrm_amount") if prev else ("thstrm_add_amount", "thstrm_amount")
    v = _amt(fs, names, a)
    return v if v is not None else _amt(fs, names, b)


def _shares(corp_code, year, reprt):
    """→ (보통주 발행주식 수, 그 정기보고서 접수번호) 또는 None"""
    def run():
        rows = dart._json("stockTotqySttus.json", corp_code=corp_code, bsns_year=str(year), reprt_code=reprt).get("list") or []
        se = {(r.get("se") or "").strip(): dart.num(r.get("istc_totqy")) for r in rows}
        n = se.get("보통주") or se.get("보통주식") or se.get("합계")
        return (n, rows[0].get("rcept_no")) if n else None
    return _try(("lst_shr", corp_code, year, reprt), run)


def _share_count(corp_code, annual, interim):
    """가장 최근 정기보고서의 보통주 발행주식 수 → (주식 수, 기준일, 근거). 분기보고서는 표가 비어 있는 일이 있어 앞 보고서로 내려간다."""
    if not annual:
        return None, None, None
    tries = []
    if interim and interim["year"] == annual["year"] + 1:
        order = ["11014", "11012", "11013"]
        for rc in order[order.index(interim["reprt"]):]:
            tries.append((interim["year"], rc, market.edate(annual["end"], _Q[rc]).isoformat()))
    tries.append((annual["year"], "11011", annual["end"]))
    for y, rc, end in tries:
        got = _shares(corp_code, y, rc)
        if got:
            return got[0], end, _ev(got[1], f"{REPORT.get(rc, '')}보고서 ({end[:7]}) — 주식의 총수".replace("사업연도보고서", "사업보고서"),
                                    _mark(["발행주식의 총수", "발행주식총수", "유통주식수"], f"{got[0]:,.0f}"))
    return None, None, None


def notice_text(rcept_no):
    """거래소 공시 본문 → 한 줄 글 (서식·꾸밈 제거)."""
    x = dart.document_xml(rcept_no)
    x = re.sub(r"<style.*?</style>", " ", x, flags=re.S | re.I)
    t = html.unescape(re.sub(r"<[^>]+>", " ", x))
    i = t.rfind("}", 0, 6000)
    return re.sub(r"\s+", " ", t[i + 1:] if ".xforms" in t[:6000] and i > 0 else t).strip()


_NUM = re.compile(r"-?[\d,]*\d[\d,]*(?:\.\d+)?$")


def _vals(seg, label, n):
    """label 뒤에 이어지는 숫자 n개 ('-'는 None). 숫자가 바로 오지 않는 자리(제목·산식 안의 같은 낱말)는 건너뛴다."""
    for m in re.finditer(label, seg):
        out = []
        for tk in seg[m.end():m.end() + 240].split()[:n]:
            if tk == "-":
                out.append(None)
            elif _NUM.match(tk):
                out.append(float(tk.replace(",", "")))
            else:
                break
        if out and (len(out) == n or any(v is not None for v in out)):
            return out + [None] * (n - len(out))
    return [None] * n


def _words(seg, pattern):
    m = re.search(pattern + r"\s+(\S+)\s+(\S+)", seg)
    return [m.group(1), m.group(2)] if m else [None, None]


def _block(seg):
    return {"opinion": _words(seg, r"-\s*감사의견"), "gc": _words(seg, r"계속기업\s*존속\s*불확실성\s*사유\s*해당\s*여부"),
            "gc_other": _words(seg, r"관련\s*없는\s*계속기업\s*존속\s*불확실성\s*기재\s*여부"), "icfr": _words(seg, r"비적정\s*등\s*여부"),
            "equity": _vals(seg, "자본총계", 2), "capital": _vals(seg, "자본금", 2), "rev": _vals(seg, "매출액", 2),
            "pretax": _vals(seg, "법인세비용차감전계속사업이익", 2)}


def parse_notice(t):
    """거래소 '감사보고서 제출' 공시 글 → 요건 판정용 숫자. 당해·직전(·전전) 사업연도 순서."""
    a = t.find("[자본잠식률]")
    head, tail = (t[:a], t[a:]) if a >= 0 else (t, "")
    s = head.find("[개별/별도")
    con = _block(head[:s]) if s > 0 and "연결" in head[:s] and any(v is not None for v in _vals(head[:s], "자본총계", 2)) else None
    sep = _block(head[s:] if s >= 0 else head)
    ends = re.search(r"종료일\s+(\d{4}-\d{2}-\d{2})\s+(\d{4}-\d{2}-\d{2})", head)
    b = tail.find("[최근 3사업연도")
    c = tail.find("[최근 5사업연도")
    ero, loss = (tail[:b], tail[b:c if c > b else len(tail)]) if b >= 0 else (tail, "")
    aud = re.search(r"회계감사인명\s+(\S+)", head)
    excl = re.search(r"평가손실\s*제외\s*여부\s+(\S+)", loss)
    return {"ends": [ends.group(1), ends.group(2)] if ends else None, "con": con, "sep": sep,
            "eq_ctrl": _vals(ero, r"자기자본(?:\s*\[[^\]]*\])?", 2), "cap": _vals(ero, "자본금", 2),
            "loss": _vals(loss, "법인세비용차감전계속사업손실", 3), "eq_all": _vals(loss, r"자기자본(?:\s*\[[^\]]*\])?", 3),
            "loss_row": bool(re.search("법인세비용차감전계속사업손실", loss)),
            "excl": excl.group(1) if excl else None, "auditor": aud.group(1) if aud else None}


def _notice(items):
    """가장 최근 '감사보고서 제출' 거래소 공시."""
    for d in items:
        if re.search(r"감사보고서\s*제출", d.get("report_nm") or "") and "코" in (d.get("rm") or ""):
            try:
                n = parse_notice(notice_text(d["rcept_no"]))
            except Exception:
                return None
            if n["ends"]:
                n.update(rcept_no=d["rcept_no"], date=dart._iso(d["rcept_dt"]))
                return n
            return None
    return None


_EMPTY = ("rev_sep", "rev_con", "pretax", "equity", "capital", "eq_ctrl")


_LABELS = {"rev": ["매출액", "영업수익", "매출"], "pretax": ["법인세비용차감전", "법인세차감전"], "equity": ["자본총계"], "capital": ["자본금"]}
_SEC_CON, _SEC_SEP, _SEC_ERO, _SEC_LOSS = "연결재무제표 기준 감사의견", "개별/별도재무제표 관련", "[자본잠식률]", "[최근 3사업연도"


def build_years(annual, notice):
    """{결산일: {rev_sep, rev_con, pretax, equity(비지배 포함), eq_ctrl(비지배 제외), capital, loss(공시된 손실)…, ev: {숫자 이름: 근거}}}"""
    yrs = {}
    if annual:
        main = annual["CFS"] or annual["OFS"]
        title = f"사업보고서 ({annual['end'][:7]})"
        for k, f in enumerate(("thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount")):
            y = yrs[_add_year(annual["end"], -k)] = {"eq_ctrl": None, "src": "사업보고서 주요계정", "ev": {}}
            for key, fs, names in (("rev_sep", annual["OFS"], REV), ("rev_con", annual["CFS"], REV), ("pretax", main, PRETAX),
                                   ("equity", main, EQUITY), ("capital", main, CAPITAL)):
                y[key] = v = _amt(fs, names, f)
                if v is not None:
                    y["ev"][key] = (annual["rcept_no"], title, _mark(_LABELS[key[:3] if key.startswith("rev") else key], *_amounts(v)))
    if notice and notice.get("ends"):
        blocks = [b for b in (notice["con"], notice["sep"]) if b]
        main = blocks[0]
        rc, title = notice.get("rcept_no"), f"감사보고서 제출 공시 ({notice.get('date') or ''})"
        sec = _SEC_CON if notice["con"] else _SEC_SEP
        for k, end in enumerate(notice["ends"]):
            y = yrs.setdefault(end, dict.fromkeys(_EMPTY))
            ev = y.setdefault("ev", {})
            for key, v, where, label in (("rev_sep", notice["sep"]["rev"][k], _SEC_SEP, "매출액"),
                                         ("rev_con", notice["con"]["rev"][k] if notice["con"] else None, _SEC_CON, "매출액"),
                                         ("pretax", main["pretax"][k], sec, "법인세비용차감전계속사업이익"), ("equity", main["equity"][k], sec, "자본총계"),
                                         ("capital", main["capital"][k], sec, "자본금"), ("eq_ctrl", notice["eq_ctrl"][k], _SEC_ERO, "자기자본")):
                if v is not None:
                    y[key] = v
                    ev[key] = (rc, title, _mark(label, _won(v), sec=where))
            if notice["cap"][k] is not None:
                ev["cap_ero"] = (rc, title, _mark("자본금", _won(notice["cap"][k]), sec=_SEC_ERO))
            y["src"] = "거래소 감사보고서 제출 공시"
            y["opinion"] = [b["opinion"][k] for b in blocks if b["opinion"][k] and b["opinion"][k] != "-"]
            y["gc"] = any((b[g][k] or "") in ("해당", "기재") for b in blocks for g in ("gc", "gc_other"))
            y["icfr"] = any((b["icfr"][k] or "") == "해당" for b in blocks)
            for key, label in (("opinion", "- 감사의견"), ("gc", "계속기업 존속불확실성 사유 해당여부")):
                ev[key] = (rc, title, _mark(label, "".join(x for x in main[key] if x), sec=sec))
        for k, v in enumerate(notice["loss"]):
            if v is None and notice["eq_all"][k] is None:
                continue
            y = yrs.setdefault(_add_year(notice["ends"][0], -k), dict.fromkeys(_EMPTY))
            ev = y.setdefault("ev", {})
            if v is not None or notice.get("loss_row", True):
                y["loss"] = v or 0.0
            if v:
                ev["loss"] = (rc, title, _mark("법인세비용차감전계속사업손실", _won(v), sec=_SEC_LOSS))
            if notice["eq_all"][k] is not None:
                y["equity"] = notice["eq_all"][k]
                ev["equity"] = (rc, title, _mark("자기자본", _won(notice["eq_all"][k]), sec=_SEC_LOSS))
        yrs[notice["ends"][0]]["excl"] = notice.get("excl")
    return yrs


def build_cur(interim, last):
    """사업보고서 뒤에 나온 분기·반기 보고서 → 진행 중인 사업연도의 누적 숫자."""
    if not interim or interim["end"] <= last:
        return None
    main = interim["CFS"] or interim["OFS"]
    sep = interim["OFS"] or interim["CFS"]
    fy_end = _add_year(last, 1)
    while fy_end < interim["end"]:
        fy_end = _add_year(fy_end, 1)
    cur = {"label": REPORT.get(interim["reprt"], "분기"), "end": interim["end"], "fy_end": fy_end, "rcept_no": interim["rcept_no"],
           "follows": fy_end == _add_year(last, 1), "rev": _cum(sep, REV), "rev_prev": _cum(sep, REV, True),
           "pretax": _cum(main, PRETAX), "equity": _amt(main, EQUITY), "capital": _amt(main, CAPITAL), "consol": bool(interim["CFS"])}
    title = f"{cur['label']}보고서 ({cur['end'][:7]})"
    cur["ev"] = {k: (interim["rcept_no"], title, _mark(_LABELS[k], *_amounts(cur[k]))) for k in _LABELS if cur.get(k) is not None}
    return cur


def _rev(y):
    return y.get("rev_sep") if y.get("rev_sep") is not None else y.get("rev_con")


def _exempt_line(avg, when):
    return f"{when} 일평균 시가총액이 약 {_eok(avg)}(추정)입니다 — 600억 이상이면 매출 요건을 적용받지 않습니다 (거래소 확인 필요)"


def row_revenue(yrs, last, cur, avg_cur=None, avg_last=None):
    y = yrs[last]
    v = _rev(y)
    thr = _step(REV_STEPS, _judge_day(last))[0]
    lines, st = [], "na"
    if v is not None:
        st = "hit" if v < thr else "near" if v < thr * NEAR else "ok"
        lines.append((f"{_fy(last)} 매출 {_eok(v)} — 그해 기준 {_eok(thr)}" + (" 미달 (관리종목 지정 사유)" if v < thr else ""),
                      _evj(y, "rev_sep" if y.get("rev_sep") is not None else "rev_con")))
        p = yrs.get(_add_year(last, -1))
        pv = _rev(p) if p else None
        if v < thr and pv is not None and pv < _step(REV_STEPS, _judge_day(_add_year(last, -1)))[0]:
            lines.append("2개 사업연도 연속 미달 — 상장적격성 실질심사 사유")
        if v < thr and avg_last is not None and avg_last >= REV_EXEMPT_CAP:
            st = "near"
            lines.append(_exempt_line(avg_last, "그해"))
    value, limit, room, base, shown = _eok(v), f"{_eok(thr)} 이상", _room(v, thr), v, thr
    if cur and cur.get("rev") is not None:
        thr2, eff2, _ = _step(REV_STEPS, _judge_day(cur["fy_end"]))
        ytd = cur["rev"]
        rest = v - cur["rev_prev"] if cur["follows"] and v is not None and cur.get("rev_prev") is not None else None
        if rest is not None and rest < 0:
            rest = None
        head = f"{_fy(cur['fy_end'])} {cur['label']} 누적 매출 {_eok(ytd)} — 그해 기준 {_eok(thr2)}" + (f" ({_ym(eff2)} 시행)" if eff2 > "2001" else "")
        if ytd >= thr2:
            st2, base, room = "ok", ytd + (rest or 0), _room(ytd, thr2)
            lines.append((head + " — 이미 넘음", _evj(cur, "rev")))
        else:
            need = thr2 - ytd
            room = f"남은 기간에 {_eok(need)} 필요"
            lines.append((head + f" — 남은 기간에 {_eok(need)} 더 필요", _evj(cur, "rev")))
            if rest is None:
                st2, base = "near", ytd
            else:
                st2, base = ("risk" if rest < need else "near" if ytd + rest < thr2 * NEAR else "ok"), ytd + rest
                lines.append(f"작년 같은 기간(남은 분기)의 매출은 {_eok(rest)} — "
                             + ("작년만큼 팔면 기준을 넘음" if rest >= need else f"작년만큼 팔아도 {_eok(need - rest)} 모자람"))
            if st == "hit" and st2 == "risk":
                lines.append("올해도 미달이면 2개 사업연도 연속 — 상장적격성 실질심사 사유")
            if st2 != "ok" and avg_cur is not None and avg_cur >= REV_EXEMPT_CAP:
                st2 = "near"
                lines.append(_exempt_line(avg_cur, "올해"))
        st = "hit" if st == "hit" else st2
        value, limit, shown = f"{_eok(ytd)} ({cur['label']} 누적)", f"{_eok(thr2)} 이상", thr2
    nxt = next(((eff, t) for eff, t in REV_STEPS if t > shown), None)
    if nxt and base is not None and base < nxt[1]:
        lines.append(f"{_ym(nxt[0])}부터 기준이 {_eok(nxt[1])}으로 오름 — 지금 매출 규모(연 {_eok(base)} 안팎)로는 미달")
        st = _worst(st, "near")
    con = y.get("rev_con")
    if con is not None and y.get("rev_sep") is not None and abs(con - y["rev_sep"]) > 0.005 * abs(con):
        lines.append((f"별도(개별) 매출 기준입니다. 지주회사는 연결 매출({_fy(last)} {_eok(con)})로 판정합니다.", _evj(y, "rev_con")))
    else:
        lines.append("별도(개별) 매출 기준입니다. 지주회사는 연결 매출로 판정합니다.")
    r = _row("rev", "매출액", "별도", st, value, limit, room, lines)
    r["con_ok"] = con is not None and con >= thr
    return r


def _loss_hit(loss, eq):
    """자기자본의 50% 초과 & 10억 이상 손실인가 → (해당 여부, 손실률)."""
    if not loss or loss <= 0 or eq is None:
        return False, None
    if eq <= 0:
        return loss >= LOSS_MIN, None
    return loss >= LOSS_MIN and loss / eq > LOSS_RATIO, loss / eq


def _loss_line(tag, loss, eq, ratio, hit, tail="", unknown=False):
    if loss <= 0:
        return f"{tag}: 손실 아님"
    r = "자기자본 모름" if eq is None else "자기자본 0 이하" if eq <= 0 else _pct(ratio)
    return (f"{tag}: 손실 {_eok(loss)} ÷ 자기자본 {_eok(eq)} = {r}" + (" → 요건 해당" + tail if hit else "")
            + (" → 해당 여부를 판정하지 못함" if unknown else ""))


def row_loss(yrs, last, cur, consol):
    prev, prev2 = _add_year(last, -1), _add_year(last, -2)
    lines, hits, lossy, unk = [], {}, {}, set()
    for e in (prev2, prev, last):
        y = yrs.get(e)
        if not y or (y.get("pretax") is None and y.get("loss") is None):
            continue
        loss = y["loss"] if y.get("loss") is not None else max(-y["pretax"], 0.0)
        hit, ratio = _loss_hit(loss, y.get("equity"))
        hits[e], lossy[e] = hit, loss > 0
        if loss >= LOSS_MIN and y.get("equity") is None:
            unk.add(e)
        lines.append((_loss_line(_fy(e), loss, y.get("equity"), ratio, hit, unknown=e in unk),
                      _evj(y, "loss" if "loss" in (y.get("ev") or {}) else "pretax", "equity")))

    def verdict(h):
        n3_, n2_ = sum(h.values()), int(h.get(last, False)) + int(h.get(prev, False))
        return n3_, n2_, n3_ >= 2 and lossy.get(last, False)
    n3, n2, desig = verdict(hits)
    worst = verdict({**hits, **{e: True for e in unk}})
    amb = (worst[2] and not desig) or (bool(worst[1]) and not n2)
    st = "na" if last not in hits else "hit" if desig else "near" if n2 else "ok"
    if desig:
        lines.append(f"최근 3년 중 {n3}회 해당하고 {_fy(last)}에도 손실 — 관리종목 지정 사유")
    value, room = (f"최근 3년 중 {n3}회" + (f" · {len(unk)}개 연도 모름" if unk else "") if hits else "-"), "2회면 지정 사유"
    if cur and cur.get("pretax") is not None:
        loss = max(-cur["pretax"], 0.0)
        hit, ratio = _loss_hit(loss, cur.get("equity"))
        cur_unk = loss >= LOSS_MIN and cur.get("equity") is None
        lines.append((_loss_line(f"{_fy(cur['fy_end'])} {cur['label']} 누적", loss, cur.get("equity"), ratio, hit, " (사업연도 말까지 이어지면)",
                                 unknown=cur_unk),
                      _evj(cur, "pretax", "equity")))
        amb = amb or (cur_unk and cur["follows"] and last in hits and not desig)
        if cur["follows"] and last in hits:
            after, nxt = n2 + int(hit), "ok"
            if desig and hit:
                lines.append("지정 사유가 생긴 다음 사업연도에도 해당 — 이대로면 상장적격성 실질심사 사유")
            elif after >= 2 and loss > 0:
                nxt = "risk"
                lines.append(f"이대로 사업연도를 마치면 최근 3년 중 {after}회 — 관리종목 지정 사유")
            elif hit:
                nxt = "near"
                lines.append("올해 처음 기준을 넘는 손실 — 그 뒤 2년 안에 한 번 더면 지정 사유")
            elif n2:
                nxt = "near"
                lines.append("최근 2년에 1회 해당 — 올해 손실이 자기자본의 50%(10억 이상)를 넘으면 지정 사유")
            elif ratio is not None and ratio > LOSS_RATIO * 0.7 and loss >= LOSS_MIN * 0.7:
                nxt = "near"
            st = "hit" if desig else nxt
        if loss <= 0:
            value, room = f"손실 아님 ({cur['label']} 누적)", "-"
        elif ratio is not None:
            value = f"{_pct(ratio)} ({cur['label']} 누적)"
            room = f"{(LOSS_RATIO - ratio) * 100:.1f}%p 여유" if ratio <= LOSS_RATIO else "50% 초과"
        if loss > 0:
            lines.append("판정은 사업연도 전체 손실과 사업연도 말 자기자본으로 합니다 (분기 숫자는 중간 점검).")
    if amb and st != "hit":
        st = "na"
        lines.append("자기자본을 읽지 못한 해가 있어 판정하지 못했습니다 — 그해 재무상태표의 자본총계로 직접 확인하세요.")
    if (yrs.get(last) or {}).get("excl") == "해당":
        lines.append("회사가 금융부채 평가손실을 뺀 손실로 신고했습니다 (외부감사인 확인서 제출).")
    elif st not in ("ok", "na"):
        lines.append("전환사채 등 금융부채 평가손실은 외부감사인 확인서를 내면 손실에서 뺍니다 — 확인서 요청이 올 수 있습니다.")
    return _row("loss", "세전 계속사업손실", "연결" if consol else "별도", st, value, "자기자본의 50% 이하", room, lines)


def _erosion(eq, cap):
    if eq is None or not cap or cap <= 0:
        return None
    return max((cap - eq) / cap, 0.0)


def _ero_txt(r):
    return "-" if r is None else "잠식 없음" if r == 0 else "전액잠식" if r >= 1 else _pct(r)


def _ero_say(r):
    return "잠식 없음" if r == 0 else "자본전액잠식" if r >= 1 else f"잠식률 {_pct(r)}"


def _eq(y):
    return y.get("eq_ctrl") if y.get("eq_ctrl") is not None else y.get("equity")


def _eq_key(y):
    return "eq_ctrl" if y.get("eq_ctrl") is not None else "equity"


def _nci(y):
    """사업연도 말 비지배지분 = 공시의 자기자본(비지배 포함) − 자기자본(비지배 제외). 모르거나 없으면 None."""
    a, b = y.get("equity"), y.get("eq_ctrl")
    return a - b if a is not None and b is not None and a > b else None


def row_erosion(yrs, last, cur, consol):
    y = yrs[last]
    eq, cap = _eq(y), y.get("capital")
    r = _erosion(eq, cap)
    lines, st = [], "na"
    if r is not None:
        st = "hit" if r >= 0.5 else "near" if r > 0 else "ok"
        lines.append((f"{_fy(last)} 말: 자기자본 {_eok(eq)} · 자본금 {_eok(cap)} → {_ero_say(r)}"
                      + (" (형식적 상장폐지 사유)" if r >= 1 else " — 관리종목 지정 사유" if r >= 0.5 else " (부분 자본잠식)" if r > 0 else ""),
                      _evj(y, _eq_key(y), "cap_ero" if "cap_ero" in (y.get("ev") or {}) else "capital")))
        p = yrs.get(_add_year(last, -1))
        rp = _erosion(_eq(p), p.get("capital")) if p else None
        if r >= 0.5 and rp is not None and rp >= 0.5:
            lines.append("2개 사업연도 연속 50% 이상 — 상장적격성 실질심사 사유")
    value, shown = _ero_txt(r), r
    if cur and cur.get("equity") is not None and cur.get("capital"):
        q, capq = cur["equity"], cur["capital"]
        rq = _erosion(q, capq)
        nci = _nci(y) if cur["consol"] else None
        ra = _erosion(q - nci, capq) if nci else None
        est = ra is not None and ra > rq
        rr = ra if est else rq
        half = cur["label"] == "반기"
        line = f"{cur['end']} ({cur['label']} 말): 자기자본 {_eok(q)} · 자본금 {_eok(capq)} → {_ero_say(rq)}"
        if est:
            line += f" · 비지배지분을 {_fy(last)} 말 금액({_eok(nci)})만큼 빼면 {_ero_say(ra)} (추정)"
        new = cur["end"] >= HALF_FROM
        if rq >= 1 and half and new:
            nxt, line = "hit", line + " — 반기보고서 자본전액잠식 (상장적격성 실질심사 사유)"
        elif rr >= 1:
            nxt, line = "risk", line + (" — 비지배지분을 뺀 숫자가 전액잠식이면 실질심사 사유 (반기보고서의 지배기업 소유주지분 확인)" if half and new
                                        else " — 사업연도 말까지 이어지면 형식적 상장폐지 사유" + (" (반기보고서에서도 전액잠식이었는지 확인)" if new else ""))
        elif rr >= 0.5:
            nxt, line = "risk", line + " — 사업연도 말까지 이어지면 관리종목 지정 사유"
        else:
            nxt = "near" if rr > 0 else "ok"
        lines.append((line, _evj(cur, "equity", "capital")))
        if half and not new and rr >= 0.5:
            lines.append("반기 말 자본잠식률 50% 이상은 투자주의 환기종목 지정 사유입니다 (거래소 2024년 해설서 기준).")
        if st == "hit" and rr < 0.5:
            lines.append("그 뒤 잠식률이 50% 아래로 내려왔습니다 — 결산 뒤 증자·감자로 해소한 경우도 실질심사 사유(자구이행)입니다.")
        st = "hit" if st == "hit" else nxt
        value, shown = (f"약 {_ero_txt(ra)} ({cur['label']} 말·추정)" if est else f"{_ero_txt(rq)} ({cur['label']} 말)"), rr
        if cur["consol"] and y.get("eq_ctrl") is None and (rq > 0 or st != "ok"):
            lines.append("분기·반기 숫자는 비지배지분을 포함한 자본총계입니다 — 판정은 비지배지분을 빼므로 실제 잠식률은 더 높을 수 있습니다.")
    if consol and y.get("eq_ctrl") is None and r is not None and st != "ok":
        lines.append("사업연도 말 숫자도 비지배지분을 포함한 자본총계로 계산했습니다 (판정은 비지배지분 제외).")
    room = "-" if shown is None else f"{(0.5 - shown) * 100:.1f}%p 여유" if shown < 0.5 else "50% 이상"
    return _row("erosion", "자본잠식률", "연결" if consol else "별도", st, value, "50% 미만", room, lines)


def _eq_band(v):
    return "risk" if v < EQUITY_MIN else "near" if v < EQUITY_MIN * 3 else "ok"


def row_equity(yrs, last, cur, consol):
    eq = _eq(yrs[last])
    lines, st = [], "na"
    if eq is not None:
        st = "hit" if eq < EQUITY_MIN else "near" if eq < EQUITY_MIN * 3 else "ok"
        lines.append((f"{_fy(last)} 말 자기자본 {_eok(eq)}" + (" — 관리종목 지정 사유" if eq < EQUITY_MIN else ""), _evj(yrs[last], _eq_key(yrs[last]))))
        p = yrs.get(_add_year(last, -1))
        if eq < EQUITY_MIN and p and _eq(p) is not None and _eq(p) < EQUITY_MIN:
            lines.append("2개 사업연도 연속 10억 미만 — 상장적격성 실질심사 사유")
    value, shown = _eok(eq), eq
    if cur and cur.get("equity") is not None:
        q = cur["equity"]
        nci = _nci(yrs[last]) if cur.get("consol") else None
        qa = q - nci if nci else q
        est = _eq_band(qa) != _eq_band(q)
        nxt = _eq_band(qa)
        lines.append((f"{cur['end']} ({cur['label']} 말) 자기자본 {_eok(q)}"
                      + (f" · 비지배지분을 {_fy(last)} 말 금액({_eok(nci)})만큼 빼면 약 {_eok(qa)} (추정)" if est else "")
                      + (" — 사업연도 말까지 이어지면 관리종목 지정 사유" if qa < EQUITY_MIN else ""), _evj(cur, "equity")))
        if st == "hit" and qa >= EQUITY_MIN:
            lines.append("그 뒤 10억을 넘었습니다 — 결산 뒤 증자 등으로 해소한 경우도 실질심사 사유(자구이행)입니다.")
        st = "hit" if st == "hit" else nxt
        value, shown = (f"약 {_eok(qa)} ({cur['label']} 말·추정)" if est else f"{_eok(q)} ({cur['label']} 말)"), (qa if est else q)
    return _row("equity", "자기자본", "연결" if consol else "별도", st, value, "10억 이상", _room(shown, EQUITY_MIN), lines)


def _bad_opinion(op):
    return bool(re.search(r"부적정|의견\s*거절|한정", op or ""))


def row_audit(yrs, last, api_rows):
    """api_rows: DART 감사의견 [(기수 표시, 감사인, 의견)] 당기·전기·전전기."""
    y, p = yrs[last], yrs.get(_add_year(last, -1)) or {}
    ops = y.get("opinion") or [r[2] for r in api_rows[:1] if r[2]]
    ops_p = p.get("opinion") or [r[2] for r in api_rows[1:2] if r[2]]
    lines, st = [], "na"
    bad = any(map(_bad_opinion, ops))
    if ops:
        bad_p = any(map(_bad_opinion, ops_p))
        st = "hit" if bad else "ok"
        clear = any(re.search(r"부적정|의견\s*거절", o) for o in ops)
        lines.append((f"{_fy(last)} 감사의견: {' · '.join(dict.fromkeys(ops))}"
                      + (" — 비적정: 형식적 상장폐지 사유" if clear else " — 감사범위 제한에 따른 한정이면 형식적 상장폐지 사유 (감사보고서에서 한정 사유 확인)" if bad else ""),
                      _evj(y, "opinion")))
        if ops_p:
            lines.append((f"{_fy(_add_year(last, -1))} 감사의견: {' · '.join(dict.fromkeys(ops_p))}", _evj(p, "opinion")))
        if bad and bad_p:
            lines.append("2년 연속 비적정 — 이의신청 없이 즉시 상장폐지")
    gc, gc_p = y.get("gc"), p.get("gc")
    if gc is not None:
        if gc and gc_p:
            st = "hit"
            lines.append(("계속기업 불확실성이 2개 사업연도 연속 기재됨 — 상장적격성 실질심사 사유", _evj(y, "gc")))
        elif gc:
            st = _worst(st, "risk")
            lines.append((f"{_fy(last)}에 계속기업 불확실성이 기재됨 — 다음 사업연도에도 기재되면 2개 사업연도 연속으로 실질심사 사유", _evj(y, "gc")))
        else:
            lines.append((f"{_fy(last)}: 계속기업 불확실성 기재 없음", _evj(y, "gc")))
    elif ops:
        lines.append("계속기업 불확실성 기재 여부는 받지 못했습니다 (거래소 감사보고서 제출 공시가 없음).")
    if y.get("icfr"):
        st = _worst(st, "near")
        lines.append("내부회계관리제도 의견이 비적정")
    value = "-" if not ops else ("비적정" if bad else "적정") + (" · 계속기업 불확실성" if gc else "")
    return _row("audit", "감사의견 · 계속기업", "연결·별도", st, value, "적정 · 불확실성 없음", "-", lines)


def _run(series, thr):
    n = 0
    for _, v in series:
        if v < thr:
            n += 1
        else:
            break
    return n


def _streak(series, thr):
    """기준 이상이 며칠째인가 (최신부터)."""
    n = 0
    for _, v in series:
        if v >= thr:
            n += 1
        else:
            break
    return n


def _anchored(series, thr, flag):
    """연속 미달 일수 → (일수, 거래소 안내에서 이어 셌는가). 안내 뒤로 줄곧 미달이면 안내에 적힌 일수에 그 뒤 날수를 더한다."""
    if flag and flag.get("kind") == "warn" and flag.get("n") and flag.get("asof") and series and flag["asof"] >= series[-1][0]:
        after = [x for x in series if x[0] > flag["asof"]]
        k = _run(after, thr)
        if k == len(after):
            return flag["n"] + k, True
    return _run(series, thr), False


def _flag_lines(flag, st, run, up, what, today):
    """거래소 안내가 있을 때의 상태와 설명 → (상태, 줄들)."""
    if not flag:
        return st, []
    if flag["kind"] == "warn":
        head = f"거래소 안내 ({flag['date']}): " + (f"{flag['asof']} 현재 {flag['n']}거래일 연속 미달 — {RUN}거래일이면 관리종목 지정" if flag.get("n") else "관리종목 지정 우려 종목")
        return _worst(st, "near"), [(head, flag.get("ev"))]
    bits = [f"{flag['since']} 관리종목 지정" if flag.get("since") else "관리종목 지정 사유 발생",
            f"지정 뒤 {flag['passed']}거래일" if flag.get("passed") is not None else None,
            f"기준 이상 연속 {flag['good']}일" if flag.get("good") is not None else None]
    lines = [(f"거래소 안내 ({flag['date']}): " + " · ".join(b for b in bits if b) + f" — {CURE_SPAN}일 안에 {_cure(today)}이 아니면 상장폐지 사유",
              flag.get("ev"))]
    need = CURE_RUN if today >= CURE_FROM else 30
    if up >= need:
        return "near", lines + [f"지금 {what} 기준 이상이 {up}거래일째 — 해제 요건({need}일 연속)을 채운 것으로 보입니다 (해제 여부는 아래 '거래소 관리종목 현황'에서 확인)."]
    return "hit", lines + [f"지금 {what} 기준 이상이 {up}거래일째입니다 ({need}거래일 연속이면 해제 사유)." if up else f"지금도 {what} 기준에 못 미칩니다 ({run}거래일째)."]


def _run_line(run, anchored, what=""):
    if run >= RUN:
        return f"{what}기준 미달이 {run}거래일째 — {RUN}거래일 연속을 넘겨 관리종목 지정 사유에 해당합니다 (지정 통보는 DART에 오지 않으므로 지정일은 아래 '거래소 관리종목 현황'에서 확인)"
    return f"{what}기준 미달이 {run}거래일째 이어짐" + (" (거래소 안내 일수에서 이어 셈)" if anchored else "") + f" — {RUN}거래일 연속이면 관리종목 지정 사유"


def row_cap(caps, today, note=None, flag=None):
    """caps: [(날짜, 시가총액)] 최신순. flag: 거래소의 '시가총액 미달' 안내 (flag_of)."""
    if not caps:
        return _row("mcap", "시가총액", "보통주", "na", "-", "-", "-", [note or "주가를 받지 못했습니다."])
    thr, eff, nxt = _step(CAP_STEPS, today)
    now = caps[0][1]
    run, anchored = _anchored([c for c in caps if c[0] >= eff], thr, flag)
    recent = caps[:RUN]
    st = "hit" if run >= RUN else "risk" if run else "near" if now < thr * NEAR else "ok"
    st, lines = _flag_lines(flag, st, run, _streak(caps, thr), "시가총액이", today)
    lines += [f"{caps[0][0]} 시가총액 약 {_eok(now)} — 기준 {_eok(thr)} ({_ym(eff)} 시행)",
              f"최근 {len(recent)}거래일 최저 약 {_eok(min(v for _, v in recent))}"]
    if run:
        lines.append(_run_line(run, anchored))
    if nxt:
        short = now < nxt[1]
        lines.append(f"{_ym(nxt[0])}부터 기준이 {_eok(nxt[1])}으로 오름 — 지금 시가총액으로는 " + (f"{_eok(nxt[1] - now)} 부족" if short else f"{_eok(now - nxt[1])} 여유"))
        if short:
            st = _worst(st, "risk" if _days(today, nxt[0]) <= SOON else "near")
        elif now < nxt[1] * NEAR:
            st = _worst(st, "near")
    if st != "ok" and not (flag and flag["kind"] == "delist"):
        lines.append(f"지정 뒤 {CURE_SPAN}일 안에 {_cure(today)}을 채우지 못하면 상장폐지 사유")
    lines.append(note)
    return _row("mcap", "시가총액", "보통주", st, f"약 {_eok(now)}", f"{_eok(thr)} 이상", f"미달 {run}거래일째" if run else _room(now, thr), lines,
                [{"t": flag["title"], "rc": flag["rc"]}] if flag else None)


def row_price(closes, today, acts=(), flag=None):
    """closes: [(날짜, 실제 종가)] 최신순. flag: 거래소의 '주가 미달' 안내 (flag_of)."""
    if not closes:
        return _row("price", "주가 (동전주)", "종가", "na", "-", "-", "-", ["주가를 받지 못했습니다."])
    now = closes[0][1]
    if today < PRICE_FROM:
        return _row("price", "주가 (동전주)", "종가", "ok", f"{now:,.0f}원", "-", "-", [f"{_ym(PRICE_FROM)}부터 시행"])
    run, anchored = _anchored([c for c in closes if c[0] >= PRICE_FROM], PRICE_MIN, flag)
    recent = closes[:RUN]
    st = "hit" if run >= RUN else "risk" if run else "near" if now < PRICE_MIN * NEAR else "ok"
    st, lines = _flag_lines(flag, st, run, _streak(closes, PRICE_MIN), "종가가", today)
    lines += [f"{closes[0][0]} 종가 {now:,.0f}원 — 기준 {PRICE_MIN:,}원", f"최근 {len(recent)}거래일 최저 {min(v for _, v in recent):,.0f}원"]
    if run:
        lines.append(_run_line(run, anchored, f"{PRICE_MIN:,}원 "))
    if st != "ok":
        if not (flag and flag["kind"] == "delist"):
            lines.append(f"지정 뒤 {CURE_SPAN}일 안에 '{CURE_RUN}일 연속 {PRICE_MIN:,}원 이상'을 채우지 못하면 상장폐지 사유")
        year_ago = _add_year(today, -1)
        if any(a.get("kind") in ("병합", "감자") and (a.get("listing") or a.get("effective") or "") >= year_ago for a in acts):
            lines.append("최근 1년 안에 주식병합·감자가 있었습니다 — 지정 뒤 다시 병합·감자로 요건을 채우면 상장폐지 사유")
        else:
            lines.append("지정 뒤 주식병합·감자로 채우는 것은 제한됩니다 (과거 1년 안에 병합·감자가 있었거나 합친 비율이 10:1을 넘으면 상장폐지 사유).")
    return _row("price", "주가 (동전주)", "종가", st, f"{now:,.0f}원", f"{PRICE_MIN:,}원 이상",
                f"미달 {run}거래일째" if run else f"{now - PRICE_MIN:,.0f}원 여유", lines, [{"t": flag["title"], "rc": flag["rc"]}] if flag else None)


def _title(d):
    """공시 한 건의 제목 (접수일 붙임) — 원문 창 머리에 쓴다."""
    name = re.sub(r"\s+", " ", d.get("report_nm") or "").strip()
    return f"{name} ({dart._iso(d['rcept_dt'])})"


_PTS_OWN = re.compile(r"부과\s*벌점\s+([\d.]+)")
_PTS_YEAR = re.compile(r"최근\s*1\s*년간\s*불성실공시법인\s*부과\s*벌점\s*(?:\([^)]*\))?\s*([\d.]+)")
_JDATE = re.compile(r"지정\s*일\s*:?\s*(\d{4})\s*[-.년]\s*(\d{1,2})\s*[-.월]\s*(\d{1,2})")
_FIX = re.compile(r"^\s*\[[^\]]*정정[^\]]*\]")


def _base(d):
    return re.sub(r"\s+", "", _FIX.sub("", d.get("report_nm") or ""))


def row_penalty(items, today, read=notice_text):
    """불성실공시 벌점 — 최근 1년 안의 지정 공시마다 적힌 부과벌점을 더한다 (지정예고는 벌점이 아직 없다).
    기준은 2026-07-01에 15점에서 10점으로 바뀌었고, 그 전에 받은 벌점은 3분의 2로 환산해 더한다."""
    lim = _step(PEN_STEPS, today)[0]
    year_ago = _add_year(today, -1).replace("-", "")
    mine = []
    for d in items:
        m = re.search(r"불성실공시법인(미지정|지정예고|지정)", re.sub(r"\s+", "", d.get("report_nm") or ""))
        if m and d["rcept_dt"] >= year_ago and dart.own(d["report_nm"]):
            mine.append((d, m.group(1)))
    firm = [d for d, k in mine if k == "지정"]
    pending = 0
    for d, k in reversed(mine):
        if _FIX.match(d.get("report_nm") or ""):
            continue
        pending = pending + 1 if k == "지정예고" else max(pending - 1, 0)
    if not firm and not pending:
        return _row("penalty", "불성실공시 벌점", "최근 1년", "ok", "지정 없음", f"{lim}점 미만", "-",
                    ["최근 1년 동안 불성실공시법인 지정 공시가 없습니다."])
    lines, pts, raw, stated, stated_txt = [], 0.0, 0.0, None, None
    fixed, skip, dup = {}, set(), 0
    for i, d in enumerate(firm[:6]):
        if d["rcept_no"] in skip:
            dup += 1
            continue
        try:
            t = read(d["rcept_no"])
            jd = _JDATE.search(t)
            key = tuple(int(x) for x in jd.groups()) if jd else None
            fix = bool(_FIX.match(d.get("report_nm") or ""))
            if key and fixed.get(key):
                dup += 1
                continue
            if key:
                fixed[key] = fixed.get(key) or fix
            elif fix:
                older = next((x for x in firm[i + 1:6] if _base(x) == _base(d)), None)
                if older:
                    skip.add(older["rcept_no"])
            own = _PTS_OWN.search(t)
            if i == 0:
                m = _PTS_YEAR.search(t)
                stated, stated_txt = (float(m.group(1)), m.group(1)) if m else (None, None)
            if not own:
                raise ValueError
            got = float(own.group(1))
            day = "%04d-%02d-%02d" % key if key else dart._iso(d["rcept_dt"])
            conv = got * PEN_RATE if today >= PEN_CUT and day < PEN_CUT else got
            pts, raw = pts + conv, raw + got
            lines.append((f"{day} 지정 — 벌점 {got:g}점" + (f" → {_pt(conv)}점 ({PEN_CUT} 전에 받은 벌점은 3분의 2로 환산)" if conv != got else ""),
                          _ev(d["rcept_no"], _title(d), _mark("부과벌점", own.group(1)))))
        except Exception:
            pts = None
            lines.append((f"{dart._iso(d['rcept_dt'])} 지정 — 본문에서 벌점을 읽지 못했습니다", _ev(d["rcept_no"], _title(d))))
            break
    if dup:
        lines.append(f"정정 공시가 대신한 원래 지정 공시 {dup}건은 빼고 셌습니다 (같은 지정을 두 번 세지 않음).")
    if firm and stated is not None:
        lines.append((f"가장 최근 지정 공시에 적힌 최근 1년 누계: {stated:g}점",
                      _ev(firm[0]["rcept_no"], _title(firm[0]), _mark("최근 1년간 불성실공시법인 부과벌점", stated_txt))))
        if pts is None or (stated > raw and _days(dart._iso(firm[0]["rcept_dt"]), today) <= 30):
            pts = stated
            if today >= PEN_CUT > dart._iso(year_ago):
                lines.append(f"공시에 적힌 누계를 그대로 썼습니다 — {PEN_CUT} 전 벌점의 환산(3분의 2)이 들어 있는지는 공시만으로 알 수 없습니다.")
    if pending:
        lines.append(f"지정예고 {pending}건이 진행 중 — 지정되면 벌점이 더해집니다")
    over = pts is not None and pts >= lim - 1e-9
    st = "hit" if over else "near"
    lines.append(f"최근 1년 누계 {lim}점 이상이" + ("거나 중대·고의 위반이" if today >= PEN_CUT else "") + "면 상장적격성 실질심사 사유")
    value = ("-" if pts is None else f"{_pt(pts)}점") + (f" · 예고 {pending}건" if pending else "")
    room = "-" if pts is None else f"{lim}점 이상" if over else f"{_pt(lim - pts)}점 여유"
    return _row("penalty", "불성실공시 벌점", "최근 1년", st, value, f"{lim}점 미만", room, lines,
                [{"t": re.sub(r"\s+", " ", d["report_nm"]).strip(), "rc": d["rcept_no"]} for d, _ in mine[:4]])


_PERIODIC = re.compile(r"^(사업|반기|분기)보고서\s*\((\d{4})\.(\d{2})\)")


def _due(y, m, days):
    """보고기간 말(y년 m월 말)에서 days일 뒤 (주말이면 다음 월요일. 공휴일은 반영하지 않는다)."""
    d = market.edate(dt.date(y, m, 1), 1) - dt.timedelta(days=1) + dt.timedelta(days=days)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d


def _missing(first, items, today):
    """기한이 지났는데 아직 내지 않은 정기보고서 [(종류, 연, 월, 기한)] — 결산월을 모르면 None.
    결산월 = 가장 최근 사업보고서의 보고기간 월. 결산월에서 3·6·9·12개월 뒤가 분기·반기·분기·사업보고서 기간 말이다.
    처음 낸 정기보고서 뒤 기간만 본다 (상장 전 기간을 미제출로 세지 않게). 공시 목록이 잘려 앞이 없으면 목록 첫날 뒤만 본다."""
    annual = sorted(((y, m) for k, y, m in first if k == "사업"), reverse=True)
    if not annual:
        return None
    fy = annual[0][1]
    y, m = min((y, m) for _, y, m in first)
    oldest = dart._iso(min(d["rcept_dt"] for d in items))
    out = []
    while True:
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        gap = (m - fy) % 12
        if gap % 3:
            continue
        kind = "사업" if gap == 0 else "반기" if gap == 6 else "분기"
        due = _due(y, m, 90 if kind == "사업" else 45)
        if due.isoformat() >= today:
            break
        end = market.edate(dt.date(y, m, 1), 1) - dt.timedelta(days=1)
        if (kind, y, m) not in first and end.isoformat() >= oldest:
            out.append((kind, y, m, due))
    return out


def row_filing(items, today):
    """정기보고서를 법정 기한(사업 90일, 분기·반기 45일) 뒤에 냈는지, 기한이 지났는데 아직 내지 않은 것이 있는지.
    분기·반기를 45일 뒤 60일 안에 낸 것은 따로 센다 (연결재무제표를 처음 만드는 회사는 처음 2개 사업연도 동안 60일까지 낼 수 있다).
    사업보고서를 기한 뒤 10일이 지나도록 내지 않았으면 상장폐지 사유(hit), 10일 안이면 이대로면 해당(risk)."""
    since = _add_year(today, -2).replace("-", "")
    first = {}
    for d in items:
        m = _PERIODIC.match((d.get("report_nm") or "").strip())
        if m:
            key = (m.group(1), int(m.group(2)), int(m.group(3)))
            first[key] = min(first.get(key, ("99999999", None)), (d["rcept_dt"], d.get("rcept_no") or ""))
    if not first:
        return _row("filing", "정기보고서 제출", "최근 2년", "na", "-", "기한 안 제출", "-", ["정기보고서 공시를 찾지 못했습니다."])
    late, grace, lines, refs = 0, 0, [], []
    for (kind, y, mth), (filed, rc) in sorted(first.items(), key=lambda kv: kv[1], reverse=True):
        if filed < since:
            continue
        day = dt.date.fromisoformat(dart._iso(filed))
        due = _due(y, mth, 90 if kind == "사업" else 45)
        if day <= due:
            continue
        head = f"{kind}보고서 ({y}.{mth:02d}): 기한 {due.isoformat()} · 제출 {day.isoformat()}"
        if rc:
            refs.append({"t": f"{kind}보고서 ({y}.{mth:02d}) — 접수 {day.isoformat()}", "rc": rc})
        if kind != "사업" and day <= _due(y, mth, 60):
            grace += 1
            lines.append(head + " — 45일 뒤 60일 안에 제출 (연결재무제표를 처음 만든 회사의 60일 특례인지 확인)")
        else:
            late += 1
            lines.append(head + f" — {(day - due).days}일 늦음" + (" (기한일이 공휴일이었는지 확인)" if (day - due).days <= 3 else ""))
    miss = _missing(first, items, today)
    unpaid, dead = [], False
    for kind, y, mth, due in sorted(miss or [], key=lambda x: x[3], reverse=True):
        if due.isoformat() < dart._iso(since):
            continue
        over = (dt.date.fromisoformat(today) - due).days
        dead = dead or (kind == "사업" and over > 10)
        unpaid.append(f"{kind}보고서 ({y}.{mth:02d}): 기한 {due.isoformat()} — 아직 내지 않음 ({over}일 지남)"
                      + (" — 기한 뒤 10일 안에 내지 않아 상장폐지 사유" if kind == "사업" and over > 10 else
                         " — 기한 뒤 10일 안에 내지 않으면 상장폐지 사유" if kind == "사업" else " — 관리종목 지정 사유"))
    lines[:0] = unpaid
    ext = sum(1 for d in items if d["rcept_dt"] >= since and re.search(r"제출\s*기한\s*연장", d.get("report_nm") or ""))
    if ext:
        lines.append(f"제출기한 연장 신고 {ext}건 — 연장된 기한 안에 냈으면 늦은 것이 아닙니다")
    if miss is None:
        lines.append("사업보고서가 공시 목록에 없어 결산월을 정하지 못했습니다 — 내지 않은 보고서가 있는지는 확인하지 못했습니다.")
    n = late + len(unpaid)
    st = ("hit" if dead or n >= 3 else "risk" if unpaid else "near" if late or grace or ext else
          "na" if miss is None else "ok")
    lines.append("최근 2년 정기보고서를 모두 법정 기한 안에 냈습니다 (공휴일 미반영)." if st == "ok" else
                 "기한 안에 내지 않으면(늦게 내거나 안 냄) 관리종목 지정 사유, 2년간 3회이거나 사업보고서를 기한 뒤 10일 안에 내지 않으면 상장폐지 사유")
    value = " · ".join(x for x in (f"아직 안 낸 것 {len(unpaid)}건" if unpaid else "", f"늦게 낸 것 {late}건" if late else "") if x) \
        or (f"60일 안 제출 {grace}건" if grace else "결산월 모름" if miss is None else "모두 기한 안")
    return _row("filing", "정기보고서 제출", "최근 2년", st, value, "기한 안 제출", f"3회면 상장폐지 사유 (지금 {n}회)" if n else "-", lines, refs[:4])


_HALT_WHY = re.compile(r"상장폐지|실질심사|투자자보호|풍문|영업정지|관리종목|회생|파산|부도|불성실|개선기간|감사의견|횡령|배임|미제출")
_STOCK_ONLY = re.compile(r"신주인수권|우선주|\dWR")


def classify(report_nm):
    """공시 제목 → (색, 묶음). 상장 유지와 관계없는 제목은 None."""
    s = re.sub(r"\s+", "", report_nm or "")
    if re.search(r"상장폐지", s) and _STOCK_ONLY.search(s):
        return None
    if "내부결산시점" in s:
        return "bad", "관리종목·상장폐지 사유 발생 (회사 공시)"
    if "불성실공시법인미지정" in s:
        return "good", "불성실공시 미지정"
    if "불성실공시법인지정예고" in s:
        return "warn", "불성실공시 지정예고"
    if "불성실공시" in s:
        return "bad", "불성실공시법인 지정"
    if "매매거래정지" in s:
        if "정리매매" in s:
            return "bad", "정리매매"
        if not _HALT_WHY.search(s):
            return None
        if "해제" in s or "해소" in s:
            return "good", "거래정지 해제·사유 해소"
        return ("bad" if re.search(r"상장폐지|실질심사|관리종목|회생|파산|부도|횡령|배임", s) else "warn"), "거래정지"
    if "관리종목지정우려" in s or re.search(r"지정사유추가\s*우려", s):
        return "warn", "관리종목 지정 우려 (거래소 안내)"
    if "상장폐지우려" in s:
        return "bad", "상장폐지 우려 (거래소 안내)"
    if re.search(r"실질심사|상장폐지|관리종목|환기종목", s) and re.search(r"제외결정|사유해소|해제|미진행|보류", s):
        return "info", "절차 해제·보류"
    if "정리매매" in s:
        return "bad", "정리매매"
    if re.search(r"상장폐지|실질심사|개선기간|개선계획|기업심사위원회|코스닥시장위원회|이의신청", s):
        return "bad", "상장폐지·실질심사 절차"
    if "관리종목" in s:
        return "bad", "관리종목"
    if "투자주의환기" in s or "환기종목" in s:
        return "warn", "투자주의환기종목"
    if re.search(r"횡령|배임", s):
        return "bad", "횡령·배임"
    if "출자법인" in s and re.search(r"회생|파산", s):
        return "info", "출자법인의 회생·파산"
    if re.search(r"회생절차|파산", s):
        return "bad", "회생·파산"
    if re.search(r"부도발생|당좌거래정지|은행거래정지", s):
        return "bad", "부도"
    if re.search(r"회계처리기준위반|증권선물위원회", s):
        return "bad", "회계처리기준 위반"
    if "영업정지" in s:
        return "bad", "영업정지"
    if re.search(r"감사의견|의견거절|비적정", s):
        return "bad", "감사의견"
    if "제출기한연장" in s:
        return "warn", "보고서 제출기한 연장"
    if re.search(r"가중벌점|공시위반제재금", s):
        return "warn", "공시 제재"
    if re.search(r"최대주주(?:의)?변경", s):
        return "info", "최대주주 변경"
    if re.search(r"주식병합결정|감자결정", s):
        return "info", "주식병합·감자"
    if "유상증자결정" in s or "유무상증자결정" in s:
        return "info", "유상증자"
    return None


def events(items, today, years=3, limit=40):
    """상장 유지와 관계있는 공시 (최신순). 같은 제목이 되풀이되면 가장 최근 것에 건수만 적는다."""
    since = _add_year(today, -years).replace("-", "")
    out, seen = [], {}
    for d in items:
        nm = re.sub(r"\s+", " ", d.get("report_nm") or "").strip()
        if d["rcept_dt"] < since:
            continue
        c = classify(nm)
        if not c:
            continue
        mine = dart.own(nm)
        group = c[1] + ("" if mine else " (종속회사)")
        key = (group, re.sub(r"\[.*?\]|\s", "", nm))
        if key in seen:
            seen[key]["n"] += 1
            continue
        seen[key] = e = {"date": dart._iso(d["rcept_dt"]), "title": nm, "tone": c[0] if mine else "info", "group": group,
                         "rc": d["rcept_no"], "n": 1}
        out.append(e)
    return out[:limit]


_ASOF = re.compile(r"(\d{2})\.(\d{2})\.(\d{2})\s*현재[^.]*?연속하여\s*(\d+)\s*매매거래일")
_SINCE = re.compile(r"(\d{2})\.(\d{2})\.(\d{2})\s*자로")
_PASSED = re.compile(r"경과\s*일수\s*:\s*(\d+)\s*일")
_GOOD = re.compile(r"연속\s*충족\s*일수\s*:\s*(\d+)\s*일")


def flag_of(items, word, today, days=120, read=notice_text):
    """거래소가 낸 가장 최근 '<word> 미달' 안내 (items는 최신순).
    → {'kind': 'warn'(관리종목 지정 우려: 기준일 asof·연속 n일) | 'delist'(지정 뒤 상장폐지 우려: 지정일 since·경과 passed·충족 good), …} 또는 None"""
    since = (dt.date.fromisoformat(today) - dt.timedelta(days=days)).strftime("%Y%m%d")
    for d in items:
        s = re.sub(r"\s+", "", d.get("report_nm") or "")
        if d["rcept_dt"] < since or "우선주" in s or not dart.own(s) or not re.search(word + r"[^)]*미달", s) or "우려" not in s:
            continue
        f = {"kind": "delist" if "상장폐지우려" in s else "warn", "date": dart._iso(d["rcept_dt"]),
             "title": re.sub(r"\s+", " ", d["report_nm"]).strip(), "rc": d["rcept_no"]}
        marks = []
        try:
            t = read(d["rcept_no"])
            if f["kind"] == "warn":
                m = _ASOF.search(t)
                if m:
                    f.update(asof=f"20{m.group(1)}-{m.group(2)}-{m.group(3)}", n=int(m.group(4)))
                    marks = [_mark("연속하여", f"{m.group(4)}매매거래일"), _mark(None, _written(t, m.start(1), m.end(3)) + " 현재")]
            else:
                m, p, g = _SINCE.search(t), _PASSED.search(t), _GOOD.search(t)
                f.update(since=f"20{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None, passed=int(p.group(1)) if p else None,
                         good=int(g.group(1)) if g else None)
                marks = [m and _mark(None, _written(t, m.start(1), m.end(3)) + "자로"), p and _mark("경과일수", f"{p.group(1)}일"),
                         g and _mark("연속충족일수", f"{g.group(1)}일")]
        except Exception:
            pass
        f["ev"] = _ev(f["rc"], f"{f['title']} ({f['date']})", *marks)
        return f
    return None


def designation_proof(evs, last):
    """결산 뒤 회사·거래소가 낸, 사업연도 요건과 이어지는 관리종목·상장폐지 공시 (없으면 None)."""
    for e in evs:
        if e["date"] <= last or "종속회사" in e["group"]:
            continue
        g, t = e["group"], e["title"].replace(" ", "")
        if g.startswith(("관리종목·상장폐지 사유 발생", "상장폐지·실질심사 절차", "정리매매")) or g == "관리종목":
            return e
        if g == "거래정지" and re.search(r"관리종목|상장폐지|실질심사", t):
            return e
        if g.startswith("관리종목 지정 우려") and not re.search(r"시가총액|주가|거래량", t):
            return e
    return None


def _listing_fy(first_trade, last):
    """첫 거래일이 속한 사업연도의 결산일 (상장 1년차)."""
    fy = last
    while _add_year(fy, -1) >= first_trade:
        fy = _add_year(fy, -1)
    while fy < first_trade:
        fy = _add_year(fy, 1)
    return fy


def settle(rows, evs, last, first_trade=None):
    """사업연도 숫자로는 요건에 해당하는데(hit) 회사·거래소 공시가 뒷받침하는지 본다.
    매출·손실 요건은 유예 대상(기술성장기업·이익미실현기업)이나 지주회사(연결 매출)면 적용되지 않으므로, 공시가 없으면 '주의'로 낮춘다."""
    proof = designation_proof(evs, last)
    y1 = _listing_fy(first_trade, last) if first_trade else None
    rev_until, loss_until = (_add_year(y1, 4), _add_year(y1, 2)) if y1 else (None, None)
    for r in rows:
        k = r["key"]
        if k in ("rev", "loss") and r["status"] in ("near", "risk", "hit") and rev_until and rev_until >= last:
            _add(r, f"첫 거래일 {first_trade}(야후) 기준 — 기술성장기업·이익미실현기업이면 {_fy(rev_until)}까지 매출 요건을 적용받지 않습니다." if k == "rev" else
                 f"첫 거래일 {first_trade}(야후) 기준 — 이익미실현기업이면 {_fy(rev_until)}까지"
                 + (f", 기술성장기업이면 {_fy(loss_until)}까지" if loss_until >= last else "") + " 손실 요건을 적용받지 않습니다.")
        if r["status"] != "hit" or k not in ("rev", "loss", "erosion", "equity"):
            continue
        if proof:
            _add(r, f"관련 공시: {proof['date']} {proof['title']}", _ev(proof["rc"], f"{proof['title']} ({proof['date']})"))
            r["refs"].append({"t": proof["title"], "rc": proof["rc"]})
        elif k in ("rev", "loss") and rev_until and (rev_until if k == "rev" else max(loss_until, rev_until)) >= last:
            r["status"] = "near"
            _add(r, "다만 결산 뒤 관리종목 관련 공시가 없습니다 — 숫자로는 해당하지만 유예 대상(기술성장기업·이익미실현기업)으로 보입니다. 유예가 끝나는 사업연도를 확인하세요.")
        elif k == "rev" and r.get("con_ok"):
            r["status"] = "near"
            _add(r, "다만 결산 뒤 관리종목 관련 공시가 없습니다 — 연결 매출로 판정받는 지주회사로 보입니다 (연결 매출은 기준을 넘음).")
        else:
            _add(r, "다만 결산 뒤 회사·거래소의 관리종목 관련 공시는 찾지 못했습니다 — 숫자와 아래 '거래소 관리종목 현황'을 확인하세요.")


def signals(rows, evs, today):
    """요건 근처에 있는 항목 → 감사에서 살펴볼 점 (참고 메모)."""
    st = {r["key"]: r["status"] for r in rows}
    hot = lambda k: st.get(k) in ("near", "risk", "hit")
    out = []
    if hot("rev"):
        out.append("매출이 판정 기준 근처입니다. 기말 매출의 실재성과 기간귀속, 4분기에 새로 생긴 거래처·특수관계자 매출을 부정위험 요소로 살펴볼 근거가 됩니다.")
    if hot("loss"):
        out.append("세전손실 요건 근처입니다. 손실을 줄이는 쪽의 추정(손상·충당부채·비용 이연)과 금융부채 평가손실 제외 확인서 요청 가능성을 염두에 두세요.")
    if hot("erosion") or hot("equity"):
        out.append("자본 요건 근처입니다. 기말 전후의 증자·감자·출자전환과 자산 과대계상 여부를 살펴보세요. 결산 뒤 자구이행으로 해소해도 실질심사 사유입니다.")
    if hot("audit"):
        out.append("감사의견·계속기업 기재가 곧바로 퇴출 요건과 이어지는 회사입니다. 계속기업 가정 평가와 그 근거의 문서화가 특히 중요합니다.")
    if hot("mcap") or hot("price"):
        out.append("시가총액·주가 요건 근처입니다. 주가에 영향을 주는 공시(공급계약·투자·증자)와 관련 회계처리, 주식병합·감자 계획을 확인하세요.")
    if hot("penalty") or hot("filing"):
        out.append("공시·보고서 제출 요건 근처입니다. 결산 일정과 감사보고서 제출 시점을 회사와 미리 맞춰 두세요.")
    year_ago = _add_year(today, -1)
    recent = [e for e in evs if e["date"] >= year_ago and e["tone"] in ("bad", "warn")]
    if recent:
        out.append(f"최근 1년 안에 거래소 조치·사건 공시가 {sum(e['n'] for e in recent)}건 있습니다 (아래 목록).")
    if any(e["date"] >= year_ago and e["group"] == "유상증자" for e in evs) and any(hot(k) for k in ("erosion", "equity", "mcap", "rev", "loss")):
        out.append("요건 근처에서 유상증자 결정이 있었습니다. 상장폐지 요건을 피하려는 증자는 실질심사 사유이므로 자금의 실제 납입과 사용처를 확인하세요.")
    return out


_NEW_SHARES = re.compile(r"유상증자결정|전환청구권행사|신주인수권행사|주식매수선택권행사|교환청구권행사")


def _avg(caps, start, end):
    xs = [v for d, v in caps if start < d <= end]
    return sum(xs) / len(xs) if len(xs) >= 60 else None


def _prices(co, corp_code, items, annual, interim, today, notes):
    """→ (실제 종가 [(날짜, 원)], 시가총액 [(날짜, 원)], 주식 수가 바뀐 사건, 시가총액 설명, 첫 거래일)"""
    try:
        res, _ = market.yahoo_chart(co["stock_code"], "K", today, months=26)
        rows = market.chart_rows(res, today)
        now = dt.datetime.now(dart._KST)
        if rows and rows[0][0] == now.date().isoformat() and now.time() < dt.time(15, 40):
            rows = rows[1:]
        ft = (res.get("meta") or {}).get("firstTradeDate")
        first = dt.datetime.fromtimestamp(ft, dart._KST).date().isoformat() if ft else None
    except Exception as ex:
        notes.append(f"주가를 받지 못했습니다: {ex}")
        return [], [], [], None, None
    past = dart.asof_date()
    try:
        acts = dart.actions_now(corp_code) if past else dart.corporate_actions(corp_code, items)
    except Exception:
        acts = []
        notes.append("주식병합·분할 이력을 읽지 못해 주가·주식 수를 조정하지 못했습니다.")
    until = None if past else today
    closes = [(d, c / dart.price_divisor_after(acts, d, until)[0]) for d, c in rows]
    if rows and _days(rows[0][0], today) > 7:
        notes.append(f"마지막 종가가 {rows[0][0]}입니다 — 거래정지 중일 수 있습니다.")
    shares, asof, sh_ev = _share_count(corp_code, annual, interim)
    if not shares:
        return closes, [], acts, "정기보고서에서 발행주식 수를 받지 못해 시가총액을 계산하지 못했습니다.", first
    unit = shares / dart.price_divisor_after(acts, asof, until)[0]
    caps = [(d, c * unit) for d, c in rows]
    acts = [a for a in acts if not past or (a.get("listing") or a.get("effective") or "9999") <= today]
    now = shares / dart.price_divisor_after(acts, asof, today)[0]
    cut = asof.replace("-", "")
    more = sum(1 for d in items if d["rcept_dt"] > cut and dart.own(d.get("report_nm") or "") and _NEW_SHARES.search(re.sub(r"\s+", "", d.get("report_nm") or "")))
    note = (f"시가총액 = 종가 × 보통주 {now:,.0f}주 ({asof} 정기보고서 기준, 추정)."
            + (f" 보고서에 적힌 {shares:,.0f}주를 그 뒤의 주식병합·분할 비율로 바꾼 수입니다." if abs(now - shares) >= 1 else "")
            + (f" 그 뒤 주식 수가 늘어나는 공시(증자·전환 청구 등)가 {more}건 있어 실제 시가총액은 더 클 수 있습니다." if more else ""))
    return closes, caps, acts, (note, sh_ev), first


def _audit_api(corp_code, year):
    rows = dart._json("accnutAdtorNmNdAdtOpinion.json", corp_code=corp_code, bsns_year=str(year), reprt_code="11011").get("list") or []
    seen, out = set(), []
    for r in rows:
        tag = (r.get("bsns_year") or "").replace("\n", " ")
        if tag not in seen:
            seen.add(tag)
            out.append((tag, r.get("adtor"), (r.get("adt_opinion") or "").strip()))
    return out


OTHERS = [
    ("거래량", "분기 월평균 거래량이 유동주식 수의 1% 미만", "2분기 연속이면 상장폐지"),
    ("지분분산", "사업연도 말 소액주주 200인 미만 또는 소액주주 지분 20% 미만", "2년 연속이면 상장폐지"),
    ("지배구조", "사외이사·감사위원회 요건을 채우지 못함", "2년 연속이면 상장폐지"),
    ("회생절차·파산", "회생절차 개시 신청 또는 파산 신청", "신청 기각·결정 취소·회생계획 불인가 등은 상장적격성 실질심사"),
    ("재무관리 기준", "변경·추가 상장이 유예된 기간에 재무관리 기준 위반", ""),
    ("그 밖의 상장폐지 사유", "", "최종 부도·은행거래정지, 해산(피흡수합병·파산선고), 정관의 주식양도 제한, 우회상장 규정 위반"),
    ("그 밖의 실질심사 사유", "", "횡령·배임, 회계처리기준 위반, 주된 영업 정지, 폐지 요건을 피하려는 증자·분할, 결산 뒤 자구이행으로 자본잠식 해소 등"),
]


def _later(steps, day):
    """day 뒤에 시행될 단계 → '2027.1월부터 50억 → 2028.1월부터 75억' (없으면 빈 글자)."""
    return " → ".join(f"{_ym(eff)}부터 {_eok(v)}" for eff, v in steps if eff > day)


def _rev_fy(year):
    """12월 결산 year 사업연도의 매출 기준 — 점검 계산(row_revenue)과 같은 방법: 사업보고서 제출 기한에 시행 중인 기준."""
    return _step(REV_STEPS, _judge_day(f"{year}-12-31"))[0]


def _rev_by_fy(fy):
    """fy 앞 해부터 마지막 단계까지, 사업연도별 매출 기준 → '2025까지 30억 → 2026 50억 → 2027 75억 → 2028부터 100억' (더 바뀔 것이 없으면 빈 글자)."""
    segs = []
    for y in range(fy - 1, fy + len(REV_STEPS) + 1):
        if not segs or segs[-1][1] != _rev_fy(y):
            segs.append((y, _rev_fy(y)))
    if len(segs) < 2:
        return ""
    out = [f"{segs[1][0] - 1}까지 {_eok(segs[0][1])}" if segs[0][1] == REV_STEPS[0][1] else f"{segs[0][0]} {_eok(segs[0][1])}"]
    out += [f"{y} {_eok(v)}" for y, v in segs[1:-1]] + [f"{segs[-1][0]}부터 {_eok(segs[-1][1])}"]
    return " → ".join(out)


def criteria(today=None):
    """화면에 바로 보여 주는 기준표. 거래소 표(RULE_URL)의 세 칸을 줄여 적는다 —
    watch = 관리종목 지정 · review = 상장적격성 실질심사 · delist = 형식적 상장폐지 (칸이 비면 그 단계가 없는 요건).
    숫자는 점검 계산이 쓰는 상수에서 만든다. 시가총액은 today에 시행 중인 기준, 매출은 지금 판정을 앞둔 사업연도(12월 결산)의 기준 —
    기준이 오르는 해에는 1분기에 전년도 매출에 바로 적용된다 (금융위 2025.1.21 '상장폐지 제도개선 방안' 7쪽).
    next = 그 뒤에 달라지는 기준. 글자 속 [[ ]]는 화면이 굵게 쓰는 자리. 줄 순서와 key는 check()의 요건 행과 같다."""
    today = today or dt.datetime.now(dart._KST).date().isoformat()
    y = int(today[:4])
    fy = y - 1 if today <= _judge_day(f"{y - 1}-12-31") else y
    by_fy = _rev_by_fy(fy)
    cap = _step(CAP_STEPS, today)[0]
    cap_next = _later(CAP_STEPS, today)
    on, strict = today >= PRICE_FROM, today >= PEN_CUT
    won = f"{PRICE_MIN:,}원"
    rows = [
        {"key": "rev", "name": "매출액", "basis": "별도 · 지주회사는 연결",
         "watch": [f"최근 사업연도 매출이 [[{_eok(_rev_fy(fy))} 미만]] ({fy} 사업연도 · 12월 결산)"],
         "next": f"사업연도별: {by_fy}" if by_fy else "",
         "review": ["지정 다음 해에도 매출 미달"], "delist": [],
         "notes": [f"기준은 {_later(REV_STEPS, REV_STEPS[0][0])}으로 오르고, 오른 해에 판정하는 직전 사업연도 매출부터 적용됨 "
                   "(금융위 2025.1.21 발표: 연초에 기준이 오르면 1분기에 전년도 매출에 바로 적용). 12월 결산이 아니면 결산 뒤 90일(사업보고서 제출 기한)에 시행 중인 기준으로 봄",
                   f"최근 사업연도 일평균 시가총액이 {_eok(REV_EXEMPT_CAP)} 이상이면 적용하지 않음",
                   "기술성장기업(우량기업부 제외)·이익미실현기업은 상장한 사업연도부터 5개 사업연도 동안 적용하지 않음"]},
        {"key": "loss", "name": "세전 계속사업손실", "basis": "연결 · 없으면 별도",
         "watch": [f"[[자기자본의 {LOSS_RATIO * 100:.0f}%를 넘고 {_eok(LOSS_MIN)} 이상]]인 손실이 [[최근 3년 중 2번 이상]] (최근 사업연도에도 손실)"], "next": "",
         "review": ["지정 다음 해에도 같은 크기의 손실"], "delist": [],
         "notes": ["법인세비용차감전계속사업손실 기준. 전환사채 등 금융부채 평가손실은 외부감사인 확인서를 내면 뺌",
                   "기술성장기업(우량기업부 제외)은 상장한 사업연도부터 3개, 이익미실현기업은 5개 사업연도 동안 적용하지 않음"]},
        {"key": "erosion", "name": "자본잠식률", "basis": "연결 · 비지배지분 제외",
         "watch": ["최근 사업연도 말 자본잠식률 [[50% 이상]]"], "next": "",
         "review": ["지정 다음 해에도 50% 이상"] + (["반기보고서에서 자본전액잠식"] if today >= HALF_FROM else []), "delist": ["최근 사업연도 말 [[자본전액잠식]]"],
         "notes": ["자본잠식률 = (자본금 − 자기자본) ÷ 자본금"]},
        {"key": "equity", "name": "자기자본", "basis": "연결 · 비지배지분 제외",
         "watch": [f"최근 사업연도 말 자기자본 [[{_eok(EQUITY_MIN)} 미만]]"], "next": "",
         "review": [f"지정 다음 해에도 {_eok(EQUITY_MIN)} 미만"], "delist": [], "notes": []},
        {"key": "audit", "name": "감사의견 · 계속기업", "basis": "연결·별도",
         "watch": [], "next": "",
         "review": ["계속기업 불확실성이 [[2개 사업연도 연속]] 기재", "비적정이 적정으로 바뀌어 폐지 사유가 풀린 경우"],
         "delist": ["최근 사업연도 감사의견 [[비적정]] (부적정·의견거절·범위제한 한정)", "2년 연속이면 이의신청 없이 바로 폐지"], "notes": []},
        {"key": "mcap", "name": "시가총액", "basis": "보통주",
         "watch": [f"시가총액 [[{_eok(cap)} 미만]]이 [[{RUN}거래일 연속]]"], "next": f"앞으로 {cap_next}" if cap_next else "",
         "review": [], "delist": [f"지정 뒤 {CURE_SPAN}일 안에 {_cure(today)}을 채우지 못함"], "notes": []},
        {"key": "price", "name": "주가 (동전주)", "basis": "종가",
         "watch": [f"종가 [[{won} 미만]]이 [[{RUN}거래일 연속]]"], "next": "" if on else f"앞으로 {_ym(PRICE_FROM)}부터 시행",
         "review": [], "delist": [f"지정 뒤 {CURE_SPAN}일 안에 '{CURE_RUN}일 연속 {won} 이상'을 채우지 못함"],
         "notes": [f"지정 뒤 {CURE_SPAN}일 안에 주식병합·감자를 마쳐 요건을 채웠더라도, 지정 전 1년 안에 병합·감자가 있었거나 합친 비율이 10:1을 넘으면 상장폐지"]},
        {"key": "penalty", "name": "불성실공시 벌점", "basis": "최근 1년",
         "watch": [], "next": "" if strict else f"앞으로 {_ym(PEN_CUT)}부터 {PEN_STEPS[-1][1]}점 · 중대하고 고의적인 공시 위반도 추가",
         "review": [f"최근 1년 누계 벌점 [[{_step(PEN_STEPS, today)[0]}점 이상]]"] + (["중대하고 고의적인 공시 위반"] if strict else []), "delist": [],
         "notes": [f"{_ym(PEN_CUT)} 전에 받은 벌점은 3분의 2로 환산해 더함 (코스닥시장 상장규정 제2440호 부칙 제5조)"] if strict else []},
        {"key": "filing", "name": "정기보고서 제출", "basis": "분기·반기·사업보고서",
         "watch": ["법정 기한 안에 내지 않음"], "next": "",
         "review": [], "delist": ["[[2년 동안 3번 이상]] 미제출", "사업보고서를 기한 뒤 10일 안에도 미제출", "미제출로 지정된 상태에서 또 미제출"],
         "notes": ["법정 기한: 사업보고서는 결산 뒤 90일, 분기·반기보고서는 45일",
                   "공시 목록에 없는 보고서: 가장 최근 사업보고서의 결산월로 분기·반기·사업보고서의 기한을 정해, 기한이 지났는데 목록에 없으면 "
                   "'아직 내지 않음'으로 셈 (최근 2년 · 첫 정기보고서 뒤만)"]},
    ]
    return {"asof": today, "url": RULE_URL, "checked": RULE_CHECKED, "status_url": STATUS_URL,
            "cols": ["관리종목 지정", "상장적격성 실질심사", "형식적 상장폐지"], "rows": rows,
            "others": [{"name": n, "watch": w, "end": e} for n, w, e in OTHERS]}


def _check(corp_code, today):
    co = _try(("company", corp_code), lambda: dart.company(corp_code), 86400)
    if not co:
        raise RuntimeError("회사 정보를 받지 못했습니다.")
    out = {"corp": {"corp_code": corp_code, "corp_name": co.get("corp_name"), "stock_code": co.get("stock_code"), "acc_mt": co.get("acc_mt")},
           "asof": today, "rule": {"url": RULE_URL, "checked": RULE_CHECKED, "status_url": STATUS_URL}, "supported": co.get("corp_cls") == "K"}
    if not out["supported"]:
        out["why"] = {"Y": "유가증권시장 상장사입니다. 지금은 코스닥 기준만 점검합니다.", "N": "코넥스 상장사입니다. 지금은 코스닥 기준만 점검합니다."}.get(
            co.get("corp_cls"), "코스닥 상장사가 아닙니다.")
        return out
    if re.search(r"기업인수목적|스팩", co.get("corp_name") or ""):
        out["supported"] = False
        out["why"] = "기업인수목적회사(스팩)는 일반 기업과 다른 요건이 적용됩니다. 이 탭은 일반 기업 기준만 점검합니다."
        return out
    notes = []
    items = _try(("disc", corp_code), lambda: dart.disclosures(corp_code), 1800) or []
    if not items:
        notes.append("공시 목록을 받지 못했습니다.")
    elif dart.cut_note(items):
        notes.append(dart.cut_note(items))
    y0 = int(today[:4])
    annual = next((a for a in (_accounts(corp_code, y, "11011") for y in (y0, y0 - 1, y0 - 2)) if a), None)
    interim = annual and next((a for a in (_accounts(corp_code, annual["year"] + 1, rc) for rc in ("11014", "11012", "11013")) if a), None)
    notice = _notice(items)
    yrs = build_years(annual, notice)
    rows, refs = [], []
    consol = bool((annual and annual["CFS"]) or (notice and notice["con"]))
    closes, caps, acts, cap_note, first_trade = _prices(co, corp_code, items, annual, interim, today, notes)
    last = max(yrs) if yrs else None
    if last:
        cur = build_cur(interim, last)
        year = annual["year"] if annual else int(last[:4])
        api = _try(("lst_aud", corp_code, year), lambda: _audit_api(corp_code, year)) or []
        if annual and annual["end"] != last:
            api = [("", None, "")] + api
        rows += [row_revenue(yrs, last, cur, _avg(caps, last, cur["fy_end"]) if cur else None, _avg(caps, _add_year(last, -1), last)),
                 row_loss(yrs, last, cur, consol), row_erosion(yrs, last, cur, consol), row_equity(yrs, last, cur, consol), row_audit(yrs, last, api)]
        out["fy"] = {"last": last, "cur": cur and {"label": cur["label"], "end": cur["end"], "fy_end": cur["fy_end"]},
                     "auditor": (notice or {}).get("auditor") or next((r[1] for r in api if r[1]), None)}
        if annual:
            refs.append({"t": f"사업보고서 ({annual['end'][:7]})", "rc": annual["rcept_no"]})
        if cur:
            refs.append({"t": f"{cur['label']}보고서 ({cur['end'][:7]})", "rc": cur["rcept_no"]})
        if notice:
            refs.append({"t": f"감사보고서 제출 공시 ({notice['date']})", "rc": notice["rcept_no"]})
        else:
            notes.append("거래소 '감사보고서 제출' 공시를 찾지 못해 사업보고서 주요계정만으로 계산했습니다 (자기자본은 비지배지분 포함).")
    else:
        notes.append("재무 자료(사업보고서 주요계정·감사보고서 제출 공시)를 받지 못해 재무 요건은 점검하지 못했습니다.")
    rows += [row_cap(caps, today, cap_note, flag_of(items, "시가총액", today)), row_price(closes, today, acts, flag_of(items, "주가", today))]
    if closes:
        for r in rows[-2:]:
            r["refs"].append({"t": "일별 종가 (야후 파이낸스)", "url": f"https://finance.yahoo.com/quote/{co['stock_code']}.KQ/history"})
    if items:
        rows += [row_penalty(items, today), row_filing(items, today)]
    evs = events(items, today)
    if last:
        settle(rows, evs, last, first_trade)
        out["fy"]["first_trade"] = first_trade
    out.update(rows=rows, refs=refs, events=evs, signals=signals(rows, evs, today), notes=notes, skipped=SKIPPED,
               count={k: sum(1 for r in rows if r["status"] == k) for k in ST})
    return out


def check(corp_code, today=None):
    if not re.fullmatch(r"\d{8}", str(corp_code or "")):
        raise ValueError("회사 코드 형식 오류")
    today = today or dt.datetime.now(dart._KST).date().isoformat()
    return screen._memo(("listing", corp_code, today), lambda: _check(corp_code, today), ttl=1800)
