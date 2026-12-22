"""㉙ 투자 케이스 — 발행일에 알 수 있던 공시만으로 규칙이 판단하고, 그 뒤 실제 결과와 맞춰 채점한다 (PC 대시보드 · 별도 사이트).

순서: 달 고르기 → [돌리기] → 그 달 전환사채 발행결정을 접수 순서대로, 건마다
      발행일까지의 공시로 사실 모으기 → 12개 항목 점수(기준표대로 0~10점) → 판단 규칙(JUDGES) → 판단 저장(규칙 판 · 시각 · 지문)
      → 판단을 모두 저장한 뒤에 발행 뒤 결과 가져오기(좋음 · 본전 · 나쁨 · 아직 모름) → 성적표(판단 × 결과)
- 사람도 AI도 판단하지 않는다. 판단은 파이썬 규칙이 내리고, 규칙의 숫자는 판 번호와 함께 결과를 보기 전에 정해 둔다.
- 사실은 모두 dart.asof(발행일) 안에서 모은다. 발행일 뒤에 접수된 공시가 근거로 섞이면 저장하지 않는다.
- ④~⑦의 판정(빨강·노랑)은 가져오지 않는다. 원문에 적힌 글과 숫자, 그 자리만 옮긴다. 못 읽은 값은 0이나 기본값으로 메우지 않는다.
- 결과를 본 뒤에 내린 판단(규칙 판을 올려 다시 판단한 것 포함)과 저장 뒤 바뀐 판단은 성적표에서 뺀다.
기록은 사례마다 파일 하나 — PC 대시보드는 data/invest 폴더, 별도 사이트(build_web.py --site=invest)는 그 브라우저의 저장소(IndexedDB)에
같은 꼴로 둔다. 달마다 돌린 자취(건너뜀 · 오류 포함)는 data/invest/runs. 둘 사이는 내보내기 · 가져오기로 옮긴다.
대시보드 웹판(cb-review)에는 이 파일도 화면도 싣지 않는다.
"""
import copy
import datetime as dt
import hashlib
import html
import json
import re
import threading
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from urllib.parse import quote

import requests

import balance
import dart
import engine
import funds
import listing
import market
import notes
import onboard as O
import pubrate
import repay
import screen
import segment

HOME = Path(__file__).resolve().parent / "data" / "invest"
EOK = 1e8

GROUPS = {"A": "회사가 버티나", "B": "사람을 믿을 수 있나", "C": "조건이 좋은가", "D": "회수할 수 있나"}
ITEMS = [
    ("1", "A", "상환 능력", "1년 안에 갚을 돈을 지금 가진 현금과 영업에서 들어오는 현금으로 갚을 수 있나"),
    ("2", "A", "상장 유지", "관리종목·상장폐지 요건에 가까운가, 거래소 조치가 있었나"),
    ("3", "A", "사업 전망", "2~3년 뒤(전환할 때)에 매출과 이익이 나아질 사업인가"),
    ("4", "A", "회계의 질", "감사의견·감사인 교체·내부회계·다시 낸 보고서에 걸리는 것이 있나"),
    ("5", "A", "우발채무·특수관계자", "장부 밖에서 갚을 돈, 대주주 쪽과 오간 돈이 있나"),
    ("6", "B", "대주주·경영진", "주인과 대표가 자주 바뀌었나, 새 주인은 누구이고 얼마나 가졌나"),
    ("7", "B", "자금 용도", "이번 돈은 어디에 쓰나, 지난번에 받은 돈은 적은 대로 썼나"),
    ("8", "C", "발행 조건", "상환권 · Put 2년 안 · Call 30% 이하 · 리픽싱 한도 70% · 이자율"),
    ("9", "C", "담보·보증", "이 사채에 담보나 보증이 있나, 회사 자산은 이미 잡혀 있나"),
    ("10", "C", "같이 들어오는 투자자", "누가 같이 넣나, 회사나 대주주와 어떤 사이인가"),
    ("11", "D", "시장에서 팔기", "전환한 주식을 시장에서 며칠 만에 팔 수 있나"),
    ("12", "D", "기존 메자닌 물량", "먼저 나간 전환사채가 주식으로 바뀌면 얼마나 쏟아지나"),
]
NAME = {n: t for n, _, t, _ in ITEMS}
GATE = ("1", "2", "6")
DECIDE = ("넣는다", "안 넣는다", "판단 못 함")
VERDICT = ("좋음", "본전", "나쁨", "아직 모름")
RUN = {"pc": 20, "web": 5}
_KST = dt.timezone(dt.timedelta(hours=9))
_sq = O._sq


def _now():
    return dt.datetime.now(_KST).replace(tzinfo=None).isoformat(timespec="seconds")


def pick(vers):
    """같은 회차의 판들 [{rc, date(접수일), pay(납입일)}] → (쓸 판, 처음 판). 납입일까지 나온 마지막 판을 쓴다 — 납입 뒤에 고친 판은
    발행일에 알 수 없던 것이다. 납입일이 미뤄졌으면 미뤄진 납입일로 본다."""
    xs = sorted(vers, key=lambda r: r["rc"])
    if not xs:
        return None, None
    ok = [r for r in xs if r.get("pay") and r["date"] <= r["pay"]]
    return (ok[-1] if ok else xs[0]), xs[0]


def _coded_rows(x, code):
    """그 꼬리표가 든 줄들 → [{꼬리표: 글}]."""
    out = []
    for row in O._rows(x or ""):
        d = {c: t for c, t, _ in row if c}
        if code in d:
            out.append(d)
    return out


def _unit_of(nums, total):
    """표의 합이 권면총액과 맞는 단위 (원 · 천원 · 백만원). 어느 것도 맞지 않으면 None — 짐작하지 않는다."""
    s = sum(n for n in nums if n)
    return next((k for k in (1.0, 1e3, 1e6) if s and total and abs(s * k - total) <= max(total * 0.005, k)), None)


def investors(x):
    """발행 대상자 표 → [{name, rel, amount(원, 단위를 모르면 None), raw, why}]. 표가 없으면 None."""
    rows = _coded_rows(x, "ISSU_NM")
    if not rows:
        return None
    total = dart.num(next((d["DNM_SUM"] for d in _coded_rows(x, "DNM_SUM")), None))
    rows = [d for d in rows if not O._none(d["ISSU_NM"]) and _sq(d["ISSU_NM"]) not in ("합계", "계", "소계")]
    k = _unit_of([dart.num(d.get("ISSU_AMT")) for d in rows], total)
    clean = lambda t: "" if O._none(t) else re.sub(r"\s+", " ", t).strip()
    return [{"name": clean(d["ISSU_NM"]), "rel": clean(d.get("RLT")), "raw": clean(d.get("ISSU_AMT")), "why": clean(d.get("ISSU_SLT")), "hist": clean(d.get("ISSU_HST")),
             "etc": clean(d.get("ISSU_ETC")), "amount": dart.num(d.get("ISSU_AMT")) * k if k and dart.num(d.get("ISSU_AMT")) is not None else None} for d in rows]


_FUND_HEAD = r"본\s*건\s*(?:펀드|집합투자기구|투자신탁)\s*(?:제\s*)?(\d+)\s*[’'”\"」』]?\s*(?:이?라\s*함은|[:：]|(?<=\s)(?=[^()]{2,60}?(?:투자신탁|사모펀드)))"


def fund_names(x):
    """신탁업자 이름으로 들어온 펀드의 풀이 ('본건 펀드1 : ○○ 일반사모투자신탁' · '‘본건 펀드1’이라 함은 … “○○”을 말한다' · 표로 '본건 펀드 1 | ○○투자신탁 | 운용사') → {번호: 이름}."""
    p = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", (x or "").replace("&cr;", " "))))
    out, ms = {}, list(re.finditer(_FUND_HEAD, p))
    for m, nxt in zip(ms, [q.start() for q in ms[1:]] + [len(p)]):
        t = re.split(r"[을를]\s*말한다|【|주\s*\d+\s*\)|[‘“「『]\s*본\s*건", p[m.end():min(nxt, m.end() + 420)])[0]
        q = re.findall(r"[“\"『]([^”\"』]{4,80})[”\"』]?", t)
        name = (q[-1] if q else t).strip(" ·,.-‘“'\"")
        name = re.sub(r"(?<=[호탁)])\s+\S{0,20}?자산운용.*$", "", name)
        if re.search(r"펀드|신탁|투자", name) and len(name) <= 90:
            out.setdefault(int(m.group(1)), name)
    return out


_BACK = (("1", "대표이사(대표조합원)"), ("2", "업무집행자(업무집행조합원)"), ("3", "최대주주(최대출자자)"))


def backers(x):
    """조합 · 법인 투자자의 '기본정보' 표 → [{name, count(출자자 수 글), people: [(구실, 이름, 지분 글)]}] — 뒤에 누가 있는지."""
    out = []
    for row in O._rows(x or ""):
        d = {c: t for c, t, _ in row if c}
        if "BAS_NAME" in d:
            out.append({"name": d["BAS_NAME"], "count": "" if O._none(d.get("BAS_CNT")) else d["BAS_CNT"], "people": []})
        for n, role in _BACK:
            if out and not O._none(d.get("BAS_NAM" + n)):
                out[-1]["people"].append((role, d["BAS_NAM" + n], "" if O._none(d.get("BAS_RAT" + n)) else d["BAS_RAT" + n]))
    return [b for b in out if not O._none(b["name"])]


def overhang(x):
    """'미상환 주권 관련 사채권' 표 → {rows: [{name, bal, price, shares, term}], shares(이번 것까지 주식 수), issued(발행주식 총수), rate(%)}. 없으면 None."""
    rows, tot = _coded_rows(x, "DEB_KND"), _coded_rows(x, "TOT_STK")
    if not rows and not tot:
        return None
    last = {k: v for d in (tot, _coded_rows(x, "ISSU_TOT"), _coded_rows(x, "ISSU_STK_RT")) if d for k, v in d[-1].items()}
    return {"rows": [{"name": d["DEB_KND"], "bal": dart.num(d.get("BAL_AMT")), "price": dart.num(d.get("EXE_MN")), "shares": dart.num(d.get("EXE_STK")), "term": d.get("EXE_DT", "")}
                     for d in rows if not O._none(d["DEB_KND"])],
            "shares": dart.num(last.get("TOT_STK")), "issued": dart.num(last.get("ISSU_TOT")), "rate": dart.num(last.get("ISSU_STK_RT"))}


def use_plan(x):
    """발행결정의 '자금 사용 계획' 표 → [(목적, 세부 내용, 금액 원)]."""
    u = next((O._UNIT.search(d["WON"]) for d in _coded_rows(x, "WON")), None)
    k = O._UNIT_K.get(_sq(u.group(1))) if u else None
    out = []
    for n in range(1, 10):
        for d in _coded_rows(x, f"FND{n}_PPS"):
            v = dart.num(d.get(f"FND{n}_AMTT"))
            if not O._none(d[f"FND{n}_PPS"]):
                out.append((d[f"FND{n}_PPS"], "" if O._none(d.get(f"FND{n}_DTL")) else d[f"FND{n}_DTL"], v * k if v is not None and k else None))
    return out


def quarter(x):
    """분기·반기보고서 손익계산서의 누적 칸 → {'C'|'S': {rev|op|ni: (올해 누적, 작년 같은 기간 누적, 글, 글)}}.
    머리에 '3개월 | 누적 | 3개월 | 누적'이 적힌 표만 읽는다 — 칸의 뜻을 모르는 표에서 세 달치를 누적으로 잘못 읽지 않으려고."""
    out = {}
    for m in O._GROUP.finditer(x or ""):
        cls = re.search(r'ACLASS="([^"]*)"', m.group(1))
        k = cls and O._XB.match(cls.group(1))
        tabs = O._TABLE.findall(m.group(2)) if k and k.group(1) == "IS" else []
        u = O._UNIT.search(notes._cell(tabs[0])) if len(tabs) > 1 else None
        mult = O._UNIT_K.get(_sq(u.group(1))) if u else None
        if not mult:
            continue
        basis = k.group(2) or O._old_basis(x, m.start())
        for tab in tabs[1:]:
            rows = O._rows(tab)
            if not any([_sq(c[1]) for c in r if _sq(c[1]) in ("3개월", "누적")] == ["3개월", "누적"] * 2 for r in rows[:4]):
                continue
            for r in rows:
                if len(r) != 5 or r[0][0]:
                    continue
                norm = _sq(O._NUMBERING.sub("", r[0][1]))
                for key, _, kind, cre, lre in O._LINES:
                    if key not in ("rev", "op", "ni") or not (re.search(cre, r[1][0] or "") or re.match(lre, norm)) or key in out.get(basis, {}):
                        continue
                    loss = not r[1][0] and bool(re.fullmatch(r"(?:영업|(?:연결)?(?:당기|반기|분기)?순)손실", norm))
                    a, b = (O._amount(r[i][1], 'ANEGATED="Y"' in r[i][2]) for i in (2, 4))
                    if a is None and b is None:
                        continue
                    a, b = (-v if loss and v and v > 0 else v for v in (a, b))
                    out.setdefault(basis, {})[key] = (None if a is None else a * mult, None if b is None else b * mult, r[2][1], r[4][1])
    return out


def _file(cid):
    if not re.fullmatch(r"c\d{3,}", str(cid or "")):
        raise ValueError("기록 번호가 올바르지 않습니다.")
    return HOME / f"{cid}.json"


def _read(path, empty=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else empty


def _write(path, d):
    path.parent.mkdir(parents=True, exist_ok=True)
    _META.pop(path.stem, None)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def load(cid):
    d = _read(_file(cid))
    if d is None:
        raise ValueError("그 번호의 기록이 없습니다.")
    return d


def _ids():
    return sorted(p.stem for p in HOME.glob("c*.json") if re.fullmatch(r"c\d{3,}", p.stem))


def _key(d):
    return d["corp"]["code"], d["deal"]["kind"], str(d["deal"]["tm"])


def guard(d, issue):
    """근거로 단 공시가 모두 발행일까지 접수된 것인가 — 하나라도 뒤의 것이면 오류."""
    stack, late = [d], issue.replace("-", "")
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            rc = v.get("rc")
            if isinstance(rc, str) and re.match(r"\d{8}", rc) and rc[:8] > late:
                raise ValueError(f"발행일 뒤에 접수된 공시({rc})가 근거로 섞여 저장하지 않았습니다.")
            stack += list(v.values())
        elif isinstance(v, (list, tuple)):
            stack += list(v)


def create(case):
    """새 기록 → 번호. 같은 회차(회사 · 종류 · 회차)가 있으면 그 번호를 돌려준다. 판단 · 결과는 여기서 넣지 않는다."""
    guard(case, case["deal"]["issue"])
    for cid in _ids():
        if _meta(cid)["key"] == _key(case):
            return cid
    n = max([int(i[1:]) for i in _ids()] + [0]) + 1
    cid = f"c{n:03d}"
    _write(_file(cid), {"id": cid, "made": _now(), **{k: v for k, v in case.items() if k not in ("judged", "result", "result_err", "seen")}})
    return cid


def _canon(x):
    """숫자 표기를 하나로 — 소수점 아래가 0인 수는 정수로 (브라우저가 파일을 읽고 쓰면 5000000000.0이 5000000000이 된다)."""
    if isinstance(x, dict):
        return {k: _canon(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_canon(v) for v in x]
    return int(x) if isinstance(x, float) and x.is_integer() else x


BUNDLE = "mezz-cases"
_LEGACY = ("mine", "checked", "locked", "after")


def export_all():
    """모든 기록과 달마다 돌린 자취(건너뜀 · 오류 포함)를 파일 하나로 (2판)."""
    return {"kind": BUNDLE, "ver": 2, "at": _now(), "cases": [{k: v for k, v in load(c).items() if k not in _LEGACY} for c in _ids()],
            "runs": {r["ym"]: r for r in _runs()}}


def _fits(d):
    """가져온 기록의 꼴 — 번호 · 회사 · 회차 · 발행일이 다 있는가."""
    try:
        _file(d["id"])
        return isinstance(d["corp"], dict) and isinstance(d["deal"], dict) and bool(_key(d)[0]) and bool(d["deal"].get("issue")) \
            and all(isinstance(d.get(k) or {}, dict) for k in ("facts", "judged", "result", "seen"))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def _skip(out, d, why):
    d = d if isinstance(d, dict) else {}
    g = lambda x, k: (x if isinstance(x, dict) else {}).get(k)
    out["skipped"].append({"id": str(d.get("id") or "")[:20], "name": str(g(d.get("corp"), "name") or "")[:60], "tm": str(g(d.get("deal"), "tm") or "")[:10], "why": why})


def _from_v1(b):
    """1판 파일(사람 칸 · 봉인을 쓰던 때) → 기록. 결과를 봉해 둔 기록은 그때 결과를 본 것으로 남긴다 — 그 뒤에 내린 판단은 성적표에서 빠진다."""
    sealed = b.get("sealed") if isinstance(b.get("sealed"), dict) else {}
    out = []
    for d in b.get("cases") if isinstance(b.get("cases"), list) else []:
        if not isinstance(d, dict):
            continue
        d = {k: v for k, v in d.items() if k not in _LEGACY}
        s = sealed.get(d.get("id")) if isinstance(d.get("id"), str) else None
        at = s["result"].get("at") if isinstance(s, dict) and isinstance(s.get("result"), dict) else None
        if isinstance(at, str):
            d["seen"] = {"at": at, "why": "판단 규칙을 쓰기 전에 결과를 봉해 둔 기록"}
        out.append(d)
    return out


def _first(*xs):
    """가장 이른 시각 (없으면 None)."""
    xs = [x for x in xs if isinstance(x, str) and x]
    return min(xs) if xs else None


def _merge(here, d):
    """같은 회차의 두 기록을 합친다 — 판단은 판마다 먼저 한 쪽(나중 판단으로 덮지 않는다), 결과는 나중에 가져온 쪽 내용에 처음 가져온 시각은 이른 쪽,
    결과를 본 시각은 이른 쪽. 사실 칸은 이 기기 것을 둔다."""
    out = copy.deepcopy(here)
    for v, j in (d.get("judged") or {}).items():
        mine = (out.get("judged") or {}).get(v)
        if isinstance(j, dict) and (not mine or (j.get("at") or "") < (mine.get("at") or "")):
            out.setdefault("judged", {})[v] = j
    a, b = here.get("result"), d.get("result")
    if a or b:
        newer = b if b and (not a or (b.get("at") or "") > (a.get("at") or "")) else a
        out["result"] = {**newer, "first_at": _first((a or {}).get("first_at"), (b or {}).get("first_at"))}
        out.pop("result_err", None)
    seen = [x for x in (here.get("seen"), d.get("seen")) if isinstance(x, dict) and x.get("at")]
    if seen:
        out["seen"] = min(seen, key=lambda x: x["at"])
    return out


def import_all(b):
    """내보낸 파일을 더한다 → {added, merged, same, skipped: [{id, name, tm, why}], warn}.

    같은 회차(회사 · 종류 · 회차)끼리 합친다(_merge). 번호가 겹치는데 다른 회차면 새 번호를 준다.
    발행일 뒤 공시가 사실 칸의 근거로 섞인 기록은 들이지 않는다. 달마다 돌린 자취도 합친다 (이 기기 것이 먼저).
    1판 파일(봉인을 쓰던 때)도 읽는다 — 사람 칸은 버리고, 결과를 봉해 둔 기록은 그때 결과를 본 것으로 남긴다."""
    if not isinstance(b, dict) or b.get("kind") != BUNDLE:
        raise ValueError("투자 케이스에서 내보낸 파일이 아닙니다.")
    if b.get("ver") not in (1, 2):
        raise ValueError("이 프로그램이 읽지 못하는 판의 파일입니다 — 사이트나 대시보드를 새로 받아 주세요.")
    cases = _from_v1(b) if b["ver"] == 1 else [d for d in b["cases"] if isinstance(d, dict)] if isinstance(b.get("cases"), list) else []
    out = {"added": [], "merged": [], "same": [], "skipped": [], "warn": []}
    have, used, idmap = {_meta(c)["key"]: c for c in _ids()}, set(_ids()), {}
    for d in cases:
        if not _fits(d):
            _skip(out, d, "기록 형식이 맞지 않음")
            continue
        d = {k: v for k, v in d.items() if k not in _LEGACY}
        try:
            guard({k: v for k, v in d.items() if k not in ("result", "result_err", "seen", "judged")}, d["deal"]["issue"])
        except ValueError as ex:
            _skip(out, d, str(ex))
            continue
        cid = have.get(_key(d))
        if cid:
            here = load(cid)
            new = _merge(here, d)
            if _canon(new) == _canon(here):
                out["same"].append(cid)
            else:
                _write(_file(cid), new)
                out["merged"].append(cid)
        else:
            cid = d["id"] if d["id"] not in used else f"c{max([int(i[1:]) for i in used] + [0]) + 1:03d}"
            used.add(cid)
            have[_key(d)] = cid
            _write(_file(cid), {**d, "id": cid})
            out["added"].append(cid)
        idmap[d["id"]] = cid
    for ym, r in (b.get("runs") if isinstance(b.get("runs"), dict) else {}).items():
        if not (isinstance(r, dict) and _YM.fullmatch(str(ym)) and isinstance(r.get("rows"), list) and isinstance(r.get("done") or {}, dict)):
            continue
        theirs = {}
        for rc, e in (r.get("done") or {}).items():
            if not (isinstance(e, dict) and re.fullmatch(r"\d{14}", str(rc))):
                continue
            if e.get("id") in idmap:
                theirs[rc] = {**e, "id": idmap[e["id"]]}
            elif not e.get("id") and e.get("kind") in ("건너뜀", "오류") and isinstance(e.get("skip"), str):
                theirs[rc] = e
        here = _read(_run_path(ym))
        rows = [{"rc": x["rc"], "date": x.get("date")} for x in r["rows"] if isinstance(x, dict) and re.fullmatch(r"\d{14}", str(x.get("rc")))]
        new = {"ym": ym, "at": r.get("at"), "calls": r.get("calls") or 0, "rows": rows, "done": theirs} if here is None else {**here, "done": {**theirs, **here["done"]}}
        if new != here:
            _write_run(new)
    return out


def promises(rows):
    """약속 줄의 자동 표시(지킴 · 어김) → 지킨 비율. 확인된 약속이 3건이 안 되면 비율을 내지 않는다."""
    got = [r.get("auto") for r in rows if r.get("auto") in ("지킴", "어김")]
    kept = got.count("지킴")
    return {"kept": kept, "seen": len(got), "ratio": kept / len(got) if len(got) >= 3 else None}


def flow(face, hist, table=None, issue=None):
    """발행액이 어디로 갔나 → {conv 전환, back 취득 · 상환, resold 재매각, left 잔액, gap 공시 없이 줄어든 금액, odd 쓰지 않은 공시 잔액, steps}.
    발행액 + 재매각 = 전환 + 취득 + 잔액 + gap. hist = dart.history, table = 정기보고서 미상환 표의 {date, balance}.
    공시의 잔액이 앞보다 늘었으면 앞서 되산 사채가 다시 잔액에 든 것으로 따로 센다(resold) — 다시 판 것(재매각)일 수도, 전환청구 공시의
    '미전환사채 잔액'에 회사가 되사 가진 사채를 넣어 적은 것일 수도 있다. 되산 것보다 많이 늘었거나 발행액보다 큰 잔액은
    적을 때 틀린 수로 보고 쓰지 않는다(odd에 까닭과 함께). 마지막 공시 뒤의 표에서 잔액이 더 적으면 그 차이는 까닭을 모르므로 gap에 둔다."""
    bal, conv, back, resold, steps, odd, last = face, 0.0, 0.0, 0.0, [], [], issue or ""
    tol = max(1.0, face * 1e-6)

    def drop(h, b, why):
        odd.append({"type": h["type"], "date": h["date"], "rc": h["rcept_no"], "balance": b, "why": why})

    for h in sorted((h for h in hist if h["type"] in ("conversion", "buyback")), key=lambda h: (h["date"] or "", h["rcept_no"])):
        b, again = h.get("balance"), None
        if b is not None and b > face + tol:
            drop(h, b, f"공시에 적힌 잔액 {_won(b)}이 발행액 {_won(face)}보다 큽니다 — 적을 때 틀린 수로 보고 쓰지 않았습니다")
            b = None
        if h["type"] == "buyback":
            got = h["amount"] if h.get("amount") is not None else (max(bal - b, 0.0) if b is not None else 0.0)
            exp = bal - got
            if b is not None and b > exp + tol:
                if b - exp <= back - resold + tol:
                    again = b - exp
                else:
                    drop(h, b, f"취득 뒤 잔액 {_won(b)}이 앞 잔액에서 취득액을 뺀 {_won(exp)}보다 큰데, 앞서 되산 사채가 그만큼 없습니다 — 쓰지 않았습니다")
                    b = None
            b = exp if b is None else b
            back += got
            conv += max(exp - b, 0.0)
        elif b is None:
            continue
        else:
            if b > bal + tol:
                if b - bal > back - resold + tol:
                    drop(h, b, f"잔액이 {_won(bal)}에서 {_won(b)}으로 늘었는데, 앞서 되산 사채가 그만큼 없습니다 — 쓰지 않았습니다")
                    continue
                again = b - bal
            got = max(bal - b, 0.0)
            conv += got
        resold += again or 0.0
        steps.append({"type": h["type"], "date": h["date"], "rc": h["rcept_no"], "amount": got, "left": b, "why": h.get("reason"), "resold": again})
        bal, last = b, h["date"] or last
    gap = 0.0
    if table and table.get("balance") is not None and table["date"] >= last and table["balance"] < bal:
        gap, bal = bal - table["balance"], table["balance"]
    return {"face": face, "conv": conv, "back": back, "resold": resold, "left": bal, "gap": gap, "odd": odd, "steps": steps}


def touched(px, strikes, start, end):
    """전환할 수 있던 동안(start~end) 종가가 그날의 전환가를 넘은 적이 있나. px = [(날짜, 그때 단위의 종가)], strikes = [(적용일, 전환가)].
    → {hit: True·False·None(주가 없음), date, close, strike, days(넘은 날 수), best: (날짜, 종가÷전환가), n(본 날 수)}"""
    rows, ks = sorted(p for p in px if start <= p[0] <= end), sorted(strikes)
    at = lambda d: next((k for t, k in reversed(ks) if t <= d), ks[0][1] if ks else None)
    xs = [(d, c, at(d)) for d, c in rows if at(d)]
    if not xs:
        return {"hit": None, "n": 0}
    over = [x for x in xs if x[1] > x[2]]
    best = max(xs, key=lambda x: x[1] / x[2])
    out = {"hit": bool(over), "n": len(xs), "days": len(over), "best": (best[0], best[1] / best[2]), "last": xs[-1][0]}
    return {**out, "date": over[0][0], "close": over[0][1], "strike": over[0][2]} if over else out


_NEED = ["발행일", "만기일", "발행총액", "최초전환가격", "표면이자율", "만기이자율"]


def holes(f, fixed=None):
    """이론가치에 들어가는 조건 가운데 원문에서 읽지 못해 기본값이거나 빈 칸 → [이름]. 옛 기록에 직접 넣어 둔 값(fixed)이 있으면 채워진 것으로 본다."""
    on = lambda k: k in f and (f[k].get("value") is not None or f[k].get("conf") == "low")
    bad = lambda k: (f.get(k) or {}).get("value") is None or f[k].get("conf") == "low" or any(e.get("text") == "" for e in f[k].get("evidence") or [])
    soft = lambda *ks: [k for k in ks if k in f]
    table = lambda k: bool((f.get(k) or {}).get("value")) and all(r for _, r in f[k]["value"])
    need = list(_NEED)
    if on("Put초일"):
        need += ["Put초일", *soft("Put말일", "Put연회수"), *([] if table("Put일정") else ["YTP"])]
    if on("Call초일"):
        need += ["Call초일", "Call말일", *soft("Call연회수"), "Call한도", "YTC"]
    if (f.get("상하향조정") or {}).get("value") in ("하", "상하"):
        need += [*soft("전환가조정연회수"), "Refix최소"]
    return [k for k in need if k not in (fixed or {}) and bad(k)]


PARTS = ("일반사채", "전환권", "Put", "Call")
_NO_EVEN = (("발행가를 넘음", "할인율을 무위험 이자율보다 60%p 높게 올려도 계산값이 발행액보다 큽니다 (전환권 가치가 커서 할인율로 맞출 수 없음)"),
            ("발행가에 못 미침", "할인율을 무위험 이자율보다 3%p 낮게 내려도 계산값이 발행액보다 작습니다 (발행액이 이론가치보다 큼)"))


def worth(f, S, sigma, rf, loan, fixed=None):
    """조건의 값 — 발행일에 발행액과 이론가치가 같아지는 할인율(본전 할인율, 연 %)과 그때의 구성요소.
    loan = 회사의 실제 차입이자율(%). 있으면 그 이자율로도 계산해 나란히 놓는다 (없으면 None — 지어내지 않는다)."""
    miss = holes(f, fixed)
    if miss:
        raise ValueError("원문에서 읽지 못한 조건이 있어 계산을 멈췄습니다: " + " · ".join(miss))
    f = copy.deepcopy(f)
    for k, v in (fixed or {}).items():
        f[k] = {"value": v, "conf": "high"}
    face, day = f["발행총액"]["value"], f["발행일"]["value"]
    f["현조정행사가격"], f["잔여총액"] = {"value": f["최초전환가격"]["value"]}, {"value": face}
    run = lambda rd: screen.value_state(screen._state(f, day, "CB", S, sigma, rf, rd))
    parts = lambda r: {k: r.get(k) or 0.0 for k in PARTS}
    s, why = screen.implied_spread(f, day, "CB", S, sigma, rf, face)
    why = next((t for w, t in _NO_EVEN if w in (why or "")), why)
    T = engine.yf(dt.date.fromisoformat(day), dt.date.fromisoformat(f["만기일"]["value"]))
    out = {"face": face, "S": S, "sigma": sigma, "rf": screen._par(engine.RF_TENORS, rf, T), "T": T, "even": None, "why": why, "parts": None, "at_loan": None}
    if s is not None:
        r = run(screen.rd_from_spread(rf, s))
        out.update(even=out["rf"] + s * 100, parts=parts(r), total=r["전체가치"])
    if loan is not None:
        r = run([loan] * len(engine.RD_TENORS))
        out["at_loan"] = {"rate": loan, "total": r["전체가치"], "parts": parts(r)}
    return out


_ev, _mark = listing._ev, listing._mark


def _won(v):
    if v is None:
        return "-"
    x = abs(v) / EOK
    t = f"{abs(v) / 1e4:,.0f}만원" if 0 < x < 1 else f"{x:,.0f}억원" if x >= 100 else re.sub(r"\.0$", "", f"{x:,.1f}") + "억원"
    return ("-" if v < 0 else "") + t


def _num(v):
    return re.sub(r"\.0+$", "", f"{v:,.2f}")


def _shares(v):
    return f"{v / 1e4:,.0f}만주" if v >= 1e4 else f"{v:,.0f}주"


def _pct(v, n=1):
    return re.sub(r"\.0+$", "", f"{v * 100:,.{n}f}") + "%"


def _row(k, v, note="", ev=None):
    return {"k": k, "v": v, "note": note, "ev": ev}


def _out(rows, miss):
    """같은 이름의 줄은 (2), (3)을 붙인다 — 확인 표시가 줄 이름에 달리므로."""
    seen = {}
    for r in rows:
        n = seen[r["k"]] = seen.get(r["k"], 0) + 1
        if n > 1:
            r["k"] += f" ({n})"
    return {"rows": rows, "miss": [m for m in miss if m]}


def _rtitle(rep, part=""):
    return rep["report_nm"] + (f" — {part}" if part else "")


def _line_ev(rep, *lines):
    """재무제표 줄들의 근거 — 칸에 적힌 글자 그대로."""
    return _ev(rep["rcept_no"], _rtitle(rep), *[m for r in lines if r for m in O._rmarks(r)])


def _series(st, key, n=3):
    """재무제표 한 줄의 해마다 값 → '2021년 -5억원 · 2020년 48억원'. 외화거나 단위를 모르면 적힌 수 그대로."""
    r = ((st or {}).get("rows") or {}).get(key)
    if not r:
        return None
    say = O._cells_say(r) if r.get("unit") is None else [_won(v) for v in r["vals"]]
    ys = [y["end"][:4] + "년" for y in st["years"]] + ["당기", "전기", "전전기"][len(st["years"]):]
    return " · ".join(f"{y} {s}" for y, s, v in list(zip(ys, say, r["vals"]))[:n] if v is not None)


def _two(c, key):
    """사업보고서 별도·연결의 같은 줄."""
    return {b: _series((c["sann"] or {}).get(b), key) for b in ("S", "C")}


_BN = {"S": "별도", "C": "연결"}


def _year_row(c, key, name, first="S"):
    got = _two(c, key)
    b = first if got[first] else "SC".replace(first, "")
    if not got[b]:
        return None
    other = "C" if b == "S" else "S"
    return _row(f"{name} (3년)", f"{_BN[b]} {got[b]}", f"{_BN[other]} {got[other]}" if got[other] else "",
                _line_ev(c["ann"], *[c["sann"][q]["rows"].get(key) for q in (b, other) if c["sann"].get(q)]))


def _interim(c):
    """사업보고서 뒤에 나온 분기·반기보고서가 있는가."""
    return c["rep"] and c["ann"] and c["rep"]["period"] > c["ann"]["period"]


_DOUBT = re.compile(r"의문|불확실성")


def going(c):
    """최근 정기보고서(없으면 사업보고서)의 주석이 계속기업에 대한 의문 · 불확실성을 말하는가 → 사실 칸 한 줄. 볼 주석 절이 없으면 None."""
    seen = []
    for rep, x in ((c["rep"], c["rx"]), (c["ann"], c["ax"])):
        s = (O.note_section(x, True) or O.note_section(x, False)) if rep and x else None
        if not s or _rtitle(rep) in seen:
            continue
        a, b, name = s
        seen.append(_rtitle(rep))
        hs = O.note_heads(x, a, b)
        i = next((k for k, h in enumerate(hs) if "계속기업" in _sq(h["title"])), None)
        if i is not None:
            h = hs[i]
            t = O._note_text(x, h["pos"], hs[i + 1]["pos"] if i + 1 < len(hs) else b)
            t = re.sub(r"^\s*" + re.escape(h["no"]) + r"\s*\.\s*" + re.escape(h["title"]) + r"\s*", "", t)
            return _row("계속기업 불확실성", O._clip(t, 700), f"{_rtitle(rep)} 주석 {h['no']}. {h['title']}", _ev(rep["rcept_no"], _rtitle(rep), O._head_mark(x, h)))
        said = [t.strip() for t in re.split(r"(?<=[다음함임됨])\s*\.", O._note_text(x, a, b)) if "계속기업" in t and _DOUBT.search(t)]
        if said:
            return _row("계속기업 불확실성", O._clip(" … ".join(t[-400:] for t in said[:3]), 700), f"{_rtitle(rep)} {name} — 제목 없이 글 속에 적힘",
                        _ev(rep["rcept_no"], _rtitle(rep), *[_mark(None, O._snip(t[-400:], 40), sec=[name]) for t in said[:3]]))
    return _row("계속기업 불확실성", "적힌 글을 찾지 못함", f"{' · '.join(seen)} 주석에서 ‘계속기업’을 의문이나 불확실성과 함께 말한 문장이 없음 — 감사의견의 강조사항(4번)도 같이 보세요") if seen else None


def item1(c):
    """상환 능력 — 갚을 돈과 들어오는 돈."""
    rows, miss, sh, rep = [], [], c["sheet"], c["rep"]
    base = rep["period"] if rep else ""
    if not sh:
        miss.append("재무상태표를 읽지 못했습니다 (최근 정기보고서)")
    else:
        sev = lambda *xs: _ev(rep["rcept_no"], _rtitle(rep, "재무상태표"), *[_mark(x["label"], x["raw"]) for x in xs if x])
        tot = lambda xs: sum(x["v"] for x in xs)
        each = lambda xs: " · ".join(f"{x['label']} {_won(x['v'])}" for x in xs)
        if sh["cash"]:
            con = f" · 연결 재무제표의 현금과 단기예금 {_won(sh['con'])}" if sh.get("con") is not None else ""
            rows.append(_row("현금및현금성자산", _won(tot(sh["cash"])), f"{base} {sh['scope']}{con}", sev(*sh["cash"])))
        else:
            miss.append("재무상태표에서 현금및현금성자산 줄을 찾지 못했습니다")
        if sh["near"]:
            rows.append(_row("단기금융상품·예금", _won(tot(sh["near"])), each(sh["near"]), sev(*sh["near"])))
        if sh["fin"]:
            rows.append(_row("그 밖의 유동 금융자산", _won(tot(sh["fin"])), each(sh["fin"]) + " — 바로 쓸 수 없는 것이 섞였을 수 있음", sev(*sh["fin"])))
        due = sh["debt"] + (sh["mez"].get("유동") or [])
        rows.append(_row("1년 안에 갚거나 연장할 차입금", _won(tot(due)) if due else "적힌 줄 없음", each(due), sev(*due)))
        if sh["mez"].get(None):
            rows.append(_row("만기 구분이 없는 전환사채 등", _won(tot(sh["mez"][None])), "재무상태표에 유동·비유동 구분이 없음", sev(*sh["mez"][None])))
        if sh["ca"] and sh["cl"] and sh["cl"]["v"]:
            rows.append(_row("유동자산 ÷ 유동부채", _pct(sh["ca"]["v"] / sh["cl"]["v"], 0), f"유동자산 {_won(sh['ca']['v'])} · 유동부채 {_won(sh['cl']['v'])}", sev(sh["ca"], sh["cl"])))
    b = "S" if (c["srep"] or {}).get("S") else "C"
    st = ((c["srep"] or {}).get(b) or {}).get("rows") or {}
    li, eq = st.get("liab"), st.get("equity")
    if li and eq and li["vals"][0] is not None and eq["vals"][0] is not None and li.get("unit"):
        a, e = li["vals"][0], eq["vals"][0]
        rows.append(_row("부채총계 ÷ 자본총계", _pct(a / e, 0) if e > 0 else "자본총계가 0 이하", f"{base} {_BN[b]} · 부채총계 {_won(a)} · 자본총계 {_won(e)}", _line_ev(rep, li, eq)))
    r = _year_row(c, "cfo", "영업활동현금흐름")
    rows += [r] if r else []
    miss += [] if r else ["사업보고서에서 영업활동현금흐름 줄을 찾지 못했습니다"]
    cf = st.get("cfo")
    if _interim(c) and cf and cf["vals"][0] is not None:
        v = cf["vals"]
        rows.append(_row("영업활동현금흐름 (올해 누적)", _won(v[0]) + (f" · 작년 같은 기간 {_won(v[1])}" if v[1] is not None else ""), f"{base}까지 {_BN[b]}", _line_ev(rep, cf)))
    it = c["interest"] or {}
    if it.get("cur") is not None:
        s = (c["sann"] or {}).get("S") or {}
        ys = [y["end"][:4] + "년" for y in s.get("years") or []][:2] or ["당기", "전기"]
        op = _series(s, "op", 2)
        rows.append(_row("이자비용 (별도)", " · ".join(f"{y} {_won(v)}" for y, v in zip(ys, (it["cur"], it["prev"]))), f"주석 {it['head']['no']}. {it['head']['title']}" + (f" · 같은 해 영업이익 {op}" if op else ""),
                         _ev(c["ann"]["rcept_no"], _rtitle(c["ann"], it["sec"]), *O._int_marks(it))))
    else:
        miss.append("이자비용: " + (it.get("why") or "읽지 못했습니다"))
    g = going(c)
    rows += [g] if g else []
    miss += [] if g else ["정기보고서의 주석을 찾지 못해 계속기업 불확실성이 적혀 있는지 확인하지 못했습니다"]
    pay = dart.num((c["raw"] or {}).get("fdpp_dtrp"))
    rows.append(_row("이번 발행 가운데 채무상환", _won(pay) if pay else "적힌 금액 없음", "발행결정의 자금조달 목적", _dev(c, _mark("채무상환자금", c["raw"]["fdpp_dtrp"]) if pay else None)))
    return _out(rows, miss)


def _dev(c, *marks):
    """발행결정 원문의 근거."""
    return _ev(c["deal"]["rc"], c["deal"]["title"], *marks)


def item2(c):
    """상장 유지 — ④의 숫자와 기준만 옮긴다 (판정 글은 옮기지 않음). ④는 코스닥 기준이라 유가증권시장 회사는 원문 숫자만."""
    rows, miss, got = [], [], c["listing"]
    if c["market"] == "K" and (got or {}).get("rows"):
        for r in got["rows"]:
            v = str(r["value"]) if r["value"] not in (None, "") else "읽지 못함"
            rows.append(_row(r["name"], v + (f" (기준 {r['limit']})" if r.get("limit") else ""), "", next((e for e in r.get("evs") or [] if e), None)))
    else:
        miss.append("유가증권시장 회사라 ④(코스닥 요건)로 기준까지 남은 여유를 계산하지 않았습니다 — 아래는 보고서의 숫자만입니다" if c["market"] == "Y" else "④ 상장 유지 점검을 읽지 못했습니다" + (f" — {got['why']}" if (got or {}).get("why") else "" if c["market"] else " — 사업보고서에 어느 시장인지 적혀 있지 않습니다"))
        b = "C" if (c["srep"] or {}).get("C") else "S"
        st = (c["srep"] or {}).get(b) or {}
        cap = next((r for r in (st.get("full") or {}).get("BS") or [] if re.fullmatch(r"(?:납입)?자본금", _sq(O._NUMBERING.sub("", r["label"])))), None)
        eq = (st.get("rows") or {}).get("equity")
        if cap and eq and cap["vals"][0] and eq["vals"][0] is not None and cap.get("unit"):
            a, e = cap["vals"][0], eq["vals"][0]
            rows.append(_row("자본금과 자본총계", f"자본금 {_won(a)} · 자본총계 {_won(e)}", f"{c['rep']['period']} {_BN[b]} · " + (f"자본금의 {_pct((a - e) / a, 0)}가 잠식됨" if e < a else "자본총계가 자본금보다 많음"), _line_ev(c["rep"], cap, eq)))
        r = _year_row(c, "rev", "매출")
        rows += [r] if r else []
    evs = listing.events(c["items"], c["issue"], limit=14)
    for e in evs[:12]:
        rows.append(_row(f"공시 {e['date']}", e["title"], f"같은 제목 {e['n']}건" if e["n"] > 1 else "", _ev(e["rc"], f"{e['title']} ({e['date']})")))
    if len(evs) > 12:
        miss.append("이런 공시가 더 있습니다 — 최근 12개 제목만 적었습니다")
    return _out(rows, miss)


def _parts_of(seg):
    """부문별 매출 → (종류, [(이름, 비중 %, 글자)] 큰 순, 주석 제목). 부문 → 품목 → 지역 순으로 먼저 있는 것."""
    for k in ("seg", "item", "geo"):
        g = ((seg or {}).get("kinds") or {}).get(k)
        if g and g.get(0) and g[0]["parts"]:
            ps = g[0]["parts"]
            total = sum(p[1] for p in ps)
            return k, sorted(((n, v / total * 100, t) for n, v, t in ps), key=lambda p: -p[1]), g[0]["hd"]
    return None, [], None


def item3(c):
    """사업 전망 — 매출과 이익이 움직인 방향 (앞으로의 전망 글은 읽지 않는다)."""
    rows, miss = [], []
    for key, name in (("rev", "매출"), ("op", "영업이익")):
        r = _year_row(c, key, name, "C")
        rows += [r] if r else []
        miss += [] if r else [f"사업보고서에서 {name} 줄을 찾지 못했습니다"]
        if not _interim(c):
            continue
        b = next((b for b in ("C", "S") if (c["quarter"] or {}).get(b, {}).get(key)), None)
        if b:
            now, old, t0, t1 = c["quarter"][b][key]
            rows.append(_row(f"{name} (올해 누적)", f"{_BN[b]} {_won(now)}" + (f" · 작년 같은 기간 {_won(old)}" if old is not None else ""), f"{c['rep']['period']}까지",
                             _ev(c["rep"]["rcept_no"], _rtitle(c["rep"], "손익계산서"), _mark(None, t0, t1))))
        else:
            miss.append(f"{name}: 분기보고서 손익계산서에서 누적 칸을 가려 읽지 못했습니다")
    kind, parts, hd = _parts_of(c["seg"])
    if parts:
        rows.append(_row(f"매출 구성 ({segment.KIND[kind]})", " · ".join(f"{n} {s:.0f}%" for n, s, _ in parts[:5]), f"사업보고서 주석 {hd['no']}. {hd['title']}", _parts_ev(c, parts[:5], hd)))
    rows += [_said_row(s) for s in c.get("said") or [] if not _CONTROL.search(s["t"])][:6]
    if c["ann"]:
        rows.append(_row("사업의 내용", "원문을 열어 읽는 칸", "사업보고서 'II. 사업의 내용' — 시장 상황 · 수주 · 가동률은 자동으로 옮기지 않습니다", _ev(c["ann"]["rcept_no"], _rtitle(c["ann"]), _mark(None, "사업의 내용"))))
    return _out(rows, miss)


_CONTROL = re.compile(r"최대\s*주주|경영권|대표\s*이사|주식\s*(?:매매|양수도|양도)|지분\s*(?:매각|양도)|임원|주주\s*총회")


def _said_row(s):
    """제목만으로는 내용을 알 수 없는 '투자판단 관련 주요경영사항' — 본문 첫 줄의 제목을 옮긴다."""
    d = s["d"]
    return _row(f"주요경영사항 공시 {dart._iso(d['rcept_dt'])}", s["t"], "", _ev(d["rcept_no"], listing._title(d), _mark("제목", O._snip(s["t"]))))


def _parts_ev(c, parts, hd):
    return _ev(c["ann"]["rcept_no"], _rtitle(c["ann"]), *[_mark(None, t, sec=[f"{hd['no']}. {hd['title']}"]) for _, _, t in parts])


def item4(c):
    """회계의 질 — 감사의견 · 감사인 · 내부회계 · 다시 낸 보고서."""
    rows, miss, x, rc = [], [], c["ax"], c["ann"] and c["ann"]["rcept_no"]
    for y in O.audit_opinions(x) if x else []:
        s, k = y["sep"], y["con"]
        if not (s or k):
            continue
        rest = [f"{n}: {O._pair(s, k, f, 160)}" for f, n in (("rsn", "의견 변형 사유"), ("uct", "계속기업 불확실성"), ("emp", "강조사항"), ("kam", "핵심감사사항")) if O._pair(s, k, f) != "-"]
        sec = y.get("sec", O._AUD_SEC) + [y["year"]]
        rows.append(_row(f"{y['year']} 감사의견", f"{O._pair(s, k, 'aur', 30)} · {O._pair(s, k, 'op', 60)}", " / ".join(rest),
                         _ev(rc, _rtitle(c["ann"]), *[_mark(None, O._snip((s or k)[f]), sec=sec) for f in ("aur", "op", "emp") if not O._none((s or k)[f])])))
    if not rows:
        miss.append("사업보고서에서 감사의견 표를 읽지 못했습니다")
    cur = next((y for y in (O.audit_opinions(c["rx"]) if c["rx"] and _interim(c) else []) if y["n"] == 1 and (y["sep"] or y["con"])), None)
    who = (cur["sep"] or cur["con"])["aur"] if cur else ""
    if not O._none(who):
        rows.append(_row("올해 감사인", who, f"{_rtitle(c['rep'])}에 적힌 {cur['year']}", _ev(c["rep"]["rcept_no"], _rtitle(c["rep"]), _mark(None, who, sec=cur.get("sec", O._AUD_SEC) + [cur["year"]]))))
    for q, rep in ((c["rx"], c["rep"]), (x, c["ann"])):
        ch = O.auditor_change(q) if q else None
        if ch and ch["text"].strip():
            rows.append(_row("감사인 변경에 적힌 글", O._clip(ch["text"], 400), _rtitle(rep), _ev(rep["rcept_no"], _rtitle(rep), _mark(None, O._snip(ch["text"]), sec=[ch["head"]]))))
            break
    ic = O.icfr_tables(x) if x else []
    for r in ic:
        weak = next((r[f] for f in ("frg", "mfrg") if not O._none(r[f])), "")
        rows.append(_row(f"내부회계관리제도 {r['year']}{' 연결' if r['side'] == '연결' else ''}", f"{r['tp'] or '-'} · {O._clip(r['op'], 60) or '-'}", "경영진 평가: " + (O._clip(r["mgmt"], 60) or "-") + (f" · 취약점: {O._clip(weak, 160)}" if weak else ""),
                         _ev(rc, _rtitle(c["ann"]), *[_mark(None, O._snip(r[f]), sec=r.get("sec", ["유형(감사/검토)"]) + [r["year"]]) for f in ("aud", "tp", "op") if not O._none(r[f])])))
    said = O.icfr_say(x) if x and not ic else None
    if said:
        rows.append(_row("내부회계관리제도", O._clip(said[1], 300), "표가 없고 글로만 적혀 있음", _ev(rc, _rtitle(c["ann"]), _mark(None, O._snip(said[1], 40)))))
    elif not ic:
        miss.append("내부회계관리제도 표나 글을 찾지 못했습니다")
    fixes, nfix, ext = O.refilings(c["items"], c["issue"])
    for e in (fixes + nfix + ext)[:8]:
        rows.append(_row(f"다시 내거나 늦춘 보고서 {dart._iso(e['d']['rcept_dt'])}", e["nm"], "", _ev(e["d"]["rcept_no"], listing._title(e["d"]))))
    return _out(rows, miss)


_OFFBOOK = re.compile(r"소송|가압류|가처분|채무\s*보증|담보\s*제공|금전\s*대여|채무\s*인수|횡령|배임|특수관계인|파산|회생|지급정지|당좌거래정지|부도")


def _nm(d):
    return re.sub(r"\s+", " ", d.get("report_nm") or "").strip()


def _filings(c, pat, years=3, skip=None):
    """제목이 맞는 공시 (정정 공시는 빼고, 최신순)."""
    since = listing._add_year(c["issue"], -years).replace("-", "")
    return sorted((d for d in c["items"] if d["rcept_dt"] >= since and pat.search(_nm(d)) and not _nm(d).startswith("[") and not (skip and skip.search(_nm(d)))), key=lambda d: d["rcept_no"], reverse=True)


def _filing_row(d, label):
    return _row(f"{label} {dart._iso(d['rcept_dt'])}", _nm(d), "", _ev(d["rcept_no"], listing._title(d)))


def item5(c):
    """우발채무 · 특수관계자 — 주석 글과 공시 제목."""
    rows, miss = [], []
    for rep, x in ((c["rep"], c["rx"]), (c["ann"], c["ax"])):
        got = O.note_topics(x, True) if x else None
        if not got:
            continue
        for name, hd, body in got:
            if not hd:
                miss += [] if name == "담보·보증" else [f"{_rtitle(rep)} 별도 주석에서 '{name}' 제목을 찾지 못했습니다"]
                continue
            full = (hd.get("full") or "").strip()
            rows.append(_row(f"주석: {name}", O._clip(full, 1200) if len(full) > len(body) else body, f"{_rtitle(rep)} 주석 {hd['no']}. {hd['title']}" + (f" (앞 1,200자 · 전체 {len(full):,}자)" if len(full) > 1200 else ""),
                             _ev(rep["rcept_no"], _rtitle(rep), hd.get("mark"))))
        break
    else:
        miss.append("정기보고서에서 별도 재무제표 주석의 제목을 찾지 못했습니다 — 우발부채·특수관계자 주석을 직접 확인하세요")
    for d in _filings(c, _OFFBOOK, skip=re.compile(r"주식\s*담보|주식\s*등의\s*대량"))[:12]:
        rows.append(_filing_row(d, "공시"))
    return _out(rows, miss)


def item6(c):
    """대주주 · 경영진 — 누구이고 언제 바뀌었나."""
    rows, miss = [], []
    both = [(x, rep) for x, rep in ((c["rx"], c["rep"]), (c["ax"], c["ann"])) if x]
    h, rep = next(((O.holders(x), rep) for x, rep in both if O.holders(x)["owner"]), (None, None))
    if h:
        rev = lambda *m: _ev(rep["rcept_no"], _rtitle(rep), *m)
        tot, b = (h["total"] or {}).get("rate"), h["corp"]
        rows.append(_row("최대주주", f"{h['owner']['name']} · {h['owner']['rate'] or '-'}%", (f"특수관계인까지 {tot}% · " if tot else "") + f"{h['base'] or rep['period']} 기준",
                         rev(_mark(None, h["owner"]["name"], h["owner"]["rate"], sec=["최대주주 및 특수관계인의 주식소유 현황"]))))
        if b:
            rows.append(_row("최대주주인 법인", b["name"] + (f" · 대표 {b['ceo']}" if b["ceo"] else "") + (f" · 가장 많이 가진 쪽 {b['top']} {b['top_rt']}%" if b["top"] else ""), "", rev(_mark(None, b["name"], b["ceo"], b["top"]))))
        for p in h["five"][:5]:
            rows.append(_row(f"5% 넘는 주주 {p['name']}", f"{p['rate'] or '-'}%", "", rev(_mark(None, p["name"], p["rate"], sec=["5% 이상 주주"]))))
    else:
        miss.append("정기보고서에서 최대주주 표를 읽지 못했습니다")
    tab, rep = next(((O.owner_table(x)[1], rep) for x, rep in both if O.owner_table(x)[1]), ([], None))
    for r in tab[:6]:
        rows.append(_row(f"최대주주 변동 {r['date'] or r['date_txt']}", f"{r['name']} · {r['rate'] or '-'}%", r["why"], _ev(rep["rcept_no"], _rtitle(rep), _mark(None, r["date_txt"], r["name"]))))
    tab, rep = next(((O.exec_changes(x), rep) for x, rep in both if O.exec_changes(x)), ([], None))
    for r in tab[:6]:
        say = " / ".join(f"{n}: {O._entries_text(r[k])}" for k, n in (("new", "새로 선임"), ("again", "재선임"), ("gone", "물러남")) if r[k])
        rows.append(_row(f"임원 변동 {r['date'] or r['date_txt']}", say or "-", r["gm"], _ev(rep["rcept_no"], _rtitle(rep), _mark(None, r["date_txt"], O._snip(r["new"] or r["gone"] or r["again"])))))
    g = O.gov_events(c["items"], c["issue"])
    for k, name in (("owner", "최대주주변경 공시"), ("ceo", "대표이사변경 공시"), ("pre", "주인이 바뀔 수 있는 계약"), ("name", "상호변경 공시")):
        rows += [_filing_row(d, name) for d in g[k][:5]]
    rows += [_said_row(s) for s in c.get("said") or [] if _CONTROL.search(s["t"])][:6]
    rows += [_filing_row(d, "주식담보 공시") for d in _filings(c, re.compile(r"주식\s*담보"))[:4] if d not in g["pre"]]
    return _out(rows, miss)


def _gname(g):
    return f"{g['type']} {g['seq']}" if funds._has(g["seq"]) else g["type"]


def _spent(g):
    """사용내역 표의 조달 한 건 → '계획 … → 실제 …' (회사가 적은 글과 금액 그대로)."""
    return " / ".join(f"계획 {funds._text(r['plan_use'], 60) or '-'} {_won(r['plan'])} → 실제 {funds._text(r['use'], 60) or '-'} {_won(r['used'])}" for r in g["rows"])


def item7(c):
    """자금 용도 — 이번에 적은 목적과 지난번에 쓴 곳."""
    rows, miss, raw = [], [], c["raw"]
    face = dart.num(raw.get("bd_fta"))
    goal = [(n, v) for n, v in ((n, dart.num(raw.get("fdpp_" + k))) for k, n in funds.PURPOSE) if v]
    if goal:
        got = sum(v for _, v in goal)
        rows.append(_row("이번 자금의 목적", " · ".join(f"{n} {_won(v)}" for n, v in goal), "발행결정의 '자금조달의 목적'", _dev(c, *[_mark(n[:4], f"{v:,.0f}") for n, v in goal])))
        if face and abs(got - face) > face * 0.005:
            miss.append(f"목적별 금액의 합({_won(got)})이 발행액({_won(face)})과 다릅니다 — 원문에 적힌 그대로이니 확인하세요")
    else:
        miss.append("발행결정에서 목적별 금액을 읽지 못했습니다")
    plan = use_plan(c["dx"])
    for n, t, v in plan:
        rows.append(_row(f"{n} 계획", (t or "설명 없음") + f" · {_won(v)}", "발행결정의 세부 사용 계획", _dev(c, _mark(None, O._snip(t)) if t else None)))
    if not plan:
        miss.append("발행결정에 세부 사용 계획 표가 없거나 읽지 못했습니다")
    u = c["uses"] or {}
    if not u.get("found"):
        miss.append("정기보고서에서 '자금의 사용내역' 표를 찾지 못했습니다 — 지난 조달을 어디에 썼는지는 확인하지 못했습니다")
    for g in funds.table_groups(u.get("rows") or []):
        why = " / ".join(dict.fromkeys(t for t in (funds._why(r["why_use"], funds._foot_for(u, g["where"]), 160) for r in g["rows"]) if t))
        rows.append(_row(f"지난 조달 {_gname(g)} ({g['pay'] or g['rows'][0]['pay_raw']})", _spent(g), " · ".join(t for t in (f"회사가 적은 사유: {why}" if why else "", f"{u['base']} 기준" if u.get("base") else "") if t), funds._row_ev(c.get("urep") or c["rep"], g["rows"][0])))
    return _out(rows, miss)


def _term_ev(c, *keys):
    """발행조건 칸들의 근거 — 원문에 적힌 글자로 (parse_cb가 남긴 자리)."""
    return _dev(c, *[_mark(e["label"], e["text"]) for k in keys for e in (c["f"].get(k) or {}).get("evidence") or []])


def _later(issue, day):
    n = dart.months_between(issue, day)
    return f"발행 {n:.0f}개월 뒤" if abs(n - round(n)) < 0.1 else f"발행 {n:.1f}개월 뒤"


def item8(c):
    """발행 조건 — 원문에서 읽은 값. 기본값으로 채운 칸은 '확인 안 됨'으로 알린다."""
    rows, f, issue = [], c["f"], c["issue"]
    val = lambda k: (f.get(k) or {}).get("value")
    memo = lambda k: (f.get(k) or {}).get("note") or ""
    say = lambda k: " (원문에서 확인 안 됨)" if (f.get(k) or {}).get("conf") == "low" else ""
    none, K = "찾지 못함 — 원문 확인", val("최초전환가격")
    rows.append(_row("발행액과 만기", f"{_won(val('발행총액'))} · {val('만기일') or '-'}", _later(issue, val("만기일")) if val("만기일") else "", _term_ev(c, "발행총액", "만기일")))
    if val("Put초일"):
        rows.append(_row("Put (조기상환청구)", f"{val('Put초일')}부터 · {_later(issue, val('Put초일'))}", f"돌려받는 이율 {_pct(val('YTP') or 0, 2)} {val('YTP복리') or ''}{say('YTP')}", _term_ev(c, "Put초일", "YTP")))
    else:
        rows.append(_row("Put (조기상환청구)", none, memo("Put초일") or "발행결정에서 조기상환청구 조항을 찾지 못했습니다", _dev(c)))
    if val("Call초일"):
        rows.append(_row("Call (매도청구)", f"{val('Call초일')} ~ {val('Call말일') or '-'} · 발행액의 {_pct(val('Call한도') or 0, 2)}{say('Call한도')}", f"이율 {_pct(val('YTC') or 0, 2)}{say('YTC')}", _term_ev(c, "Call초일", "Call한도", "YTC")))
    else:
        rows.append(_row("Call (매도청구)", none, memo("Call초일") or "발행결정에서 매도청구 조항을 찾지 못했습니다", _dev(c)))
    if val("상하향조정") in ("하", "상하"):
        low = val("Refix최소")
        rows.append(_row("리픽싱 한도", f"최초 전환가의 {_pct(low / K)} ({_num(low)}원 ÷ {_num(K)}원)" if low and K else none, "주가가 오르면 다시 올리는 조항이 있음" if val("상하향조정") == "상하" else "", _term_ev(c, "Refix최소", "상하향조정")))
    else:
        rows.append(_row("리픽싱 한도", "주가 하락에 따른 조정 없음" if (f.get("상하향조정") or {}).get("no_market_refix") else none, memo("상하향조정"), _term_ev(c, "상하향조정")))
    rows.append(_row("이자율", f"표면 {_pct(val('표면이자율') or 0, 2)} · 만기 {_pct(val('만기이자율') or 0, 2)}", "", _term_ev(c, "표면이자율", "만기이자율")))
    if val("전환초일"):
        rows.append(_row("전환할 수 있는 기간", f"{val('전환초일')} ~ {val('전환말일') or '-'}", _later(issue, val("전환초일")) + "부터", _term_ev(c, "전환초일", "전환말일")))
    S, day = _close(c)
    if K and S:
        rows.append(_row("전환가와 발행일 종가", f"{_num(K)}원 · {_num(S)}원", f"전환가가 종가보다 {_pct(abs(K / S - 1))} {'높음' if K > S else '낮음'} · 종가는 {day} 네이버", _term_ev(c, "최초전환가격")))
    if val("전환주식수"):
        rows.append(_row("전환 주식", _shares(val("전환주식수")) + (f" · 주식총수의 {_pct(val('주식총수대비'), 2)}" if val("주식총수대비") else ""), "", _term_ev(c, "전환주식수", "주식총수대비")))
    miss = holes(f)
    return _out(rows, [f"원문에서 확인되지 않아 기본값이거나 빈 조건: {' · '.join(miss)}"] if miss else [])


def item9(c):
    """담보 · 보증 — 이 사채에 붙은 것과 회사 자산에 이미 잡힌 것."""
    rows, miss, raw = [], [], c["raw"]
    cell = lambda code: next((d[code] for d in _coded_rows(c["dx"], code)), None)
    none = lambda t: "적힌 것 없음" if O._none(t) else t
    rows.append(_row("사채의 종류", raw.get("bd_knd") or "읽지 못함", "", _dev(c, _mark("사채의 종류", raw.get("bd_knd")))))
    rows.append(_row("보증기관", none(cell("WTY_ORG") or raw.get("grint")), "발행결정의 '보증기관' 칸", _dev(c, _mark(None, "보증기관"))))
    rows.append(_row("담보 제공", none(cell("MOR_OFR")), "발행결정의 '담보제공에 관한 사항' 칸", _dev(c, _mark(None, "담보제공"))))
    for rep, x in ((c["rep"], c["rx"]), (c["ann"], c["ax"])):
        got = O.pledge_notes(x, True) if x else None
        if got is None:
            continue
        for hd, n, text in got[:5]:
            rows.append(_row(f"회사 자산의 담보·보증: {hd['title']}", text, f"{_rtitle(rep)} 주석 {hd['no']} · 이 낱말이 {n}곳", _ev(rep["rcept_no"], _rtitle(rep), hd.get("mark"))))
        miss += [] if got else [f"{_rtitle(rep)} 별도 주석에서 담보·지급보증 글을 찾지 못했습니다 (없다는 뜻은 아닙니다)"]
        break
    else:
        miss.append("정기보고서에서 별도 재무제표 주석을 찾지 못해 회사 자산에 잡힌 담보를 확인하지 못했습니다")
    return _out(rows, miss)


def item10(c):
    """같이 들어오는 투자자 — 발행 대상자 표."""
    rows, miss, got, pool = [], [], investors(c["dx"]), fund_names(c["dx"])
    face, blind, trust = dart.num(c["raw"].get("bd_fta")), [], []
    if not got:
        return _out([], ["발행결정에서 투자자 표를 읽지 못했습니다 (투자자가 없다는 뜻이 아닙니다)"])
    for r in got:
        who = f"{r['name']} {r['etc']}"
        ns = [int(n) for t in re.findall(r"본\s*건\s*(?:펀드|집합투자기구|투자신탁)\s*(?:제\s*)?([\d\s,·및]+)", who) for n in re.findall(r"\d+", t)] if "신탁업자" in who else []
        fund = [pool[n] for n in ns if n in pool]
        trust += [r["name"]] if len(fund) < len(ns) and "집합투자업자" not in who else []
        note = [f"펀드: {' · '.join(fund)}" if fund else "", f"회사 또는 최대주주와의 관계: {r['rel']}" if r["rel"] else "관계 칸이 비어 있음", f"선정 경위: {r['why']}" if r["why"] else "", f"최근 6개월 거래: {r['hist']}" if r["hist"] else ""]
        v = f"{r['raw'] or '금액 없음'} (단위 확인 필요)" if r["amount"] is None else _won(r["amount"]) + (f" ({_pct(r['amount'] / face, 0)})" if face else "")
        rows.append(_row(r["name"], v, " · ".join(t for t in note if t), _dev(c, _mark(None, O._snip(r["name"]), r["raw"], sec=["발행 대상자명"]))))
    back = backers(c["dx"])
    for b in back:
        rows.append(_row(f"{b['name']}의 뒤에 있는 쪽", " · ".join(f"{role} {who}" + (f" {rate}%" if rate else "") for role, who, rate in b["people"]) or "적힌 이름 없음",
                         f"출자자 {b['count']}명" if b["count"] else "", _dev(c, _mark(None, O._snip(b["name"]), *[O._snip(p[1]) for p in b["people"][:3]], sec=["출자자수"]))))
    known = {_sq(b["name"]) for b in back}
    for r in got:
        if re.search(r"조합|펀드|fund|파트너스", r["name"], re.I) and "신탁업자" not in r["name"] and _sq(r["name"]) not in known:
            blind.append(r["name"])
    if blind:
        miss.append(f"{' · '.join(blind)}의 대표조합원과 최대출자자가 이 공시에 적혀 있지 않습니다 — 누구의 돈인지 확인하지 못했습니다")
    if trust:
        miss.append(f"신탁업자 이름으로 들어온 투자자 {len(trust)}곳이 어느 펀드인지 이 공시에서 찾지 못했습니다")
    total = sum(r["amount"] or 0 for r in got)
    if face and abs(total - face) > face * 0.005:
        miss.append(f"투자자별 금액의 합({_won(total)})이 발행액({_won(face)})과 다릅니다")
    return _out(rows, miss)


SRC = "네이버 종가·거래량 (뒤에 병합·분할이 있었으면 그때 단위로 되돌린 값)"


def _close(c):
    """발행일(쉬는 날이면 바로 앞 거래일)의 종가."""
    xs = [p for p in c["px"] or [] if p[0] <= c["issue"]]
    return (max(xs)[1], max(xs)[0]) if xs else (None, None)


def item11(c):
    """시장에서 팔기 — 발행일까지의 거래대금과 전환 주식 수."""
    rows, miss = [], []
    xs = sorted(p for p in c["px"] or [] if p[0] <= c["issue"])
    if not xs:
        return _out([], ["발행일까지의 주가·거래량을 받지 못했습니다"])
    for n in (20, 60, 120):
        part = xs[-n:]
        if len(part) == n:
            idle = sum(not p[2] for p in part)
            rows.append(_row(f"하루 평균 거래대금 ({n}거래일)", _won(sum(p[1] * p[2] for p in part) / n), f"{part[0][0]} ~ {part[-1][0]} · 종가 × 거래량" + (f" · 거래가 없던 날 {idle}일" if idle else "")))
    q, part = (c["f"].get("전환주식수") or {}).get("value"), xs[-60:]
    avg = sum(p[2] for p in part) / len(part)
    if q and avg:
        n = q / avg
        rows.append(_row("전환 주식 ÷ 하루 평균 거래량", (f"{n:,.1f}" if n < 10 else f"{n:,.0f}") + "일치", f"최근 {len(part)}거래일 하루 평균 {_shares(avg)} — 하루 거래를 모두 이 물량이 차지한다고 본 날수라 실제로는 더 걸립니다", _term_ev(c, "전환주식수")))
    else:
        miss.append("전환 주식 수나 거래량을 읽지 못했습니다")
    o, (S, day) = overhang(c["dx"]), _close(c)
    if o and o["issued"]:
        rows.append(_row("시가총액", _won(S * o["issued"]), f"{day} 종가 {_num(S)}원 × 발행결정에 적힌 발행주식총수 {o['issued']:,.0f}주", _dev(c, _mark(None, f"{o['issued']:,.0f}"))))
    return _out(rows, miss)


def item12(c):
    """기존 메자닌 물량 — 발행결정의 미상환 표와 정기보고서의 미상환 표."""
    rows, miss, o = [], [], overhang(c["dx"])
    if o:
        for r in o["rows"]:
            rows.append(_row(r["name"], _won(r["bal"]) + (f" · 전환가 {_num(r['price'])}원" if r["price"] else "") + (f" · {_shares(r['shares'])}" if r["shares"] else ""), r["term"],
                             _dev(c, _mark(None, O._snip(r["name"]), f"{r['bal']:,.0f}" if r["bal"] else None))))
        if not o["rows"]:
            rows.append(_row("먼저 나간 전환사채 등", "발행결정 표에 적힌 것 없음"))
        if o["shares"]:
            rows.append(_row("이번 것까지 전환될 수 있는 주식", _shares(o["shares"]) + (f" · 발행주식총수의 {_num(o['rate'])}%" if o["rate"] else ""), f"발행주식총수 {o['issued']:,.0f}주" if o["issued"] else "", _dev(c, _mark(None, f"{o['shares']:,.0f}"))))
    else:
        miss.append("발행결정에 미상환 사채권 표가 없습니다 (예전 서식이거나 읽지 못함)")
    left = [r for r in c["out"] or [] if r["balance"]]
    for r in left:
        rows.append(_row(f"정기보고서의 미상환 {repay._name(r['kind'], r['seq'])}", _won(r["balance"]) + (f" · 전환가 {_num(r['price'])}원" if r["price"] else ""), f"{c['rep']['period']} 기준 · 만기 {r['maturity'] or '-'}",
                         _ev(c["rep"]["rcept_no"], _rtitle(c["rep"], "미상환 사채 발행현황"), _mark(None, r["raw_balance"], sec=["미상환"]))))
    if c["rep"] and not left:
        miss.append(f"{_rtitle(c['rep'])}에서 미상환 전환사채 표를 읽지 못했거나 적힌 회차가 없습니다" if re.search(r"미상환(?:전환사채|신주인수권부사채|교환사채)", _sq(re.sub(r"<[^>]+>", "", c["rx"] or "")))
                    else f"{_rtitle(c['rep'])}에 미상환 전환사채 표가 없습니다 (그때 남은 회차가 없으면 표를 싣지 않습니다)")
    return _out(rows, miss)


def price_it(out, f, rate, fixed):
    """조건의 값을 계산해 out에 넣는다. 읽지 못한 조건이 있으면 계산하지 않고 칸을 알린다."""
    gaps = holes(f, fixed)
    miss = [f"원문에서 읽지 못한 조건: {' · '.join(gaps)} — 기본값으로 메우지 않고 계산하지 않았습니다"] if gaps else []
    out.update(holes=gaps, fixed=dict(fixed or {}), worth=None)
    if not gaps and out["S"] and out["rf"]:
        out["worth"] = w = worth(f, out["S"], out["sigma"], out["rf"], rate, fixed)
        miss += [f"본전 할인율이 나오지 않습니다: {w['why']}"] if w["even"] is None else []
    out["miss"] = out["keep"] + miss


def own_loans(x):
    """회사 자신의 차입금 이자율 — 별도 주석에서 읽고, 없으면 연결 주석(자회사 차입금이 섞임), 그래도 없으면 원문 전체 → {…, scope: 읽은 곳}."""
    for sep, name in ((True, "별도 주석"), (False, "연결 주석")):
        s = O.note_section(x, sep)
        got = notes.loan_rates(x, s[0], s[1]) if s else None
        if got and got["n"]:
            return {**got, "scope": name}
    return {**notes.loan_rates(x), "scope": "보고서 본문"}


def value_fact(c):
    """조건의 값 — 채권 · 전환권 · Put · Call로 나눠 발행액과 견준다."""
    (S, day), f, loan, keep = _close(c), c["f"], c["loan"] or {}, []
    out = {"S": S, "S_date": day, "src": SRC, "sigma": None, "n_vol": None, "rf": c["rf"], "rf_src": "한국은행 일별 시장금리 (통안증권 91일 · 국고채 1~30년)", "rf_T": None, "loan": None, "rows": [], "keep": keep}
    K = (f.get("최초전환가격") or {}).get("value")
    if not S:
        keep.append("발행일 주가가 없어 계산하지 않았습니다")
    else:
        if K and not 0.4 <= S / K <= 2.5:
            keep.append(f"종가({_num(S)}원)가 전환가({_num(K)}원)와 크게 다릅니다 — 주식 수가 바뀌어 단위가 어긋났을 수 있으니 원문을 확인하세요")
        vol = market.vol_temp([(p[0], p[1]) for p in sorted((p for p in c["px"] if p[0] <= c["issue"]), reverse=True)], c["issue"])
        out.update(sigma=vol["vol"], n_vol=vol["n_returns"])
    if loan.get("n"):
        rep = c.get("lrep") or c["rep"]
        its = sorted(({k: v for k, v in i.items() if k != "pos"} for i in loan["items"]), key=lambda i: -i["rate"])
        out["loan"] = {"rate": loan["max"], "min": loan["min"], "n": loan["n"], "top": its[0], "items": its[:12], "rep": _rtitle(rep), "scope": loan.get("scope", ""),
                       "ev": _ev(rep["rcept_no"], _rtitle(rep), *[_mark(None, i["text"], sec=[i["lender"]] if i["lender"] else None) for i in its[:8]])}
        if loan.get("floating"):
            keep.append("변동금리로만 적혀 숫자로 읽지 않은 차입금: " + " · ".join(loan["floating"][:4]))
    else:
        keep.append("정기보고서 주석에서 차입이자율을 읽지 못해 나란히 놓지 못했습니다")
    end = (f.get("만기일") or {}).get("value")
    if not c["rf"]:
        keep.append("한국은행 금리를 받지 못해 계산하지 않았습니다")
    elif end:
        T = engine.yf(dt.date.fromisoformat(c["issue"]), dt.date.fromisoformat(end))
        out["rf_T"] = {"T": T, "rate": screen._par(engine.RF_TENORS, c["rf"], T)}
    if c["rf"] and c.get("rf_miss"):
        keep.append(f"그날 한국은행 자료가 없는 만기({' · '.join(_yr(t) for t in c['rf_miss'])})는 빼고 앞뒤 만기 사이를 직선으로 이었습니다")
    price_it(out, f, loan.get("max"), {})
    return out


def market_fact(c):
    """시장 환경 — 발행일에 알 수 있던 숫자만. 사업 이름과 매출 비중은 사업보고서에서."""
    kind, parts, hd = _parts_of(c["seg"])
    miss, rows, m = [], [], c["mkt"] or []
    if not parts:
        miss.append("사업별 매출을 읽지 못했습니다: " + ((c["seg"] or {}).get("why") or "사업보고서 주석에서 매출과 합이 맞는 표를 찾지 못함"))
    if not m:
        miss.append("시장 지수와 금리를 받지 못했습니다")
    for r in m:
        if r.get("why"):
            miss.append(f"{r['name']}: {r['why']}")
            continue
        p = r["unit"] == "%"
        rows.append(_row(r["name"], f"{_num(r['old'])} → {_num(r['now'])}" + (f"% ({r['now'] - r['old']:+.2f}%p)" if p else f" ({r['chg']:+.1f}%)"), f"{r['d_old']} → {r['d_now']} · {r['src']}"))
    return {"rows": rows, "biz": [{"name": n, "share": s} for n, s, _ in parts[:3]], "kind": kind and segment.KIND[kind], "note": f"사업보고서 주석 {hd['no']}. {hd['title']}" if hd else "",
            "ev": _parts_ev(c, parts[:3], hd) if hd else None, "index": {r["key"]: r.get("chg") for r in m if r.get("key")}, "miss": miss}


_OUTLOOK, _FACILITY = re.compile(r"영업실적\s*등에\s*대한\s*전망"), re.compile(r"신규\s*시설\s*투자")


_PAID = (("CB", r"전환사채"), ("BW", r"신주인수권부\s*사채"), ("EB", r"교환사채"), ("RI", r"유상\s*증자"))


def paid_report(p):
    """'증권 발행결과' 공시의 글 → {kind, tm, amount, pay} (실제로 들어온 금액과 날). 양식이 다르면 None."""
    m = re.search(r"1\.\s*증권의\s*종류\s*(.+?)\s*2\.\s*발행\s*방법\s*(.+?)\s*3\.\s*발행\s*내역.*?실제\s*발행\s*금액\s*\(원\)\s*([\d,]+)\s*납입일\s*" + dart.DATE, p or "", re.S)
    kind = m and next((k for k, w in _PAID if re.search(w, m.group(1) + " " + m.group(2))), None)
    if not kind:
        return None
    tm = re.search(r"제\s*(\d+)\s*회", m.group(1)) if kind != "RI" else None
    return {"kind": kind, "tm": tm and tm.group(1), "amount": dart.num(m.group(3)), "pay": dart.kdate(m.group(4))}


def _paid_for(c, kind, tm, amount, pay):
    """그 조달의 발행결과 공시 — 사채는 회차로, 유상증자는 납입일(사흘 안)과 금액(0.5% 안)으로 잇는다."""
    near = lambda a, b: a and b and abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days) <= 3
    for p in c.get("paid") or []:
        if p["kind"] == kind and (str(p["tm"]) == str(tm) if kind != "RI" else near(p["pay"], pay) and amount and abs(p["amount"] - amount) <= amount * 0.005):
            return p
    return None


def promise(c):
    """회사가 한 약속 → [{id, kind, date, what, done, auto, why, ev}]. 자동 표시는 공시의 표와 날짜로 알 수 있는 것만 하고, 나머지는 비워 둔다."""
    rows, miss, u = [], [], c["uses"] or {}
    groups = funds.table_groups(u.get("rows") or [])
    for g in groups:
        st, left, diff = funds.table_state(g, u.get("base"), funds._foot_for(u, g["where"]))
        vague = list(dict.fromkeys(t for t in (funds._vague(r) for r in g["rows"]) if t))
        rows.append({"id": f"use|{g['where']}|{_gname(g)}|{g['pay']}", "kind": "자금 사용", "date": g["pay"], "what": f"{_gname(g)} {_won(g['plan'])}", "done": _spent(g), "auto": {"ok": "지킴", "diff": "어김"}.get(st),
                     "why": " · ".join(diff + vague + ([f"남은 돈 {_won(left)}"] if left else [])), "ev": funds._row_ev(c.get("urep") or c["rep"], g["rows"][0])})
    seen = [{"kind": g["kind"], "tm_no": g["seq_no"], "pay": g["pay"], "decided": g["pay"], "amount": g["plan"]} for g in groups]
    for r in c["raises"]:
        was, now = (r["pays"] or [None])[0], r["pay"]
        auto, why = None, "납입됐는지 공시에서 확인하지 못함"
        p = _paid_for(c, r["kind"], r["tm_no"], r["amount"], now)
        if p:
            days = (dt.date.fromisoformat(p["pay"]) - dt.date.fromisoformat(was)).days if was else 0
            auto, why = "어김" if days > 0 else "지킴", f"{p['title']} ({p['date']}): {p['pay']}에 {_won(p['amount'])} 납입" + (f" · 처음 적은 날보다 {days:,}일 늦춤" if days > 0 else "")
        elif r.get("dead"):
            auto, why = "어김", "철회 · 부결"
        elif was and now and now > was:
            auto, why = "어김", f"납입일을 {len(r['pays']) - 1}번 바꿈 ({(dt.date.fromisoformat(now) - dt.date.fromisoformat(was)).days:,}일 늦춤)"
        elif now and funds.match_group({"kind": r["kind"], "seq_no": r["tm_no"], "pay": now, "plan": r["amount"] or 0}, seen):
            auto, why = "지킴", "정기보고서의 자금 사용내역에 같은 납입이 있음"
        rows.append({"id": f"pay|{r['rc']}", "kind": "납입 일정", "date": r["first"], "what": f"{r['name']} {_won(r['amount'])} · 처음 납입일 {was or '-'}", "done": f"마지막에 적힌 납입일 {now or '-'}", "auto": auto, "why": why,
                     "ev": _ev(r["rc"], f"{r['doc']} ({r['filed']})", _mark("납입일", r["pay_raw"]) if r.get("pay_raw") else None)})
    d0, face = c["deal"].get("first") or {}, dart.num(c["raw"].get("bd_fta"))
    if d0 and d0.get("rc") != c["deal"]["rc"]:
        diff = [f"발행액 {_won(d0['amount'])} → {_won(face)}"] if d0.get("amount") and face and abs(d0["amount"] - face) > 1 else []
        diff += [f"납입일 {d0['pay']} → {c['issue']}"] if d0.get("pay") and d0["pay"] != c["issue"] else []
        p = _paid_for(c, c["kind"], c["tm"], face, c["issue"])
        rows.append({"id": f"this|{c['deal']['rc']}", "kind": "이번 회차", "date": d0["date"], "what": f"처음 공시 {d0['date']}", "done": " · ".join(diff) or "발행액과 납입일은 그대로", "auto": None,
                     "why": "이번 발행을 처음 공시한 뒤 바뀐 것" + (f" · {p['title']} ({p['date']}): {_won(p['amount'])} 납입" if p else ""), "ev": _dev(c)})
    for pat, kind, say in ((_OUTLOOK, "실적 전망", "전망한 숫자를 뒤의 실적과 견주지는 않습니다 — 지킴 · 어김을 세지 않는 약속"), (_FACILITY, "시설투자", "투자를 마쳤는지는 뒤의 공시로 가리지 않습니다 — 지킴 · 어김을 세지 않는 약속")):
        for d in _filings(c, pat)[:6]:
            rows.append({"id": f"say|{d['rcept_no']}", "kind": kind, "date": dart._iso(d["rcept_dt"]), "what": _nm(d), "done": "", "auto": None, "why": say, "ev": _ev(d["rcept_no"], listing._title(d))})
    if not u.get("found"):
        miss.append("정기보고서에서 자금 사용내역 표를 찾지 못했습니다")
    return {"rows": rows, "miss": miss}


def collect_safe(name, fn, c):
    """한 칸이 깨져도 나머지는 모은다 — 까닭을 적어 둔다. 발행일 뒤 공시를 읽으려 한 것만은 그대로 멈춘다."""
    try:
        return fn(c)
    except dart.AfterAsOf:
        raise
    except Exception as ex:
        return {"rows": [], "miss": [f"읽지 못함 ({type(ex).__name__}: {dart.scrub(str(ex))[:160]})"]}


_FROM_REP = re.compile(r"정기보고서|사업보고서|주석|재무상태표|감사의견|내부회계|이자비용")


def facts(c):
    fns = {str(i): globals()[f"item{i}"] for i in range(1, 13)}
    got = {k: collect_safe(k, fn, c) for k, fn in {**fns, "value": value_fact, "market": market_fact, "promise": promise}.items()}
    if not c.get("rep") and not c.get("ann"):
        for v in got.values():
            v["miss"] = [m for m in v["miss"] if not _FROM_REP.search(m)]
        got["1"]["miss"].insert(0, f"발행일({c['issue']}) 앞에 낸 정기보고서(사업·반기·분기)가 DART에 없습니다 — 재무 · 감사의견 · 주석 · 최대주주 · "
                                   "자금 사용내역 · 사업별 매출처럼 보고서에서 읽는 칸은 비어 있습니다")
    return got


_CB = dart._DECIDE["CB"]
_CODE = re.compile(r"[A-Za-z0-9^=.\-]{2,15}")
_UA = {"User-Agent": "Mozilla/5.0"}


def _pages(**k):
    """주요사항보고서 목록 (모든 쪽)."""
    rows, page = [], 1
    while True:
        j = dart._json("list.json", pblntf_ty="B", page_no=page, page_count=100, **k)
        rows += j.get("list") or []
        if page >= min(int(j.get("total_page") or 1), 60):
            return rows
        page += 1


def run_of(vers, rc):
    """그 공시가 든 발행 건 — 같은 회차의 판들을 접수 순서로 놓고, 제목에 [정정]이 없는 새 결정마다 끊는다."""
    xs = sorted(vers, key=lambda v: v["rc"])
    me = next((v for v in xs if v["rc"] == rc), None)
    if not me:
        raise ValueError("그 발행결정 공시를 회사의 공시 목록에서 찾지 못했습니다.")
    runs = []
    for v in xs:
        if (v["kind"], v["tm"]) == (me["kind"], me["tm"]):
            if not runs or not v["title"].lstrip().startswith("["):
                runs.append([])
            runs[-1].append(v)
    return next(r for r in runs if me in r)


def versions(rc):
    """고른 발행결정과 같은 발행 건의 판들 → (회사 코드, 판들). 납입이 오래 미뤄지는 일이 있어 앞뒤 400일을 본다."""
    if not re.fullmatch(r"\d{14}", str(rc or "")):
        raise ValueError("접수번호 형식이 올바르지 않습니다.")
    corp, day = dart.decision_raw(rc, "CB")["corp_code"], dt.date.fromisoformat(dart._iso(rc[:8]))
    if not corp:
        raise ValueError("발행결정 원문에서 회사를 읽지 못했습니다.")
    a, b = day - dt.timedelta(days=400), min(dt.date.today(), day + dt.timedelta(days=400))
    out = []
    for d in _pages(corp_code=corp, bgn_de=a.strftime("%Y%m%d"), end_de=b.strftime("%Y%m%d")):
        if _CB.search(d["report_nm"]) and dart.own(d["report_nm"]) and not dart.attach_only(d["report_nm"]):
            raw = dart.decision_raw(d["rcept_no"], "CB")
            out.append({"rc": d["rcept_no"], "date": dart._iso(d["rcept_dt"]), "title": _nm(d), "kind": "CB", "tm": re.sub(r"\D", "", raw.get("bd_tm") or ""), "pay": dart.kdate(raw.get("pymd")),
                        "amount": dart.num(raw.get("bd_fta")), "raw": raw})
    return corp, run_of(out, rc)


def month(ym, skip=0, n=15):
    """그 달에 처음 나온 전환사채 발행결정 — 접수 순서대로. 이름은 그때 공시에 적힌 이름이고, DART 목록의 지금 이름·시장 구분은 쓰지 않는다
    (상장폐지된 회사가 목록에서 티가 나면 결과를 미리 아는 셈이다)."""
    if not re.fullmatch(r"20\d\d-(?:0[1-9]|1[0-2])", str(ym or "")):
        raise ValueError("달은 2023-01처럼 적어 주세요.")
    a = dt.date.fromisoformat(ym + "-01")
    b = min(market.edate(a, 1) - dt.timedelta(days=1), dt.date.today())
    xs = sorted((d for d in _pages(bgn_de=a.strftime("%Y%m%d"), end_de=b.strftime("%Y%m%d"))
                 if _CB.search(d["report_nm"]) and dart.own(d["report_nm"]) and not _nm(d).startswith("[") and d.get("corp_cls") != "N"), key=lambda d: d["rcept_no"])
    rows = []
    for d in xs[skip:skip + n]:
        raw = dart.decision_raw(d["rcept_no"], "CB")
        rows.append({"rc": d["rcept_no"], "date": dart._iso(d["rcept_dt"]), "name": raw.get("corp_name"), "tm": raw.get("bd_tm"), "amount": dart.num(raw.get("bd_fta")), "method": raw.get("bdis_mthn"),
                     "pay": dart.kdate(raw.get("pymd"))})
    return {"ym": ym, "n": len(xs), "skip": skip, "rows": rows}


def deals(corp):
    """회사 하나의 전환사채 발행결정 (최신순)."""
    if not re.fullmatch(r"\d{8}", str(corp or "")):
        raise ValueError("회사 코드 형식이 올바르지 않습니다.")
    return {"rows": [{"rc": r["rcept_no"], "tm": r["bd_tm"], "decided": dart.kdate(r["bddd"]), "amount": dart.num(r["bd_fta"]), "pay": dart.kdate((r["raw"] or {}).get("pymd"))}
                     for r in dart.cb_list(corp) if r["kind"] == "CB"]}


def market_of(x, now):
    """그때 상장된 시장 — 사업보고서의 '주권상장 여부' 칸에 시장 이름이 적혀 있으면 그것, 없으면 지금의 구분(상장 중일 때만). 모르면 None."""
    for t in O._TABLE.findall(x or "")[:80]:
        s = notes._cell(t)
        if re.search(r"주권\s*상장\s*\(", s):
            m = re.search(r"(코스닥)|(유가증권|코스피)|(코넥스)", s)
            if m:
                return "KYN"[m.lastindex - 1]
            break
    return now if now in ("Y", "K", "N") else None


def _naver(code, until, since=None):
    """네이버 일별 [(날짜, 종가, 거래량)] 최신순과 이름. 병합·분할이 있으면 종가만 소급되고 거래량은 그날 숫자 그대로다.

    네이버는 오늘부터 거꾸로 몇 거래일만 준다 — since가 있으면 그날까지 닿게 센다."""
    back = max(0, (dt.date.today() - dt.date.fromisoformat(min(until, since or until))).days)
    r = requests.get(market.NAVER, params={"symbol": code, "timeframe": "day", "count": back * 5 // 7 + 400, "requestType": 0}, headers=_UA, timeout=40)
    r.raise_for_status()
    rows = sorted(((f"{a[:4]}-{a[4:6]}-{a[6:]}", float(p), float(v)) for a, p, v in re.findall(r'data="(\d{8})\|[^|]*\|[^|]*\|[^|]*\|([\d.]+)\|(\d+)"', r.text)), reverse=True)
    rows = [x for x in rows if x[0] <= until]
    if len(rows) < 30:
        raise RuntimeError("네이버 시세가 없습니다.")
    nm = re.search(r'\bname="([^"]*)"', r.text)
    return rows, nm and nm.group(1)


def _yahoo(symbol, until, since=None):
    end = dt.date.fromisoformat(until) + dt.timedelta(days=1)
    start = min(market.edate(end, -60), dt.date.fromisoformat(since or until) - dt.timedelta(days=30))
    stamp = lambda d: int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp())
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol)}", params={"period1": stamp(start), "period2": stamp(end), "interval": "1d"}, headers=_UA, timeout=40)
    r.raise_for_status()
    res = ((r.json().get("chart") or {}).get("result") or [None])[0]
    if not res:
        raise RuntimeError("야후 파이낸스에 시세가 없습니다.")
    return market.chart_rows(res, until), (res.get("meta") or {}).get("shortName")


def closes(code, until, since=None):
    """지수·종목 코드 → ([(날짜, 종가, …)] 최신순, 이름). 여섯 자리와 KOSPI·KOSDAQ은 네이버, 나머지는 야후. since까지는 꼭 닿게 받는다."""
    if not _CODE.fullmatch(str(code or "")):
        raise ValueError("지수 코드는 영문·숫자로 적어 주세요 (예: 091160, KOSDAQ, ^GSPC).")
    return screen._memo(("inv_px", code, until, since), lambda: (_naver if code in ("KOSPI", "KOSDAQ") or re.fullmatch(r"\d[0-9A-Z]{5}", code) else _yahoo)(code, until, since), ttl=3600)


def _at(rows, day):
    """그날(쉬는 날이면 바로 앞)의 값."""
    x = next((r for r in rows if r[0] <= day), None)
    if not x:
        raise RuntimeError(f"{day} 앞의 시세가 없습니다.")
    return x


def index_change(code, start, end):
    """두 날 사이의 등락률 (%)."""
    rows, name = closes(code, end, start)
    a, b = _at(rows, start), _at(rows, end)
    return {"code": code, "label": name or code, "old": a[1], "now": b[1], "d_old": a[0], "d_now": b[0], "chg": (b[1] / a[1] - 1) * 100}


ABROAD = ("^GSPC", "미국 S&P 500")
_RATES = (("010200000", "국고채 3년"), ("010300000", "회사채 AA- 3년"), ("010320000", "회사채 BBB- 3년"))


def market_env(issue, close=None, rate=None):
    """지수와 금리의 12개월 변화 → [{name, key, unit, old, now, d_old, d_now, chg, src} 또는 {name, why}]. 해외 지수는 발행일 전날까지 (그날 장은 한국의 밤에 끝난다)."""
    close, rate, past, out = close or (lambda code, day: closes(code, day)[0]), rate or pubrate._item, market.edate(issue, -12).isoformat(), []
    eve = (dt.date.fromisoformat(issue) - dt.timedelta(days=1)).isoformat()
    for key, name, end, src in (("KOSPI", "코스피", issue, "네이버"), ("KOSDAQ", "코스닥", issue, "네이버"), (ABROAD[0], ABROAD[1], eve, "야후 파이낸스")):
        try:
            rows = close(key, end)
            a, b = _at(rows, past), _at(rows, end)
            out.append({"name": name, "key": key, "unit": "", "old": a[1], "now": b[1], "d_old": a[0], "d_now": b[0], "chg": (b[1] / a[1] - 1) * 100, "src": src})
        except Exception as ex:
            out.append({"name": name, "why": f"받지 못함 ({dart.scrub(str(ex))[:80]})"})
    got = {}
    for code, name in _RATES:
        try:
            (d0, v0), (d1, v1) = rate(code, past), rate(code, issue)
            got[name] = r = {"name": name, "unit": "%", "old": v0, "now": v1, "d_old": dart._iso(d0), "d_now": dart._iso(d1), "src": "한국은행"}
            out.append(r)
        except Exception as ex:
            out.append({"name": name, "why": f"받지 못함 ({dart.scrub(str(ex))[:80]})"})
    base = got.get("국고채 3년")
    for name in ("회사채 AA- 3년", "회사채 BBB- 3년"):
        if base and name in got:
            out.append({**got[name], "name": f"{name} − 국고채 3년", "old": got[name]["old"] - base["old"], "now": got[name]["now"] - base["now"]})
    return out


def then_px(rows, acts, issue, today=None):
    """네이버 시세 → 발행일의 주식 단위로 맞춘 [(날짜, 종가, 거래량)]. 종가는 오늘까지의 병합·분할로 소급돼 있고 거래량은 그날 단위다."""
    k0 = dart.price_divisor_after(acts, issue, today)[0]
    return [(d, p / k0, v * k0 / dart.price_divisor_after(acts, d, today)[0]) for d, p, v in rows]


def _yr(t):
    return "91일" if t == 0.25 else f"{t:g}년"


def rf_curve(day):
    """그날 한국은행 금리 → (Rf 16칸, 그날 자료가 없어 뺀 만기들). 빈 만기는 빼고 앞뒤 만기 사이를 직선으로 잇는다 — 곡선 칸 사이를 잇는 방식 그대로.
    곡선 끝(91일 · 30년)이 비면 잇지 않고 멈춘다. 연결이 끊긴 것(OSError)은 자료 없음으로 보지 않는다."""
    pts, miss = [], []
    for t, code in pubrate.RF_ITEMS:
        try:
            pts.append((t, pubrate._item(code, day)[1]))
        except RuntimeError:
            miss.append(t)
    ends = {pubrate.RF_ITEMS[0][0], pubrate.RF_ITEMS[-1][0]}
    if miss and (ends & set(miss) or len(pts) < 2):
        raise RuntimeError(f"그날 한국은행 금리 자료가 곡선 끝 만기({' · '.join(_yr(t) for t in miss)})에 없어 곡선을 만들지 않았습니다.")
    return [round(engine._interp(pts, t), 4) for t in engine.RF_TENORS], miss


def listed_then(stock, mk):
    """지금 종목 코드와 그때 시장(발행일 앞 사업보고서의 '주권상장 여부') → (다룰지, 알림). 코스피 · 코스닥 회사의 전환사채만 다룬다.
    지금 종목 코드가 없어도(상장폐지) 그때 코스피 · 코스닥 회사였으면 다룬다 — 살아남은 회사만 보면 성적이 부풀려진다."""
    if mk == "N":
        return False, "발행 때 코넥스 회사입니다 — 코스피 · 코스닥 회사의 전환사채만 다룹니다."
    if mk in ("Y", "K"):
        return True, None if stock else "지금 종목 코드가 없습니다(상장폐지된 회사일 수 있음) — 주가 · 시가총액처럼 시세로 재는 칸은 비어 있습니다."
    if stock:
        return True, None
    return False, "발행 때 코스피 · 코스닥 회사였는지 확인하지 못했습니다 — 발행일 앞 사업보고서에 '주권상장 여부' 칸이 없고 지금 종목 코드도 없습니다."


def gather(rc):
    """발행결정 하나 → 새 기록에 넣을 {corp, deal, facts, terms, loan, errs}. 근거 자료는 모두 발행일까지 접수된 것만 본다."""
    corp, run = versions(rc)
    use, first = pick(run)
    raw, issue = use["raw"], use["pay"]
    if not issue:
        raise ValueError("발행결정에서 납입일을 읽지 못했습니다.")
    if issue > dt.date.today().isoformat():
        raise ValueError(f"아직 납입 전인 발행입니다 (납입일 {issue}) — 납입된 뒤에 고르세요.")
    co, errs = dart.company(corp), []
    stock = (co.get("stock_code") or "").strip()

    def get(name, fn, none=None):
        try:
            return fn()
        except dart.AfterAsOf:
            raise
        except Exception as ex:
            errs.append(f"{name}: {dart.scrub(str(ex))[:160]}")
            return none

    with dart.asof(issue):
        items = dart.disclosures(corp)
        reps = balance.reports(corp, items)
        rep, ann = reps[0] if reps else None, next((r for r in reps if r["type"] == "사업보고서"), None)
        ax = get("사업보고서", lambda: dart.document_xml(ann["rcept_no"]), "") if ann else ""
    mk, memo = market_of(ax, co.get("corp_cls")), []
    go, note = listed_then(stock, mk)
    if not go:
        raise ValueError(note)
    if note:
        errs.append(note)
    with dart.asof(issue, market=mk):
        rx = (ax if rep == ann else get("정기보고서", lambda: dart.document_xml(rep["rcept_no"]), "")) if rep else ""
        since, names = listing._add_year(issue, -3), {d["rcept_no"]: d["report_nm"] for d in items}
        urep, uses = get("자금 사용내역", lambda: funds.report_table(items, memo), (None, None))
        raises = get("지난 조달", lambda: funds.bond_raises(corp, since, memo, names) + funds.rights_raises(items, since, memo), [])
        raises = [r for r in raises if not (r["kind"] == "CB" and str(r["tm_no"]) == use["tm"] and r["first"] >= first["date"])]
        for r in raises:
            r["dead"] = funds._cancelled(r)
        since3 = since.replace("-", "")
        paid = [{**p, "rc": d["rcept_no"], "title": _nm(d), "date": dart._iso(d["rcept_dt"])} for d in items if d["rcept_dt"] >= since3 and re.search(r"발행\s*결과", _nm(d))
                for p in [get("발행결과 공시", lambda d=d: paid_report(dart.plain(d["rcept_no"])))] if p][:20]
        said = [{"d": d, "t": m.group(1)} for d in items if d["rcept_dt"] >= since3 and re.match(r"투자판단\s*관련\s*주요\s*경영\s*사항", _nm(d))
                for m in [re.search(r"1\.\s*제목\s*(.+?)\s*2\.\s*주요\s*내용", get("주요경영사항 공시", lambda d=d: dart.plain(d["rcept_no"]), "") or "")] if m][:12]
        loans = [(r, get("차입이자율", lambda t=t: own_loans(t), {"n": 0})) for r, t in ((rep, rx), (ann, ax)) if r]
        rf, rf_miss = get("무위험이자율", lambda: rf_curve(issue), (None, []))
        lrep, loan = next(((x, q) for x, q in loans if q["n"]), (rep, {"n": 0}))
        title = f"전환사채권발행결정{' 정정' if use['title'].startswith('[') else ''} ({use['date']})"
        c = {"corp": corp, "stock": stock, "issue": issue, "market": mk, "kind": "CB", "tm": use["tm"], "raw": raw, "dx": dart.document_xml(use["rc"]), "f": dart.parse_cb(raw, "CB"),
             "deal": {"rc": use["rc"], "title": title, "first": {k: first[k] for k in ("rc", "date", "amount", "pay")}}, "rep": rep, "ann": ann, "rx": rx, "ax": ax, "items": items,
             "srep": get("재무제표", lambda: O.statements(rx), {}), "sann": get("사업보고서 재무제표", lambda: O.statements(ax), {}), "quarter": get("분기 손익", lambda: quarter(rx), {}) if rep != ann else {},
             "sheet": get("재무상태표", lambda: repay.sheet_of(balance.balance_tables(rep["rcept_no"]))) if rep else None, "interest": get("이자비용", lambda: O.interest(ax), {}) if ax else {},
             "listing": get("상장 유지 점검", lambda: listing.check(corp, issue)) if mk == "K" else None, "loan": loan, "lrep": lrep,
             "out": get("미상환 사채 표", lambda: balance.outstanding(rep["rcept_no"]), []) if rep else [], "uses": uses, "urep": urep, "raises": raises, "paid": paid, "said": said, "seg": get("부문별 매출", lambda: segment.read(ax)) if ax else None,
             "px": get("주가", lambda: then_px(_naver(stock, issue)[0], dart.actions_now(corp), issue), []) if stock else [], "mkt": get("시장 환경", lambda: market_env(issue)), "rf": rf, "rf_miss": rf_miss}
        got = facts(c)
        got["measure"] = measure(c)
    val = lambda k: (c["f"].get(k) or {}).get("value")
    cut = dart.cut_note(items)
    return {"corp": {"code": corp, "name": raw.get("corp_name"), "stock": stock, "market": mk}, "facts": got, "terms": {k: v for k, v in c["f"].items()}, "loan": loan.get("max"), "errs": errs + ([cut] if cut else []) + memo,
            "deal": {"kind": "CB", "tm": use["tm"], "issue": issue, "rc": use["rc"], "date": use["date"], "title": title, "first": c["deal"]["first"], "n": len([v for v in run if v["date"] <= issue]), "face": dart.num(raw.get("bd_fta")),
                     "price": val("최초전환가격"), "conv": [val("전환초일"), val("전환말일")], "maturity": val("만기일"), "method": raw.get("bdis_mthn")},
            "reports": [{"rc": r["rcept_no"], "t": r["report_nm"], "period": r["period"]} for r in (rep, ann) if r]}


_UNPAID = re.compile(r"사채\s*원리금\s*미지급|회생절차\s*개시|파산\s*(?:신청|선고)")
_UNDO = re.compile(r"기각|취하|해소|철회")
_BIG = re.compile(r"원리금\s*미지급|기한\s*이익|주식\s*병합|감자\s*결정|회생|파산|상장\s*폐지|매매\s*거래\s*정지|최대주주\s*변경")


def outcome(d, hist, table, px, items, today, idx):
    """발행 뒤에 일어난 일. px = [(날짜, 발행일 단위 종가, 그날 단위 종가)], idx = {KOSPI·KOSDAQ: 같은 기간 등락률 %}."""
    deal, after_ = d["deal"], lambda day: day > d["deal"]["issue"]
    issue, face, conv = deal["issue"], deal["face"], deal.get("conv") or [None, None]
    f = flow(face, [h for h in hist if (h["date"] or "") >= issue], table, issue)
    strikes = [(issue, deal["price"])] + [(h["date"], h["after"]) for h in hist if h["type"] == "refix" and h.get("after") and (h["date"] or "") >= issue]
    hit = touched([(p[0], p[2]) for p in px], strikes, conv[0] or issue, min(conv[1] or deal.get("maturity") or today, today))
    later = [x for x in items if after_(dart._iso(x["rcept_dt"])) and not _nm(x).startswith("[") and (_BIG.search(_nm(x)) or listing.classify(x["report_nm"])) and dart.own(x["report_nm"])]
    mat = deal.get("maturity")

    def bad(x):
        """나쁨의 근거인가 → unpaid(이 회차 원리금 미지급 — 만기 뒤에도) · fail(만기 전 회생 · 파산) · late(만기 뒤 회생 · 파산 — 세지 않음) · None."""
        nm = _nm(x)
        if not _UNPAID.search(nm) or _UNDO.search(nm) or not x.get("mine", True):
            return None
        if "원리금" in nm:
            return "unpaid"
        return "late" if mat and dart._iso(x["rcept_dt"]) > mat else "fail"
    ks = {x["rcept_no"]: bad(x) for x in later}
    unpaid = [x for x in later if ks[x["rcept_no"]] in ("unpaid", "fail")]
    left = f["left"] + f["gap"]
    stuck = bool(table and table.get("seen") and mat and table["date"] > mat and (table.get("balance") or 0) > face * 0.001)
    end = min(deal.get("maturity") or today, today)
    a = next((p for p in sorted(px, reverse=True) if p[0] <= issue), None) or (min(px) if px else None)
    b = next((p for p in sorted(px, reverse=True) if p[0] <= end), None)
    ret = (b[1] / a[1] - 1) * 100 if a and b and b[0] > a[0] else None
    mkt = (idx or {}).get({"K": "KOSDAQ", "Y": "KOSPI"}.get(d["corp"].get("market")))
    return {"flow": f, "touched": hit, "strikes": strikes, "loss": True if unpaid and left > face * 0.001 else False if f["left"] <= face * 0.001 else None, "table": table, "stuck": stuck,
            "events": [{"date": dart._iso(x["rcept_dt"]), "title": _nm(x), "rc": x["rcept_no"], "unpaid": ks[x["rcept_no"]] in ("unpaid", "fail"), "late": ks[x["rcept_no"]] == "late"}
                       for x in sorted(later, key=lambda x: x["rcept_no"])][:40],
            "period": [a[0], b[0]] if ret is not None else None, "ret": ret, "idx": idx or {}, "mkt": mkt, "own": ret - mkt if ret is not None and mkt is not None else None, "at": today}


def series_in(rc, deal):
    """정기보고서 하나의 미상환 전환사채 표에서 이 회차 → {seen, balance(원)} (못 읽은 칸이면 balance None과 why) · 표가 없으면 None.
    표에 다른 회차만 있거나 '-'뿐이면 이 회차는 다 없어진 것(잔액 0)으로 본다 — 표 자체가 없으면 0으로 보지 않는다.
    번호가 같아도 표의 발행일이 31일 넘게 다르면 다른 사채로 본다."""
    kind = deal.get("kind") or "CB"
    seq = re.sub(r"\D", "", str(deal.get("tm") or "")).lstrip("0")
    rows = [r for r in balance.outstanding(rc) if r["kind"] == kind and r["seq"] == seq and balance._days(r.get("issue") or "", deal["issue"]) <= 31]
    if rows:
        if any(r.get("unread") for r in rows):
            return {"seen": True, "balance": None, "why": "잔액 칸을 읽지 못했습니다"}
        if any(r["balance"] for r in rows) and not all(r.get("unit") for r in rows):
            return {"seen": True, "balance": None, "why": "표에 금액 단위 글이 없어 원으로 바꾸지 못했습니다"}
        return {"seen": True, "balance": float(sum(r["balance"] for r in rows))}
    there = any(c.get("code") == f"{kind}_SEQ" for t in notes.xml_tables(rc) for r in t["rows"] for c in r)
    return {"seen": False, "balance": 0.0} if there else None


def balance_after(deal, reps, read, last, today):
    """이 회차 잔액을 볼 정기보고서를 골라 읽는다 → {seen, balance, date, rc, title (, why)} 또는 None. reps = balance.reports (최신순), read(rc) = series_in.
    만기가 지났으면 만기 뒤 첫 보고서, 거기 미상환 표가 없으면 마지막 공시(last) 뒤 · 만기 전의 마지막 보고서.
    만기 전이면 마지막 공시 뒤의 가장 최근 보고서, 표가 없으면 그 앞 하나. 마지막 공시 앞의 보고서는 보지 않는다 — 보고서는 두 개까지만 (하나에 DART 1회)."""
    mat, since = deal.get("maturity"), max(last or "", deal["issue"])
    if mat and mat < today:
        pool = sorted((r for r in reps if r["period"] > mat), key=lambda r: r["period"])[:1] + \
            sorted((r for r in reps if since < r["period"] <= mat), key=lambda r: r["period"], reverse=True)[:1]
    else:
        pool = [r for r in reps if r["period"] > since]
    for rep in pool[:2]:
        got = read(rep["rcept_no"])
        if got is not None:
            return {**got, "date": rep["period"], "rc": rep["rcept_no"], "title": rep.get("report_nm")}
    return None


def fetch_outcome(d):
    """발행 뒤의 공시 · 주가 · 지수를 모아 outcome으로. 공시로 잔액이 남았을 때만 정기보고서 미상환 표를 본다."""
    code, deal, today = d["corp"]["code"], d["deal"], dt.date.today().isoformat()
    items = dart.disclosures(code, years=dt.date.today().year - int(deal["issue"][:4]) + 2)
    hist = dart.history(code, deal["tm"], deal["kind"], items)
    f0, table = flow(deal["face"], [h for h in hist if (h["date"] or "") >= deal["issue"]], None, deal["issue"]), None
    if f0["left"] > deal["face"] * 0.001:
        last = max([s["date"] or "" for s in f0["steps"]] + [deal["issue"]])
        table = balance_after(deal, balance.reports(code, items), lambda rc: series_in(rc, deal), last, today)
    for x in items:
        if _UNPAID.search(_nm(x)) and "원리금" in _nm(x):
            x["mine"] = bool(re.search(rf"제?\s*{deal['tm']}\s*회", dart.plain(x["rcept_no"])))
    acts = dart.corporate_actions(code, items)
    k0 = dart.price_divisor_after(acts, deal["issue"], today)[0]
    since, px_why = listing._add_year(deal["issue"], -1), None
    try:
        if not d["corp"].get("stock"):
            raise RuntimeError("종목 코드가 없어 시세를 받지 못했습니다.")
        got = _naver(d["corp"]["stock"], today, since)[0]
    except RuntimeError as ex:
        got, px_why = [], f"{ex} 상장폐지됐으면 시세가 남지 않을 수 있습니다."
    px = [(day, p / k0, p / dart.price_divisor_after(acts, day, today)[0]) for day, p, _ in got if day >= since]
    end = min(deal.get("maturity") or today, today, max(px)[0] if px else today)
    idx = {k: index_change(k, deal["issue"], end)["chg"] for k in ("KOSPI", "KOSDAQ")}
    return {**outcome(d, hist, table, px, items, today, idx), "table": table, "px_why": px_why}


SCORE_VER = 1
GATE_LOW = 3
MY = "내 기준"
_LAW = "외부감사법 제11조 ① (감사인 지정 사유, 시행 2025.4.1.)"
_KIS = "한국신용평가 「제조업 평가방법론(2026)」 2026.01.28 p.5"
_FSS = "금감원 보도자료 2025-02-24 「상장회사 결산시즌에 발생하는 불공정거래행위에 유의하세요!」"
_OK4 = [["==", "ok", 10, "여유"], ["==", "near", 5, "가까움"], ["==", "risk", 2, "위험"], ["==", "hit", 0, "걸림"]]
_ST4 = {b[1]: b[3] for b in _OK4}
_LS = (("rev", "매출액"), ("loss", "세전 계속사업손실"), ("erosion", "자본잠식률"), ("equity", "자기자본"), ("mcap", "시가총액"), ("price", "주가 (동전주)"),
       ("penalty", "불성실공시 벌점"), ("filing", "정기보고서 제출"))
_GROWTH = [[">=", 20, 10], [">=", 5, 7], [">=", -5, 5], [">=", -20, 3], ["else", None, 0, "-20% 미만"]]
_RUN3 = [["==", 0, 10], ["==", 1, 5], ["==", 2, 2], ["else", None, 0, "3년"]]


def _p(key, name, unit, bands, src=MY):
    return {"key": key, "name": name, "unit": unit, "bands": bands, "src": src}


def _cap(key, op, x, top, label, src=MY):
    return {"key": key, "op": op, "x": x, "max": top, "label": label, "src": src}


AUTO = {1: {
    "1": {"parts": [
        _p("cash_cover", "현금 ÷ 1년 안에 갚을 차입금", "배", [["==", "갚을 차입금 없음", 10], [">=", 2, 10], [">=", 1, 7], [">=", 0.5, 4], ["else", None, 1, "0.5배 미만"]]),
        _p("icr", "이자보상배율 (영업이익 ÷ 이자비용, 별도)", "배",
           [["==", "이자비용 없음", 10], ["==", "영업손실", 0], [">=", 6, 10], [">=", 3, 8], [">=", 1.5, 6], [">=", 1, 4], ["else", None, 2, "1배 미만"]],
           "1배 — 한국은행 금융안정보고서(2025.12) p.34 각주 53의 한계기업(이자보상배율 3년 연속 1 미만) · " + _LAW + " 6호 다목 / "
           "1.5 · 3 · 6배 — " + _KIS + " EBITDA/이자비용의 BB · BBB · A 경계를 빌림(그 표는 EBITDA 기준) / 점수는 내 기준"),
        _p("cfo_neg", "영업현금흐름이 0보다 작은 해 (최근 해부터 이어진, 별도)", "년", _RUN3, "3년 — " + _LAW + " 6호 나목(3개 사업연도 연속 0 미만) / 1 · 2년과 점수는 내 기준"),
        _p("debt_ratio", "부채비율 (부채총계 ÷ 자본총계)", "%",
           [["==", "완전자본잠식", 0], ["<=", 80, 10], ["<=", 120, 8], ["<=", 200, 6], ["<=", 300, 4], ["<=", 450, 2], ["else", None, 0, "450% 넘음"]],
           "80 · 120 · 200 · 300 · 450% — " + _KIS + " 부채비율의 AA · A · BBB · BB · B 경계, 자본총계가 0 이하이면 CCC(같은 방법론 p.14 주3) / 점수는 내 기준")],
          "caps": [_cap("going", "==", True, 2, "감사보고서에 계속기업 관련 중요한 불확실성")]},
    "2": {"parts": [_p(f"ls_{k}", f"{n} (④ 코스닥 요건)", "", _OK4, "코스닥시장 상장규정 — ④ 상장 유지 점검의 판정 그대로 / 점수는 내 기준") for k, n in _LS] + [
        _p("erosion_y", "자본잠식률 (유가증권시장)", "%", [["<=", 0, 10, "잠식 없음"], ["<", 50, 4], ["else", None, 0, "50% 이상"]],
           "50% — 한국거래소 유가증권시장 결산 안내(KIND 2026-02-02 공지) p.3: 자본잠식률 50% 이상이면 관리종목, 자본잠식률 = (자본금 − 자기자본) ÷ 자본금 / 점수는 내 기준"),
        _p("exch_bad", "최근 1년 거래소 조치 공시 (관리종목 · 불성실공시 · 실질심사처럼 ④가 빨간색으로 묶는 것)", "건", [["==", 0, 10], ["==", 1, 4], ["else", None, 0, "2건 이상"]])],
          "caps": [_cap("ls_worst", "==", "hit", 1, "④ 요건 하나가 이미 걸림"), _cap("ls_worst", "==", "risk", 3, "④ 요건 하나가 위험"),
                   _cap("ls_worst", "==", "near", 6, "④ 요건 하나가 가까움"),
                   _cap("erosion_y", ">=", 50, 1, "유가증권시장 자본잠식률 50% 이상", "50% — 한국거래소 유가증권시장 결산 안내(KIND 2026-02-02 공지) p.3 / 상한 1점은 내 기준")]},
    "3": {"parts": [
        _p("rev_growth", "매출 증가율 (최근 사업연도, 연결)", "%", _GROWTH),
        _p("op_neg", "영업손실이 이어진 해 (최근 해부터, 연결)", "년", _RUN3),
        _p("ytd_growth", "올해 누적 매출 증가율 (작년 같은 기간과)", "%", _GROWTH)]},
    "4": {"parts": [
        _p("opinion", "감사의견 (최근 사업연도, 별도 · 연결 가운데 나쁜 쪽)", "", [["==", "적정", 10], ["==", "한정", 2], ["else", None, 0, "부적정 · 의견거절"]]),
        _p("auditor_chg", "감사인이 바뀐 횟수 (감사의견 표의 3년과 올해)", "번", [["==", 0, 10], ["==", 1, 5], ["else", None, 2, "2번 이상"]]),
        _p("icfr", "내부회계관리제도 감사 · 검토 의견 (최근 사업연도)", "", [["==", "적정", 10], ["else", None, 0, "중요한 취약점 · 적정 아님"]]),
        _p("refile", "다시 내거나 늦춘 보고서 (3년)", "건", [["==", 0, 10], ["<=", 2, 6], ["<=", 5, 3], ["else", None, 0, "6건 이상"]],
           "내 기준 — 근거: " + _FSS + " p.3 (조사한 18개사 가운데 감사의견 비적정 9곳 · 감사보고서 제출 지연 6곳)")],
          "caps": [_cap("opinion", "!=", "적정", 0, "감사의견이 적정이 아님")]},
    "5": {"parts": [
        _p("grave_n", "횡령 · 배임 · 회생 · 파산 · 부도 · 지급정지 공시 (3년)", "건", [["==", 0, 10], ["else", None, 0, "1건 이상"]]),
        _p("offbook_n", "그 밖의 우발 공시 — 소송 · 가압류 · 채무보증 · 담보제공 · 금전대여 · 특수관계인 (3년)", "건", [["==", 0, 10], ["<=", 2, 6], ["<=", 5, 3], ["else", None, 0, "6건 이상"]])],
          "caps": [_cap("grave_n", ">=", 1, 1, "횡령 · 배임 · 회생 같은 공시가 있음")]},
    "6": {"parts": [
        _p("owner_rate", "최대주주와 특수관계인 지분율", "%", [[">=", 43.1, 10], [">=", 26.9, 6], [">=", 15, 3], ["else", None, 1, "15% 미만"]],
           "43.1 · 26.9% — " + _FSS + " p.4 (불공정거래가 있던 18개사의 최대주주 평균 지분율 26.9%, 다른 상장사 43.1%) / 15%와 점수는 내 기준"),
        _p("owner_chg", "최대주주변경 공시 (3년)", "건", [["==", 0, 10], ["==", 1, 5], ["else", None, 0, "2건 이상"]], "2건 — " + _LAW + " 11호(과거 3년간 최대주주 변경 2회 이상) / 1건과 점수는 내 기준"),
        _p("ceo_chg", "대표이사변경 공시 (3년)", "건", [["==", 0, 10], ["==", 1, 7], ["==", 2, 4], ["else", None, 0, "3건 이상"]], "3건 — " + _LAW + " 11호(과거 3년간 대표이사 교체 3회 이상) / 1 · 2건과 점수는 내 기준"),
        _p("pledge_n", "주식담보 공시 (3년)", "건", [["==", 0, 10], ["==", 1, 5], ["else", None, 2, "2건 이상"]])]},
    "7": {"parts": [
        _p("repay_share", "이번 돈 가운데 채무상환자금", "%", [["==", 0, 10], ["<=", 30, 7], ["<=", 60, 4], ["else", None, 1, "60% 넘음"]]),
        _p("mna_share", "이번 돈 가운데 타법인 증권 취득자금", "%", [["==", 0, 10], ["<=", 30, 6], ["<=", 60, 3], ["else", None, 1, "60% 넘음"]]),
        _p("promise_rate", "지난 약속을 지킨 비율 (확인된 것 3건 이상일 때)", "%", [[">=", 90, 10], [">=", 70, 6], [">=", 50, 3], ["else", None, 0, "50% 미만"]])]},
    "8": {"parts": [
        _p("v2p", "회사의 실제 차입이자율로 계산한 값 ÷ 발행액", "%", [[">=", 110, 10], [">=", 100, 7], [">=", 90, 4], ["else", None, 1, "90% 미만"]]),
        _p("put_m", "Put(조기상환청구권) 시작 — 발행 뒤", "개월", [["==", "Put 없음", 0], ["<=", 12, 10], ["<=", 24, 7], ["<=", 36, 3], ["else", None, 0, "36개월 넘음"]]),
        _p("call_pct", "Call(매도청구권) 한도", "%", [["==", "Call 없음", 10], ["<=", 30, 6], ["<=", 50, 3], ["else", None, 0, "50% 넘음"]]),
        _p("refix_floor", "리픽싱 하한 ÷ 최초 전환가", "%", [["==", "리픽싱 없음", 3], ["<=", 70, 10], ["<=", 80, 6], ["else", None, 3, "80% 넘음"]],
           "70% — 증권의 발행 및 공시 등에 관한 규정의 시가하락 조정 하한(금감원 보도자료 2023-07-25 p.2) / 점수는 내 기준")]},
    "9": {"parts": [_p("secured", "이 사채의 담보 · 보증", "", [["==", "있음", 10], ["==", "없음", 3]])]},
    "10": {"parts": [
        _p("fin_share", "금융회사(증권 · 운용 · 은행 · 보험 · 캐피탈 · 신탁)가 받은 비율", "%", [[">=", 50, 10], [">=", 20, 6], [">", 0, 3], ["else", None, 1, "없음"]]),
        _p("pool_share", "투자조합이 받은 비율", "%", [["==", 0, 10], ["<=", 30, 6], ["<=", 60, 3], ["else", None, 0, "60% 넘음"]],
           "내 기준 — 근거: 금감원 보도자료 2023-07-25 「사모CB 악용 불공정거래 기획조사 진행경과」 p.4 (조사 40건 가운데 27건이 투자조합 · 투자회사를 거쳐 인수)"),
        _p("rel_n", "회사 · 대주주와 관계가 적힌 투자자", "곳", [["==", 0, 10], ["else", None, 3, "1곳 이상"]])]},
    "11": {"parts": [
        _p("days_sell", "전환 주식을 다 팔 날 수 (전환 주식 ÷ 60거래일 하루 평균 거래량)", "일", [["<=", 5, 10], ["<=", 20, 7], ["<=", 60, 4], ["<=", 120, 2], ["else", None, 0, "120일 넘음"]]),
        _p("tv60", "하루 평균 거래대금 (60거래일)", "억원", [[">=", 10, 10], [">=", 3, 7], [">=", 1, 4], ["else", None, 1, "1억원 미만"]])]},
    "12": {"parts": [
        _p("dilution", "이번 것까지 전환될 수 있는 주식 ÷ 발행주식총수", "%", [["<=", 5, 10], ["<=", 10, 7], ["<=", 20, 4], ["<=", 30, 2], ["else", None, 0, "30% 넘음"]]),
        _p("prior_n", "먼저 나가 남은 회차 (발행결정의 미상환 표)", "개", [["==", 0, 10], ["==", 1, 6], ["==", 2, 3], ["else", None, 1, "3개 이상"]])]},
}}


def _isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _hit(op, v, x):
    """잰 값 v가 비교(op, 기준값 x)에 드는가. 참거짓은 숫자와 섞지 않는다 (True ≠ 1). 숫자 비교에 글이 오면 들지 않는다."""
    if op == "else":
        return True
    if op in ("==", "!="):
        same = isinstance(v, bool) == isinstance(x, bool) and v == x
        return same if op == "==" else not same
    if not (_isnum(v) and _isnum(x)):
        return False
    return {">=": v >= x, "<=": v <= x, "<": v < x, ">": v > x}[op]


def band_of(bands, v):
    """잰 값이 드는 첫 구간. 값이 없으면 None — 0점으로 메우지 않는다."""
    return None if v is None else next((b for b in bands if _hit(b[0], v, b[1])), None)


def band(bands, v):
    b = band_of(bands, v)
    return b[2] if b else None


def _n(x):
    return f"{int(x):,}" if float(x).is_integer() else re.sub(r"\.?0+$", "", f"{x:,.2f}")


def band_say(b, unit=""):
    """구간 → 화면 글 ('2배 이상' · '100% 이하' · '그 밖')."""
    op, x = b[0], b[1]
    if len(b) > 3 and b[3]:
        return b[3]
    if op == "else":
        return "그 밖"
    if isinstance(x, bool):
        return "있음" if x == (op == "==") else "없음"
    t = f"{_n(x)}{unit}" if _isnum(x) else str(x)
    return {">=": f"{t} 이상", "<=": f"{t} 이하", "<": f"{t} 미만", ">": f"{t} 초과", "==": t, "!=": f"{t} 아님"}[op]


def _half_up(x):
    return float(Decimal(str(x)).quantize(Decimal("0.1"), ROUND_HALF_UP))


def score_item(spec, m):
    """항목 하나 → {score: 0~10(소수 한 자리) | None, seen, need, parts, cap, caps, why}.
    해당 없는 잴 것은 세지 않는다. 잰 것이 셀 것의 절반이 안 되면 점수를 내지 않는다. 상한에 걸리면 그 상한까지만."""
    parts = []
    for p in spec["parts"]:
        x = m.get(p["key"]) or {"v": None, "why": "잰 값이 없습니다"}
        b = None if x.get("na") else band_of(p["bands"], x.get("v"))
        parts.append({"key": p["key"], "name": p["name"], "v": x.get("v"), "show": x.get("show"), "note": x.get("note"), "ev": x.get("ev"), "na": bool(x.get("na")),
                      "pt": b[2] if b else None, "band": band_say(b, p["unit"]) if b else None,
                      "why": None if b else (x.get("why") or ("해당 없음" if x.get("na") else "구간에 들지 않습니다"))})
    caps = []
    for k in spec.get("caps") or []:
        x = m.get(k["key"]) or {}
        caps.append({"label": k["label"], "max": k["max"], "src": k["src"], "hit": None if x.get("v") is None else _hit(k["op"], x["v"], k["x"]),
                     "na": bool(x.get("na")), "show": x.get("show"), "why": x.get("why")})
    need = [r for r in parts if not r["na"]]
    got = [r["pt"] for r in need if r["pt"] is not None]
    out = {"score": None, "seen": len(got), "need": len(need), "parts": parts, "cap": None, "caps": caps, "why": None}
    if not need:
        out["why"] = "잴 것이 모두 해당 없음"
    elif len(got) * 2 < len(need):
        out["why"] = f"잰 것이 {len(got)}/{len(need)}개로 절반이 안 됩니다"
    else:
        s = _half_up(sum(got) / len(got))
        top = min((c for c in caps if c["hit"]), key=lambda c: c["max"], default=None)
        if top and s > top["max"]:
            s, out["cap"] = float(top["max"]), top
        out["score"] = s
    return out


def _term(d, k):
    """조건 하나 → (공시가 말한 조건인가, 값). 옛 기록에 직접 넣어 둔 값(조건의 값 칸)이 먼저. 공시가 말했는데 못 읽은 칸은 (True, None) — holes()와 같은 셈."""
    fx = ((d.get("facts") or {}).get("value") or {}).get("fixed") or {}
    if k in fx:
        return True, fx[k]
    t = (d.get("terms") or {}).get(k)
    if not t:
        return False, None
    return t.get("value") is not None or t.get("conf") == "low", t.get("value")


def _v(v, show, note="", ev=None):
    return {"v": v, "show": show, "note": note, **({"ev": ev} if ev else {})}


def _no(why):
    return {"v": None, "why": why}


def _na(why):
    return {"v": None, "na": True, "why": why}


def _late(d):
    """점수를 매길 때 재는 것 — 약속(자동 표시) · 조건의 값 · 발행 조건."""
    f, out = d.get("facts") or {}, {}
    pr = promises((f.get("promise") or {}).get("rows") or [])
    out["promise_rate"] = (_v(pr["ratio"] * 100, _pct(pr["ratio"], 0), f"확인된 약속 {pr['seen']}건 가운데 {pr['kept']}건 지킴 (약속 칸의 자동 표시)")
                           if pr["ratio"] is not None else _no(f"지킴 · 어김으로 확인된 약속이 {pr['seen']}건 — 3건이 안 되면 비율을 내지 않습니다"))
    val = f.get("value") or {}
    w = val.get("worth")
    if w and w.get("at_loan") and w.get("face"):
        a = w["at_loan"]
        out["v2p"] = _v(a["total"] / w["face"] * 100, _pct(a["total"] / w["face"]), f"실제 이자율 연 {_n(a['rate'])}%로 계산한 값 {_won(a['total'])} ÷ 발행액 {_won(w['face'])} (조건의 값 칸)")
    elif w:
        out["v2p"] = _no("회사의 실제 차입이자율을 찾지 못해 그 이자율로 계산하지 않았습니다")
    else:
        out["v2p"] = _no("조건의 값을 계산하지 않았습니다" + (f" — 읽지 못한 조건: {' · '.join(val['holes'])}" if val.get("holes") else ""))
    issue = d["deal"]["issue"]
    on, put = _term(d, "Put초일")
    if not on:
        out["put_m"] = _v("Put 없음", "Put 없음", "발행결정에 조기상환청구권(Put) 조항이 없습니다")
    elif not put:
        out["put_m"] = _no("Put 시작일을 읽지 못했습니다")
    else:
        mo = dart.months_between(issue, put)
        out["put_m"] = _v(mo, f"{_n(round(mo, 1))}개월", f"발행 {issue} → Put 시작 {put}")
    on, _ = _term(d, "Call초일")
    lim = _term(d, "Call한도")[1]
    if not on or lim == 0:
        out["call_pct"] = _v("Call 없음", "Call 없음", "발행결정에 매도청구권(Call) 조항이 없거나 한도가 0")
    elif lim is None:
        out["call_pct"] = _no("Call 한도를 읽지 못했습니다")
    else:
        pc = lim * 100 if lim <= 1 else lim
        out["call_pct"] = _v(pc, f"{_n(pc)}%", "발행금액 가운데 회사 · 지정한 사람이 사 갈 수 있는 비율")
    how, low, k0 = _term(d, "상하향조정")[1], _term(d, "Refix최소")[1], _term(d, "최초전환가격")[1]
    if how == "일반":
        out["refix_floor"] = _v("리픽싱 없음", "시가하락 조정 없음", "발행결정에 주가가 내리면 전환가를 낮추는 조항이 없습니다")
    elif how in ("하", "상하") and low and k0:
        out["refix_floor"] = _v(low / k0 * 100, _pct(low / k0, 0), f"하한 {_n(low)}원 ÷ 최초 전환가 {_n(k0)}원" + (" · 주가가 오르면 다시 올리는 조항도 있음" if how == "상하" else ""))
    else:
        out["refix_floor"] = _no("리픽싱 조항이나 하한을 읽지 못했습니다")
    return out


def auto_score(d, ver=None):
    """기록 → {ver, items: {번호: score_item 결과}, low: 가장 낮은 두 항목, gate: 관문 항목 가운데 GATE_LOW 미만, why}."""
    ver = ver or SCORE_VER
    f = d.get("facts") or {}
    m = {**(f.get("measure") or {}), **_late(d)}
    items = {n: score_item(spec, m) for n, spec in AUTO[ver].items()}
    done = [n for n, x in items.items() if x["score"] is not None]
    return {"ver": ver, "items": items, "low": sorted(done, key=lambda n: (items[n]["score"], int(n)))[:2],
            "gate": [n for n in GATE if items[n]["score"] is not None and items[n]["score"] < GATE_LOW],
            "why": None if "measure" in f else "점수를 매기기 전에 모은 기록이라 잰 값이 없습니다"}


def rules_auto(ver=None):
    """화면의 기준표 — 잴 것마다 구간 글 · 점수 · 출처, 상한."""
    ver = ver or SCORE_VER
    return {"ver": ver, "gate_low": GATE_LOW, "gate": list(GATE),
            "items": {n: {"parts": [{**p, "say": [band_say(b, p["unit"]) for b in p["bands"]]} for p in s["parts"]],
                          "caps": [{**k, "say": f"{k['label']} → 최대 {_n(k['max'])}점"} for k in s.get("caps") or []]} for n, s in AUTO[ver].items()}}


_MEASURES = []


def _measure(*keys):
    def wrap(fn):
        _MEASURES.append((keys, fn))
        return fn
    return wrap


def measure(c):
    """점수에 쓸 값을 잰다 — 하나가 깨져도 나머지는 잰다. 못 잰 것은 까닭을 남긴다."""
    out = {}
    for keys, fn in _MEASURES:
        try:
            got = fn(c)
        except Exception as ex:
            got = {k: _no(f"재는 중에 멈췄습니다 ({type(ex).__name__})") for k in keys}
        out.update({k: got.get(k) or _no("잰 값이 없습니다") for k in keys})
    return out


def _rowof(c, key, first="S"):
    """사업보고서 재무제표의 한 줄 → (별도 · 연결, 줄). first 쪽이 먼저."""
    for b in (first, "SC".replace(first, "")):
        r = ((((c["sann"] or {}).get(b) or {}).get("rows")) or {}).get(key)
        if r and r.get("vals") and r["vals"][0] is not None:
            return b, r
    return None, None


@_measure("cash_cover")
def _m_cash(c):
    sh, rep = c["sheet"], c["rep"]
    if not sh:
        return {"cash_cover": _no("재무상태표를 읽지 못했습니다")}
    if not sh["cash"]:
        return {"cash_cover": _no("재무상태표에서 현금및현금성자산 줄을 찾지 못했습니다")}
    cash, owe = sum(x["v"] for x in sh["cash"] + sh["near"]), sum(x["v"] for x in sh["debt"] + (sh["mez"].get("유동") or []))
    where = f"{rep['period']} {sh['scope']} 재무상태표" if rep else "재무상태표"
    ev = _ev(rep["rcept_no"], _rtitle(rep, "재무상태표")) if rep else None
    if owe <= 0:
        return {"cash_cover": _v("갚을 차입금 없음", "1년 안 차입금 줄 없음", f"{where} · 현금과 단기금융상품 {_won(cash)}", ev)}
    return {"cash_cover": _v(cash / owe, f"{_n(round(cash / owe, 2))}배", f"현금과 단기금융상품 {_won(cash)} ÷ 1년 안 차입금(전환사채 등 포함) {_won(owe)} · {where}", ev)}


@_measure("icr")
def _m_icr(c):
    it, s = c["interest"] or {}, (c["sann"] or {}).get("S") or {}
    op = (s.get("rows") or {}).get("op") or {}
    if it.get("cur") is None:
        return {"icr": _no("이자비용: " + (it.get("why") or "사업보고서 별도 주석에서 읽지 못했습니다"))}
    if not op.get("vals") or op["vals"][0] is None or op.get("unit") is None:
        return {"icr": _no("사업보고서 별도 손익계산서에서 영업이익 줄을 읽지 못했습니다")}
    o, i = op["vals"][0], it["cur"]
    note = f"{(s.get('years') or [{}])[0].get('end', '')[:4]}년 별도 영업이익 {_won(o)} ÷ 이자비용 {_won(i)} (사업보고서)"
    if o <= 0:
        return {"icr": _v("영업손실", f"영업손실 {_won(o)}", note)}
    if not i:
        return {"icr": _v("이자비용 없음", "이자비용 없음", note)}
    return {"icr": _v(o / i, f"{_n(round(o / i, 2))}배", note)}


@_measure("cfo_neg")
def _m_cfo(c):
    b, r = _rowof(c, "cfo", "S")
    if not r:
        return {"cfo_neg": _no("사업보고서에서 영업활동현금흐름 줄을 찾지 못했습니다")}
    n = O._streak(r["vals"])
    return {"cfo_neg": _v(n, f"{n}년 이어짐" if n else "최근 해 0 이상", f"{_BN[b]} {_series(c['sann'][b], 'cfo')}")}


@_measure("debt_ratio")
def _m_debt(c):
    b = "S" if (c["srep"] or {}).get("S") else "C"
    st = (((c["srep"] or {}).get(b) or {}).get("rows")) or {}
    li, eq = st.get("liab"), st.get("equity")
    if not (li and eq and li["vals"][0] is not None and eq["vals"][0] is not None):
        return {"debt_ratio": _no("최근 정기보고서에서 부채총계 · 자본총계 줄을 찾지 못했습니다")}
    a, e = li["vals"][0], eq["vals"][0]
    w = (lambda v: _won(v)) if li.get("unit") else (lambda v: f"{v:,.0f}")
    where = f"{c['rep']['period']} {_BN[b]}" if c.get("rep") else _BN[b]
    if e <= 0:
        return {"debt_ratio": _v("완전자본잠식", f"자본총계 {w(e)} (완전자본잠식)", f"{where} · 부채총계 {w(a)}")}
    return {"debt_ratio": _v(a / e * 100, _pct(a / e, 0), f"{where} · 부채총계 {w(a)} ÷ 자본총계 {w(e)}")}


@_measure("going")
def _m_going(c):
    y = next((y for y in (O.audit_opinions(c["ax"]) if c["ax"] else []) if y["n"] == 1 and (y["sep"] or y["con"])), None)
    if not y:
        return {"going": _no("사업보고서에서 감사의견 표를 읽지 못했습니다")}
    said = [s["uct"] for s in (y["sep"], y["con"]) if s and not O._none(s.get("uct"))]
    return {"going": _v(bool(said), "있음" if said else "없음", f"{y['year']} 감사의견 표의 '계속기업 관련 중요한 불확실성' 칸" + (f": {O._clip(said[0], 80)}" if said else ""))}


@_measure(*[f"ls_{k}" for k, _ in _LS], "ls_worst", "erosion_y", "exch_bad")
def _m_listing(c):
    out, mk = {}, c["market"]
    if mk != "K":
        why = "유가증권시장 회사 — ④는 코스닥 요건입니다" if mk == "Y" else "코스닥 회사가 아닙니다 — ④는 코스닥 요건입니다"
        out.update({f"ls_{k}": _na(why) for k, _ in _LS}, ls_worst=_na(why))
    elif not (c["listing"] or {}).get("rows"):
        out.update({f"ls_{k}": _no("④ 상장 유지 점검을 하지 못했습니다") for k, _ in _LS}, ls_worst=_no("④ 상장 유지 점검을 하지 못했습니다"))
    else:
        rows, seen = {r["key"]: r for r in c["listing"]["rows"]}, []
        for k, _ in _LS:
            r = rows.get(k)
            if not r:
                out[f"ls_{k}"] = _no("④ 결과에 이 요건 줄이 없습니다")
            elif r["status"] == "ok" and any(str(t).endswith("부터 시행") for t in r.get("lines") or []):
                out[f"ls_{k}"] = _na("발행일에는 아직 시행 전인 요건")
            elif r["status"] not in _ST4:
                out[f"ls_{k}"] = _no("④가 판정하지 못했습니다" + (f" — {r['lines'][0]}" if r.get("lines") else ""))
            else:
                v, lim = str(r.get("value") or ""), str(r.get("limit") or "")
                out[f"ls_{k}"] = _v(r["status"], _ST4[r["status"]] + (f" · {v}" if v not in ("", "-") else "") + (f" (기준 {lim})" if lim not in ("", "-") else ""),
                                    f"④ 상장 유지 점검 ({c['issue']} 기준)", next((e for e in r.get("evs") or [] if e), None))
                seen.append(r["status"])
        out["ls_worst"] = _v(max(seen, key=listing.ST.get), _ST4[max(seen, key=listing.ST.get)], "④ 요건 가운데 가장 가까운 것") if seen else _no("④가 판정한 요건이 없습니다")
    if mk == "Y":
        b = "C" if (c["srep"] or {}).get("C") else "S"
        st = (c["srep"] or {}).get(b) or {}
        cap = next((r for r in (st.get("full") or {}).get("BS") or [] if re.fullmatch(r"(?:납입)?자본금", _sq(O._NUMBERING.sub("", r["label"])))), None)
        eq = (st.get("rows") or {}).get("equity")
        if cap and eq and cap["vals"][0] and eq["vals"][0] is not None:
            a, e = cap["vals"][0], eq["vals"][0]
            out["erosion_y"] = _v((a - e) / a * 100, _pct((a - e) / a, 0) if e < a else "잠식 없음", f"{c['rep']['period']} {_BN[b]} · 자본금 {_won(a)} · 자본총계 {_won(e)}")
        else:
            out["erosion_y"] = _no("최근 정기보고서에서 자본금 · 자본총계 줄을 찾지 못했습니다")
    else:
        out["erosion_y"] = _na("코스닥 회사는 ④의 자본잠식률로 봅니다" if mk == "K" else "유가증권시장 회사가 아닙니다")
    since = listing._add_year(c["issue"], -1)
    evs = [e for e in listing.events(c["items"], c["issue"], years=1, limit=200) if e["tone"] == "bad" and e["date"] >= since]
    n = sum(e["n"] for e in evs)
    out["exch_bad"] = _v(n, f"{n}건" if n else "없음", " · ".join(f"{e['date']} {e['title']}" for e in evs[:4]) or f"{since} ~ {c['issue']} 공시 목록")
    return out


@_measure("rev_growth", "op_neg", "ytd_growth")
def _m_biz(c):
    out = {}
    b, r = _rowof(c, "rev", "C")
    if not r or len(r["vals"]) < 2 or r["vals"][1] is None:
        out["rev_growth"] = _no("사업보고서에서 두 해 매출을 읽지 못했습니다")
    elif r["vals"][1] <= 0:
        out["rev_growth"] = _no("작년 매출이 0 이하라 증가율을 내지 않습니다")
    else:
        g = (r["vals"][0] / r["vals"][1] - 1) * 100
        out["rev_growth"] = _v(g, f"{g:+.0f}%", f"{_BN[b]} {_series(c['sann'][b], 'rev', 2)}")
    b, r = _rowof(c, "op", "C")
    if r:
        n = O._streak(r["vals"])
        out["op_neg"] = _v(n, f"{n}년 이어짐" if n else "최근 해 흑자", f"{_BN[b]} {_series(c['sann'][b], 'op')}")
    else:
        out["op_neg"] = _no("사업보고서에서 영업이익 줄을 찾지 못했습니다")
    if not _interim(c):
        out["ytd_growth"] = _na("사업보고서 뒤에 나온 분기 · 반기보고서가 없습니다")
    else:
        b = next((b for b in ("C", "S") if ((c["quarter"] or {}).get(b) or {}).get("rev")), None)
        now, old = c["quarter"][b]["rev"][:2] if b else (None, None)
        if now is None or not old or old <= 0:
            out["ytd_growth"] = _no("분기 · 반기보고서 손익계산서에서 올해 누적과 작년 같은 기간을 가려 읽지 못했습니다")
        else:
            g = (now / old - 1) * 100
            out["ytd_growth"] = _v(g, f"{g:+.0f}%", f"{c['rep']['period']}까지 {_BN[b]} 누적 {_won(now)} · 작년 같은 기간 {_won(old)}")
    return out


_OPS = ("적정", "한정", "부적정", "의견거절")


def _opin(t):
    t = _sq(t or "")
    if not t or O._none(t):
        return None
    return "의견거절" if "거절" in t else "부적정" if "부적정" in t else "한정" if "한정" in t else "적정" if "적정" in t else None


def _firm(t):
    return re.sub(r"\s|\(주\)|주식회사|유한회사|회계법인|감사반", "", t or "")


def _icfr_op(r):
    t = _sq(r.get("op") or "")
    if not (O._none(r.get("frg")) and O._none(r.get("mfrg"))) or re.search(r"부적정|의견거절|한정", t):
        return "적정 아님"
    if re.search(r"적정|발견되지(?:아니|않)|해당사항없|없(?:음|습니다)", t):
        return "적정"
    return "적정 아님" if "취약점" in t else None


@_measure("opinion", "auditor_chg", "icfr", "refile")
def _m_audit(c):
    out, x = {}, c["ax"]
    ys = [y for y in (O.audit_opinions(x) if x else []) if y["sep"] or y["con"]]
    y = next((y for y in ys if y["n"] == 1), None)
    got = [o for o in (_opin((s or {}).get("op")) for s in ((y["sep"], y["con"]) if y else ())) if o]
    out["opinion"] = (_v(max(got, key=_OPS.index), max(got, key=_OPS.index), f"{y['year']} 감사의견 (별도 · 연결)") if got else
                      _no(f"{y['year']} 감사의견 칸을 가려 읽지 못했습니다" if y else "사업보고서에서 감사의견 표를 읽지 못했습니다"))
    cur = next((q for q in (O.audit_opinions(c["rx"]) if c["rx"] and _interim(c) else []) if q["n"] == 1 and (q["sep"] or q["con"])), None)
    names, seen = [], set()
    for q in ([cur] if cur else []) + sorted(ys, key=lambda q: q["n"]):
        who = ((q["sep"] or q["con"]) or {}).get("aur")
        if q["year"] not in seen and not O._none(who):
            seen.add(q["year"])
            names.append((q["year"], who))
    if len(names) < 2:
        out["auditor_chg"] = _no("감사인 이름을 두 해 이상 읽지 못했습니다")
    else:
        n = sum(_firm(a[1]) != _firm(b[1]) for a, b in zip(names, names[1:]))
        out["auditor_chg"] = _v(n, f"{n}번" if n else "바뀌지 않음", " · ".join(f"{yr} {who}" for yr, who in names))
    ic = [r for r in (O.icfr_tables(x) if x else []) if r["n"] == 1]
    ops = [o for o in map(_icfr_op, ic) if o]
    if ops:
        v = "적정 아님" if "적정 아님" in ops else "적정"
        out["icfr"] = _v(v, v, f"{ic[0]['year']} 내부회계관리제도 표: " + " / ".join(f"{r['side']} {r['tp'] or ''} {O._clip(r['op'], 40)}".strip() for r in ic))
    else:
        out["icfr"] = _no("내부회계관리제도 의견 칸을 가려 읽지 못했습니다" if ic else "사업보고서에 내부회계관리제도 표가 없습니다 (글로만 적었거나 읽지 못함)")
    fixes, nfix, ext = O.refilings(c["items"], c["issue"])
    n = len(fixes) + len(nfix) + len(ext)
    out["refile"] = _v(n, f"{n}건" if n else "없음", f"정기보고서 정정 {len(fixes)} · 감사보고서 제출 공시 정정 {len(nfix)} · 제출기한 연장 · 지연 {len(ext)} (발행일 앞 3년)")
    return out


_GRAVE = re.compile(r"횡령|배임|회생|파산|부도|지급\s*정지|당좌\s*거래\s*정지")


@_measure("grave_n", "offbook_n")
def _m_offbook(c):
    ds = _filings(c, _OFFBOOK, skip=re.compile(r"주식\s*담보|주식\s*등의\s*대량"))
    grave = [d for d in ds if _GRAVE.search(_nm(d))]
    rest = [d for d in ds if not _GRAVE.search(_nm(d))]
    say = lambda xs: " · ".join(f"{dart._iso(d['rcept_dt'])} {_nm(d)}" for d in xs[:4]) or "발행일 앞 3년 공시 목록에 없음"
    return {"grave_n": _v(len(grave), f"{len(grave)}건" if grave else "없음", say(grave)), "offbook_n": _v(len(rest), f"{len(rest)}건" if rest else "없음", say(rest))}


@_measure("owner_rate", "owner_chg", "ceo_chg", "pledge_n")
def _m_owner(c):
    out = {}
    both = [(x, rep) for x, rep in ((c["rx"], c["rep"]), (c["ax"], c["ann"])) if x]
    h, rep = next(((h, rep) for x, rep in both for h in [O.holders(x)] if h["owner"]), (None, None))
    v = None
    if h:
        tot, own = dart.num((h["total"] or {}).get("rate")), dart.num(h["owner"].get("rate"))
        v = tot if tot is not None else own
    out["owner_rate"] = (_v(v, f"{_n(v)}%", f"{h['base'] or rep['period']} {_rtitle(rep)} — " + ("최대주주와 특수관계인 합계" if tot is not None else "최대주주 혼자 (합계 칸 없음)"))
                         if v is not None else _no("정기보고서에서 최대주주 지분율을 읽지 못했습니다"))
    g = O.gov_events(c["items"], c["issue"])
    for k, name in (("owner", "owner_chg"), ("ceo", "ceo_chg")):
        out[name] = _v(len(g[k]), f"{len(g[k])}건" if g[k] else "없음", " · ".join(f"{dart._iso(d['rcept_dt'])} {_nm(d)}" for d in g[k][:4]) or "발행일 앞 3년 공시 목록에 없음")
    pl = _filings(c, re.compile(r"주식\s*담보"))
    out["pledge_n"] = _v(len(pl), f"{len(pl)}건" if pl else "없음", " · ".join(f"{dart._iso(d['rcept_dt'])} {_nm(d)}" for d in pl[:4]) or "발행일 앞 3년 공시 목록에 없음")
    return out


@_measure("repay_share", "mna_share")
def _m_use(c):
    raw = c["raw"] or {}
    face = dart.num(raw.get("bd_fta"))
    if not face or not any(dart.num(raw.get(f"fdpp_{k}")) for k, _ in funds.PURPOSE):
        why = "발행결정에서 권면총액이나 자금조달 목적별 금액을 읽지 못했습니다"
        return {"repay_share": _no(why), "mna_share": _no(why)}
    amt = lambda k: dart.num(raw.get(f"fdpp_{k}")) or 0.0
    out = {}
    for key, k, name in (("repay_share", "dtrp", "채무상환자금"), ("mna_share", "ocsa", "타법인 증권 취득자금")):
        out[key] = _v(amt(k) / face * 100, _pct(amt(k) / face, 0), (f"{name} {_won(amt(k))} ÷ 권면총액 {_won(face)}" if amt(k) else f"{name} 없음 · 권면총액 {_won(face)}") + " (발행결정의 자금조달 목적)")
    return out


@_measure("secured")
def _m_secured(c):
    raw = c["raw"] or {}
    cell = lambda code: next((d[code] for d in _coded_rows(c["dx"], code)), None)
    wty, mor, kind = cell("WTY_ORG") or raw.get("grint"), cell("MOR_OFR"), _sq(raw.get("bd_knd") or "")
    yes = [t for t in (wty, mor) if t is not None and not O._none(t)]
    note = "발행결정의 보증기관 · 담보제공 칸 · 사채의 종류" + (f" ({raw.get('bd_knd')})" if kind else "")
    if yes or re.search(r"담보부|(?<!무)보증", kind):
        return {"secured": _v("있음", "있음" + (f" — {O._clip(yes[0], 40)}" if yes else ""), note)}
    if wty is None and mor is None and not kind:
        return {"secured": _no("발행결정에서 보증기관 · 담보 칸을 읽지 못했습니다")}
    return {"secured": _v("없음", "없음", note)}


_FIN = re.compile(r"증권|자산운용|운용|은행|보험|캐피탈|신탁")


@_measure("fin_share", "pool_share", "rel_n")
def _m_investors(c):
    got = investors(c["dx"])
    if not got:
        why = "발행결정에서 투자자 표를 읽지 못했습니다"
        return {"fin_share": _no(why), "pool_share": _no(why), "rel_n": _no(why)}
    rel = [r for r in got if r["rel"] and not re.search(r"없|해당\s*사항|무관", r["rel"])]
    out = {"rel_n": _v(len(rel), f"{len(rel)}곳" if rel else "없음", " · ".join(f"{r['name']}: {r['rel']}" for r in rel[:3]) or "발행 대상자 표의 '회사 또는 최대주주와의 관계' 칸")}
    if any(r["amount"] is None for r in got):
        why = "투자자별 금액의 단위를 읽지 못했습니다"
        return {**out, "fin_share": _no(why), "pool_share": _no(why)}
    total = sum(r["amount"] for r in got)
    pool = [r for r in got if "조합" in r["name"] and "신탁업자" not in r["name"]]
    fin = [r for r in got if r not in pool and _FIN.search(f"{r['name']} {r['etc']}")]
    for key, xs, name in (("fin_share", fin, "금융회사"), ("pool_share", pool, "투자조합")):
        s = sum(r["amount"] for r in xs)
        out[key] = _v(s / total * 100 if total else 0.0, _pct(s / total, 0) if total else "0%", f"{name} {len(xs)}곳 {_won(s)} ÷ 투자자 합계 {_won(total)}" + (f" — {' · '.join(r['name'] for r in xs[:3])}" if xs else ""))
    return out


@_measure("days_sell", "tv60")
def _m_trade(c):
    xs = sorted(p for p in c["px"] or [] if p[0] <= c["issue"])[-60:]
    if len(xs) < 20:
        why = f"발행일까지 거래일이 {len(xs)}일치뿐이라 재지 않았습니다 (20거래일 이상일 때만)"
        return {"days_sell": _no(why), "tv60": _no(why)}
    vol, tv = sum(p[2] or 0 for p in xs) / len(xs), sum(p[1] * (p[2] or 0) for p in xs) / len(xs)
    span = f"{xs[0][0]} ~ {xs[-1][0]} {len(xs)}거래일"
    q = (c["f"].get("전환주식수") or {}).get("value")
    out = {"tv60": _v(tv / EOK, _won(tv), f"{span} 종가 × 거래량의 평균 · {SRC}")}
    if not q:
        out["days_sell"] = _no("발행결정에서 전환에 따라 발행할 주식 수를 읽지 못했습니다")
    elif not vol:
        out["days_sell"] = _v("거래 없음", "그 기간 거래 없음", span)
    else:
        out["days_sell"] = _v(q / vol, f"{_n(round(q / vol, 1))}일", f"전환 주식 {_shares(q)} ÷ 하루 평균 {_shares(vol)} · {span}")
    return out


@_measure("dilution", "prior_n")
def _m_overhang(c):
    o = overhang(c["dx"])
    if not o:
        why = "발행결정에 미상환 사채권 표가 없습니다 (예전 서식이거나 읽지 못함)"
        return {"dilution": _no(why), "prior_n": _no(why)}
    rate = o["rate"] if o["rate"] is not None else (o["shares"] / o["issued"] * 100 if o["shares"] and o["issued"] else None)
    return {"prior_n": _v(len(o["rows"]), f"{len(o['rows'])}개" if o["rows"] else "없음", " · ".join(r["name"] for r in o["rows"][:4]) or "발행결정의 미상환 표에 적힌 것 없음"),
            "dilution": (_v(rate, f"{_n(round(rate, 1))}%", (f"{_shares(o['shares'])} ÷ 발행주식총수 {o['issued']:,.0f}주" if o["shares"] and o["issued"] else "발행결정에 적힌 비율"))
                         if rate is not None else _no("미상환 표에서 주식 수 · 발행주식총수를 읽지 못했습니다"))}


RESULT_VER = 2
JUDGE_VER = 1
JUDGES = {1: {"low": 3, "low_n": 3, "unknown_n": 3, "made": "2026-12-21"}}
STALE = 30


def _knock_caps(lo):
    """lo점 미만으로 묶는 상한 이름들 (점수 기준표에서)."""
    return list(dict.fromkeys(k["label"] for it in AUTO[SCORE_VER].values() for k in it.get("caps") or [] if k["max"] < lo))


def _judge_say(R):
    """규칙 판 → [{key, say}] — 판단에 쓰는 숫자로 글을 만든다 (기준표 글과 판단이 어긋나지 않게)."""
    lo, gate = R["low"], " · ".join(f"{n}. {NAME[n]}" for n in GATE)
    return [{"key": "gate", "say": f"안 넣는다 — 관문 항목({gate}) 가운데 하나라도 {lo}점 미만"},
            {"key": "knock", "say": f"안 넣는다 — {lo}점 미만으로 묶는 상한에 걸림 ({' · '.join(_knock_caps(lo))})"},
            {"key": "many", "say": f"안 넣는다 — {lo}점 미만 항목이 {R['low_n']}개 이상"},
            {"key": "gate_unknown", "say": "판단 못 함 — 위에 걸리지 않았는데 관문 항목에 '확인 못 함'이 있음"},
            {"key": "unknown", "say": f"판단 못 함 — 위에 걸리지 않았는데 '확인 못 함'이 {R['unknown_n']}개 이상"},
            {"key": "pass", "say": "넣는다 — 그 밖의 경우"}]


def _nn(x):
    return "?" if x is None else _n(x)


def judge(auto, ver=None):
    """자동 점수 → {ver, decision, rules: [{key, say}], line, low, unknown, knock, scores}.
    안 넣는다를 먼저 본다 — 안 넣을 까닭이 확인됐으면 다른 칸을 못 읽었어도 안 넣는다.
    넣는다는 관문 항목을 모두 확인했고 '확인 못 함'이 적을 때만. 못 잰 칸을 점수로 메우지 않는다."""
    ver = ver or JUDGE_VER
    R, its = JUDGES[ver], auto["items"]
    order = sorted(its, key=int)
    sc = {n: its[n].get("score") for n in order}
    lo = R["low"]
    low = [n for n in order if sc[n] is not None and sc[n] < lo]
    unknown = [n for n in order if sc[n] is None]
    knock = [{"no": n, "label": k["label"], "max": k["max"]} for n in order for k in its[n].get("caps") or [] if k.get("hit") is True and k["max"] < lo]
    name = lambda n: f"{n}. {NAME[n]}"
    rules = []
    gl = [n for n in GATE if n in low]
    if gl:
        rules.append(("gate", f"관문 항목 {lo}점 미만: " + " · ".join(f"{name(n)} {_nn(sc[n])}점" for n in gl)))
    if knock:
        rules.append(("knock", f"{lo}점 미만으로 묶는 상한: " + " · ".join(f"{k['label']} ({name(k['no'])})" for k in knock)))
    if len(low) >= R["low_n"]:
        rules.append(("many", f"{lo}점 미만 {len(low)}개: " + " · ".join(f"{name(n)} {_nn(sc[n])}점" for n in low)))
    if rules:
        decision = "안 넣는다"
    else:
        gu = [n for n in GATE if n in unknown]
        if gu:
            rules.append(("gate_unknown", "관문 항목 확인 못 함: " + " · ".join(name(n) for n in gu)))
        if len(unknown) >= R["unknown_n"]:
            rules.append(("unknown", f"확인 못 함 {len(unknown)}개: " + " · ".join(name(n) for n in unknown)))
        decision = "판단 못 함" if rules else "넣는다"
        if not rules:
            rules.append(("pass", f"관문 항목 모두 {lo}점 이상 · {lo}점 미만 {len(low)}개 · 확인 못 함 {len(unknown)}개"))
    return {"ver": ver, "decision": decision, "rules": [{"key": k, "say": t} for k, t in rules], "line": rules[0][1], "low": low, "unknown": unknown,
            "knock": knock, "scores": sc}


def verdict(res):
    """결과(outcome) → (좋음 · 본전 · 나쁨 · 아직 모름, 까닭). 지금 결과 판정(loss · touched)을 그대로 쓴다."""
    res = res or {}
    loss, t = res.get("loss"), res.get("touched") or {}
    tb, fl = res.get("table") or {}, res.get("flow") or {}
    if loss is True:
        return "나쁨", "이 회차 원리금을 못 준 공시가 있거나 만기 전에 회생 · 파산 공시가 났고, 그때 공시로 본 잔액이 남아 있었습니다"
    if loss is not False:
        if res.get("stuck"):
            return "아직 모름", (f"만기 뒤 정기보고서({tb.get('date')})에도 이 회차 잔액 {_won(tb.get('balance'))}이 남아 있습니다 — "
                                 "원리금을 못 준 공시는 없어 어떻게 끝났는지 모릅니다")
        return "아직 모름", "잔액이 남았고 원리금을 못 준 공시도 없습니다 — 아직 끝나지 않았거나 어떻게 끝났는지 공시로 확인되지 않은 건입니다"
    how = "" if not (fl.get("gap") and tb) else f" ({tb.get('date')} 정기보고서 미상환 표에 이 회차가 없습니다)" if not tb.get("seen") \
        else f" ({tb.get('date')} 정기보고서 미상환 표에 이 회차 잔액이 0입니다)"
    if t.get("hit") is True:
        return "좋음", f"잔액이 다 없어졌고{how}, 전환할 수 있던 동안 종가가 그날 전환가를 넘었습니다 ({t.get('date')} 종가 {_nn(t.get('close'))}원 · 전환가 {_nn(t.get('strike'))}원)"
    if t.get("hit") is False:
        return "본전", f"잔액이 다 없어졌지만{how}, 전환할 수 있던 동안 종가가 그날 전환가를 넘은 적이 없습니다"
    return "아직 모름", f"잔액은 다 없어졌지만{how} 주가를 받지 못해 좋음 · 본전을 가르지 못했습니다"


def grade(decision, v):
    """판단 × 결과 → 맞음 · 틀림 · None(채점 안 함 — 판단 못 함 · 아직 모름 · 결과 전)."""
    if decision == "넣는다" and v in ("좋음", "본전", "나쁨"):
        return "틀림" if v == "나쁨" else "맞음"
    if decision == "안 넣는다" and v in ("좋음", "본전", "나쁨"):
        return "맞음" if v == "나쁨" else "틀림"
    return None


def _jprint(j):
    """판단의 지문 — 판 · 시각 · 판단 · 점수 · 걸린 상한. 저장한 파일을 고쳐 판단을 바꾸면 어긋난다."""
    body = json.dumps(_canon({k: j.get(k) for k in ("ver", "score_ver", "at", "decision", "scores", "knock")}), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]


def decide(cid, ver=None):
    """기록 하나를 판단 규칙으로 판단해 저장한다 → 판단. 그 판으로 이미 판단했으면 그대로 둔다 (먼저 한 판단을 덮지 않는다)."""
    ver = ver or JUDGE_VER
    d = load(cid)
    have = (d.get("judged") or {}).get(str(ver))
    if have:
        return have
    auto = auto_score(d)
    j = {**judge(auto, ver), "score_ver": auto["ver"], "at": _now()}
    j["hash"] = _jprint(j)
    d.setdefault("judged", {})[str(ver)] = j
    _write(_file(cid), d)
    return j


_tally = threading.local()


def _counted(fn):
    """DART 호출(dart._get)을 이 스레드에서 센다 — 돌리기 한 걸음마다 몇 번 불렀는지 남긴다 (모든 DART 요청이 dart._get을 지난다)."""
    if getattr(fn, "_counted", False):
        return fn

    def wrap(path, **params):
        _tally.n = getattr(_tally, "n", 0) + 1
        return fn(path, **params)

    wrap._counted = True
    return wrap


dart._get = _counted(dart._get)


class Quota(RuntimeError):
    """DART 하루 호출 한도(020)에 걸렸다 — 그 건은 저장하지 않고 멈춘다."""


QUOTA_SAY = "DART 하루 호출 한도(020)에 걸려 멈췄습니다 — 이 건은 저장하지 않았습니다. 한도가 풀리는 내일 [돌리기]를 누르면 이 건부터 이어 갑니다."


def _spent_all():
    """오늘 모든 인증키가 한도에 걸렸나 (dart._get이 020을 받으면 그 키를 그날 쓰지 않는다)."""
    today = dt.datetime.now(_KST).date().isoformat()
    try:
        ks = dart.api_keys()
    except RuntimeError:
        return False
    return bool(ks) and all(dart._spent.get(k) == today for k in ks)


def _quota(ex=None):
    return _spent_all() or (ex is not None and bool(re.search(r"DART [\w./]+: 020\b|한도\(020\)", str(ex))))


_YM = re.compile(r"20\d\d-(?:0[1-9]|1[0-2])")


def _ym_ok(ym):
    if not _YM.fullmatch(str(ym or "")):
        raise ValueError("달은 2023-01처럼 적어 주세요.")
    a = dt.date.fromisoformat(ym + "-01")
    if market.edate(a, 1) > dt.date.today():
        raise ValueError(f"{ym}은 아직 끝나지 않은 달입니다 — 결과가 나올 만큼 지난 달을 고르세요.")
    return a


def month_rows(ym):
    """그 달에 처음 나온 전환사채 발행결정 → [{rc, date}] 접수 순서. 정정 공시는 빼고, DART 목록의 지금 이름 · 시장 구분은 남기지 않는다 —
    상장폐지돼 지금 '기타'로 바뀐 회사를 빼면 살아남은 회사만 보게 된다 (그때 시장은 gather가 발행일 앞 사업보고서로 본다)."""
    a = _ym_ok(ym)
    b = market.edate(a, 1) - dt.timedelta(days=1)
    xs = {d["rcept_no"]: d for d in _pages(bgn_de=a.strftime("%Y%m%d"), end_de=b.strftime("%Y%m%d"))
          if _CB.search(d["report_nm"]) and dart.own(d["report_nm"]) and not _nm(d).startswith("[")}
    return [{"rc": rc, "date": dart._iso(xs[rc]["rcept_dt"])} for rc in sorted(xs)]


def _run_path(ym):
    return HOME / "runs" / f"{ym}.json"


def _write_run(r):
    _write(_run_path(r["ym"]), r)


def _runs():
    return [r for p in sorted((HOME / "runs").glob("*.json")) if _YM.fullmatch(p.stem) for r in [_read(p)] if r] if (HOME / "runs").exists() else []


def _run(ym):
    """그 달 돌린 자취 — 처음이면 달 목록을 받아 둔다 (지난 달의 목록은 바뀌지 않으니 다시 부르지 않는다)."""
    _ym_ok(ym)
    r = _read(_run_path(ym))
    if r is None:
        _tally.n = 0
        try:
            rows = month_rows(ym)
        except Exception as ex:
            if _quota(ex):
                raise Quota(QUOTA_SAY.replace("이 건은 저장하지 않았습니다", "달 목록을 받지 못했습니다")) from None
            raise
        r = {"ym": ym, "at": _now(), "calls": _tally.n, "rows": rows, "done": {}}
        _write_run(r)
    return r


_META = {}


def _meta(cid):
    """기록 하나의 요약 (찾기 · 성적표용) — 파일을 고치지 않았으면 다시 읽지 않는다 (_write가 지운다)."""
    p = _file(cid)
    tag = (str(p), p.stat().st_mtime_ns)
    hit = _META.get(cid)
    if hit and hit[0] == tag:
        return hit[1]
    d = load(cid)
    deal, res = d["deal"], d.get("result")
    first = deal.get("first") or {}
    m = {"id": cid, "key": _key(d), "first": first.get("rc") or deal.get("rc"), "ym": (first.get("date") or deal.get("date") or deal["issue"])[:7],
         "name": d["corp"].get("name"), "tm": deal.get("tm"), "issue": deal.get("issue"),
         "judged": {v: {**{k: j.get(k) for k in ("ver", "decision", "line", "at")}, "ok": j.get("hash") == _jprint(j)} for v, j in (d.get("judged") or {}).items()},
         "result": {k: res.get(k) for k in ("v", "why", "rv", "at", "first_at")} if res else None, "result_err": d.get("result_err"),
         "seen": d.get("seen") if isinstance(d.get("seen"), dict) else None, "calls": d.get("calls") or {}}
    _META[cid] = (tag, m)
    return m


def _by_first(rc):
    return next((c for c in _ids() if _meta(c)["first"] == rc), None)


def _old(at, days=STALE):
    try:
        return dt.datetime.fromisoformat(_now()) - dt.datetime.fromisoformat(at) > dt.timedelta(days=days)
    except (TypeError, ValueError):
        return True


def _needs_result(m):
    """결과를 (다시) 가져올 기록인가 — 판단했고, 결과가 없거나 옛 결과 판정 판으로 나눴거나 '아직 모름'이 오래됐거나, 못 가져온 지 오래됐을 때."""
    if not m["judged"]:
        return False
    r, e = m["result"], m["result_err"]
    if r:
        return r.get("rv") != RESULT_VER or (r["v"] == "아직 모름" and _old(r["at"]))
    return not e or _old(e.get("at"))


def plan(ym):
    """그 달 할 일 → {ym, n, todo: [접수번호 — 아직 판단하지 않은 것, 접수 순서], settle: [결과를 가져올 기록], done: {판단 · 건너뜀 · 오류}, calls}."""
    r = _run(ym)
    done = r["done"]
    ids = list(dict.fromkeys(e["id"] for e in done.values() if e.get("id")))
    return {"ym": ym, "n": len(r["rows"]), "todo": [x["rc"] for x in r["rows"] if x["rc"] not in done], "settle": [c for c in ids if _needs_result(_meta(c))],
            "done": {"판단": sum(1 for e in done.values() if e.get("id")), "건너뜀": sum(1 for e in done.values() if e.get("kind") == "건너뜀"),
                     "오류": sum(1 for e in done.values() if e.get("kind") == "오류")}, "calls": r.get("calls") or 0}


def _step_out(rc, e):
    if e.get("id"):
        m = _meta(e["id"])
        j = m["judged"].get(str(JUDGE_VER)) or {}
        return {"rc": rc, "id": e["id"], "decision": j.get("decision"), "line": j.get("line"), "name": m["name"], "issue": m["issue"], "calls": e.get("calls") or 0}
    return {"rc": rc, "skip": e["skip"], "kind": e["kind"], "calls": e.get("calls") or 0}


def step(ym, rc):
    """그 달 발행결정 하나를 판단까지 → {rc, id, decision, line, name, issue, calls} 또는 {rc, skip, kind(건너뜀 · 오류), calls}.
    한도(020)에 걸리면 기록도 자취도 남기지 않고 Quota를 낸다 — 다음 날 그 건부터 이어 간다. 이미 한 건은 다시 모으지 않는다."""
    r = _run(ym)
    if rc not in {x["rc"] for x in r["rows"]}:
        raise ValueError("그 달 목록에 없는 접수번호입니다.")
    if rc in r["done"]:
        return _step_out(rc, r["done"][rc])
    if _spent_all():
        raise Quota(QUOTA_SAY)
    _tally.n = 0
    cid, note, new = _by_first(rc), None, False
    try:
        if cid is None:
            case = gather(rc)
            if _spent_all():
                raise Quota(QUOTA_SAY)
            cid = create(case)
            first = _meta(cid)["first"]
            if first != rc:
                note = {"skip": f"같은 회차(제{case['deal']['tm']}회)를 앞선 발행결정({first})으로 이미 기록했습니다 ({cid})", "kind": "건너뜀"}
            new = True
        if note is None:
            decide(cid)
    except Quota:
        raise
    except Exception as ex:
        if _quota(ex):
            raise Quota(QUOTA_SAY) from None
        note = {"skip": dart.scrub(str(ex))[:300], "kind": "건너뜀"} if isinstance(ex, ValueError) else \
            {"skip": f"{type(ex).__name__}: {dart.scrub(str(ex))[:240]}", "kind": "오류"}
    calls = _tally.n
    if note is None and new:
        d = load(cid)
        d.setdefault("calls", {})["judge"] = calls
        _write(_file(cid), d)
    r["done"][rc] = {**(note or {"id": cid}), "at": _now(), "calls": calls}
    _write_run(r)
    return _step_out(rc, r["done"][rc])


def settle(cid):
    """판단을 저장한 기록의 결과를 가져와 나눈다 → {id, v, why, calls} 또는 {id, err, calls}. 처음 가져온 시각(first_at)은 바꾸지 않는다."""
    d = load(cid)
    if not d.get("judged"):
        raise ValueError("판단을 저장한 뒤에 결과를 가져옵니다.")
    if _spent_all():
        raise Quota(QUOTA_SAY)
    _tally.n = 0
    try:
        res = fetch_outcome(d)
    except Exception as ex:
        if _quota(ex):
            raise Quota(QUOTA_SAY) from None
        d["result_err"] = {"at": _now(), "why": f"{type(ex).__name__}: {dart.scrub(str(ex))[:240]}", "calls": _tally.n}
        _write(_file(cid), d)
        return {"id": cid, "err": d["result_err"]["why"], "calls": _tally.n}
    if _spent_all():
        raise Quota(QUOTA_SAY)
    v, why = verdict(res)
    now, old = _now(), d.get("result") or {}
    d["result"] = {**res, "v": v, "why": why, "rv": RESULT_VER, "at": now, "first_at": old.get("first_at") or now}
    d.pop("result_err", None)
    d.setdefault("calls", {})["result"] = _tally.n
    _write(_file(cid), d)
    return {"id": cid, "v": v, "why": why, "calls": _tally.n}


def _fair(m, j):
    """그 판단을 채점에 넣을 수 있나 → 뺄 까닭 (넣으면 None)."""
    if not j.get("ok"):
        return "판단을 저장한 뒤 바뀜 — 지문이 맞지 않습니다"
    seen = _first((m["result"] or {}).get("first_at"), (m["seen"] or {}).get("at"))
    if seen and seen <= (j.get("at") or ""):
        why = (m["seen"] or {}).get("why") if (m["seen"] or {}).get("at") == seen else None
        return "결과를 본 뒤 판단 — " + (why or "결과를 가져온 뒤에 내린 판단입니다")
    return None


def _rate(k, n):
    return {"k": k, "n": n, "pct": round(k / n * 100, 1) if n else None}


def board(ver=None, ym=None):
    """성적표 → {ver, ym, months, table: {판단: {결과: 건수}}, lines: {bad_in, bad_all, miss, hit}, rows, excluded, skipped, calls}.
    결과를 본 뒤 내린 판단과 저장 뒤 바뀐 판단은 숫자에서 빼고 목록에 까닭과 함께 둔다."""
    ver = int(ver or JUDGE_VER)
    if ver not in JUDGES:
        raise ValueError("그런 판단 규칙 판이 없습니다.")
    if ym and not _YM.fullmatch(str(ym)):
        raise ValueError("달은 2023-01처럼 적어 주세요.")
    heads = VERDICT + ("결과 전",)
    table = {k: {h: 0 for h in heads} for k in DECIDE}
    rows, excluded, months, calls, hits = [], [], {r["ym"] for r in _runs()}, {"judge": 0, "result": 0, "list": sum(r.get("calls") or 0 for r in _runs())}, [0, 0]
    for cid in _ids():
        m = _meta(cid)
        j = m["judged"].get(str(ver))
        if not j:
            continue
        months.add(m["ym"])
        if ym and m["ym"] != ym:
            continue
        calls["judge"] += m["calls"].get("judge") or 0
        calls["result"] += m["calls"].get("result") or 0
        res = m["result"]
        v, out = (res or {}).get("v"), _fair(m, j)
        g = None if out else grade(j["decision"], v)
        rows.append({"id": cid, "ym": m["ym"], "first": m["first"], "issue": m["issue"], "name": m["name"], "tm": m["tm"], "decision": j["decision"], "line": j["line"], "v": v,
                     "why_v": (res or {}).get("why"), "err": (m["result_err"] or {}).get("why") if not res else None, "grade": g,
                     "miss": not out and j["decision"] == "안 넣는다" and v == "좋음", "out": out})
        if out:
            excluded.append({"id": cid, "why": out})
            continue
        table[j["decision"]][v or "결과 전"] += 1
        if g:
            hits[0] += g == "맞음"
            hits[1] += 1
    known = lambda k: sum(table[k][h] for h in ("좋음", "본전", "나쁨"))
    sk = [{"rc": rc, "ym": r["ym"], "kind": e["kind"], "why": e["skip"], "at": e.get("at"), "calls": e.get("calls") or 0} for r in _runs() if not ym or r["ym"] == ym
          for rc, e in sorted(r["done"].items()) if e.get("kind")]
    calls["judge"] += sum(x["calls"] for x in sk)
    return {"ver": ver, "ym": ym, "months": sorted(months), "table": table,
            "lines": {"bad_in": _rate(table["넣는다"]["나쁨"], known("넣는다")), "bad_all": _rate(sum(table[k]["나쁨"] for k in DECIDE), sum(known(k) for k in DECIDE)),
                      "miss": _rate(table["안 넣는다"]["좋음"], known("안 넣는다")), "hit": _rate(*hits)},
            "rows": sorted(rows, key=lambda x: (x["ym"], x["first"] or "", x["id"])), "excluded": excluded,
            "skipped": {"n": {"건너뜀": sum(1 for x in sk if x["kind"] == "건너뜀"), "오류": sum(1 for x in sk if x["kind"] == "오류")}, "rows": sk}, "calls": calls}


def view(cid):
    """건 하나 (보기만) → 회사 · 발행 조건 · 판단(판마다) · 판단할 때의 점수(잰 것 · 구간 · 근거) · 결과와 근거 공시 · 호출 수."""
    d = load(cid)
    m = _meta(cid)
    js = d.get("judged") or {}
    j = js.get(str(JUDGE_VER)) or (js[max(js, key=int)] if js else None)
    sv = (j or {}).get("score_ver")
    mj = m["judged"].get(str(j["ver"])) if j else None
    return {"id": cid, "ym": m["ym"], "corp": d["corp"], "deal": d["deal"], "judged": js, "judge": j, "out": _fair(m, mj) if mj else None,
            "auto": auto_score(d, sv if sv in AUTO else None), "result": d.get("result"), "result_err": d.get("result_err"), "seen": m["seen"],
            "calls": d.get("calls") or {}, "errs": d.get("errs") or [], "reports": d.get("reports") or []}


JSON = "application/json; charset=utf-8"

RULES = {
    "groups": GROUPS, "items": [{"no": n, "group": g, "name": t, "what": w} for n, g, t, w in ITEMS], "gate": GATE, "decide": DECIDE, "verdict": VERDICT, "run": RUN,
    "note": "공시로 확인할 수 있게 직접 정한 기준입니다. 12개 항목마다 잴 것과 구간을 정해 두고 0~10점을 매깁니다 — 구간에 출처가 있으면 출처를, 없으면 '내 기준'이라고 적었습니다. "
            "항목끼리 더한 총점은 내지 않습니다 — 항목끼리 비중을 정할 근거가 없어서입니다.",
    "auto": rules_auto(),
    "judge": {"ver": JUDGE_VER, "made": JUDGES[JUDGE_VER]["made"], "rules": _judge_say(JUDGES[JUDGE_VER]),
              "note": f"숫자({JUDGES[JUDGE_VER]['low']}점 · {JUDGES[JUDGE_VER]['low_n']}개 · {JUDGES[JUDGE_VER]['unknown_n']}개)는 내 기준입니다 — 결과를 보기 전에 정했습니다. "
                      "결과를 보고 바꾸면 판을 올리고 다른 기간으로 다시 채점합니다. 확률은 내지 않습니다 — 점수를 확률로 바꿀 근거가 없어서입니다."},
    "result": [["좋음", "잔액이 다 없어졌고(상환 · 전환 · 취득 — 공시로, 공시로 남은 잔액은 정기보고서 미상환 표로 확인), 전환할 수 있던 동안 종가가 그날 전환가를 한 번이라도 넘음"],
               ["본전", "잔액이 다 없어졌지만 종가가 그날 전환가를 넘은 적이 없음"],
               ["나쁨", "이 회차 원리금을 못 준 공시가 있거나 만기 전에 회생 · 파산 공시가 났고(기각 · 사유 해소 공시는 세지 않음), 그때 공시로 본 잔액이 남음"],
               ["아직 모름", "잔액이 남았고 못 준 공시도 없음(만기 뒤 정기보고서에 잔액이 남아 있어도) · 주가를 받지 못해 좋음과 본전을 가르지 못함 — 채점하지 않음"]],
    "grade": [["맞음", "넣는다 → 좋음 · 본전, 안 넣는다 → 나쁨"], ["틀림", "넣는다 → 나쁨, 안 넣는다 → 좋음 · 본전 (안 넣었는데 좋음이면 놓친 기회)"],
              ["채점 안 함", "판단 못 함 · 아직 모름 · 결과 전"]],
    "how": [
        ["발행일까지만", "사실 칸과 근거는 모두 납입일까지 접수된 공시에서 모읍니다. 같은 회차를 여러 번 정정했으면 납입일까지 나온 마지막 판을 씁니다. 납입일 뒤의 공시가 섞이면 저장하지 않습니다."],
        ["점수 매기는 법", "항목마다 잴 것을 공시와 시세로 재고, 기준표의 구간에 넣어 0~10점을 줍니다. 항목 점수는 잰 것들의 평균(소수 한 자리 반올림)이고, "
                          "상한에 걸리면 상한까지만입니다. 해당 없는 잴 것은 세지 않고, 잰 것이 절반이 안 되면 '확인 못 함'으로 둡니다 — 못 잰 칸을 0점이나 기본값으로 메우지 않습니다."],
        ["판단 규칙", f"점수를 판단 규칙 {JUDGE_VER}판에 넣어 넣는다 · 안 넣는다 · 판단 못 함을 정합니다. 사람도 AI도 판단하지 않습니다. 안 넣는다를 먼저 봅니다 — "
                     "안 넣을 까닭이 확인됐으면 다른 칸을 못 읽었어도 안 넣습니다. 넣는다는 관문 항목을 모두 확인했고 '확인 못 함'이 적을 때만입니다."],
        ["결과 나누기", f"발행 뒤의 공시와 주가로 좋음 · 본전 · 나쁨 · 아직 모름으로 나눕니다. 결과는 판단을 모두 저장한 뒤에 가져옵니다. "
                     "잔액은 전환 · 취득 공시를 차례로 이어 셉니다 — 잔액이 늘어난 공시는 앞서 되산 사채가 다시 잔액에 든 것(재매각이거나, "
                     "전환청구 공시가 회사가 되사 가진 사채를 잔액에 넣어 적은 것)으로 따로 세고, "
                     "되산 것보다 많이 늘었거나 발행액보다 큰 잔액은 적을 때 틀린 수로 보고 쓰지 않습니다. 공시로 잔액이 남으면 만기 뒤 첫 정기보고서"
                     "(거기 미상환 표가 없으면 마지막 공시 뒤 · 만기 전의 마지막 보고서, 만기 전이면 가장 최근 보고서)의 미상환 표를 봅니다 — "
                     "표에 이 회차가 없거나 잔액이 0이면 다 없어진 것, 표가 없으면 모름입니다. "
                     f"결과 판정은 {RESULT_VER}판입니다 — 고치면 판을 올리고, 옛 판으로 나눈 결과는 [돌리기] 때 다시 가져옵니다(판단은 그대로)."],
        ["채점", "넣는다는 좋음 · 본전이면 맞음, 나쁨이면 틀림입니다. 안 넣는다는 나쁨이면 맞음, 좋음 · 본전이면 틀림입니다(좋음은 놓친 기회). "
                "판단 못 함 · 아직 모름 · 결과 전은 채점하지 않고 따로 셉니다. 건수가 적을 때는 비율이 크게 흔들립니다."],
        ["공정하게", "결과를 가져온 뒤에 내린 판단(규칙 판을 올려 다시 판단한 것 포함)과 저장 뒤 바뀐 판단(지문이 다름)은 성적표에서 뺍니다. "
                    "상장폐지된 회사도 빼지 않습니다 — 지금 시장 구분은 보지 않고, 그때 시장은 발행일 앞 사업보고서로 봅니다."],
        ["기준표 판", f"점수 기준표는 {SCORE_VER}판, 판단 규칙은 {JUDGE_VER}판입니다. 판단마다 두 판 번호와 그때의 점수를 남깁니다. 결과를 보고 기준을 바꾸면 판을 올리고 다른 기간으로 다시 채점합니다."],
        ["한 번에 돌리는 건수", f"[돌리기] 한 번에 PC는 {RUN['pc']}건, 별도 사이트는 {RUN['web']}건을 판단하고, 이어서 그 달에 판단해 둔 건의 결과를 가져옵니다. "
                              "DART 하루 호출 한도(020)에 걸리면 그 건은 저장하지 않고 멈춥니다 — 다음 날 그 건부터 이어 갑니다."],
        ["본전 할인율", "이항모형(Temp 방식)으로 계산한 값이 발행액과 같아지는 할인율입니다. 이 할인율이 회사가 실제로 무는 이자율보다 높으면 투자자가 싸게 받은 조건, 낮으면 비싸게 받은 조건으로 읽습니다 — 실제 이자율로 다시 계산한 값이 발행액보다 큰지 작은지와 같은 말입니다. 전환권 값이 커서 이 할인율이 나오지 않는 건은 실제 이자율로 계산한 값이 발행액의 몇 %인지를 봅니다. 등급이 없는 회사의 할인율을 지어내지 않으려고 거꾸로 구합니다."],
        ["구성요소", "본전 할인율에서 일반사채 · 전환권 · Put · Call의 값을 나눕니다. 합은 발행액입니다. 원문에서 읽지 못한 조건이 있으면 계산하지 않고 어느 칸인지 알립니다."],
        ["약속을 지킨 비율", "자금 사용 · 납입 일정 · 실적 전망 · 시설투자 가운데 공시로 지킴이나 어김이 확인된 것만 셉니다. 확인된 것이 3건이 안 되면 비율을 내지 않습니다."],
        ["회사 몫과 시장 몫", "결과의 회사 몫 = 주가 수익률 − 같은 기간 코스피(코스닥) 등락률입니다. 판단에는 쓰지 않고 결과 옆에 보여 주기만 합니다."],
        ["기록 옮기기", "[내보내기]로 받은 파일을 다른 PC나 브라우저에서 [가져오기]합니다. 같은 회차끼리 합치고, 판단은 판마다 먼저 한 쪽을 둡니다 (나중 판단으로 덮지 않습니다)."],
    ],
    "src": [{"t": "더벨 2026-04 — 메자닌 투자 기준", "url": "https://www.thebell.co.kr/front/newsview.asp?key=202604141658169440104423"}],
}


def _do(method, name, q, st):
    if method == "GET":
        if name == "rules":
            return RULES
        if name == "board":
            return board(q.get("ver") or None, q.get("ym") or None)
        if name == "case":
            return view(q.get("id"))
        if name == "plan":
            return plan(q.get("ym"))
        if name == "export":
            return export_all()
        return None
    if name == "step":
        return step(st.get("ym"), str(st.get("rc") or ""))
    if name == "settle":
        return settle(st.get("id"))
    if name == "import":
        return {"report": import_all(st.get("bundle")), "board": board()}
    return None


def route(method, path, q, body):
    try:
        out = _do(method, path.rsplit("/", 1)[-1], q, json.loads(body or "{}") if method == "POST" else {})
    except Quota as ex:
        return 429, {"error": str(ex), "quota": True}, JSON, None
    except ValueError as ex:
        return 400, {"error": str(ex)}, JSON, None
    return (200, out, JSON, None) if out is not None else (404, {"error": "not found"}, JSON, None)
