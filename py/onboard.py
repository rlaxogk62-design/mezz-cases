"""처음 맡는 회사 요약 — 지정감사 등으로 처음 맡는 회사를 계획 단계에서 한 화면으로 본다 (감사팀용 탭 ⑦).

회사 이름만 넣으면 DART 공개 자료에서 열한 상자를 모은다:
  1 감사인·감사의견 3개 사업연도   2 내부회계관리제도   3 감사보수·감사시간   4 다시 낸 보고서(정정·기한 연장)
  5 지배구조 변동   6 사건·제재   7 3개 사업연도 숫자(전체 줄·비율·이자보상배율)   8 메자닌·자금·상장 유지(④·⑤·⑥ 탭으로 잇는 자리)
  9 종속회사·연결 범위   10 사람·지분   11 주석 발췌   (화면에는 번호 없이 이름만 보인다)
읽는 것: 가장 최근 사업보고서 원문 1건(표준 표의 ACLASS·ACODE 코드), 최근 6년 공시 목록, 거래소 '감사보고서 제출' 공시 1건,
        정기보고서 정정 원문 최대 4건, 가장 최근 정기보고서(미상환 사채 표), 이자보상배율이 두 해 연속 1 미만일 때만 전년도 사업보고서 1건.
        회사 한 곳에 DART 조회 15회 안팎.
알림 기준: '법'이라고 적은 것은 외부감사법 제11조 ①(증권선물위원회의 감사인 지정 사유)과 외부감사규정 제12조,
          '어림'이라고 적은 것은 이 화면이 정한 기준 (법규의 문턱이 아니다).
이 화면은 계획 단계에서 살펴볼 자리를 찾는 도구이고 감사절차를 대신하지 않는다.
감사인 지정 여부·지정 사유는 공시되지 않으므로 회사가 사업보고서에 적은 글만 옮긴다 (단정하지 않는다).
"""
import datetime as dt
import html
import re

import balance
import dart
import listing
import notes
import screen
from listing import _add_year, _ev, _mark, _title, _try

EOK = 1e8
TONE = {"good": 0, "na": 1, "info": 2, "warn": 3, "bad": 4}
STATUS = {"bad": "확인 필요", "warn": "눈여겨볼 것", "info": "참고만 있음", "good": "알림 없음", "na": "자료 없음"}
YEARS = 3
FIX_CAP = 4
LINE_CAP = 12
HOUR_GAP = 0.20
HOUR_SWING = 0.30
OWNER_HIT = 2
CEO_HIT = 3
LOSS_YEARS = 3
LAW = {
    "checked": "2026-12-07",
    "refs": [
        {"t": "외부감사법 제11조 ① — 증권선물위원회의 감사인 지정 사유 (시행 2025.4.1., 법률 제20896호)",
         "url": "https://www.law.go.kr/법령/주식회사등의외부감사에관한법률"},
        {"t": "외부감사 및 회계 등에 관한 규정 제12조 — 감사인 지정 대상 판단기준 (시행 2026.10.7., 금융위원회고시 제2026-43호)",
         "url": "https://www.law.go.kr/행정규칙/외부감사및회계등에관한규정"},
        {"t": "금융위원회 2023.6.9 '회계제도 보완방안' — 재무기준 지정 사유는 별도재무제표로 판단",
         "url": "https://www.fsc.go.kr/no010101/80165"},
    ],
    "say": ("'법'이라고 적은 알림은 외부감사법 제11조 ① 6호(3개 사업연도 연속 영업이익 또는 영업현금흐름이 0보다 작은 주권상장법인)와 "
            "11호(과거 3년간 최대주주 변경 2회 이상 또는 대표이사 교체 3회 이상인 주권상장법인)에 견준 것입니다. "
            "6호의 숫자는 회사가 증권선물위원회에 낸 재무제표(별도재무제표) 기준이고 직전 사업연도를 포함한 3개 사업연도를 봅니다(외부감사규정 제12조 ②·③). "
            "'어림'이라고 적은 알림(감사시간 20%·30%)은 이 화면이 정한 기준이고 법규의 문턱이 아닙니다. "
            "해당한다고 실제로 지정되는 것은 아니며, 지정 여부와 사유는 공시되지 않습니다."),
}
SKIPPED = [
    "감사인 지정 여부·지정 사유·지정 통지 — 공시되지 않습니다. 회사가 사업보고서 '회계감사인의 변경'에 적은 글만 옮깁니다.",
    "이자보상배율 — 별도 재무제표 주석의 금융수익·금융원가 표에서 '이자비용'만 적힌 줄이 숫자 두 칸(당기·전기)일 때만 읽습니다. 줄이 나뉘어 있거나 단위·칸 이름이 없으면 '못 읽음'으로 둡니다.",
    "표준 감사시간과의 비교 (법 제11조 ① 10호), 감리 결과 조치 (4호) — 표준 감사시간과 조치 내역은 DART 공시 목록에 없습니다.",
    "특수관계자 거래·우발부채·담보의 금액과 상대방 전체 — 주석 발췌는 제목으로 찾은 주석의 앞부분만 보여 줍니다. '우발부채 등에 관한 사항'(XI장)은 읽지 않습니다.",
    "주요 제품 매출 비중·주요 고객, 주식담보 내용 — 사업보고서에 정해진 표 모양이 없어 읽지 않습니다.",
    "핵심감사사항의 내용과 전기 감사인의 감사조서 — 제목 앞부분만 보여 줍니다.",
    "종속회사의 사건·제재, 6년보다 오래된 공시 (목록은 최근 6년, 알림은 최근 3년).",
    "공시 제목에 드러나지 않는 사건 (언론 보도, 수사, 세무조사 등).",
]

_GROUP = re.compile(r"<TABLE-GROUP\b([^>]*)>(.*?)</TABLE-GROUP>", re.S)
_TABLE = re.compile(r"<TABLE\b.*?</TABLE>", re.S | re.I)
_TR = re.compile(r"<TR\b.*?</TR>", re.S | re.I)
_TC = re.compile(r"<(TD|TE|TU|TH)\b([^>]*)>(.*?)</\1>", re.S | re.I)
_NONE = re.compile(r"(?:[-–—―ㅡ.\s]*|해당\s*사항\s*(?:이\s*)?없(?:음|습니다)\.?|해당\s*없음|없음|미\s*해당|n\s*/\s*a)", re.I)
_PREFIX = re.compile(r"^\[([^\]]+)\]\s*")
_PERIODIC = re.compile(r"^(사업|반기|분기)보고서\s*\((\d{4})\.(\d{2})\)")


def _sq(s):
    return re.sub(r"\s+", "", s or "")


def _none(s):
    """표 칸이 '해당사항 없음'·'-'처럼 비어 있다는 뜻인가."""
    return bool(_NONE.fullmatch((s or "").strip()))


def _clip(s, n=70):
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[:n].rstrip() + "…"


def _snip(s, n=26):
    """형광펜이 찾을 글머리 — 칸에 적힌 글의 앞부분 그대로. 낱말 가운데에서 끊기면 그 낱말은 뺀다 (숫자 토막으로 끝나면 형광펜이 믿지 않는다)."""
    s = re.sub(r"\s+", " ", s or "").strip()
    if len(s) <= n:
        return s
    cut = s[:n]
    if not s[n].isspace() and " " in cut.strip():
        head = cut[:cut.rstrip().rfind(" ")].rstrip()
        if len(_sq(head)) >= 6:
            cut = head
    return cut.strip()


def _eok(v):
    if v is None:
        return "-"
    a = abs(v) / EOK
    if 0 < a < 0.1:
        s = f"{abs(v) / 1e4:,.0f}만원"
    else:
        s = (f"{a:,.0f}" if a >= 100 else f"{a:,.1f}".rstrip("0").rstrip(".") or "0") + "억원"
    return ("-" if v < 0 else "") + s


def _amount(t, negated=False):
    """재무제표 칸의 숫자 — 괄호·△·-는 음수. negated는 원문이 부호를 뒤집어 보여 준 칸(ANEGATED)."""
    m = re.fullmatch(r"([(\-△▲]?)\s*(\d+(?:\.\d+)?)\s*\)?", (t or "").replace(",", "").strip())
    if not m:
        return None
    v = float(m.group(2)) * (-1 if m.group(1) else 1)
    return -v if negated else v


def _since(today, years=YEARS):
    return _add_year(today, -years).replace("-", "")


def groups(x):
    """원문의 표준 표 묶음 → {ACLASS: [(자리, 본문)]}."""
    out = {}
    for m in _GROUP.finditer(x or ""):
        c = re.search(r'ACLASS="([^"]*)"', m.group(1))
        if c:
            out.setdefault(c.group(1), []).append((m.start(), m.group(2)))
    return out


def _rows(body):
    """표 본문 → 줄마다 [(코드 또는 None, 글, 속성)]."""
    rows = []
    for tr in _TR.findall(body):
        cells = []
        for _, attrs, inner in _TC.findall(tr):
            c = re.search(r'A(?:CODE|UNIT)="([^"]*)"', attrs)
            cells.append((c.group(1) if c else None, notes._cell(inner), attrs))
        if cells:
            rows.append(cells)
    return rows


def _coded(body):
    """표준 표의 칸 코드 → 글 (같은 코드가 여러 번이면 처음 것)."""
    out = {}
    for row in _rows(body):
        for code, t, _ in row:
            if code and code not in out:
                out[code] = t
    return out


def _tag(year, n):
    """'제26기(당기)' → '당기'."""
    m = re.search(r"\((당기|전기|전전기)\)", _sq(year))
    return m.group(1) if m else ("당기", "전기", "전전기")[min(n, 3) - 1]


def _card(no, key, name, basis):
    return {"no": no, "key": key, "name": name, "basis": basis, "tone": "good", "say": "", "lines": [], "evs": [], "tones": [],
            "table": None, "refs": [], "sigs": []}


def _line(card, text, ev=None, tone=None):
    card["lines"].append(text)
    card["evs"].append(ev)
    card["tones"].append(tone)


def _sig(card, tone, text):
    card["sigs"].append({"tone": tone, "text": text})
    if TONE[tone] > TONE[card["tone"]]:
        card["tone"] = tone


def _empty(card, say):
    card["tone"], card["say"] = "na", say
    return card


_AUD_SEC = ["회계감사인의 명칭 및 감사의견", "사업연도 구분 감사인 감사의견"]
_CHG_HEAD = re.compile(r"<(P|TITLE|TD|TE|SPAN)\b[^>]*>([^<]{0,30}회계\s*감사인의\s*변경[^<]{0,40})</\1>", re.I)
_NEXT_HEAD = re.compile(r"<TITLE\b|<TABLE-GROUP\b|<SECTION-\d|<P\b[^>]*>\s*(?:[가-하]\s*\.|\d{1,2}\s*\.|\(\s*\d{1,2}\s*\))\s*([^<]{2,40})</P>", re.I)


_FOOT = re.compile(r"\(?\s*주\s*(\d{1,2})\s*\)?")
_FOOT_HEAD = re.compile(r"주\s*(\d{1,2})\s*\)")
_FOOT_LABEL = re.compile(r"^\s*(?:강조\s*사항(?:\s*등)?|기타\s*사항|의견\s*변형\s*사유|계속기업[^.:]{0,24}불확실성)\s*[:：]?\s*")
_EMP_LEAD = re.compile(r"^\s*감사의견에는\s*영향을\s*미치지\s*않는\s*사항으로서.{0,90}?필요가\s*있습니다\.?\s*", re.S)
_FOOT_END = re.compile(r"(?:\s*(?:</?(?:LIBRARY|SECTION-\d)\b[^>]*>|<P\b[^>]*>(?:\s|&nbsp;)*(?:[^<]{0,60}감사\s*용역[^<]{0,60})?</P>))+\s*$", re.I)
_FOOT_ONLY = " (표 아래 주석 번호만 적혀 있음 — 원문에서 확인)"


def _footnotes(x, start):
    """감사의견 표 바로 아래에 번호를 달아 풀어 쓴 글 → {번호: 글}. 다음 표준 표가 나오기 전까지만 본다."""
    end = x.find("</TABLE-GROUP>", start)
    if end < 0:
        return {}
    tail = x[end:end + 300000]
    nxt = re.search(r"<TABLE-GROUP\b", tail)
    text = notes._cell(_FOOT_END.sub("", tail[:nxt.start()] if nxt else tail[:20000]))
    hits, out = list(_FOOT_HEAD.finditer(text)), {}
    for i, h in enumerate(hits):
        body = re.sub(r"\s*\(\s*$", "", text[h.end():hits[i + 1].start() if i + 1 < len(hits) else h.end() + 2000]).strip()
        if body:
            out.setdefault(int(h.group(1)), body[:2000])
    return out


def _foot_text(f, body):
    """주석 글의 머리말을 뗀다 — '강조사항 감사의견에는 영향을 미치지 않는 사항으로서 … 필요가 있습니다.' 뒤부터. 핵심감사사항은 _kam이 다듬는다."""
    if f == "kam":
        return body
    t = _FOOT_LABEL.sub("", body)
    return _EMP_LEAD.sub("", t).strip() or t.strip() or body


_OPN_COL = (("year", r"사?업[연년]도"), ("div", r"구분"), ("aur", r"(?:회계)?감사인"), ("op", r"감사의견"), ("rsn", r"의견변형|변형사유"), ("uct", r"계속기업"), ("emp", r"강조사항"), ("kam", r"핵심감사"))


def _drawn_opinions(x):
    """표준 꼬리표 없이 회사가 직접 그린 감사의견 표 → audit_opinions와 같은 모양. 머리글에 사업연도·감사인·감사의견과 (강조사항 또는 핵심감사사항)이 있는 첫 표만 본다.
    '감사의견(별도/연결)'에 '적정/해당없음'처럼 적은 칸은 별도와 연결로 나누고, '구분' 칸이 있으면 '연결'이 든 줄을 연결로 본다."""
    for t in _TABLE.finditer(x or ""):
        rows = _rows(t.group(0))
        head = [_sq(c[1]) for c in rows[0]] if rows else []
        at = {k: next((i for i, h in enumerate(head) if re.match(p, h)), None) for k, p in _OPN_COL}
        if any(at[k] is None for k in ("year", "aur", "op")) or (at["emp"] is None and at["kam"] is None):
            continue
        both, out = "/" in head[at["op"]], []
        for r in rows[1:]:
            cell = lambda k: r[at[k]][1].strip() if at[k] is not None and at[k] < len(r) else ""
            if len(r) < len(head):
                r = [(None, out[-1]["year"], "")] * (len(head) - len(r)) + r if out else r
            if not cell("year") or _none(cell("year")):
                continue
            d = {k: cell(k) for k in ("aur", "op", "rsn", "uct", "emp", "kam")}
            ops = [v.strip() for v in d["op"].split("/")] if both and d["op"].count("/") == 1 else [d["op"], None]
            side = [None if v is None or _none(d["aur"]) or (_none(v) and both) else dict(d, op=v, ref={}) for v in ops]
            con = at["div"] is not None and "연결" in cell("div")
            if con and out and out[-1]["year"] == cell("year"):
                out[-1]["con"] = side[0]
            elif len(out) < 3:
                n = len(out) + 1
                out.append({"n": n, "year": cell("year"), "tag": _tag(cell("year"), n), "sep": None if con else side[0], "con": side[0] if con else side[1],
                            "pos": t.start(), "sec": [" ".join(c[1] for c in rows[0])]})
            else:
                break
        if out:
            return out
    return []


def audit_opinions(x):
    """'회계감사인의 명칭 및 감사의견' 표 → [{n, year, tag, sep, con}] 당기·전기·전전기. sep·con = {aur, op, rsn, uct, emp, kam, ref} 또는 None.
    칸에 '주13)'처럼 주석 번호만 적은 회사는 표 아래 주석 글을 찾아 넣고, ref[칸] = (칸에 적힌 글, 번호)로 적어 둔다 (형광펜 길잡이).
    표준 꼬리표가 없는 표(2025년 앞 보고서와 일부 회사)는 머리글로 읽는다."""
    g = groups(x).get("AUD_OPN")
    if not g:
        return _drawn_opinions(x)
    cells = _coded(g[0][1])
    out, foot = [], None
    for n in (1, 2, 3):
        year = cells.get(f"OPN_YEAR{n}")
        if not year:
            continue

        def side(sfx):
            d = {k: cells.get(f"OPN_{c}{n}{sfx}") or "" for k, c in (("aur", "AUR"), ("op", "CMT"), ("rsn", "RSN"), ("uct", "UCT"), ("emp", "EMP"), ("kam", "POT"))}
            return None if _none(d["aur"]) and _none(d["op"]) else dict(d, ref={})
        sep, con = side("_A"), side("_C")
        out.append({"n": n, "year": year, "tag": _tag(year, n), "sep": sep if sep or con else side(""), "con": con, "pos": g[0][0]})
    for y in out:
        for d in (y["sep"], y["con"]):
            for f in ("rsn", "uct", "emp", "kam") if d else ():
                m = _FOOT.fullmatch(d[f].strip())
                if not m:
                    continue
                foot = _footnotes(x, g[0][0]) if foot is None else foot
                body = foot.get(int(m.group(1)))
                if body:
                    d["ref"][f] = (d[f].strip(), int(m.group(1)))
                    d[f] = _foot_text(f, body)
    return out


def _bad_op(op):
    return bool(re.search(r"부적정|의견\s*거절|한정|비적정", op or ""))


def _firm(name):
    return re.sub(r"\(주\)|주식회사|\s", "", name or "")


def _lines_of(frag):
    """제목 아래 글 토막 → 읽기 쉬운 줄들. 표는 줄마다 칸을 ' · '로 잇는다."""
    out, pos = [], 0
    for t in _TABLE.finditer(frag):
        out.append(notes._cell(frag[pos:t.start()]))
        for tr in _TR.findall(t.group(0)):
            out.append(" · ".join(v for v in (notes._cell(c[2]) for c in _TC.findall(tr)) if v))
        pos = t.end()
    out.append(notes._cell(frag[pos:]))
    return [v for v in out if v]


def auditor_change(x, after=0):
    """'회계감사인의 변경' 제목 아래에 회사가 적은 글 → {head, text, rows} 또는 None. 표준 서식이 아니라서 글·표 어느 쪽이든 그대로 옮긴다."""
    for m in _CHG_HEAD.finditer(x or "", after):
        tail = x[m.end():m.end() + 12000]
        cut = len(tail)
        for s in _NEXT_HEAD.finditer(tail):
            if s.group(1) is None or not re.search(r"다\.?\s*$", s.group(1).strip()):
                cut = s.start()
                break
        return {"head": notes._cell(m.group(2)), "text": notes._cell(tail[:cut]), "rows": _lines_of(tail[:cut])}
    return None


_KAM_LEAD = re.compile(r"^\s*핵심\s*감사\s*사항.{0,260}?의견을\s*제공하지는\s*않습니다\.?\s*", re.S)
_KAM_CUT = re.compile(r"핵심\s*감사\s*사항으로\s*(?:결정|선정)[한된]\s*이유|(?:연결)?재무제표에\s*대한\s*주석")
_KAM_TAIL = re.compile(r"\s*(?:\(\s*\d{1,2}\s*\)|\d{1,2}\s*\)|[가-하]\s*\.)\s*$")


def _kam(t):
    """핵심감사사항 칸 → 제목 부분만 (감사보고서의 머리말 문단은 빼고, '핵심감사사항으로 결정한 이유'·'재무제표에 대한 주석 …' 앞까지)."""
    t = _KAM_LEAD.sub("", t or "")
    m = _KAM_CUT.search(t)
    return (_KAM_TAIL.sub("", t[:m.start()]).strip() or t[:m.start()].strip()) if m and m.start() >= 4 else t


def _pair(s, k, f, n=60):
    fix = _kam if f == "kam" else (lambda v: v)
    a = "" if not s or _none(s[f]) else _clip(fix(s[f]), n)
    b = "" if not k or _none(k[f]) else _clip(fix(k[f]), n)
    if a and b and _sq(a) != _sq(b):
        return f"별도: {a} / 연결: {b}"
    return a or b or "-"


def card_audit(x, rc, title):
    c = _card(1, "audit", "감사인·감사의견", "가장 최근 사업보고서의 '회계감사인의 명칭 및 감사의견' 표 (당기·전기·전전기)와 '회계감사인의 변경' 문단")
    yrs = audit_opinions(x) if x else []
    if not yrs:
        return _empty(c, "사업보고서에서 감사의견 표를 찾지 못했습니다."), []
    rows, evs = [], []
    for y in yrs:
        s, k = y["sep"], y["con"]
        side = s or k
        if not side:
            rows.append([y["year"], "-", "-", "-", "-", "-", "-"])
            evs.append(None)
            continue
        op = _pair(s, k, "op", 20)
        if s and k and _sq(s["op"]) == _sq(k["op"]):
            op += " (별도·연결)"
        rows.append([y["year"], _pair(s, k, "aur", 30), op, _pair(s, k, "rsn"), _pair(s, k, "uct"), _pair(s, k, "emp"), _pair(s, k, "kam", 46)])
        sec = y.get("sec", _AUD_SEC) + [y["year"]] + ([] if s or "sec" in y else ["연결감사보고서"])
        marks = [_mark(None, side["aur"], sec=sec), _mark(None, side["op"], sec=sec)]
        for f in ("rsn", "uct", "emp"):
            if not _none(side[f]):
                ref = side["ref"].get(f)
                marks.append(_mark(None, _snip(side[f]), sec=sec + ([ref[0], f"주{ref[1]})"] if ref else [])))
        ev = _ev(rc, title, *marks)
        evs.append(ev)
        ops = {nm: d["op"] for nm, d in (("별도", s), ("연결", k)) if d and _bad_op(d["op"])}
        if ops:
            why = next((d["rsn"] for d in (s, k) if d and not _none(d["rsn"])), "")
            _sig(c, "bad", f"{y['year']} 감사의견이 적정이 아님 — " + " · ".join(f"{a} {b}" for a, b in ops.items()) + (f" (회사가 적은 사유: {_clip(why, 90)})" if why else ""))
        uct = next((d["uct"] for d in (s, k) if d and not _none(d["uct"])), "")
        if uct:
            _sig(c, "bad" if y["n"] == 1 else "warn", f"{y['year']} 계속기업 관련 중요한 불확실성이 적혀 있음 — {_clip(uct, 90)}" + (_FOOT_ONLY if _FOOT.fullmatch(uct.strip()) else ""))
        emp = next((d["emp"] for d in (s, k) if d and not _none(d["emp"])), "")
        if emp:
            _sig(c, "warn" if y["n"] == 1 else "info", f"{y['year']} 강조사항이 적혀 있음 — {_clip(emp, 90)}" + (_FOOT_ONLY if _FOOT.fullmatch(emp.strip()) else ""))
    c["table"] = {"head": ["사업연도", "감사인", "감사의견", "의견변형사유", "계속기업 불확실성", "강조사항", "핵심감사사항 (앞부분)"], "rows": rows, "evs": evs}
    names = [(y, (y["sep"] or y["con"] or {}).get("aur", "")) for y in yrs]
    names = [(y, a) for y, a in names if not _none(a)]
    diff = [(old, new) for new, old in zip(names, names[1:]) if _firm(new[1]) != _firm(old[1])]
    chg = auditor_change(x, yrs[0]["pos"])
    quiet = not chg or _none(chg["text"]) or len(chg["text"]) < 4
    chg_ev = None if quiet else _ev(rc, title, _mark(None, _snip(chg["text"]), sec=[chg["head"]]))
    for (oy, oa), (ny, nw) in diff:
        _sig(c, "warn", f"감사인 이름이 다름: {oy['year']} {oa} → {ny['year']} {nw} — 감사인 교체인지 법인명만 바뀐 것인지는 회사가 적은 '회계감사인의 변경' 문단과 전기 감사보고서로 확인")
    if not quiet:
        _line(c, f"회사가 적은 '회계감사인의 변경': {_clip(' / '.join(chg['rows']), 320)}", chg_ev)
        hit = next((r for r in chg["rows"] if "지정" in r), "")
        if hit:
            _sig(c, "info", f"회사가 '회계감사인의 변경'에 '지정'이라는 말을 적음 — {_clip(hit, 110)}")
    elif diff:
        _line(c, "사업보고서에 '회계감사인의 변경' 문단이 없거나 비어 있습니다 — 이름이 달라진 까닭은 감사계약과 전기 감사보고서로 확인하세요.")
    else:
        _line(c, "감사인 이름이 3개 사업연도 동안 같고, '회계감사인의 변경' 문단에 적힌 내용이 없습니다.")
    _line(c, "감사인 지정 여부와 지정 사유는 공시되지 않습니다 — 지정 통지서와 감사계약으로 확인하세요.")
    cur = yrs[0]["sep"] or yrs[0]["con"] or {}
    c["say"] = f"{yrs[0]['year']} {cur.get('aur') or '-'} · {rows[0][2]}"
    c["refs"] = [{"t": title, "rc": rc}]
    return c, yrs


_ICFR_BAD = re.compile(r"중요한\s*취약점이\s*(?:존재|발견되었|확인되었|식별되었|있(?!는지|을|는\s*경우|다고\s*지적한\s*경우))|부적정|비적정|의견\s*거절|한정|(?<!미)변형|효과적이지\s*(?:않|아니|못)|효과적으로\s*설계[^.]{0,20}(?:않|아니|못)")


def _drawn_icfr(x):
    """표준 꼬리표 없이 그린 '회계감사인의 내부회계관리제도 검토(감사)의견' 표 → icfr_tables와 같은 모양.
    머리글에 사업연도·의견이 있고, 표 안이나 바로 앞 글에 '내부회계관리제도'가 있는 표만 (감사의견 표는 뺀다). 감사인 칸이 있는 표를 먼저 쓰고,
    없으면 '검토의견'·'감사의견' 칸의 글이 내부회계관리제도 얘기인 표를 쓴다 (회사 감사의 평가인 '감사의 의견' 표는 아니다)."""
    spare = []
    for t in _TABLE.finditer(x or ""):
        rows = _rows(t.group(0))
        head = [_sq(c[1]) for c in rows[0]] if rows else []
        find = lambda p: next((i for i, h in enumerate(head) if re.search(p, h)), None)
        at = {"year": find(r"^사업[연년]도"), "aud": find(r"^(?:회계)?감사인"), "op": find(r"의견|검토결론"), "tp": find(r"수행업무|유형"), "frg": find(r"지적사항|취약점")}
        if at["year"] is None or at["op"] is None or any(re.search(r"핵심감사|강조사항", h) for h in head):
            continue
        own = at["aud"] is None
        if own and (spare or not re.search(r"^(?:검토|감사)?(?:의견|결론)(?:내용)?$", head[at["op"]]) or "내부회계관리제도" not in _sq(notes._cell(t.group(0)))):
            continue
        if "내부회계관리제도" not in _sq(notes._cell(x[max(0, t.start() - 900):t.end()])):
            continue
        out = []
        for r in rows[1:4]:
            cell = lambda k: r[at[k]][1].strip() if at[k] is not None and at[k] < len(r) else ""
            if len(r) < len(head) or _none(cell("op")):
                continue
            n, op = len(out) + 1, cell("op")
            tp = cell("tp") or ("검토" if re.search(r"검토(?:의견|결과)", op) else "감사" if re.search(r"감사(?:의견|결과)|적정의견", op) else "")
            out.append({"n": n, "year": cell("year"), "tag": _tag(cell("year"), n), "side": "별도", "aud": cell("aud"), "tp": tp, "op": op, "frg": cell("frg"), "mgmt": "", "mfrg": "",
                        "sec": [" ".join(c[1] for c in rows[0])]})
        if out and not own:
            return out
        spare = spare or out
    return spare


_ICFR_OK = re.compile(r"발견(?:되지|하지)\s*(?:아니|않|못)|효과적으로\s*설계(?:되어|\s*및)\s*운영되고\s*있(?:다|습|음|는\s*것으로)|적정\s*의견")


def icfr_say(x):
    """내부회계관리제도를 글로만 적은 회사: '내부통제에 관한 사항' 절의 글 → (판정, 그 문장부터의 글) 또는 None.
    판정 'warn' 취약점·적정이 아닌 의견 · 'good' 적정·발견되지 않음 · 'info' 적정 여부를 말하는 문장이 없음 ('해당사항 없음', 앞으로의 계획만)."""
    for m in _TITLE_TAG.finditer(x or ""):
        if not re.search(r"내부통제|내부회계", _sq(notes._cell(m.group(1)))):
            continue
        nxt = _TITLE_TAG.search(x, m.end())
        part = x[m.end():nxt.start() if nxt else m.end() + 20000]
        part = _TABLE.sub(lambda t: " " + notes._cell(t.group(0)) + " " if re.search(r"의견|취약점|검토\s*결과", notes._cell(t.group(0))) else " [표] ", part)
        text = re.sub(r"\s+", " ", notes._cell(part)).strip()
        hits = [p for p in re.finditer(r"[^.\[\]]*(?:\.|\]|$)", text) if re.search(r"내부\s*회계\s*관리\s*제도|취약점", p.group(0))]
        for tone, pat in (("warn", _ICFR_BAD), ("good", _ICFR_OK)):
            p = next((p for p in hits if pat.search(p.group(0)) and (tone == "good" or not _ICFR_OK.search(p.group(0)))), None)
            if p:
                return tone, _clip(text[p.start():].strip(), NOTE_CUT)
        if hits:
            return "info", _clip(text[hits[0].start():].strip(), NOTE_CUT)
    return None


def icfr_tables(x):
    """사업보고서 내부회계 표 → [{n, year, tag, side('별도'|'연결'), aud, tp, op, frg, mgmt, mfrg}]. 표가 없는 회사도 있다 (글로만 적음)."""
    g = groups(x)
    t1 = _coded(g["IAM_TBL1"][0][1]) if g.get("IAM_TBL1") else {}
    t3 = _coded(g["IAM_TBL3"][0][1]) if g.get("IAM_TBL3") else {}
    out = []
    for n in (1, 2, 3):
        year = t3.get(f"IAMT3_YEAR{n}") or t1.get(f"IAMT1_YEAR{n}")
        if not year:
            continue
        for sfx, side in (("A", "별도"), ("C", "연결")):
            r = {"n": n, "year": year, "tag": _tag(year, n), "side": side,
                 "aud": t3.get(f"IAMT3_AUD{n}_{sfx}") or "", "tp": t3.get(f"IAMT3_TP{n}_{sfx}") or "", "op": t3.get(f"IAMT3_CMT{n}_{sfx}") or "",
                 "frg": t3.get(f"IAMT3_FRG{n}_{sfx}") or "", "mgmt": t1.get(f"IAMT1_CON{n}_{sfx}") or "", "mfrg": t1.get(f"IAMT1_FRG{n}_{sfx}") or ""}
            if not all(_none(r[f]) for f in ("aud", "tp", "op", "mgmt")):
                out.append(r)
    return out or _drawn_icfr(x)


def card_icfr(x, rc, title, notice):
    c = _card(2, "icfr", "내부회계관리제도", "거래소 '감사보고서 제출' 공시의 '내부회계관리제도 감사(검토)의견 비적정 등 여부' + 사업보고서의 내부회계관리제도 표")
    rows = icfr_tables(x) if x else []
    if notice:
        nt = f"감사보고서 제출 ({notice['date']})"
        for name, blk, sec in (("별도", notice.get("sep"), listing._SEC_SEP), ("연결", notice.get("con"), listing._SEC_CON)):
            w = (blk or {}).get("icfr") or [None, None]
            if not blk or (w[0] in (None, "-") and w[1] in (None, "-")):
                continue
            mark = _mark(None, w[0], sec=[sec, "비적정 등 여부"]) if w[0] not in (None, "-") else _mark(None, "비적정 등 여부", sec=[sec])
            _line(c, f"거래소 공시 ({notice['date']}) {name}: 내부회계관리제도 감사(검토)의견 비적정 등 여부 — 당해 사업연도 {w[0] or '-'} · 직전 사업연도 {w[1] or '-'}",
                  _ev(notice["rcept_no"], nt, mark), "bad" if w[0] == "해당" else "warn" if w[1] == "해당" else None)
            if w[0] == "해당":
                _sig(c, "bad", f"거래소 공시에 내부회계관리제도 감사(검토)의견이 '비적정 등'에 해당한다고 적힘 ({name}, 당해 사업연도)")
            elif w[1] == "해당":
                _sig(c, "warn", f"거래소 공시에 직전 사업연도 내부회계관리제도 감사(검토)의견이 '비적정 등'에 해당한다고 적힘 ({name})")
        c["refs"].append({"t": nt, "rc": notice["rcept_no"]})
    if rows:
        trs, evs = [], []
        for r in rows:
            trs.append([r["year"] + (" 연결" if r["side"] == "연결" else ""), r["aud"] or "-", r["tp"] or "-", _clip(r["op"], 40) or "-", _clip(r["frg"], 50) or "-",
                        _clip(r["mgmt"], 44) or "-", _clip(r["mfrg"], 50) or "-"])
            sec = r.get("sec", ["유형(감사/검토)"]) + [r["year"]] + (["연결내부회계관리제도"] if r["side"] == "연결" else [])
            evs.append(_ev(rc, title, *[_mark(None, _snip(r[f]), sec=sec) for f in ("aud", "tp", "op", "frg") if not _none(r[f])]))
            who = f"{r['year']}{' 연결' if r['side'] == '연결' else ''}"
            hot = "bad" if r["n"] == 1 else "warn"
            if _ICFR_BAD.search(r["op"]) or _ICFR_BAD.search(r["mgmt"]):
                _sig(c, hot, f"{who} 내부회계관리제도 의견이 적정(미변형)이 아님 — 감사인: {_clip(r['op'], 50) or '-'} · 경영진: {_clip(r['mgmt'], 50) or '-'}")
            weak = next((r[f] for f in ("frg", "mfrg") if not _none(r[f])), "")
            if weak:
                _sig(c, hot, f"{who} 내부회계관리제도의 중요한 취약점·지적사항이 적혀 있음 — {_clip(weak, 90)}")
        c["table"] = {"head": ["사업연도", "감사인", "유형", "감사의견·검토결론", "감사인 지적사항", "경영진 평가 결론", "중요한 취약점"], "rows": trs, "evs": evs}
        c["refs"].append({"t": title, "rc": rc})
        cur = rows[0]
        c["say"] = f"{cur['year']} {cur['tp'] or '-'} · {_clip(cur['op'], 30) or '-'}"
    else:
        tone, said = (icfr_say(x) if x else None) or (None, None)
        if said:
            _line(c, ("내부회계관리제도의 적정 여부를 말하는 문장을 찾지 못했습니다 — 적힌 글: " if tone == "info" else "내부회계관리제도 표는 없고 글로만 적혀 있습니다 — ") + said,
                  _ev(rc, title, _mark(None, _snip(said, 40))))
            c["refs"].append({"t": title, "rc": rc})
            if tone == "warn":
                _sig(c, "warn", f"내부회계관리제도 글에 취약점이나 적정이 아닌 의견이 있는 것으로 보임 — {_clip(said, 90)} (어느 사업연도인지 원문에서 확인)")
            elif tone == "info" and TONE[c["tone"]] < TONE["info"]:
                c["tone"] = "info"
        if not c["lines"]:
            return _empty(c, "사업보고서에 내부회계관리제도 표가 없고 거래소 '감사보고서 제출' 공시에서도 읽지 못했습니다.")
        if x and not said:
            _line(c, "사업보고서에 내부회계관리제도 표가 없습니다 (글로만 적은 회사) — 'V. 회계감사인의 감사의견 등'의 내부통제 절을 직접 확인하세요.")
        w = next((b["icfr"] for b in ((notice or {}).get("sep"), (notice or {}).get("con")) if b and any(v not in (None, "-") for v in b.get("icfr") or [])), [None, None])
        c["say"] = ("사업보고서에 의견 글이 없음" if tone == "info" else "사업보고서에 글로만 적혀 있음") if w == [None, None] and said else f"거래소 공시 기준 비적정 등 여부: 당해 {w[0] or '-'} · 직전 {w[1] or '-'}"
    return c


def audit_fees(x):
    """'감사용역 체결현황' 표 → (단위 글, [{n, year, tag, aur, cnt, cpay, ctim, fpay, ftim}])."""
    g = groups(x).get("AUD_SIGK")
    if not g:
        return "", []
    unit, out, last = "", [], {}
    for row in _rows(g[0][1]):
        d = {}
        for code, t, _ in row:
            m = re.fullmatch(r"SIGK_([A-Z]+)(\d)", code or "")
            if m:
                d[m.group(1)], d["n"] = t, int(m.group(2))
            elif "단위" in t and not unit:
                unit = t
        if not d:
            continue
        year = d.get("YEAR") or last.get(d["n"], "")
        last[d["n"]] = year
        out.append({"n": d["n"], "year": year, "tag": _tag(year, d["n"]), "aur": d.get("AUR", ""), "cnt": d.get("CNT", ""),
                    "cpay": d.get("CPAY", ""), "ctim": d.get("CTIM", ""), "fpay": d.get("FPAY", ""), "ftim": d.get("FTIM", "")})
    return unit, out


def non_audit(x):
    """'비감사용역 계약체결 현황' 표(감사인·네트워크 회계법인) → 내용이 적힌 줄만 [{year, crt, cnt, tim, pay, who, net}]."""
    out = []
    for cls, pre in (("AUD_SIGL", "SIGL"), ("AUD_SIGN", "SIGN")):
        for _, body in groups(x).get(cls) or []:
            last = {}
            for row in _rows(body):
                d = {}
                for code, t, _ in row:
                    m = re.fullmatch(pre + r"_([A-Z]+)(\d)", code or "")
                    if m:
                        d[m.group(1)], d["n"] = t, int(m.group(2))
                if not d:
                    continue
                year = d.get("YEAR") or last.get(d["n"], "")
                last[d["n"]] = year
                if not _none(d.get("CNT", "")):
                    out.append({"n": d["n"], "year": year, "crt": d.get("CRT", ""), "cnt": d.get("CNT", ""), "tim": d.get("TIM", ""), "pay": d.get("PAY", ""),
                                "who": d.get("FRM") or d.get("NOTE") or "", "net": pre == "SIGN"})
    return out


def _hours(rows, n, f):
    v = [dart.num(r[f]) for r in rows if r["n"] == n and not _none(r[f])]
    v = [a for a in v if a is not None]
    return sum(v) if v else None


_FEE_SEC = ["감사용역 체결현황", "감사계약내역 실제수행내역"]
_EXTRA_SEC = {False: ["비감사용역 계약체결 현황", "계약체결일 용역내용"], True: ["네트워크 회계법인과의 비감사용역", "네트워크회계법인명"]}


def card_fees(x, rc, title):
    c = _card(3, "fees", "감사보수·감사시간", "가장 최근 사업보고서의 '감사용역 체결현황'·'비감사용역 계약체결 현황' 표 (당기·전기·전전기)")
    unit, rows = audit_fees(x) if x else ("", [])
    if not rows:
        return _empty(c, "사업보고서에서 감사용역 체결현황 표를 찾지 못했습니다.")
    trs, evs = [], []
    for r in rows:
        trs.append([r["year"], r["aur"] or "-", _clip(r["cnt"], 40) or "-", r["cpay"] or "-", r["ctim"] or "-", r["fpay"] or "-", r["ftim"] or "-"])
        sec = _FEE_SEC + [r["year"]] + ([] if _none(r["cnt"]) else [_snip(r["cnt"])])
        evs.append(_ev(rc, title, *[_mark(None, r[f], sec=sec + ([r["ctim"]] if f == "ftim" and not _none(r["ctim"]) else []))
                                    for f in ("ctim", "ftim", "cpay") if not _none(r[f])]))
    c["table"] = {"head": ["사업연도", "감사인", "내용", "계약 보수", "계약 시간", "실제 보수", "실제 시간"], "rows": trs, "evs": evs}
    _line(c, f"표에 적힌 단위: {unit or '적혀 있지 않음'} — 보수는 회사가 적은 그대로 보여 줍니다 (단위를 바꿔 계산하지 않음. 머리의 단위와 다른 단위로 적는 회사가 있습니다).")
    hours = {}
    for n in sorted({r["n"] for r in rows}):
        year = next(r["year"] for r in rows if r["n"] == n)
        ct, ft = _hours(rows, n, "ctim"), _hours(rows, n, "ftim")
        hours[n] = (year, ct, ft)
        if ct and ft is not None and abs(ft - ct) / ct > HOUR_GAP:
            _sig(c, "warn" if n == 1 else "info",
                 f"{year} 실제 감사시간 {ft:,.0f}시간이 계약 {ct:,.0f}시간과 {abs(ft - ct) / ct * 100:.0f}% 다름 (어림 기준 {HOUR_GAP * 100:.0f}% — 이 화면이 정한 기준)")
    for n in sorted(hours):
        if n + 1 in hours and hours[n][2] is not None and hours[n + 1][2]:
            a, b = hours[n][2], hours[n + 1][2]
            if abs(a - b) / b > HOUR_SWING:
                _sig(c, "warn" if n == 1 else "info",
                     f"{hours[n][0]} 실제 감사시간 {a:,.0f}시간이 {hours[n + 1][0]} {b:,.0f}시간보다 {abs(a - b) / b * 100:.0f}% {'늘어남' if a > b else '줄어듦'} (어림 기준 {HOUR_SWING * 100:.0f}% — 이 화면이 정한 기준)")
    extra = non_audit(x)
    for e in extra[:6]:
        _line(c, f"비감사용역 {e['year']}: {_clip(e['cnt'], 60)} (계약 {e['crt'] or '-'} · 기간 {e['tim'] or '-'} · 보수 {e['pay'] or '-'}" + (f" · {e['who']}" if not _none(e["who"]) else "") + ")",
              _ev(rc, title, _mark(None, _snip(e["cnt"]), sec=_EXTRA_SEC[e["net"]] + [e["year"]] + ([] if _none(e["crt"]) else [e["crt"]]))))
    if extra:
        _sig(c, "info", f"감사인(네트워크 포함)과 맺은 비감사용역 계약 {len(extra)}건이 적혀 있음 — 독립성 검토 때 확인")
    else:
        _line(c, "비감사용역 계약은 3개 사업연도 모두 적힌 것이 없습니다.")
    y, ct, ft = hours[min(hours)]
    c["say"] = f"{y} 계약 {ct:,.0f}시간 · 실제 {ft:,.0f}시간" if ct is not None and ft is not None else f"{y} 감사시간이 숫자로 적혀 있지 않음"
    c["refs"] = [{"t": title, "rc": rc}]
    return c


_FIN_WORD = re.compile(r"재무제표|재무에\s*관한|재무상태표|손익계산서|현금흐름표|자본변동표|주석|감사보고서|감사의견")


def fix_items(x):
    """정정 공시 앞머리의 '정정사항' 표 → [{item, order(정정요구·명령 관련 여부), why}]. 표를 못 찾으면 []."""
    m = re.search(r"정\s*정\s*신\s*고", x or "")
    if not m:
        return []
    for t in _TABLE.finditer(x, m.start(), m.start() + 300000):
        rows = [[notes._cell(c[2]) for c in _TC.findall(tr)] for tr in _TR.findall(t.group(0))]
        k = next((i for i, r in enumerate(rows) if any("정정사유" in _sq(v) for v in r) and any(_sq(v).startswith("항목") for v in r)), None)
        if k is None:
            continue
        head = [_sq(v) for v in rows[k]]
        i_item = next(i for i, v in enumerate(head) if v.startswith("항목"))
        i_why = next(i for i, v in enumerate(head) if "정정사유" in v)
        i_ord = next((i for i, v in enumerate(head) if "정정요구" in v or "명령" in v), None)
        out = []
        for r in rows[k + 1:]:
            if len(r) != len(head) or not r[i_item].strip():
                continue
            out.append({"item": r[i_item], "why": r[i_why], "order": r[i_ord] if i_ord is not None else ""})
        return out
    return []


def refilings(items, today, years=YEARS):
    """공시 목록 → 최근 years년의 (정기보고서 정정, 감사보고서 제출 공시 정정, 제출기한 연장·지연) — 모두 최신순."""
    since = _since(today, years)
    fixes, notice_fix, ext = [], [], []
    for d in items:
        if d["rcept_dt"] < since:
            continue
        raw = re.sub(r"\s+", " ", d.get("report_nm") or "").strip()
        pre = _PREFIX.match(raw)
        kind, nm = (pre.group(1), raw[pre.end():]) if pre else ("", raw)
        if not dart.own(nm):
            continue
        m = _PERIODIC.match(nm)
        if m and kind:
            fixes.append({"d": d, "kind": kind, "rep": m.group(1) + "보고서", "period": f"{m.group(2)}.{m.group(3)}", "nm": raw})
        elif kind and re.match(r"감사보고서\s*제출", nm):
            notice_fix.append({"d": d, "kind": kind, "nm": raw})
        elif not kind and (re.search(r"제출\s*기한\s*연장", nm) or re.search(r"감사보고서\s*제출\s*지연", nm)):
            ext.append({"d": d, "nm": raw})
    key = lambda e: (e["d"]["rcept_dt"], e["d"]["rcept_no"])
    return sorted(fixes, key=key, reverse=True), sorted(notice_fix, key=key, reverse=True), sorted(ext, key=key, reverse=True)


def card_refile(items, today, read=None):
    c = _card(4, "refile", "다시 낸 보고서", f"최근 {YEARS}년 공시 목록의 정기보고서 정정·감사보고서 제출 공시 정정·제출기한 연장, 가장 최근 정정 {FIX_CAP}건은 정정 원문의 '정정사항' 표")
    if not items:
        return _empty(c, "공시 목록을 받지 못했습니다.")
    read = read or dart.document_xml
    fixes, notice_fix, ext = refilings(items, today)
    for e in notice_fix:
        d = e["d"]
        _line(c, f"{dart._iso(d['rcept_dt'])} {e['nm']} — 거래소에 낸 감사보고서 제출 공시를 고쳤습니다 (감사의견·재무 숫자가 바뀌었는지 확인)", _ev(d["rcept_no"], _title(d)), "bad")
    if notice_fix:
        _sig(c, "bad", f"감사보고서 제출 공시를 정정한 적이 있음 — {len(notice_fix)}건 (가장 최근 {dart._iso(notice_fix[0]['d']['rcept_dt'])})")
    days = {}
    for e in fixes:
        if e["kind"] == "기재정정":
            days.setdefault(e["d"]["rcept_dt"], set()).add((e["rep"], e["period"]))
    bulk = {day: v for day, v in days.items() if len(v) >= 2}
    for day in sorted(bulk, reverse=True):
        what = " · ".join(f"{r} ({p})" for r, p in sorted(bulk[day], key=lambda v: v[1], reverse=True))
        _sig(c, "bad", f"{dart._iso(day)} 하루에 서로 다른 보고기간의 정기보고서 {len(bulk[day])}건을 기재정정 — {what}. 재무제표 재작성일 수 있으니 정정 사유를 확인")
    order_hit = 0
    for i, e in enumerate(fixes[:LINE_CAP]):
        d = e["d"]
        text = f"{dart._iso(d['rcept_dt'])} [{e['kind']}] {e['rep']} ({e['period']})"
        ev, tone = _ev(d["rcept_no"], _title(d)), ("bad" if d["rcept_dt"] in bulk and e["kind"] == "기재정정" else "warn" if e["kind"] == "기재정정" else None)
        if i < FIX_CAP and e["kind"] == "기재정정":
            try:
                its = fix_items(read(d["rcept_no"]))
            except Exception:
                its = None
            if its:
                first = its[0]
                text += f" — 정정 항목 {len(its)}개: {_clip(first['item'], 46)} ({_clip(first['why'], 30) or '사유 없음'})" + (f" 외 {len(its) - 1}개" if len(its) > 1 else "")
                if any(_FIN_WORD.search(v["item"]) for v in its):
                    text += " · 재무제표·감사 관련 항목이 들어 있음"
                if any(_sq(v["order"]) == "예" for v in its):
                    order_hit += 1
                    text += " · 회사가 '정정요구·명령 관련: 예'라고 적음"
                ev = _ev(d["rcept_no"], _title(d), _mark(None, _snip(first["item"]), sec=["정정사항", "정정사유"]),
                         _mark(None, _snip(first["why"]), sec=["정정사항", "정정사유", _snip(first["item"])]) if first["why"].strip() else None)
            elif its is None:
                text += " — 정정 원문을 받지 못했습니다"
            else:
                text += " — 정정 원문에서 '정정사항' 표를 찾지 못했습니다"
        elif e["kind"] != "기재정정":
            text += " — 첨부 서류를 더하거나 고친 것 (본문 정정 아님)"
        _line(c, text, ev, tone)
    if len(fixes) > LINE_CAP:
        _line(c, f"그 밖의 정기보고서 정정 {len(fixes) - LINE_CAP}건은 줄였습니다 (DART 공시 목록에서 확인).")
    plain = [e for e in fixes if e["kind"] == "기재정정" and e["d"]["rcept_dt"] not in bulk]
    if plain:
        _sig(c, "warn", f"정기보고서 기재정정 {len(plain)}건 (가장 최근 {dart._iso(plain[0]['d']['rcept_dt'])} {plain[0]['rep']} ({plain[0]['period']}))")
    if order_hit:
        _sig(c, "warn", f"정정 원문 {order_hit}건에 회사가 '정정요구·명령 관련 여부: 예'라고 적음 — 금융감독원 정정요구가 있었는지 확인")
    for e in ext[:4]:
        d = e["d"]
        _line(c, f"{dart._iso(d['rcept_dt'])} {e['nm']}", _ev(d["rcept_no"], _title(d)), "warn")
    if ext:
        _sig(c, "warn", f"보고서 제출기한 연장·감사보고서 제출 지연 공시 {len(ext)}건 (가장 최근 {dart._iso(ext[0]['d']['rcept_dt'])})")
    if not c["lines"]:
        _line(c, f"최근 {YEARS}년 동안 정기보고서 정정, 감사보고서 제출 공시 정정, 제출기한 연장 공시가 없습니다.")
    n_fix = sum(1 for e in fixes if e["kind"] == "기재정정")
    c["say"] = f"정기보고서 기재정정 {n_fix}건 · 감사보고서 제출 공시 정정 {len(notice_fix)}건 · 기한 연장·지연 {len(ext)}건 (최근 {YEARS}년)"
    return c


_OWNER_PRE = re.compile(r"최대주주변경을수반하는|경영권변경등에관한계약|최대주주인명목회사")


_CEO = re.compile(r"대표이사(?:\([^)]*\))?변경(?:\([^)]*\))?")


def gov_events(items, today, years=YEARS):
    """공시 제목 → {'owner': 최대주주변경, 'ceo': 대표이사변경, 'pre': 변경을 예고하는 계약 공시, 'name': 상호변경, 'addr': 본점소재지변경} (정정 공시 제외, 최신순)."""
    since = _since(today, years)
    out = {"owner": [], "ceo": [], "pre": [], "name": [], "addr": []}
    for d in items:
        raw = re.sub(r"\s+", " ", d.get("report_nm") or "").strip()
        if d["rcept_dt"] < since or raw.startswith("[") or not dart.own(raw):
            continue
        s = _sq(raw)
        k = ("owner" if s == "최대주주변경" else "ceo" if _CEO.fullmatch(s) else "pre" if _OWNER_PRE.search(s)
             else "name" if s.startswith("상호변경") else "addr" if s.startswith("본점소재지변경") else None)
        if k:
            out[k].append(d)
    for v in out.values():
        v.sort(key=lambda d: (d["rcept_dt"], d["rcept_no"]), reverse=True)
    return out


def owner_table(x):
    """사업보고서 '최대주주 변동내역' 표 → (기준일 글, [{date, date_txt, name, cnt, rate, why}])."""
    g = groups(x).get("BSH_CHA")
    if not g:
        return "", []
    base, out = "", []
    for row in _rows(g[0][1]):
        d = {code: t for code, t, _ in row if code}
        base = base or d.get("BASE_DT", "")
        if d.get("BSH_NAME") and not _none(d["BSH_NAME"]):
            out.append({"date": dart.kdate(d.get("BSH_DATE") or ""), "date_txt": d.get("BSH_DATE") or "", "name": d["BSH_NAME"], "cnt": d.get("BSH_CNT", ""),
                        "rate": d.get("BSH_RATE", ""), "why": d.get("BSH_RSN", "")})
    return base, out


def purpose_changes(x):
    """사업보고서 '사업목적 변경 내용' 표 → [{date, date_txt, div, before, after}]."""
    out = []
    for _, body in groups(x).get("BPP_CHG") or []:
        for row in _rows(body):
            d = {code: t for code, t, _ in row if code}
            if d.get("BPP_CHG_DT") and not _none(d["BPP_CHG_DT"]):
                out.append({"date": dart.kdate(d["BPP_CHG_DT"]), "date_txt": d["BPP_CHG_DT"], "div": d.get("BPP_CHG_DIV", ""), "before": d.get("BPP_BFO", ""), "after": d.get("BPP_AFT", "")})
    return out


_OWNER_SEC = ["변동일 최대주주명 소유주식수"]
_PURPOSE_SEC = ["사업목적 변경 내용", "변경일 사업목적"]


def card_gov(x, rc, title, items, today, listed=True):
    c = _card(5, "gov", "지배구조 변동", f"최근 {YEARS}년 거래소 공시 제목(최대주주변경·대표이사변경·상호변경·본점소재지변경, 정정 공시 제외) + 사업보고서 '최대주주 변동내역'·'사업목적 변경 내용' 표")
    if not items and not x:
        return _empty(c, "공시 목록과 사업보고서를 받지 못했습니다.")
    g = gov_events(items, today)
    since_iso = _add_year(today, -YEARS)
    for key, name in (("owner", "최대주주변경"), ("ceo", "대표이사변경")):
        for d in g[key][:6]:
            _line(c, f"{dart._iso(d['rcept_dt'])} {name} 공시", _ev(d["rcept_no"], _title(d)), "warn")
    no, nc = len(g["owner"]), len(g["ceo"])
    law = "외부감사법 제11조 ① 11호(과거 3년간 최대주주 변경 2회 이상 또는 대표이사 교체 3회 이상)"
    if no >= OWNER_HIT or nc >= CEO_HIT:
        what = " · ".join(v for v in (f"최대주주변경 {no}건" if no >= OWNER_HIT else "", f"대표이사변경 {nc}건" if nc >= CEO_HIT else "") if v)
        _sig(c, "bad" if listed else "info", f"최근 {YEARS}년 거래소 공시 {what} — {law}의 감사인 지정 사유에 닿는 횟수"
             + ("" if listed else " (유가증권·코스닥 상장법인이 아니어서 판정하지 않음)"))
    elif no or nc:
        _sig(c, "warn" if listed else "info", f"최근 {YEARS}년 최대주주변경 {no}건 · 대표이사변경 {nc}건 — {law} 기준에는 못 미침"
             + ("" if listed else " (유가증권·코스닥 상장법인이 아니어서 판정하지 않음)"))
    if no or nc:
        _line(c, f"세는 방법: 오늘부터 {YEARS}년 전({since_iso})까지의 거래소 공시 건수 (정정 공시·종속회사 공시 제외). 실제 판단 기준일은 지정대상 선정일이고(외부감사규정 제12조 ⑧), "
                 "각자대표 추가·공동대표 선임처럼 '교체'가 아닌 변경도 건수에 들어 있을 수 있습니다 — 공시 원문으로 확인하세요.")
    else:
        _line(c, f"최근 {YEARS}년 동안 최대주주변경·대표이사변경 거래소 공시가 없습니다.")
    if g["pre"]:
        d = g["pre"][0]
        _line(c, f"최대주주 변경을 수반하는 계약·경영권 변경 계약 공시 {len(g['pre'])}건 (가장 최근 {dart._iso(d['rcept_dt'])} {_clip(d['report_nm'], 40)}) — 계약 단계의 공시라 변경 횟수에는 세지 않았습니다",
              _ev(d["rcept_no"], _title(d)), "info")
        _sig(c, "info", f"최대주주 변경을 수반하는 계약·경영권 변경 계약 공시 {len(g['pre'])}건 — 최대주주가 바뀌는 중일 수 있음")
    base, owners = owner_table(x) if x else ("", [])
    recent = [o for o in owners if o["date"] and o["date"] >= since_iso]
    for o in recent[:4]:
        _line(c, f"사업보고서 최대주주 변동내역: {o['date']} {o['name']} (지분율 {o['rate'] or '-'}% · {_clip(o['why'], 40) or '-'})",
              _ev(rc, title, _mark(None, o["name"], sec=_OWNER_SEC + [o["date_txt"]])))
    if owners and not recent:
        o = owners[-1]
        _line(c, f"사업보고서 최대주주 변동내역(기준일 {base or '-'}): 최근 {YEARS}년 안의 변동은 적혀 있지 않습니다 — 마지막으로 적힌 변동 {o['date'] or o['date_txt']} {o['name']}",
              _ev(rc, title, _mark(None, o["name"], sec=_OWNER_SEC + [o["date_txt"]])))
    for key, name in (("name", "상호변경"), ("addr", "본점소재지변경")):
        if g[key]:
            d = g[key][0]
            _line(c, f"{name} 공시 {len(g[key])}건 (가장 최근 {dart._iso(d['rcept_dt'])})", _ev(d["rcept_no"], _title(d)), "info")
    if g["name"]:
        _sig(c, "info", f"최근 {YEARS}년 상호변경 {len(g['name'])}건 — 예전 상호로 낸 공시·계약이 있는지 확인")
    by_day = {}
    for p in purpose_changes(x) if x else []:
        if p["date"] and p["date"] >= since_iso:
            by_day.setdefault((p["date"], p["date_txt"]), []).append(p)
    for (day, txt), ps in sorted(by_day.items(), reverse=True)[:3]:
        first = next((p for p in ps if not _none(p["after"])), ps[0])
        show = first["after"] if not _none(first["after"]) else first["before"]
        _line(c, f"사업목적 변경 {day}: {len(ps)}건 ({' · '.join(sorted({p['div'] for p in ps if p['div']})) or '-'}) — {_clip(show, 50)}" + (f" 외 {len(ps) - 1}건" if len(ps) > 1 else ""),
              _ev(rc, title, _mark(None, _snip(show), sec=_PURPOSE_SEC + [txt]) if not _none(show) else _mark(None, txt, sec=_PURPOSE_SEC)), "info")
    n_new = sum(len(v) for v in by_day.values())
    if n_new:
        _sig(c, "info", f"최근 {YEARS}년 사업목적 변경 {n_new}건 — 새 사업이 실제 매출·투자로 이어졌는지 확인")
    c["say"] = f"최대주주변경 {no}건 · 대표이사변경 {nc}건 · 상호변경 {len(g['name'])}건 · 사업목적 변경 {n_new}건 (최근 {YEARS}년)"
    return c


_ELSEWHERE = ("최대주주 변경", "보고서 제출기한 연장", "유상증자")
_SUIT = re.compile(r"소송등의제기|소송등의판결|경영권분쟁소송")


def card_events(items, today):
    c = _card(6, "events", "사건·제재", f"최근 {YEARS}년 공시 제목 — 횡령·배임, 불성실공시, 회생·파산, 회계처리기준 위반, 관리종목·거래정지(④ 상장 유지 점검과 같은 분류), 소송")
    if not items:
        return _empty(c, "공시 목록을 받지 못했습니다.")
    evs = [e for e in listing.events(items, today, years=YEARS, limit=200) if e["group"].replace(" (종속회사)", "") not in _ELSEWHERE]
    since, seen = _since(today), {}
    for d in items:
        nm = re.sub(r"\s+", " ", d.get("report_nm") or "").strip()
        if d["rcept_dt"] < since or not _SUIT.search(_sq(nm)) or listing.classify(nm):
            continue
        mine = dart.own(nm)
        key = re.sub(r"\[.*?\]|\s", "", nm)
        if key in seen:
            seen[key]["n"] += 1
            continue
        seen[key] = e = {"date": dart._iso(d["rcept_dt"]), "title": nm, "tone": "warn" if mine else "info", "group": "소송" + ("" if mine else " (종속회사)"), "rc": d["rcept_no"], "n": 1}
        evs.append(e)
    evs.sort(key=lambda e: (e["date"], e["rc"]), reverse=True)
    if not evs:
        _line(c, f"최근 {YEARS}년 동안 횡령·배임, 불성실공시, 소송, 회생·파산, 회계처리기준 위반, 관리종목·거래정지 공시가 없습니다.")
        c["say"] = "사건·제재 공시 없음"
        return c
    groups_ = {}
    for e in evs:
        groups_.setdefault(e["group"], []).append(e)
    order = sorted(groups_, key=lambda k: groups_[k][0]["date"], reverse=True)
    order.sort(key=lambda k: -max(TONE[e["tone"]] for e in groups_[k]))
    groups_ = {k: groups_[k] for k in order}
    for name, es in groups_.items():
        tone = max((e["tone"] for e in es), key=TONE.get)
        if tone in ("bad", "warn"):
            _sig(c, tone, f"{name} 공시 {sum(e['n'] for e in es)}건 (가장 최근 {es[0]['date']} {_clip(es[0]['title'], 44)})")
    for e in evs[:LINE_CAP]:
        _line(c, f"{e['date']} [{e['group']}] {_clip(e['title'], 70)}" + (f" — 같은 제목 {e['n']}건" if e["n"] > 1 else ""), _ev(e["rc"], f"{e['title']} ({e['date']})"),
              e["tone"] if e["tone"] in ("bad", "warn") else None)
    if len(evs) > LINE_CAP:
        _line(c, f"그 밖의 공시 {len(evs) - LINE_CAP}건은 줄였습니다 (④ 상장 유지 점검의 사건 공시 목록에서 볼 수 있습니다).")
    c["say"] = " · ".join(f"{k} {sum(e['n'] for e in v)}건" for k, v in list(groups_.items())[:5])
    return c


_XB = re.compile(r"\{XBRL\}(BS|IS|CF)(?:_([CS]))?\d*$")
_UNIT_FX = re.compile(r"단위\s*[:：]\s*((?!KRW)[A-Z]{3}|[^\s)원]{0,5}(?:달러|위안|엔|유로))")
_UNIT = re.compile(r"단위\s*[:：]\s*(백만\s*원|천\s*원|억\s*원|원)")
_UNIT_K = {"원": 1.0, "천원": 1e3, "백만원": 1e6, "억원": 1e8}
_NUMBERING = re.compile(r"^[\sIVXⅠ-Ⅻ\d.()]+")
_LINES = [
    ("rev", "매출", "IS", r"ifrs-full_Revenue$", r"^(?:매출액|매출|영업수익|수익\(매출액\)|수익)$"),
    ("op", "영업손익", "IS", r"dart_OperatingIncomeLoss$", r"^영업(?:이익|손실|손익)"),
    ("ni", "당기순손익", "IS", r"ifrs-full_ProfitLoss$", r"^(?:연결)?(?:당기|반기|분기)?순(?:이익|손실|손익)"),
    ("cfo", "영업활동현금흐름", "CF", r"ifrs-full_CashFlowsFromUsedInOperatingActivities$", r"^영업활동.{0,8}현금흐름"),
    ("assets", "자산총계", "BS", r"ifrs-full_Assets$", r"^자산총계$"),
    ("liab", "부채총계", "BS", r"ifrs-full_Liabilities$", r"^부채총계$"),
    ("equity", "자본총계", "BS", r"ifrs-full_Equity$", r"^자본총계$"),
]
_MORE = [
    ("ca", "유동자산", "BS", r"ifrs-full_CurrentAssets$", r"^유동자산(?:합계)?$"),
    ("cl", "유동부채", "BS", r"ifrs-full_CurrentLiabilities$", r"^유동부채(?:합계)?$"),
]
_KIND = {"BS": "재무상태표", "IS": "손익계산서", "CF": "현금흐름표"}


def _slots(vals, flip):
    """값 칸들 → [당기, 전기, 전전기] 자리에 (적힌 글자, 숫자)."""
    out = [None, None, None]
    for i, (_, t, attrs) in enumerate(vals[:6]):
        ctx = re.search(r'ACONTEXT="(BPFY|PFY|CFY)', attrs)
        j = {"CFY": 0, "PFY": 1, "BPFY": 2}[ctx.group(1)] if ctx else i
        if j < 3 and out[j] is None:
            v = _amount(t, bool(re.search(r'ANEGATED="Y"', attrs)))
            out[j] = (t, -v if flip and v and v > 0 else v)
    return out


def _old_basis(x, pos):
    """'_C'·'_S'가 없는 재무제표 표의 구분 — 바로 앞 절 제목이 '4. 재무제표'면 별도, 아니면 연결."""
    a = x.rfind("<TITLE", 0, pos)
    m = _TITLE_TAG.match(x, a) if a >= 0 else None
    name = _sq(notes._cell(m.group(1))) if m else ""
    return "S" if name.endswith("재무제표") and "연결" not in name else "C"


def _cells_say(r, n=3):
    """재무제표 한 줄의 칸 글자 — 원화는 억원으로. 외화이거나 단위를 모르면 적힌 수 그대로 (원으로 짐작하지 않는다)."""
    raw = "unit" in r and r["unit"] is None
    return [(t or "-") if raw else _eok(v) for v, t in list(zip(r["vals"], r["texts"]))[:n]]


def statements(x):
    """사업보고서 재무제표 본문(XBRL 표) → {'S': 별도, 'C': 연결} 각각 {'years': [{'label','end'}], 'rows': {열쇠: {label, title, texts, vals(원)}}}."""
    out = {}
    for m in _GROUP.finditer(x or ""):
        cls = re.search(r'ACLASS="([^"]*)"', m.group(1))
        k = cls and _XB.match(cls.group(1))
        tabs = _TABLE.findall(m.group(2)) if k else []
        if len(tabs) < 2:
            continue
        kind, basis = k.group(1), k.group(2) or _old_basis(x, m.start())
        tm = re.search(r"<TITLE[^>]*>(.*?)</TITLE>", m.group(2), re.S | re.I)
        title = notes._cell(tm.group(1)) if tm else ""
        u = _UNIT.search(notes._cell(tabs[0]))
        mult = _UNIT_K.get(_sq(u.group(1)), 1.0) if u else 1.0
        fx = None if u else _UNIT_FX.search(notes._cell(tabs[0]))
        money = None if u else _sq(fx.group(1)) if fx else "단위 모름"
        st = out.setdefault(basis, {"years": [], "rows": {}, "full": {}})
        if not st["years"]:
            for cells in _rows(tabs[0]):
                a, ds = re.search(r"제\s*(\d+)\s*기", cells[0][1]), re.findall(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", cells[0][1])
                if a and ds:
                    st["years"].append({"label": f"제{a.group(1)}기", "end": "%04d-%02d-%02d" % tuple(map(int, ds[-1]))})
        for tab in tabs[1:]:
            for cells in _rows(tab):
                if len(cells) < 2 or cells[0][0]:
                    continue
                label = cells[0][1]
                norm = _sq(_NUMBERING.sub("", label))
                code = next((cd for cd, _, _ in cells[1:] if cd), "")
                whole = _slots(cells[1:], False)
                if norm and any(s and s[1] is not None for s in whole):
                    st["full"].setdefault(kind, []).append({"label": label, "title": title, "code": code, "unit": mult if u else None, "texts": [s[0] if s else None for s in whole],
                                                            "vals": [s[1] * mult if s and s[1] is not None else None for s in whole]})
                for key, _, knd, cre, lre in _LINES + _MORE:
                    if knd != kind:
                        continue
                    rank = 0 if re.search(cre, code) else 1 if re.match(lre, norm) else None
                    if rank is None or (key in st["rows"] and st["rows"][key]["rank"] <= rank):
                        continue
                    flip = not code and bool(re.fullmatch(r"(?:영업|(?:연결)?(?:당기|반기|분기)?순)손실", norm))
                    sl = _slots(cells[1:], flip)
                    if all(s is None or s[1] is None for s in sl):
                        continue
                    st["rows"][key] = {"label": label, "title": title, "rank": rank, "texts": [s[0] if s else None for s in sl],
                                       "vals": [s[1] * mult if s and s[1] is not None else None for s in sl],
                                       "unit": mult if u else None, "money": money}
    return out


def _streak(vals):
    """당기부터 거슬러 연속으로 0보다 작은 사업연도 수."""
    n = 0
    for v in vals:
        if v is None or v >= 0:
            break
        n += 1
    return n


_TITLE_TAG = re.compile(r"<TITLE[^>]*>(.*?)</TITLE>", re.S | re.I)
_P_TAG = re.compile(r"<P\b[^>]*>(.*?)</P>", re.S | re.I)
_NOTE_HEAD = re.compile(r"^\s*(\d{1,2})\s*\.\s*([가-힣][가-힣\s·ㆍ,및과와등()]{1,40})")
_NOTE_TAIL = re.compile(r"\s*\((?:연결|별도)\)\s*$")
_NOTE_BODY = re.compile(r"(?<=[가-힣)])\s*(?:당기\s*(?:및|와|말)|전기\s*말|보고기간|당사는|회사는|연결실체는|연결회사는|지배기업은|\(\d\))")
_FIN_NOTE = re.compile(r"금융(?:이익|수익|손익|원가|비용)")
_CF_NOTE = re.compile(r"현금흐름|영업(?:활동|에서|으로부터)?.{0,8}창출")
_INT_ROW = re.compile(r"이자비용(?:\((?:금융(?:원가|비용)|주?[\d,*]+|\*+\d*)\))*")
BIG_MOVE = 0.30
BIG_BASE = 0.01
BIG_CAP = 10
_FIN_CO = re.compile(r"^6[456]")


def note_section(x, sep=True):
    """사업보고서의 '재무제표 주석'(sep) 또는 '연결재무제표 주석' 절 → (시작, 끝, 절 제목) — 없으면 None."""
    ts = [(m.start(), notes._cell(m.group(1)).strip()) for m in _TITLE_TAG.finditer(x or "")]
    want = re.compile(r"^\d+\.\s*재무제표\s*주석$" if sep else r"^\d+\.\s*연결\s*재무제표\s*주석$")
    for i, (p, t) in enumerate(ts):
        if want.match(t):
            end = x.find("</SECTION-2>", p)
            return p, end if end > 0 else next((q for q, u in ts[i + 1:] if re.match(r"^\d+\.\s", u)), len(x)), t
    return None


def _anchor(x, pos, text):
    """원문 BODY를 빈칸 없이 이어 붙였을 때 pos 자리의 text가 몇 번째인지 → 그만큼 같은 글을 되풀이한 길잡이 목록.
    화면은 길잡이를 차례로 찾아 좁혀 가므로, 앞쪽의 '…주석 참조' 같은 글에 걸리지 않고 바로 그 제목에 닿는다."""
    m = re.search(r"<BODY[^>]*>", x)
    s = _sq(html.unescape(re.sub(r"<[^>]+>", "", x[m.end() if m else 0:pos].replace("&cr;", " "))))
    return [text] * (s.count(_sq(text)) + 1)


def _head_mark(x, hd):
    """주석 제목 'N. 제목'에 칠할 자리 (같은 제목이 앞에 있으면 건너뛴다)."""
    k = f"{hd['no']}. {hd['title']}"
    return _mark(None, k, sec=_anchor(x, hd["pos"], k)[:-1] or None)


_CELL_TAG = re.compile(r"<TABLE\b[^>]*>(?:(?!</TABLE>|<T[DHEU]\b).)*<T[DHEU]\b[^>]*>((?:(?!</T[DHEU]>|<T[DHEU]\b).)*)</T[DHEU]>(?:(?!</TABLE>|<T[DHEU]\b).)*</TABLE>", re.S | re.I)


def note_heads(x, a, b):
    """주석 절 안의 번호 붙은 주석 제목 ('28. 금융수익과 금융비용') → [{pos, no, title, text}].
    글 문단(P)에 적힌 제목과 주석마다 단 작은 제목(TITLE)을 함께 본다. 번호가 앞에서부터 커지는 가장 긴 줄만 제목으로 친다
    (주석 안의 '1. … 2. …' 목록이나 '3. …'으로 시작하는 문단을 제목으로 잘못 잡지 않으려고).
    그렇게 찾은 제목이 열 개도 안 되면 제목을 한 칸짜리 표에 적은 보고서인지 보고, 그쪽이 두 배 넘게 많을 때만 쓴다."""
    got = _heads_in(x, a, b, (_P_TAG, _TITLE_TAG))
    if len(got) < 10:
        alt = _heads_in(x, a, b, (_P_TAG, _TITLE_TAG, _CELL_TAG))
        got = alt if len(alt) >= 10 and len(alt) > 2 * len(got) else got
    return got


def _heads_in(x, a, b, pats):
    found = []
    for pat in pats:
        for m in pat.finditer(x, a, b):
            if m.start() == a:
                continue
            t = notes._cell(m.group(1)).strip()
            h = _NOTE_HEAD.match(t)
            if h and len(t) < 3000:
                found.append((m.start(), int(h.group(1)), h, t))
    found.sort(key=lambda v: v[0])
    best, prev = [1] * len(found), [-1] * len(found)
    for i in range(len(found)):
        for j in range(i):
            if found[j][1] < found[i][1] and best[j] + 1 > best[i]:
                best[i], prev[i] = best[j] + 1, j
    i = max(range(len(found)), key=lambda k: (best[k], -k)) if found else -1
    keep = []
    while i >= 0:
        keep.append(found[i])
        i = prev[i]
    return [{"pos": pos, "no": str(no), "title": _NOTE_TAIL.sub("", re.sub(r"[\s(]+$", "", _NOTE_BODY.split(h.group(2))[0])).strip(), "text": _clip(t, 60)}
            for pos, no, h, t in reversed(keep)]


def _term_at(x, a, b):
    """표 바로 앞 글 [a, b)에 마지막으로 적힌 기간 — '당'·'전' 또는 None."""
    hits = re.findall(r"(당|전)(?:기|반기|분기)(?:말|중|동안)?", _sq(notes._cell(x[a:b])))
    return hits[-1] if hits else None


def _won_unit(x, a, b):
    u = list(_UNIT.finditer(notes._cell(x[a:b])))
    return _sq(u[-1].group(1)) if u else None


def _flip(head):
    """표 머리글(칸마다 빈칸을 뺀 것)에서 두 숫자 칸의 순서 → True(전기가 앞) · False(당기가 앞) · None(알 수 없음). '당기·전기' → '제N기' → 연도 순서로 본다."""
    cur, prev = re.search(r"당\)?(?:기|반기|분기)", head), re.search(r"전\)?(?:기|반기|분기)", head)
    if cur and prev:
        return prev.start() < cur.start()
    terms = [int(v) for v in re.findall(r"제(\d+)\(?당?\)?기", head)] or [int(v) for v in re.findall(r"(?<!\d)(20\d\d)(?!\d)", head)]
    return terms[0] < terms[1] if len(terms) >= 2 and terms[0] != terms[1] else None


def interest(x):
    """별도 재무제표 주석의 '이자비용' 줄 → {cur, prev (원), texts, head, unit} 또는 {why: 못 읽은 까닭}.
    금융수익·금융원가 주석 표에서 먼저 찾고, 거기에 없으면 현금흐름 주석의 조정 항목에서 찾는다 (리스·범주별 손익 주석의 이자비용은 일부라서 쓰지 않는다).
    숫자가 두 칸(당기·전기)이고 단위와 칸의 기간을 찾았을 때만 읽는다. 당기 표와 전기 표를 따로 둔 표준 주석은 두 표를 짝짓는다."""
    s = note_section(x, True)
    if not s:
        return {"why": "사업보고서에서 '재무제표 주석' 절을 찾지 못했습니다"}
    a, b, stitle = s
    hs, bad = note_heads(x, a, b), None
    found = []
    for t in _TABLE.finditer(x, a, b):
        hd = [h for h in hs if h["pos"] < t.start()]
        name = _sq(hd[-1]["title"]) if hd else ""
        rank = 0 if _FIN_NOTE.search(name) else 1 if _CF_NOTE.search(name) else None
        if rank is None:
            continue
        rows = _rows(t.group(0))
        hit = next(((i, j) for i, r in enumerate(rows) for j in (0, 1) if j < len(r) and _INT_ROW.fullmatch(_sq(r[j][1]))), None)
        if hit:
            found.append((rank, hd[-1], t, rows, *hit))
    found.sort(key=lambda f: (f[0], f[2].start()))
    pairs = {}
    for rank, hd, t, rows, k, j in found:
        name = f"{hd['no']}. {hd['title']}"
        vals = [c[1].strip() for c in rows[k][j + 1:] if c[1].strip()]
        head = dict(hd, anchor=_anchor(x, hd["pos"], name))
        ok = all(_amount(v) is not None or re.fullmatch(r"[-–—]", v) for v in vals)
        unit = _won_unit(x, hd["pos"], t.start() + max(t.group(0).find("이자"), 0))
        if len(vals) == 1 and ok:
            before = [q.end() for q in _TABLE.finditer(x, hd["pos"], t.start()) if any(len(r) > 1 and _amount(r[-1][1].strip()) is not None for r in _rows(q.group(0)))]
            term = _term_at(x, before[-1] if before else hd["pos"], t.start())
            got = pairs.setdefault(hd["no"], {})
            if term and unit:
                got.setdefault(term, (vals[0], unit))
            if len(got) == 2:
                nums = [abs(_amount(got[q][0]) or 0.0) * _UNIT_K[got[q][1]] for q in ("당", "전")]
                return {"cur": nums[0], "prev": nums[1], "texts": [got["당"][0], got["전"][0]], "head": head, "unit": got["당"][1], "sec": stitle}
        if len(vals) != 2 or not ok:
            why = f"'{name}' 주석의 '이자비용' 줄에 숫자가 {len(vals)}칸 있어 당기·전기를 가를 수 없습니다"
        elif not unit:
            why = f"'{name}' 주석에서 금액 단위를 찾지 못했습니다"
        else:
            flip = _flip(" ".join(_sq(c[1]) for r in rows[:k] for c in r))
            if flip is None:
                why = f"'{name}' 주석 표에서 당기·전기 칸 이름을 찾지 못했습니다"
            else:
                nums = [abs(_amount(v) or 0.0) * _UNIT_K[unit] for v in vals]
                if flip:
                    nums, vals = nums[::-1], vals[::-1]
                return {"cur": nums[0], "prev": nums[1], "texts": vals, "head": head, "unit": unit, "sec": stitle}
        bad = bad or {"why": why, "head": head, "sec": stitle}
    return bad or {"why": "금융수익·금융원가(금융비용) 주석 표에서 '이자비용' 줄을 찾지 못했습니다"}


def _ratio(a, b):
    return None if a is None or not b else a / b


def _pct(v):
    return "-" if v is None else f"{v * 100:,.1f}%"


def _times(v):
    return "-" if v is None else f"{v:,.2f}배"


def big_moves(st):
    """한 기준(별도 또는 연결)의 전체 줄에서 크게 움직인 계정 (어림) → [(표 종류, 줄, 증감, 증감률)], 큰 것부터."""
    rows = st["rows"]
    base = {"BS": (rows.get("assets") or {}).get("vals"), "CF": (rows.get("assets") or {}).get("vals"),
            "IS": (rows.get("rev") or {}).get("vals") or (rows.get("assets") or {}).get("vals")}
    out = []
    for kind, lst in st.get("full", {}).items():
        ref = base.get(kind)
        if not ref or not ref[0]:
            continue
        floor = abs(ref[0]) * BIG_BASE
        for r in lst:
            cur, prev = r["vals"][0], r["vals"][1]
            if cur is None or prev is None or _sq(_NUMBERING.sub("", r["label"])) in ("자산총계", "부채총계", "자본총계", "부채와자본총계", "자본과부채총계"):
                continue
            d = cur - prev
            if abs(d) < floor or (prev and abs(d) / abs(prev) < BIG_MOVE):
                continue
            out.append((kind, r, d, d / abs(prev) if prev else None))
    out.sort(key=lambda z: -abs(z[2]))
    return out


def _rmarks(r):
    """재무제표 한 줄의 값 칸들 → 형광펜 자리."""
    return [_mark(r["label"], t, sec=[r["title"]] if r["title"] else None) for t in r["texts"] if t and not _none(t) and _sq(t) != "0"]


def _int_marks(ir, only=None):
    """이자비용 줄의 칸 → 형광펜 자리. only = 0(당기 칸만) 또는 1(전기 칸만)."""
    texts = ir["texts"] if only is None else [ir["texts"][only]]
    return [_mark("이자비용", t, sec=ir["head"]["anchor"]) for t in texts if t and not re.fullmatch(r"[-–—]", t)]


def _coverage(c, x, st, ylab, rc, title, listed, prev_read, fin_co):
    """이자보상배율 = 영업이익 ÷ 이자비용 (외부감사규정 제12조 ③, 별도재무제표). 3개 사업연도 연속 1 미만이면 외부감사법 제11조 ① 6호 다목."""
    lead = "별도 이자보상배율 (영업손익 ÷ 이자비용)"
    if fin_co:
        _line(c, f"{lead}: 금융·보험업 회사는 영업이익 산정 방식이 달라(외부감사규정 제12조 ③) 계산하지 않았습니다.")
        return
    op = (st.get("S") or {"rows": {}})["rows"].get("op")
    if not op:
        _line(c, f"{lead}: 별도 손익계산서에서 영업손익 줄을 읽지 못해 계산하지 않았습니다.")
        return
    if op.get("unit", 1.0) is None:
        _line(c, f"{lead}: 별도 손익계산서 머리에 금액 단위가 적혀 있지 않아(단위 모름) 계산하지 않았습니다. "
                 "보고서의 손익계산서 단위와 주석의 이자비용으로 직접 확인하세요.", _ev(rc, title, *_rmarks(op)))
        return
    ir = interest(x)
    if "why" in ir:
        hd = ir.get("head")
        _line(c, f"{lead}: 못 읽음 — {ir['why']}. 별도 재무제표 주석의 금융원가에서 이자비용을 직접 확인하세요.",
              _ev(rc, title, _mark(None, f"{hd['no']}. {hd['title']}", sec=hd["anchor"][:-1] or None)) if hd else None)
        return
    ints, src = [ir["cur"], ir["prev"], None], [(rc, title, ir)]
    rat = [_ratio(op["vals"][i], ints[i]) for i in range(2)] + [None]
    below = lambda v: v is not None and v < 1
    memo = ""
    if below(rat[0]) and below(rat[1]) and prev_read:
        got = prev_read()
        ir2 = interest(got[2]) if got and got[2] else {"why": "전년도 사업보고서 원문을 받지 못했습니다"}
        if "why" in ir2:
            memo = f" · 전전기 이자비용은 못 읽음 ({ir2['why']})"
        else:
            ints[2], rat[2] = ir2["prev"], _ratio(op["vals"][2], ir2["prev"])
            src.append((got[0], got[1], ir2))
    n = 0
    for v in rat:
        if not below(v):
            break
        n += 1
    part = lambda i: (f"{ylab[i]} {_times(rat[i])} (영업손익 {_eok(op['vals'][i])} ÷ 이자비용 {_eok(ints[i])})" if rat[i] is not None
                      else f"{ylab[i]} 이자비용 없음" if ints[i] == 0 else None)
    nums = " · ".join(p for p in (part(i) for i in range(3)) if p)
    if n >= LOSS_YEARS:
        _sig(c, "bad" if listed else "info", f"별도 이자보상배율이 {LOSS_YEARS}개 사업연도 연속 1 미만 ({nums}) — 외부감사법 제11조 ① 6호 다목의 감사인 지정 사유"
             + ("" if listed else " (유가증권·코스닥 상장법인이 아니어서 판정하지 않음)"))
    elif n == LOSS_YEARS - 1:
        _sig(c, "warn" if listed else "info", f"별도 이자보상배율이 최근 {n}개 사업연도 연속 1 미만 ({nums}) — 한 해 더 이어지면 외부감사법 제11조 ① 6호 다목"
             + (memo and " (전전기는 읽지 못함)") + ("" if listed else " (유가증권·코스닥 상장법인이 아니어서 판정하지 않음)"))
    head = ir["head"]
    _line(c, f"{lead}: {nums} — 당기부터 연속 1 미만 {n}개 사업연도. 이자비용은 주석 '{head['no']}. {_clip(head['title'], 24)}' (단위 {ir['unit']}){memo}",
          _ev(rc, title, *_rmarks(op), *_int_marks(ir)), "bad" if n >= LOSS_YEARS and listed else "warn" if n == LOSS_YEARS - 1 and listed else None)
    for rc2, t2, ir2 in src[1:]:
        _line(c, f"전전기 이자비용 {_eok(ints[2])} — 전년도 사업보고서 주석 '{ir2['head']['no']}. {_clip(ir2['head']['title'], 24)}'의 전기 칸", _ev(rc2, t2, *_int_marks(ir2, 1)))


_RATIOS = [("부채비율", "부채총계 ÷ 자본총계", "liab", "equity"), ("유동비율", "유동자산 ÷ 유동부채", "ca", "cl"),
           ("영업이익률", "영업손익 ÷ 매출", "op", "rev"), ("순이익률", "당기순손익 ÷ 매출", "ni", "rev")]


def _ratios(c, st, ylab, rc, title):
    """주요 비율 (별도가 있으면 별도, 없으면 연결) — 적힌 숫자로 나눈 값만."""
    basis = "S" if "S" in st else "C"
    rows, bname = st[basis]["rows"], "별도" if basis == "S" else "연결"
    for name, how, a, b in _RATIOS:
        ra, rb = rows.get(a), rows.get(b)
        if not ra or not rb:
            continue
        vals = []
        for i in range(3):
            va, vb = ra["vals"][i], rb["vals"][i]
            if va is None or vb is None:
                continue
            vals.append(f"{ylab[i]} " + ("자본총계 0 이하" if name == "부채비율" and vb <= 0 else _pct(_ratio(va, vb))))
        if vals:
            _line(c, f"{bname} {name} ({how}): " + " · ".join(vals), _ev(rc, title, *_rmarks(ra), *_rmarks(rb)))


def _folds(c, st, ylab, rc, title):
    """접어 두는 표: 크게 움직인 계정(어림) · 재무제표 전체 줄."""
    folds = []
    basis = "S" if "S" in st else "C"
    bname = "별도" if basis == "S" else "연결"
    moves = big_moves(st[basis])
    rule = f"어림: 전기 대비 {BIG_MOVE:.0%} 넘게 변하고 증감액이 자산총계(손익 줄은 매출)의 {BIG_BASE:.0%} 이상"
    _line(c, f"크게 움직인 계정 ({bname}, {rule}): " + (f"{len(moves)}개 — 아래 '크게 움직인 계정' 표" + (f"에 큰 것부터 {BIG_CAP}개" if len(moves) > BIG_CAP else "") if moves else "없음"))
    if moves:
        folds.append({"t": f"크게 움직인 계정 — {bname} ({rule})",
                      "table": {"head": ["과목", "표", ylab[0], ylab[1], "증감", "증감률"],
                                "rows": [[r["label"], _KIND[k], *_cells_say(r, 2), ("+" if d > 0 else "") + (_eok(d) if r.get("unit", 1) is not None else f"{d:,.0f}"), "새로 생김" if p is None else f"{p:+.0%}"]
                                         for k, r, d, p in moves[:BIG_CAP]],
                                "evs": [_ev(rc, title, *_rmarks(r)) for _, r, _, _ in moves[:BIG_CAP]]}})
    for b, bn in (("S", "별도"), ("C", "연결")):
        for k in ("BS", "IS", "CF"):
            lst = (st.get(b) or {}).get("full", {}).get(k) or []
            if lst:
                folds.append({"t": f"{bn} {_KIND[k]} 전체 줄 ({len(lst)}줄)",
                              "table": {"head": ["억원"] + ylab[:3], "rows": [[r["label"]] + _cells_say(r) for r in lst],
                                        "evs": [_ev(rc, title, *_rmarks(r)) for r in lst]}})
    c["folds"] = folds


def card_numbers(x, rc, title, listed=True, prev_read=None, fin_co=False):
    c = _card(7, "numbers", "3개 사업연도 숫자", "가장 최근 사업보고서의 재무제표 본문 (연결·별도 재무상태표, 손익계산서, 현금흐름표의 당기·전기·전전기 칸)")
    st = statements(x) if x else {}
    st = {b: s for b, s in st.items() if s["rows"]}
    if not st:
        return _empty(c, "사업보고서에서 재무제표 본문 표를 찾지 못했습니다.")
    years = (st.get("S") or st.get("C"))["years"][:3]
    ylab = [f"{y['label']} ({y['end'][:7]})" for y in years] + ["당기", "전기", "전전기"][len(years):]
    rows, evs = [], []
    for basis, bname in (("S", "별도"), ("C", "연결")):
        for key, name, *_ in _LINES:
            r = (st.get(basis) or {"rows": {}})["rows"].get(key)
            if not r:
                continue
            rows.append([f"{bname} {name}" + (f" ({r['money']})" if r.get("money") else "")] + _cells_say(r))
            evs.append(_ev(rc, title, *[_mark(r["label"], t, sec=[r["title"]] if r["title"] else None) for t in r["texts"] if t and not _none(t) and _sq(t) != "0"]))
    c["table"] = {"head": ["억원"] + ylab[:3], "rows": rows, "evs": evs}
    odd = sorted({r["money"] for s in st.values() for r in s["rows"].values() if r.get("money")})
    if odd:
        _line(c, f"재무제표의 단위가 원이 아니어서({' · '.join(odd)}) 원으로 바꾸지 않고 적힌 수 그대로 보여 줍니다." if odd != ["단위 모름"] else
              "재무제표 머리에 금액 단위가 적혀 있지 않은 표가 있어, 그 표는 적힌 수 그대로 보여 줍니다 (단위 모름).")
    _line(c, "판단 기준: 직전 사업연도를 포함한 3개 사업연도, 회사가 증권선물위원회에 낸 재무제표(별도재무제표) 기준 (외부감사규정 제12조 ②·③, 금융위원회 2023.6.9 '회계제도 보완방안'). "
             "이 사유로 이미 감사인을 지정받은 회사는 지정기간이 끝난 다음 사업연도부터 다시 셉니다.")
    for key, name, mok in (("op", "영업손익", "가목"), ("cfo", "영업활동현금흐름", "나목")):
        basis = "S" if (st.get("S") or {"rows": {}})["rows"].get(key) else "C"
        r = st[basis]["rows"].get(key) if basis in st else None
        if not r:
            _line(c, f"{name} 줄을 재무제표에서 찾지 못했습니다 — 손익계산서·현금흐름표를 직접 확인하세요.")
            continue
        bname = "별도" if basis == "S" else "연결"
        n = _streak(r["vals"])
        nums = " · ".join(f"{ylab[i]} {t}" for i, (v, t) in enumerate(zip(r["vals"], _cells_say(r))) if v is not None)
        ev = _ev(rc, title, *[_mark(r["label"], t, sec=[r["title"]] if r["title"] else None) for t in r["texts"] if t and not _none(t) and _sq(t) != "0"])
        tail = "" if basis == "S" else " (별도 재무제표에서 이 줄을 읽지 못해 연결로 봄 — 지정 사유 판단은 별도 기준)"
        if n >= LOSS_YEARS:
            _sig(c, "bad" if listed else "info", f"{bname} {name}이 {LOSS_YEARS}개 사업연도 연속 0보다 작음 ({nums}) — 외부감사법 제11조 ① 6호 {mok}의 감사인 지정 사유{tail}"
                 + ("" if listed else " (유가증권·코스닥 상장법인이 아니어서 판정하지 않음)"))
        elif n == LOSS_YEARS - 1:
            _sig(c, "warn" if listed else "info", f"{bname} {name}이 최근 {n}개 사업연도 연속 0보다 작음 ({nums}) — 한 해 더 이어지면 외부감사법 제11조 ① 6호 {mok}{tail}"
                 + ("" if listed else " (유가증권·코스닥 상장법인이 아니어서 판정하지 않음)"))
        _line(c, f"{bname} {name}: {nums} — 당기부터 연속 음수 {n}개 사업연도{tail}", ev,
              "bad" if n >= LOSS_YEARS and listed else "warn" if n == LOSS_YEARS - 1 and listed else None)
        other = st.get("C") if basis == "S" else None
        ro = other and other["rows"].get(key)
        if ro and _streak(ro["vals"]) >= LOSS_YEARS > n:
            _sig(c, "info", f"연결 {name}은 {LOSS_YEARS}개 사업연도 연속 0보다 작음 — 감사인 지정 사유는 별도 기준이라 해당하지 않지만 계속기업 평가에서 볼 것")
    _coverage(c, x, st, ylab, rc, title, listed, prev_read, fin_co)
    _ratios(c, st, ylab, rc, title)
    _folds(c, st, ylab, rc, title)
    op = next((st[b]["rows"]["op"] for b in ("S", "C") if b in st and st[b]["rows"].get("op")), None)
    c["say"] = "영업손익 " + " · ".join(t for v, t in zip(op["vals"], _cells_say(op)) if v is not None) + (" (별도, 당기·전기·전전기)" if "S" in st and st["S"]["rows"].get("op") else " (연결)") if op else "영업손익 줄을 읽지 못함"
    c["refs"] = [{"t": title, "rc": rc}]
    return c


_ISSUE = (("전환사채", re.compile(r"전환사채권발행결정")), ("신주인수권부사채", re.compile(r"신주인수권부사채권발행결정")),
          ("교환사채", re.compile(r"교환사채권발행결정")), ("유상증자", re.compile(r"유상증자결정|유무상증자결정")))


def card_links(co, items, today, latest):
    c = _card(8, "links", "메자닌·자금·상장 유지", f"가장 최근 정기보고서의 '미상환 전환사채 등 발행현황' 표 + 최근 {YEARS}년 발행결정 공시 건수. 자세한 점검은 ④·⑤·⑥ 탭")
    c["jump"] = {"listing": co.get("corp_cls") == "K", "funds": True, "repay": True}
    if latest:
        lt = f"{latest['report_nm']} — 접수 {latest['date']}"
        try:
            bonds = balance.outstanding(latest["rcept_no"])
        except Exception:
            bonds = None
        if bonds is None:
            _line(c, "가장 최근 정기보고서 원문을 받지 못해 미상환 사채 표를 읽지 못했습니다.")
        else:
            live = [b for b in bonds if (b.get("balance") or 0) > 0 or b.get("unread")]
            unk = [b for b in live if b.get("unread") or ("unit" in b and b["unit"] is None)]
            total = _eok(sum(b["balance"] for b in live if b not in unk)) + (f" (잔액 단위를 모르는 {len(unk)}개 회차 빼고)" if unk else "")
            if live:
                kinds = " · ".join(f"{k} {sum(1 for b in live if b['kind'] == k)}개" for k in ("CB", "BW", "EB") if any(b["kind"] == k for b in live))
                _line(c, f"미상환 사채 {len(live)}개 회차 ({kinds}), 잔액 합계 {total} — {latest['period']} 기준 ({latest['report_nm']}). "
                         "그 뒤의 전환·취득은 넣지 않았습니다 (지금 잔액은 ⑥에서).",
                      _ev(latest["rcept_no"], lt, _mark(None, "미상환 전환사채", "미상환 신주인수권부사채", "미상환")))
                _sig(c, "info", f"미상환 전환사채 등 {len(live)}개 회차, 잔액 합계 {total} ({latest['period']} 보고서 기준) — "
                                "조기상환일·유동성 분류·지금 잔액은 ⑥ 12개월 상환 부담에서 확인")
            else:
                _line(c, f"가장 최근 정기보고서({latest['report_nm']})의 미상환 전환사채·신주인수권부사채 표에 남은 잔액이 없습니다.", _ev(latest["rcept_no"], lt))
    else:
        _line(c, "정기보고서를 찾지 못해 미상환 사채 표를 읽지 못했습니다.")
    since, found = _since(today), []
    counts = {name: 0 for name, _ in _ISSUE}
    for d in items:
        raw = re.sub(r"\s+", " ", d.get("report_nm") or "").strip()
        if d["rcept_dt"] < since or raw.startswith("[") or not dart.own(raw):
            continue
        for name, pat in _ISSUE:
            if pat.search(_sq(raw)):
                counts[name] += 1
                found.append(d)
                break
    total = sum(counts.values())
    _line(c, f"최근 {YEARS}년 발행결정 공시 (정정 공시는 세지 않음): " + " · ".join(f"{k} {v}건" for k, v in counts.items()))
    if total:
        _sig(c, "info", f"최근 {YEARS}년 사채·증자 발행결정 {total}건 — 조달한 돈의 사용은 ⑤ 자금 흐름 추적에서 확인")
    c["refs"] = [{"t": _title(d), "rc": d["rcept_no"]} for d in found[:4]]
    c["say"] = f"발행결정 {total}건 (최근 {YEARS}년)" + (" · 미상환 사채 있음" if any(s["text"].startswith("미상환") for s in c["sigs"]) else "")
    return c


_SIDO = re.compile(r"서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충청|충북|충남|전라|전북|전남|경상|경북|경남|제주|대한민국|한국")
_SHARE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")


def _home(addr):
    """주소 → '국내'(시·도 이름이 있음) / '해외로 보임' / '-'."""
    if _none(addr):
        return "-"
    return "국내" if _SIDO.search(addr[:24]) else "해외로 보임"


def subsidiaries(x):
    """종속회사 표 셋 → {sum: 요약 칸, new: [(회사, 사유)], out: [(회사, 사유)], rows: [상세 줄], unit}."""
    g = groups(x)
    out = {"sum": _coded(g["SUB_CMPN_SMR"][0][1]) if g.get("SUB_CMPN_SMR") else {}, "new": [], "out": [], "rows": [], "unit": 1.0, "found": bool(g.get("SUB_CMPN"))}
    for _, body in g.get("CONT_CHG") or []:
        for row in _rows(body):
            d = {code: t for code, t, _ in row if code}
            for k, a, b in (("new", "NEW_CPY", "NEW_RES"), ("out", "EXP_CPY", "EXP_RES")):
                if not _none(d.get(a)):
                    out[k].append((int(d[a]) if d[a].strip().isdigit() else d[a], "" if _none(d.get(b)) else d[b]))
    for _, body in g.get("SUB_CMPN") or []:
        for row in _rows(body):
            d = {code: t for code, t, _ in row if code}
            if "WON" in d:
                out["unit"] = _UNIT_K.get(_sq(re.sub(r"[()단위:：\s]", "", d["WON"])), out["unit"])
            if not _none(d.get("CRP_NM")):
                out["rows"].append({"name": d["CRP_NM"], "est": d.get("EST_DT", ""), "addr": d.get("ADR", ""), "biz": d.get("M_IND", ""), "assets": d.get("KEY_IND", ""),
                                    "rule": d.get("RUL_REL", ""), "major": d.get("M_SUB_COM", "")})
    return out


def card_subs(x, rc, title):
    c = _card(9, "subs", "종속회사·연결 범위", "가장 최근 사업보고서의 '연결대상 종속회사 현황(요약)'·'연결대상회사의 변동내용' 표와 상세표 '연결대상 종속회사 현황(상세)'")
    if not x:
        return _empty(c, "사업보고서 원문이 없어 읽지 못했습니다.")
    s = subsidiaries(x)
    sm = s["sum"]
    n = lambda k: "0" if _none(sm.get(k)) else sm[k]
    if not sm and not s["rows"]:
        return _empty(c, "사업보고서에서 종속회사 표를 찾지 못했습니다.")
    if sm:
        _line(c, f"연결대상 종속회사: 기초 {n('BASE_SUM')} → 증가 {n('INC_SUM')} · 감소 {n('DEC_SUM')} → 기말 {n('FIN_SUM')}곳 (주요종속회사 {n('MSUB_SUM')}곳)",
              _ev(rc, title, _mark(None, *[sm[k] for k in ("BASE_SUM", "INC_SUM", "DEC_SUM", "FIN_SUM") if not _none(sm.get(k))], sec=["연결대상회사수"])))
    for k, word, look in (("new", "신규연결", "사업결합 회계처리(취득일·취득대가 배분)와 연결 시작 시점을 확인"),
                          ("out", "연결제외", "처분손익·지배력 상실 시점과 남은 지분의 회계처리를 확인")):
        if s[k]:
            cnt = sum(a if isinstance(a, int) else 1 for a, _ in s[k])
            names = ", ".join((f"사유 '{_clip(b, 40)}'" if isinstance(a, int) else f"{_clip(a, 30)}" + (f" ({_clip(b, 20)})" if b else "")) for a, b in s[k][:6]) + (f" 외 {len(s[k]) - 6}줄" if len(s[k]) > 6 else "")
            if any(isinstance(a, int) for a, _ in s[k]):
                names += " — 회사 이름 칸에 곳 수만 적혀 있어 이름은 원문 사유 칸에서 확인"
            first = s[k][0]
            _line(c, f"당기 {word} {cnt}곳: {names}", _ev(rc, title, _mark(None, first[1] if isinstance(first[0], int) else first[0], sec=["연결대상회사의 변동내용"])))
            _sig(c, "info", f"당기 {word} {cnt}곳 — {look}")
    if s["rows"]:
        rows, evs, low = [], [], []
        for r in s["rows"]:
            v = _amount(r["assets"])
            m = _SHARE.search(r["rule"] or "")
            if m and float(m.group(1)) <= 50:
                low.append(f"{_clip(r['name'], 30)} ({_clip(r['rule'], 30)})")
            rows.append([_clip(r["name"], 40), _home(r["addr"]), _clip(r["biz"], 30), "-" if v is None else _eok(v * s["unit"]), _clip(r["rule"], 30), "예" if re.search(r"^해당|^예|^O$", r["major"].strip()) else "-"])
            evs.append(_ev(rc, title, _mark(None, r["name"], sec=["연결대상 종속회사 현황(상세)"])))
        c["table"] = {"head": ["회사", "주소", "주요사업", "자산총액", "지배관계 근거", "주요종속"], "rows": rows, "evs": evs}
        home = sum(1 for r in s["rows"] if _home(r["addr"]) == "국내")
        _line(c, f"상세표의 종속회사 {len(s['rows'])}곳 — 주소가 국내 시·도로 적힌 곳 {home} · 그 밖(해외로 보임) {len(s['rows']) - home}. 자산총액은 상세표의 '최근사업연도말자산총액'")
        if low:
            _sig(c, "warn", f"지분율 50% 이하로 적힌 종속회사 {len(low)}곳 ({', '.join(low[:3])}{' …' if len(low) > 3 else ''}) — 지배력 판단 근거(실질 지배력·잠재적 의결권·약정)를 확인 (어림)")
    elif s["found"] is False and sm and not _none(sm.get("FIN_SUM")):
        _line(c, "상세표 '연결대상 종속회사 현황(상세)'를 찾지 못했습니다 — 원문 XII. 상세표에서 확인하세요.")
    cnt = lambda k: sum(a if isinstance(a, int) else 1 for a, _ in s[k])
    c["say"] = f"종속회사 기말 {n('FIN_SUM')}곳" + (f" · 신규 {cnt('new')} · 제외 {cnt('out')}" if s["new"] or s["out"] else "") if sm else f"종속회사 {len(s['rows'])}곳"
    c["refs"] = [{"t": title, "rc": rc}]
    return c


_FIN_ROLE = re.compile(r"재무|회계|CFO|자금|경영\s*관리|경영\s*지원", re.I)
_ROLE = re.compile(r"\[[^\]]*\]|대표이사|사내이사|사외이사|기타\s*비상무\s*이사|비?상근\s*감\s*사|감사\s*위원(?:회\s*위원)?|감\s*사")
_LEN = re.compile(r"^\s*(?:(\d+)\s*년)?\s*(?:(\d+)\s*개월)?\s*(미만)?")
_AUD_ROLE = re.compile(r"감사")
CFO_NEW = 12
_DAY = re.compile(r"(\d{4})\s*[.년-]\s*(\d{1,2})(?:\s*[.월-]\s*(\d{1,2}))?")


def _since_months(per, end):
    """재직기간 칸 → 달 수. '1년 3개월'·'66개월'·'1개월 미만'처럼 기간으로 적었으면 그 값, 'YYYY.MM.DD ~ 현재'처럼 날짜로 적었으면 end(YYYY-MM-DD)까지 센 값.
    연도를 두 자리로 적은 날짜('03.10.24~')나 그 밖의 글은 None (미루어 읽지 않는다)."""
    g = _LEN.match(per or "")
    dated = re.match(r"\s*\d+\s*년\s*\d{1,2}\s*월", per or "")
    if g and (g.group(1) or g.group(2)) and not dated:
        n = int(g.group(1) or 0) * 12 + int(g.group(2) or 0)
        return max(n - 1, 0) if g.group(3) else n
    m = _DAY.search(per or "")
    if not m:
        return None
    y, mo = int(m.group(1)), int(m.group(2))
    ey, em = int(end[:4]), int(end[5:7])
    return (ey - y) * 12 + (em - mo)


def officers(x):
    """임원 현황 표 → [{name, pos, reg, full, job, per, until, rel}]."""
    out = []
    for _, body in groups(x).get("SH5_DRCT_STT") or []:
        for row in _rows(body):
            d = {code: t for code, t, _ in row if code}
            if not _none(d.get("SH5_NM_T")):
                out.append({"name": d["SH5_NM_T"], "pos": d.get("SH5_LEV", ""), "reg": d.get("SH5_REG_DRCT", ""), "full": d.get("SH5_FUL", ""), "job": d.get("SH5_OBJ", ""),
                            "per": d.get("SH5_PER", ""), "until": d.get("SH5_FIH", ""), "rel": d.get("SH5_RLTN", "")})
    return out


def _entries(t):
    """'[사임]사내이사 갑[임기만료]사외이사 을감사 병(사임)'처럼 줄바꿈 없이 붙은 칸 → [(묶음 꼬리표, 직위, 나머지 글)]."""
    out, label = [], ""
    ms = list(_ROLE.finditer(t or ""))
    for i, m in enumerate(ms):
        rest = (t[m.end():ms[i + 1].start()] if i + 1 < len(ms) else t[m.end():]).strip()
        if m.group(0).startswith("["):
            label = m.group(0)
            continue
        out.append((label, re.sub(r"\s+", "", m.group(0)), rest))
    return out


def _entries_text(t):
    """붙은 칸을 사람마다 쉼표로 나눠 다시 쓴다. 나눌 직위 글자가 없으면 그대로."""
    es = _entries(t)
    if not es:
        return t
    return ", ".join((f"{lb} " if lb else "") + f"{role} {rest}".strip() for lb, role, rest in es)


def _audit_quit(t):
    """변동 칸에서 감사(위원)가 사임·중도퇴임·해임으로 적힌 사람 → ['감사 병(사임)']. '퇴임'만 적힌 것은 임기만료일 수 있어 세지 않는다."""
    return [f"{role} {rest}".strip() for lb, role, rest in _entries(t)
            if "감사" in role and re.search(r"사임|중도|해임", lb + rest) and not re.search(r"임기\s*만료", lb + rest)]


def exec_changes(x):
    """'경영진 및 감사의 중요한 변동' 표 → [{date, date_txt, gm, new, again, gone}]."""
    out = []
    for _, body in groups(x).get("MNG_IMP_CHG") or []:
        for row in _rows(body):
            d = {code: t for code, t, _ in row if code}
            if not _none(d.get("CHG_DT")):
                out.append({"date": dart.kdate(d["CHG_DT"]), "date_txt": d["CHG_DT"], "gm": d.get("GM_TYPE", ""),
                            "new": "" if _none(d.get("NAPP_NM")) else d["NAPP_NM"], "again": "" if _none(d.get("RAPP_NM")) else d["RAPP_NM"],
                            "gone": "" if _none(d.get("DISM_NM")) else d["DISM_NM"]})
    return out


_OWNER = re.compile(r"(?:신규|현|변경후)?(?:본인|최대주주(?:본인)?)")


def holders(x):
    """최대주주·특수관계인 표, 5% 이상 주주 표, 최대주주(법인)의 기본정보·변동내역 → dict.
    기간 중에 최대주주가 바뀐 보고서에는 예전 주인('본인')과 새 주인('신규최대주주')이 같이 적힌다 — 기말 지분이 많은 쪽을 쓴다."""
    g, own, first = groups(x), {}, None
    out = {"owner": None, "total": None, "base": "", "five": [], "corp": None, "corp_chg": [], "staff": []}
    for _, body in g.get("BSH_SPCL") or []:
        for row in _rows(body):
            d = {code: t for code, t, _ in row if code}
            out["base"] = out["base"] or d.get("SH5_CUR_DT", "")
            rel = d.get("SH5_RET", "")
            if not _none(d.get("SH5_NM_T")) and re.search(r"본인|최대\s*주주", rel):
                r = {"name": d["SH5_NM_T"], "rate": d.get("SH5_END_RT", ""), "cnt": d.get("SH5_END_CNT", "")}
                first = first or r
                if _OWNER.fullmatch(_sq(re.sub(r"\([^)]*\)", "", rel))):
                    own.setdefault(r["name"], r)
            if not out["total"] and not _none(d.get("STK_RATE_GIML")) and re.search(r"보통|의결권\s*있는", d.get("SH5_STK_KNDT", "") or "보통"):
                out["total"] = {"rate": d["STK_RATE_GIML"], "cnt": d.get("STK_CNT_GIML", "")}
    out["owner"] = max(own.values(), key=lambda r: dart.num(r["rate"]) or 0) if own else first
    for _, body in g.get("SH5_PRE_STT") or []:
        for row in _rows(body):
            d = {code: t for code, t, _ in row if code}
            if not _none(d.get("SH5_NM")):
                out["five"].append({"name": d["SH5_NM"], "cnt": d.get("SH5_TOT_CNT", ""), "rate": d.get("SH5_TOT_RT", "")})
    for _, body in g.get("THD_ASN_BAS") or []:
        d = _coded(body)
        if not out["corp"] and not _none(d.get("BAS_NAME")):
            out["corp"] = {k: ("" if _none(d.get(c)) else d[c]) for k, c in (("name", "BAS_NAME"), ("cnt", "BAS_CNT"), ("ceo", "BAS_NAM1"), ("ceo_rt", "BAS_RAT1"),
                                                                          ("top", "BAS_NAM3"), ("top_rt", "BAS_RAT3"))}
    for _, body in g.get("THD_ASN_BASK") or []:
        for row in _rows(body):
            d = {code: t for code, t, _ in row if code}
            if not _none(d.get("BAS_DATE")):
                out["corp_chg"].append({"date": dart.kdate(d["BAS_DATE"]), "ceo": "" if _none(d.get("BAS_NAM1")) else d["BAS_NAM1"],
                                        "top": "" if _none(d.get("BAS_NAM3")) else d["BAS_NAM3"], "top_rt": d.get("BAS_RAT3", "")})
    for _, body in g.get("IAM_OO_TBL1") or []:
        for row in _rows(body):
            d = {code: t for code, t, _ in row if code}
            if not _none(d.get("IOO_ISS")):
                out["staff"].append({k: d.get(c, "") for k, c in (("unit", "IOO_ISS"), ("tot", "IOO_TOT"), ("a", "IOO_A"), ("b", "IOO_B"), ("mon", "IOO_AVR_CRR"))})
    return out


def card_people(x, rc, title, today, period):
    c = _card(10, "people", "사람·지분", "가장 최근 사업보고서의 임원 현황, '경영진 및 감사의 중요한 변동', 최대주주·5% 이상 주주 표, 최대주주(법인)의 기본정보, 내부회계 담당 인력 표")
    if not x:
        return _empty(c, "사업보고서 원문이 없어 읽지 못했습니다.")
    offs, chg, h = officers(x), exec_changes(x), holders(x)
    if not (offs or chg or h["owner"] or h["five"] or h["staff"]):
        return _empty(c, "사업보고서에서 임원·주주 표를 찾지 못했습니다.")
    end = period or today
    rows, evs, new_cfo = [], [], []
    for o in offs:
        fin, aud = bool(_FIN_ROLE.search(o["job"] + " " + o["pos"])), bool(_AUD_ROLE.search(o["pos"] + " " + o["reg"]))
        if not (fin or aud or re.search(r"사내|사외|등기|감사|기타", o["reg"]) and not re.search(r"미등기", o["reg"])):
            continue
        mon = _since_months(o["per"], end)
        if fin and not aud and mon is not None and mon < CFO_NEW:
            new_cfo.append(f"{o['name']} ({_clip(o['job'] or o['pos'], 20)}, {o['per'].strip()})")
        rows.append([o["name"], _clip(o["pos"], 20), _clip(o["reg"], 14), _clip(o["job"], 24), _clip(o["per"], 24), _clip(o["until"], 12), _clip(o["rel"], 12)])
        evs.append(_ev(rc, title, _mark(o["name"], o["per"], sec=["임원 현황"]) if not _none(o["per"]) else _mark(None, o["name"], sec=["임원 현황"])))
    if rows:
        c["table"] = {"head": ["성명", "직위", "등기임원", "담당업무", "재직기간", "임기만료", "최대주주와의 관계"], "rows": rows, "evs": evs}
        _line(c, f"임원 현황 {len(offs)}명 가운데 등기임원과 재무·회계·감사 담당 {len(rows)}명을 표에 놓았습니다. 재직기간은 원문 그대로 (날짜로 적힌 곳은 {end}까지 세어 알림에 씀).")
    if new_cfo:
        _sig(c, "warn", f"재무·회계 담당 임원의 재직이 {CFO_NEW}개월이 안 됨: {', '.join(new_cfo[:3])} — 인수인계와 결산 담당자의 경험을 확인 (어림)")
    since = _add_year(today, -YEARS)
    recent = [e for e in chg if e["date"] and e["date"] >= since]
    for e in recent[:LINE_CAP]:
        parts = [f"선임 {_entries_text(e['new'])}" if e["new"] else "", f"재선임 {_entries_text(e['again'])}" if e["again"] else "",
                 f"임기만료·해임 {_entries_text(e['gone'])}" if e["gone"] else ""]
        quit_aud = _audit_quit(e["gone"])
        _line(c, f"{e['date_txt']} {'' if _none(e['gm']) else e['gm']} — " + " · ".join(_clip(p, 90) for p in parts if p),
              _ev(rc, title, _mark(None, e["date_txt"], sec=["경영진 및 감사의 중요한 변동"])), "warn" if quit_aud else None)
        if quit_aud:
            _sig(c, "warn", f"감사(위원)가 사임·해임으로 물러난 것으로 적힘 ({e['date_txt']}: {', '.join(quit_aud[:2])}) — 사유와 감사인과의 의견 차이가 있었는지 확인 (어림)")
    if chg and not recent:
        _line(c, f"최근 {YEARS}년 안에 '경영진 및 감사의 중요한 변동' 표에 적힌 변동이 없습니다.")
    if h["owner"]:
        o, t = h["owner"], h["total"]
        _line(c, f"최대주주 {o['name']} 기말 지분 {o['rate']}%" + (f" · 특수관계인 포함 {t['rate']}%" if t else "") + (f" ({h['base']} 기준)" if h["base"] else ""),
              _ev(rc, title, _mark(o["name"], o["rate"], sec=["최대주주 및 특수관계인의 주식소유 현황"])))
    if h["five"]:
        _line(c, "5% 이상 주주: " + " · ".join(f"{_clip(f['name'], 30)} {f['rate']}%" for f in h["five"][:6]) + (f" 외 {len(h['five']) - 6}명" if len(h["five"]) > 6 else ""),
              _ev(rc, title, _mark(h["five"][0]["name"], h["five"][0]["rate"], sec=["5% 이상 주주"])))
    if h["corp"]:
        p = h["corp"]
        _line(c, f"최대주주가 법인·단체: {p['name']}" + (f" (출자자 {p['cnt']}명)" if p["cnt"] else "") + (f" — 대표 {p['ceo']}" if p["ceo"] else "")
              + (f" · 그 법인의 최대출자자 {p['top']} {p['top_rt']}%" if p["top"] else " · 그 법인의 최대출자자는 표에 없음"),
              _ev(rc, title, _mark(None, p["name"], sec=["최대주주(법인 또는 단체)의 기본정보"])))
        moved = [e for e in h["corp_chg"] if e["date"] and e["date"] >= since]
        tops = []
        for e in sorted(h["corp_chg"], key=lambda e: e["date"] or ""):
            if e["top"] and (not tops or _sq(tops[-1]) != _sq(e["top"])):
                tops.append(e["top"])
        if moved and len(tops) > 1 and any(e["top"] for e in moved):
            _sig(c, "info", f"최대주주 법인의 최대출자자가 바뀐 적이 있음 ({' → '.join(_clip(t, 20) for t in tops[-3:])}, 최근 {YEARS}년 변동 {len(moved)}건) — 실질 지배자와 특수관계자 범위를 확인")
    if h["staff"]:
        acc = next((s for s in h["staff"] if re.search(r"회계\s*처리", s["unit"])), None)
        _line(c, "내부회계 담당 인력: " + " · ".join(f"{_clip(s['unit'], 14)} {s['a'] if not _none(s['a']) else 0}명(공인회계사 {s['b'] if not _none(s['b']) else 0})" for s in h["staff"][:6]),
              _ev(rc, title, _mark(None, h["staff"][0]["unit"], sec=["공인회계사"])))
        if acc and _none(acc["b"]):
            _line(c, "회계처리부서의 내부회계 담당 인력 가운데 공인회계사 자격증 소지자가 없다고 적혀 있습니다.")
    c["say"] = (f"최대주주 {h['owner']['name']} {h['owner']['rate']}%" if h["owner"] else "최대주주 표 없음") + (f" · 최근 {YEARS}년 임원 변동 {len(recent)}건" if chg else "")
    c["refs"] = [{"t": title, "rc": rc}]
    return c


_TOPICS = [("특수관계자", re.compile(r"특수\s*관계")), ("우발부채·약정", re.compile(r"우발|약정")), ("담보·보증", re.compile(r"담보|지급\s*보증|보증"))]
_SUB_PREF = {"우발부채·약정": re.compile(r"우발"), "담보·보증": re.compile(r"담보")}
_SUBHEAD = re.compile(r"^\s*(\d{1,2}\s*-\s*\d{1,2})\s*\.\s*([가-힣][^()]{1,40}?)\s*(?:\((?:연결|별도)\))?\s*$")
_XB_LABEL = re.compile(r"(?:에\s*대한|관련)\s*(?:공시|기술|내역)\s*$")
_ENG = re.compile(r'\bENG\s*=\s*"[^"]', re.I)
_CAPS_ONLY = re.compile(r"\[표\]|[(（]\s*단위\s*[:：][^)）]*[)）]|(?:당|전)\s*(?:기|분기|반기)\s*말?|[-–]\s*(?:연결|별도)|[(（]\s*(?:연결|별도)\s*[)）]|\s+")
TABLE_ONLY = "표로만 적혀 있음 (근거로 원문 확인)"
NOTE_CUT = 320


def _tab_text(m):
    """한 칸짜리 표(DART 표준 주석이 설명 글을 담는 표)는 그 글을 — 표 이름·단위·기간 칸(영문 이름이 붙은 칸, '…에 대한 공시')은 빼고.
    여러 칸 표와 이름·단위·기간뿐인 한 칸짜리 표(바로 뒤 표의 머리)는 '[표]'로."""
    rows = _rows(m.group(0))
    if not rows or any(len([c for c in r if c[1].strip()]) > 1 for r in rows):
        return " [표] "
    t = " ".join(c[1].strip() for r in rows for c in r if c[1].strip() and not _ENG.search(c[2]) and not _XB_LABEL.search(c[1]))
    return f" {t} " if _CAPS_ONLY.sub("", t) else " [표] "


def _note_text(x, a, b):
    """주석 글 [a, b) — 표는 _tab_text로 바꾸고 이어진 '[표]'는 하나로."""
    return re.sub(r"(?:\s*\[표\])+", " [표]", notes._cell(_TABLE.sub(_tab_text, x[a:b])))


def sub_heads(x, a, b):
    """주석 절 안의 작은 제목 ('39-1. 우발부채 및 주요계약' — DART 표준 주석은 주석 하나를 이렇게 나눠 적는다) → [{pos, end, no, title, text}]."""
    out = []
    for m in _TITLE_TAG.finditer(x, a, b):
        t = notes._cell(m.group(1)).strip()
        h = _SUBHEAD.match(t)
        if h:
            out.append({"pos": m.start(), "end": m.end(), "no": re.sub(r"\s+", "", h.group(1)), "title": h.group(2).strip(), "text": t})
    return out


_PLEDGE = re.compile(r"담보|지급\s*보증")
_PLEDGE_SKIP = re.compile(r"회계정책|작성기준|추정|판단|위험관리|관리및정책|공정가치|법인세|일반사항|회사의개요|범주별")


def pledge_notes(x, sep):
    """'담보'·'지급보증' 글이 있는 주석들 → [(제목 dict, 곳 수, 그 글의 첫 문장부터)] (글이 많은 순). 주석 제목을 하나도 못 찾으면 None."""
    s = note_section(x, sep)
    hs = note_heads(x, s[0], s[1]) if s else []
    if not hs:
        return None
    out = []
    for i, h in enumerate(hs):
        if _PLEDGE_SKIP.search(_sq(h["title"])):
            continue
        end = hs[i + 1]["pos"] if i + 1 < len(hs) else s[1]
        n = len(_PLEDGE.findall(notes._cell(x[h["pos"]:end])))
        if not n:
            continue
        text = _note_text(x, h["pos"], end)
        m = _PLEDGE.search(text)
        a = max(text.rfind(". ", 0, m.start()) + 2 if ". " in text[:m.start()] else 0, text.rfind("[표] ", 0, m.start()) + 4 if "[표] " in text[:m.start()] else 0) if m else 0
        out.append((dict(h, mark=_head_mark(x, h)), n, _clip(text[a:], NOTE_CUT) if m else TABLE_ONLY))
    out.sort(key=lambda o: (-o[1], o[0]["pos"]))
    return out


def note_topics(x, sep):
    """주석 절에서 주제마다 처음 맞는 주석 제목과 그 아래 글의 앞부분 → [(주제, 제목 dict 또는 None, 글)].
    번호 하나짜리 제목('28. 특수관계자 거래')에서 먼저 찾고, 없으면 작은 제목('39-1. 우발부채 및 주요계약')에서 찾는다.
    글은 한 칸짜리 표의 글까지 읽고, 표·단위 글만 있으면 TABLE_ONLY."""
    s = note_section(x, sep)
    if not s:
        return None
    a, b, stitle = s
    hs = note_heads(x, a, b)
    out = []
    if not hs:
        return []
    subs = None
    for name, pat in _TOPICS:
        k = next((i for i, h in enumerate(hs) if pat.search(h["title"]) or pat.search(_sq(h["title"]))), None)
        if k is not None:
            end = hs[k + 1]["pos"] if k + 1 < len(hs) else b
            hd = dict(hs[k], mark=_head_mark(x, hs[k]))
            body = _note_text(x, hs[k]["pos"], end)
            body = re.sub(r"^\s*" + re.escape(hs[k]["no"]) + r"\s*\.\s*" + re.escape(hs[k]["title"]) + r"(?:\s*\((?:연결|별도)\))?\s*", "", body)
        else:
            subs = sub_heads(x, a, b) if subs is None else subs
            cand = [h for h in subs if pat.search(h["title"])]
            pref = _SUB_PREF.get(name)
            h = next((h for h in cand if pref and pref.search(h["title"])), cand[0] if cand else None)
            if not h:
                out.append((name, None, ""))
                continue
            end = min([b] + [q["pos"] for q in hs + subs if q["pos"] > h["pos"]])
            hd = {"pos": h["pos"], "no": h["no"], "title": h["title"], "text": _clip(h["text"], 60),
                  "mark": _mark(None, h["text"], sec=_anchor(x, h["pos"], h["text"])[:-1] or None)}
            body = _note_text(x, h["end"], end)
        body = body.strip()
        out.append((name, dict(hd, sec=stitle, full=body), _clip(body if not body or _CAPS_ONLY.sub("", body) else TABLE_ONLY, NOTE_CUT)))
    return out


def card_notes(x, rc, title):
    c = _card(11, "notes", "주석 발췌", "가장 최근 사업보고서의 연결재무제표 주석(없으면 재무제표 주석)에서 제목으로 찾은 특수관계자·우발부채와 약정·담보 주석의 앞부분, 감사의견 표의 핵심감사사항 3개 사업연도")
    if not x:
        return _empty(c, "사업보고서 원문이 없어 읽지 못했습니다.")
    got = note_topics(x, False)
    sep = not got
    if sep:
        got = note_topics(x, True) or None
    which = "재무제표 주석" if sep else "연결재무제표 주석"
    yrs = audit_opinions(x)
    if got is None and not any(side and not _none(side["kam"]) for y in yrs for side in (y["sep"] or y["con"],)):
        return _empty(c, "사업보고서에서 재무제표 주석 절과 핵심감사사항을 찾지 못했습니다.")
    if got is None:
        _line(c, f"사업보고서에서 '{which}' 절을 찾지 못했습니다 — 원문의 III. 재무에 관한 사항에서 확인하세요.")
    else:
        miss, seen = 0, 0
        for name, hd, body in got:
            if not hd:
                inside = [h for n2, h, _ in sorted(got, key=lambda g: g[0] != "우발부채·약정") if h and n2 != name and "담보" in h["full"]] if name == "담보·보증" else []
                held = pledge_notes(x, sep) if name == "담보·보증" else None
                if inside:
                    h = inside[0]
                    rest = [f"'{o['no']}. {_clip(o['title'], 20)}' {n}곳" for o, n, _ in held or [] if o["no"] != h["no"].split("-")[0]][:3]
                    seen += 1
                    _line(c, f"[{name}] 따로 된 주석 제목이 없습니다 — '{h['no']}. {_clip(h['title'], 30)}' 주석 안에 '담보' 글이 있습니다." + (f" 그 밖에 {' · '.join(rest)}." if rest else ""),
                          _ev(rc, title, h["mark"]))
                elif held:
                    o, _, text = held[0]
                    seen += 1
                    _line(c, f"[{name}] 따로 된 주석 제목이 없습니다 — 글이 있는 주석: " + " · ".join(f"'{q['no']}. {_clip(q['title'], 20)}'({n}곳)" for q, n, _ in held[:4])
                          + f". {o['no']}. {_clip(o['title'], 20)} — {text}", _ev(rc, title, o["mark"]))
                elif held == []:
                    _line(c, f"[{name}] {which} 전체에 '담보'·'지급보증' 글이 없습니다.")
                else:
                    miss += 1
                    _line(c, f"[{name}] 못 읽음 — {which}에서 이 주제의 주석 제목을 찾지 못했습니다. 원문 주석 목차에서 확인하세요.")
                continue
            seen += 1
            _line(c, f"[{name}] {which} {hd['no']}. {_clip(hd['title'], 30)} — {body}", _ev(rc, title, hd["mark"]))
    kams = []
    for y in yrs:
        side = y["sep"] or y["con"]
        t = "" if not side or _none(side["kam"]) else _clip(_kam(side["kam"]), 60)
        kams.append((y["year"], t))
    if any(t for _, t in kams):
        for i, (year, t) in enumerate(kams):
            before = kams[i + 1][1] if i + 1 < len(kams) else None
            tag = "" if before is None else " (전년과 같음)" if t and before and _sq(t) == _sq(before) else " (전년과 다름)" if t and _sq(t) != _sq(before or "") else ""
            _line(c, f"핵심감사사항 {year}: {t or '없음'}{tag}")
    c["say"] = f"{which} " + ("절 없음" if got is None else f"못 읽은 주제 {miss}가지" if miss else f"주제 {seen}가지 찾음")
    c["refs"] = [{"t": title, "rc": rc}]
    return c


_MARKET ={"Y": "유가증권시장", "K": "코스닥시장", "N": "코넥스시장", "E": "비상장(기타)"}
_SUB_SEC = ["연결대상 종속회사 현황(요약)", "연결대상회사수"]


def basics(co, x, rc, title):
    """회사 기본 — 시장·상장일·특례상장 유형, 결산월, 연결대상 종속회사 수, 중소기업 여부."""
    b = {"lines": [], "evs": [], "sigs": []}
    g = groups(x) if x else {}

    def add(text, ev=None):
        b["lines"].append(text)
        b["evs"].append(ev)
    spc = _coded(g["SPC_CRT"][0][1]) if g.get("SPC_CRT") else {}
    stt, market = spc.get("SPC_STT") or "", _MARKET.get(co.get("corp_cls"), "시장 구분 없음")
    if stt and not _none(stt):
        tp, day = spc.get("SPC_TP", ""), spc.get("SPC_DATE") or ""
        add(f"{stt} · 상장일 {dart.kdate(day) or (day if not _none(day) else '-')} · 특례상장 유형: {tp if not _none(tp) else '해당 없음'}",
            _ev(rc, title, *[_mark(None, v, sec=["특례상장 유형"]) for v in (stt, "" if _none(day) else day, tp)]))
        if not _none(tp):
            b["sigs"].append({"tone": "info", "text": f"특례상장 회사 ({_clip(tp, 40)}) — 매출·손실 요건의 유예 기간은 ④ 상장 유지 점검에서 확인"})
    elif stt:
        add(f"{market} (DART 기업개황) — 사업보고서의 주권상장 현황 칸: {_clip(stt, 30)}", _ev(rc, title, _mark(None, stt, sec=["특례상장 유형"])))
    else:
        add(f"{market} (DART 기업개황) — 사업보고서에서 상장일·특례상장 표를 찾지 못했습니다.")
    acc, est = co.get("acc_mt") or "", co.get("est_dt") or ""
    add((f"결산월 {int(acc)}월" if acc.isdigit() else "결산월 -") + (f" · 설립 {dart._iso(est)}" if re.fullmatch(r"\d{8}", est) else "") + " (DART 기업개황)")
    sub = _coded(g["SUB_CMPN_SMR"][0][1]) if g.get("SUB_CMPN_SMR") else {}
    if sub:
        fin = sub.get("FIN_SUM", "")
        if _none(fin):
            add("연결대상 종속회사 없음 (사업보고서 표에 '-')", _ev(rc, title, _mark(None, "합계", sec=_SUB_SEC)))
        else:
            v = lambda k: "0" if _none(sub.get(k, "")) else sub[k]
            seq = [sub[k] for k in ("BASE_SUM", "INC_SUM", "DEC_SUM") if not _none(sub.get(k, ""))]
            add(f"연결대상 종속회사 {fin}곳 (기초 {v('BASE_SUM')} · 증가 {v('INC_SUM')} · 감소 {v('DEC_SUM')}) · 주요종속회사 {v('MSUB_SUM')}곳",
                _ev(rc, title, _mark(None, fin, sec=_SUB_SEC + ["합계"] + seq)))
            if not _none(sub.get("INC_SUM", "")) or not _none(sub.get("DEC_SUM", "")):
                b["sigs"].append({"tone": "info", "text": f"당기에 연결 범위가 바뀜 — 종속회사 증가 {v('INC_SUM')}곳 · 감소 {v('DEC_SUM')}곳"})
    sm = _coded(g["SM_VEN_CMP"][0][1]) if g.get("SM_VEN_CMP") else {}
    if sm.get("SML_YN"):
        add(f"중소기업 {sm.get('SML_YN') or '-'} · 벤처기업 {sm.get('VEN_YN') or '-'} · 중견기업 {sm.get('MID_YN') or '-'}",
            _ev(rc, title, _mark("중소기업 해당 여부", sm["SML_YN"])))
    return b


def _safe(no, key, name, fn):
    try:
        return fn()
    except Exception as ex:
        return _empty(_card(no, key, name, ""), f"이 묶음을 만드는 중 문제가 생겼습니다 ({type(ex).__name__}: {_clip(str(ex), 80)}).")


def _check(corp_code, today):
    co = _try(("company", corp_code), lambda: dart.company(corp_code), 86400)
    if not co:
        raise RuntimeError("회사 정보를 받지 못했습니다.")
    memo = []
    items = _try(("disc", corp_code), lambda: dart.disclosures(corp_code), 1800) or []
    if not items:
        memo.append("공시 목록을 받지 못했습니다 — 공시 제목으로 세는 상자(다시 낸 보고서·지배구조 변동·사건·제재·메자닌·자금·상장 유지)는 비어 있습니다.")
    elif dart.cut_note(items):
        memo.append(dart.cut_note(items))
    reps = balance.reports(corp_code, items) if items else []
    annual = next((r for r in reps if r["type"] == "사업보고서"), None)
    latest = reps[0] if reps else None
    listed = co.get("corp_cls") in ("Y", "K")
    fin_co = bool(_FIN_CO.match(co.get("induty_code") or ""))
    x, rc, title = None, None, None
    before = next((r for r in reps if r["type"] == "사업보고서" and annual and r["period"] == _add_year(annual["period"], -1)), None)

    def prev_read():
        if not before:
            return None
        t2 = f"{before['report_nm']} — 접수 {before['date']}"
        try:
            return before["rcept_no"], t2, dart.document_xml(before["rcept_no"])
        except Exception:
            return before["rcept_no"], t2, None
    if annual:
        rc, title = annual["rcept_no"], f"{annual['report_nm']} — 접수 {annual['date']}"
        try:
            x = dart.document_xml(rc)
        except Exception:
            memo.append("가장 최근 사업보고서 원문을 받지 못했습니다 — 사업보고서에서 읽는 상자(감사인·감사의견·내부회계관리제도·감사보수·감사시간·3개 사업연도 숫자·종속회사·연결 범위·사람·지분·주석 발췌)는 비어 있습니다.")
        if annual["period"] < _add_year(today, -2):
            memo.append(f"가장 최근 사업보고서가 {annual['period']} 결산분입니다 — 그 뒤 사업보고서가 공시 목록에 없습니다.")
    elif items:
        memo.append("최근 6년 공시 목록에 사업보고서가 없습니다 (사업보고서 제출 대상이 아니거나 새로 상장한 회사) — 사업보고서에서 읽는 상자는 비어 있습니다.")
    if not listed:
        memo.append(f"{_MARKET.get(co.get('corp_cls'), '시장 구분 없음')} 회사입니다 — 외부감사법 제11조 ① 6호·11호(주권상장법인)에 견주는 알림은 '참고'로만 적습니다.")
    try:
        notice = listing._notice(items) if items else None
    except Exception:
        notice = None
    base = _safe(0, "basics", "회사 기본", lambda: basics(co, x, rc, title))
    if "sigs" not in base or "evs" not in base:
        base = {"lines": [base.get("say", "")], "evs": [None], "sigs": []}
    c1 = _safe(1, "audit", "감사인·감사의견", lambda: card_audit(x, rc, title)[0])
    cards = [c1,
             _safe(2, "icfr", "내부회계관리제도", lambda: card_icfr(x, rc, title, notice)),
             _safe(3, "fees", "감사보수·감사시간", lambda: card_fees(x, rc, title)),
             _safe(4, "refile", "다시 낸 보고서", lambda: card_refile(items, today)),
             _safe(5, "gov", "지배구조 변동", lambda: card_gov(x, rc, title, items, today, listed)),
             _safe(6, "events", "사건·제재", lambda: card_events(items, today)),
             _safe(7, "numbers", "3개 사업연도 숫자", lambda: card_numbers(x, rc, title, listed, prev_read, fin_co)),
             _safe(8, "links", "메자닌·자금·상장 유지", lambda: card_links(co, items, today, latest)),
             _safe(9, "subs", "종속회사·연결 범위", lambda: card_subs(x, rc, title)),
             _safe(10, "people", "사람·지분", lambda: card_people(x, rc, title, today, annual and annual["period"])),
             _safe(11, "notes", "주석 발췌", lambda: card_notes(x, rc, title))]
    sigs = [dict(s, card=0, name="회사 기본") for s in base["sigs"]]
    for c in cards:
        sigs += [dict(s, card=c["no"], name=c["name"]) for s in c["sigs"]]
    sigs.sort(key=lambda s: (-TONE[s["tone"]], s["card"]))
    count = {t: sum(1 for s in sigs if s["tone"] == t) for t in ("bad", "warn", "info")}
    tone = "bad" if count["bad"] else "warn" if count["warn"] else "na" if not (x or items) else "info" if count["info"] else "good"
    return {"corp": {"corp_code": corp_code, "corp_name": co.get("corp_name"), "stock_code": co.get("stock_code"), "acc_mt": co.get("acc_mt"),
                     "corp_cls": co.get("corp_cls"), "market": _MARKET.get(co.get("corp_cls"), "")},
            "asof": today, "years": YEARS,
            "report": annual and {"rc": rc, "t": title, "period": annual["period"], "date": annual["date"], "read": bool(x)},
            "latest": latest and {"rc": latest["rcept_no"], "t": f"{latest['report_nm']} — 접수 {latest['date']}", "period": latest["period"]},
            "basics": {"lines": base["lines"], "evs": base["evs"]}, "cards": cards, "signals": sigs, "notes": memo, "skipped": SKIPPED, "law": LAW,
            "tone": tone, "status": STATUS[tone], "count": count}


def check(corp_code, today=None):
    if not re.fullmatch(r"\d{8}", str(corp_code or "")):
        raise ValueError("회사 코드 형식 오류")
    today = today or dt.datetime.now(dart._KST).date().isoformat()
    return screen._memo(("onboard", corp_code, today), lambda: _check(corp_code, today), ttl=1800)
