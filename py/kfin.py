"""DART 주요계정 읽기 + 수식 엑셀 도구 — ㉑ 재무비율·듀퐁, ㉒ 동종 회사 비교, ㉖ 가치 비교, ㉗ 상환 스케줄이 같이 쓴다.

주요계정(fnlttSinglAcnt.json)은 사업보고서 하나를 부르면 당기·전기·전전기 세 해의 자산·부채·자본과 매출·영업이익·순이익을 원 단위로 준다.
  · 세 해 앞의 사업보고서를 한 번 더 부르면 여섯 해가 되어, 다섯 해를 평균 잔액으로 계산할 수 있다.
  · 같은 해가 두 보고서에 있으면 나중 보고서에 적힌 금액(재작성됐으면 재작성 뒤)을 쓴다.
  · 없는 계정은 None으로 두고 0이나 다른 계정으로 채우지 않는다 (은행·보험처럼 매출액 줄이 없는 회사가 있다).
"""

import datetime as dt
import io
import re

import dart
import listing
import screen

KEYS = [
    ("rev", "매출액", "IS", ("매출액", "수익(매출액)", "영업수익", "매출"), ["매출액", "수익(매출액)", "영업수익", "매출"]),
    ("op", "영업이익", "IS", ("영업이익", "영업이익(손실)", "영업손실"), ["영업이익", "영업손실", "영업손익"]),
    ("pbt", "법인세차감전 순이익", "IS", ("법인세차감전순이익", "법인세차감전순이익(손실)", "법인세비용차감전순이익", "법인세비용차감전순이익(손실)"),
     ["법인세비용차감전", "법인세차감전"]),
    ("ni", "당기순이익", "IS", ("당기순이익(손실)", "당기순이익", "당기순손실"), ["당기순이익", "당기순손실", "당기순손익", "연결당기순이익"]),
    ("ca", "유동자산", "BS", ("유동자산",), ["유동자산"]),
    ("assets", "자산총계", "BS", ("자산총계",), ["자산총계"]),
    ("cl", "유동부채", "BS", ("유동부채",), ["유동부채"]),
    ("liab", "부채총계", "BS", ("부채총계",), ["부채총계"]),
    ("equity", "자본총계", "BS", ("자본총계",), ["자본총계"]),
]
NAME = {k: n for k, n, *_ in KEYS}
FS = {"CFS": "연결", "OFS": "별도"}
_COL = (("thstrm_amount", "thstrm_dt"), ("frmtrm_amount", "frmtrm_dt"), ("bfefrmtrm_amount", "bfefrmtrm_dt"))


def _sq(s):
    return re.sub(r"\s+", "", s or "")


def today():
    return dt.datetime.now(dart._KST).date()


def corp(corp_code):
    """기업개황 (하루 기억)."""
    if not re.fullmatch(r"\d{8}", str(corp_code or "")):
        raise ValueError("회사 코드 형식 오류")
    return screen._memo(("company", corp_code), lambda: dart.company(corp_code), ttl=86400)


def _call(corp_code, year):
    """사업보고서 하나의 주요계정 줄들 (없으면 빈 목록). 조회 실패는 그대로 올린다 — '자료 없음'으로 두지 않는다."""
    return screen._memo(("kfin", corp_code, year),
                        lambda: dart._json("fnlttSinglAcnt.json", corp_code=corp_code, bsns_year=str(year), reprt_code="11011").get("list") or [], ttl=3 * 3600)


def _days(s):
    """'2025.01.01 ~ 2025.12.31' → (시작, 끝) 날짜 · '2025.12.31 현재' → (None, 끝)."""
    ds = [dt.date(*map(int, d)) for d in re.findall(r"(\d{4})\.(\d{2})\.(\d{2})", s or "")]
    return (ds[0], ds[-1]) if len(ds) > 1 else (None, ds[0]) if ds else (None, None)


def parse(rows):
    """주요계정 줄들 → {'CFS': [최근 해 → 앞 해], 'OFS': […]} 각 해 {end, months, rc, cur, vals, raw}."""
    out = {"CFS": [], "OFS": []}
    for fs in out:
        mine = [r for r in rows if r.get("fs_div") == fs]
        bs = next((r for r in mine if r.get("sj_div") == "BS"), None)
        if not bs:
            continue
        pl = next((r for r in mine if r.get("sj_div") in ("IS", "CIS")), None)
        for amt, day in _COL:
            end = _days(bs.get(day))[1]
            if not end:
                continue
            a, b = _days(pl.get(day)) if pl else (None, None)
            y = {"end": end.isoformat(), "months": round((b - a).days / 30.44) if a and b else None, "rc": bs.get("rcept_no"),
                 "cur": bs.get("currency") or "KRW", "vals": {}, "raw": {}}
            for key, _, kind, names, _m in KEYS:
                y["vals"][key] = y["raw"][key] = None
                for r in mine:
                    if (r.get("sj_div") == "BS") == (kind == "BS") and _sq(r.get("account_nm")) in names:
                        v = dart.num(r.get(amt))
                        if v is not None:
                            y["vals"][key], y["raw"][key] = v, r.get("account_nm")
                            break
            if any(v is not None for v in y["vals"].values()):
                out[fs].append(y)
    return out


def merge(news, olds):
    """나중 보고서의 해들 + 앞 보고서의 해들 → 오래된 해부터. 같은 결산일은 나중 보고서 것."""
    seen = {y["end"] for y in news}
    return sorted(news + [y for y in olds if y["end"] not in seen], key=lambda y: y["end"])


def series(corp_code, calls=2, at=None):
    """→ {'corp', 'CFS': [오래된 해 → 최근 해], 'OFS', 'calls': 새로 부른 수} — calls=1이면 세 해, 2면 여섯 해."""
    co = corp(corp_code)
    y = (at or today()).year
    tries = [y - 1, y - 2] if str(co.get("acc_mt") or "12").strip() in ("12", "") else [y, y - 1, y - 2]
    first, base = [], None
    for t in tries:
        first = _call(corp_code, t)
        if first:
            base = t
            break
    out = {"corp": {"corp_code": corp_code, "corp_name": co.get("corp_name"), "stock_code": (co.get("stock_code") or "").strip() or None,
                    "acc_mt": co.get("acc_mt"), "induty_code": co.get("induty_code")}, "CFS": [], "OFS": [], "year": base}
    if not first:
        return out
    new = parse(first)
    old = parse(_call(corp_code, base - 3)) if calls > 1 else {"CFS": [], "OFS": []}
    for fs in ("CFS", "OFS"):
        out[fs] = merge(new[fs], old[fs]) if new[fs] else []
    if calls > 1 and any(gaps(out[fs]) for fs in ("CFS", "OFS")):
        mid = parse(_call(corp_code, base - 2))
        for fs in ("CFS", "OFS"):
            fill(out[fs], mid[fs])
    return out


def gaps(rows):
    """가장 최근 해에는 있는 계정이 앞 해에 빠진 칸 [(해, 계정)]."""
    return [(y["end"], k) for y in rows[:-1] for k, v in y["vals"].items() if v is None and rows[-1]["vals"][k] is not None]


def fill(rows, other):
    """빈칸만 다른 보고서의 같은 결산일 금액으로 채우고, 어느 보고서에서 왔는지 적는다 (있는 금액은 바꾸지 않는다)."""
    by = {y["end"]: y for y in other}
    for y in rows:
        o = by.get(y["end"])
        for k, v in y["vals"].items():
            if o and v is None and o["vals"][k] is not None:
                y["vals"][k], y["raw"][k] = o["vals"][k], o["raw"][k]
                y.setdefault("fill", {})[k] = o["rc"]


def follows(a, b):
    """b가 a 바로 다음 해인가 (결산일이 한 해 차이 — 결산월을 바꾼 해는 아님)."""
    d = (dt.date.fromisoformat(b["end"]) - dt.date.fromisoformat(a["end"])).days
    return 360 <= d <= 372


SEC = {"CFS": ["1. 요약재무정보", "2. 연결재무제표", "2-1. 연결 재무상태표"], "OFS": ["1. 요약재무정보", "4. 재무제표", "4-1. 재무상태표"]}


def ev(y, fs, *keys):
    """그 해 그 계정들의 근거 — 사업보고서 원문에서 계정 이름 다음의 금액 (단위가 원·천원·백만원 어느 것이든)."""
    marks = []
    for k, _n, _s, _a, labels in KEYS:
        if k in keys and y["vals"].get(k) is not None:
            lab = [y["raw"][k]] + [x for x in labels if x != y["raw"][k]]
            marks.append(listing._mark(lab, *listing._amounts(y["vals"][k]), sec=SEC[fs]))
    rc = next((y["fill"][k] for k in keys if k in y.get("fill", {})), y["rc"])
    return listing._ev(rc, f"사업보고서 {FS[fs]}재무제표 ({y['end'][:7]}가 든 보고서)", *marks) if marks else None


class Sheets:
    """수식 조서 — 사람이 넣었거나 공시에서 옮긴 숫자는 파란 글씨, 수식은 검은 글씨. 값은 엑셀이 열 때 계산한다."""
    FMT = {"num": '#,##0;(#,##0);"-"', "num2": "#,##0.00;(#,##0.00)", "pct": "0.0%", "pct2": "0.00%", "pct4": "0.0000%", "x": '0.00"배"', "date": "yyyy-mm-dd", "": "General"}

    def __init__(self):
        from openpyxl import Workbook
        self.wb = Workbook()
        self.wb.remove(self.wb.active)

    def sheet(self, name, widths=(), freeze=None):
        from openpyxl.utils import get_column_letter
        ws = self.wb.create_sheet(re.sub(r"[\\/*?:\[\]]", " ", name)[:31])
        for i, w in enumerate(widths):
            ws.column_dimensions[get_column_letter(i + 1)].width = w
        if freeze:
            ws.freeze_panes = freeze
        ws.sheet_view.showGridLines = False
        return ws

    def put(self, ws, ref, v, fmt="", bold=False, inp=False, head=False, size=10, wrap=False, fill=None, color=None):
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        c = ws[ref]
        if isinstance(v, str) and not v.startswith("="):
            v = re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f]", "", v)
        c.value = v
        c.font = Font(name="맑은 고딕", size=size, bold=bold or head, color=color or ("1F4E9E" if inp else "1C1D1A"))
        if fmt:
            c.number_format = self.FMT.get(fmt, fmt)
        if head:
            c.border = Border(bottom=Side(style="thin", color="1C1D1A"))
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        if wrap:
            c.alignment = Alignment(wrap_text=True, vertical="top")
        if fill:
            c.fill = PatternFill("solid", fgColor=fill)
        return c

    def text(self, ws, ref, s, **kw):
        """공시·사용자 글 — '='로 시작해도 수식이 되지 않게 글자로 넣는다."""
        c = self.put(ws, ref, "", **kw)
        c.value = re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(s if s is not None else ""))
        c.data_type = "s"
        return c

    def bytes(self):
        b = io.BytesIO()
        self.wb.save(b)
        return b.getvalue()


def fname(*parts):
    return re.sub(r'[\\/:*?"<>|\s]+', "_", "_".join(str(p) for p in parts if p)).strip("_") + ".xlsx"
