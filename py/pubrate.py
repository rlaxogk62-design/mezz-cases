"""공개자료로 만드는 할인율 (근사) — 사내 등급 곡선을 못 받을 때만 쓴다.

  Rf = 한국은행 ECOS 일별 시장금리: 통안증권 91일, 국고채 1·2·3·5·10·20·30년 (평가기준일 이전 가장 가까운 날)
  Rd = Rf + 신용 스프레드. 등급은 정기보고서의 신용평가 표, 스프레드는 ECOS 회사채 3년 AA-·BBB-에서
       AA- ~ BBB-는 비율로 나누고, BBB-보다 낮으면 한 단계마다 NOTCH %p를 더한다 (가정). 3년물 스프레드를 모든 만기에 쓴다.
주석에 할인율이 적혀 있으면 그 값을 먼저 쓴다.
"""
import datetime as dt

import requests

import balance
import dart
import engine
import screen

ECOS = "https://ecos.bok.or.kr/api/StatisticSearch/sample/json/kr/1/10/817Y002/D/"
RF_ITEMS = [(0.25, "010400000"), (1, "010190000"), (2, "010195000"), (3, "010200000"), (5, "010200001"), (10, "010210000"), (20, "010220000"), (30, "010230000")]
AA, BBB = "010300000", "010320000"
TRIES = 5
NOTCH = 1.5
NOTCHES = ("AA-", "A+", "A0", "A-", "BBB+", "BBB0", "BBB-", "BB+", "BB0", "BB-", "B+", "B0", "B-", "CCC+")


def _item(code, date):
    """ECOS 한 종목의 date 이전 가장 가까운 값 → (날짜, 값)."""
    d = dt.date.fromisoformat(date)
    u = f"{ECOS}{(d - dt.timedelta(days=13)):%Y%m%d}/{d:%Y%m%d}/{code}"

    def run():
        for _ in range(TRIES):
            j = requests.get(u, timeout=30)
            j.raise_for_status()
            rows = [(r["TIME"], float(r["DATA_VALUE"])) for r in (j.json().get("StatisticSearch") or {}).get("row", []) if r.get("DATA_VALUE")]
            if rows:
                return max(rows)
        raise RuntimeError("한국은행 금리 자료가 없습니다.")
    return screen._memo(("ecos", code, date), run, ttl=12 * 3600)


def spread(grade, s_aa, s_bbb):
    """등급의 3년물 신용 스프레드(%p). AA-보다 높은 등급은 AA- 값을 쓴다."""
    i = NOTCHES.index(grade) if grade in NOTCHES else 0
    k = NOTCHES.index("BBB-")
    return s_aa * (s_bbb / s_aa) ** (i / k) if i <= k else s_bbb + NOTCH * (i - k)


def curve(date, grade):
    """(Rf 16칸, Rd 14칸, 국고채 날짜)."""
    pts = [(t, _item(code, date)) for t, code in RF_ITEMS]
    xy = [(t, v) for t, (_, v) in pts]
    rf = [round(engine._interp(xy, t), 4) for t in engine.RF_TENORS]
    rf3 = dict(xy)[3]
    s = spread(grade, max(_item(AA, date)[1] - rf3, 0.1), max(_item(BBB, date)[1] - rf3, 0.2))
    return rf, [round(screen._par(engine.RF_TENORS, rf, t) + s, 4) for t in engine.RD_TENORS], dart._iso(pts[3][1][0])


def rating(corp_code, date):
    """평가기준일 이전 정기보고서의 신용등급·주석 할인율 → {report, rating, note_rd}."""
    items = screen._memo(("disc", corp_code), lambda: dart.disclosures(corp_code), ttl=1800)
    rep = next((r for r in balance.reports(corp_code, items) if r["period"] <= date), None)
    if not rep:
        return {"report": None, "rating": None, "note_rd": None}

    def run():
        sheet = balance.balance_sheet(rep["rcept_no"])
        return {"rating": balance.report_rating(rep["rcept_no"], date),
                "note_rd": balance.note_assumptions(rep["rcept_no"], sheet["pos"] if sheet else 0).get("할인율")}
    got = screen._memo(("pubrating", rep["rcept_no"], date), run, ttl=6 * 3600)
    return {"report": {k: rep[k] for k in ("rcept_no", "report_nm", "period")}, **got}


def rates(corp_code, date, grade=None):
    """공개자료 등급·곡선. grade를 주면(화면에서 고른 등급) 그 등급으로. 금리를 못 받으면 rf·rd 없이 이유만 돌려준다."""
    date = min(date, dt.date.today().isoformat())
    info = rating(corp_code, date) if corp_code else {"report": None, "rating": None, "note_rd": None}
    rt, why = info["rating"], None
    pub = bool(grade and grade.startswith("공모부"))
    g = (grade[3:] if pub else grade) or (screen._curve_grade(rt["grade"])[0] if rt else None)
    if grade:
        why = f"고른 등급 {grade}"
    elif rt:
        why = f"정기보고서 신용등급 {rt['grade']} ({rt['date']} {rt['agency']})"
    if not g:
        g, why = "B+", "보고서에 신용등급이 없어 B+로 가정"
    out = {**info, "grade": g, "why": why, "rf": None, "rd": None}
    try:
        rf, rd, day = curve(date, g)
    except Exception as ex:
        out["error"] = "중계 서버가 한국은행 금리 조회를 아직 지원하지 않습니다." if "404" in str(ex) else "한국은행 금리를 받지 못했습니다."
        return out
    out.update({"rf": rf, "rd": rd, "rf_date": day, "src": f"공개자료 근사 — 국고채 {day} (한국은행) + {why}"})
    n = info["note_rd"]
    if n and not grade and n[1] - n[0] <= 8:
        out["rd"] = [round(sum(n) / 2, 4)] * len(engine.RD_TENORS)
        out["src"] = f"국고채 {day} (한국은행) + 회사 주석 할인율 {n[0]:g}%" + (f"~{n[1]:g}%의 가운데" if n[1] != n[0] else "")
    return out
