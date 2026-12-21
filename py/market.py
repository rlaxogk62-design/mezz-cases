"""주가·변동성 · 신용등급 → 곡선 등급코드.

주가는 사내 버전이면 법인 서버(ras.py, 엑셀 Temp_v530과 같은 출처)를 먼저 쓰고, 안 되면 야후 파이낸스 차트 API로 받는다.
나이스 등급·금리 곡선 조회도 ras.py에 있다 (외부 사이트에는 없음 → 직접 입력).

변동성은 Temp S_vol 시트와 같다:
  일간 로그수익률 = LN(오늘/직전 거래일), 일 변동성 = STDEV.S(최근 180개),
  연 변동성 = 일 변동성 × √(평가기준일 이전 1년 동안의 관측일 수)
"""
import calendar
import datetime as dt
import math

import requests


def _d(s):
    return dt.date.fromisoformat(s) if isinstance(s, str) else s


def edate(d, months):
    d = _d(d)
    y, m = divmod(d.month - 1 + months, 12)
    y += d.year
    m += 1
    return dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def yahoo_chart(code, market, dday, months=14):
    """야후 일별 시세 원자료 (chart.result[0])와 종목 꼬리표(KS·KQ). meta에 첫 거래일(firstTradeDate)이 있다."""
    suffix = {"Y": "KS", "K": "KQ"}.get(market or "", "KS")
    end = _d(dday) + dt.timedelta(days=1)
    start = edate(end, -months)
    p1 = int(dt.datetime(start.year, start.month, start.day, tzinfo=dt.timezone.utc).timestamp())
    p2 = int(dt.datetime(end.year, end.month, end.day, tzinfo=dt.timezone.utc).timestamp())
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{code}.{suffix}",
                     params={"period1": p1, "period2": p2, "interval": "1d", "events": "history"},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=40)
    r.raise_for_status()
    res = (r.json().get("chart") or {}).get("result") or []
    if not res:
        raise RuntimeError("야후 파이낸스에 시세가 없습니다.")
    return res[0], suffix


def chart_rows(res, dday):
    """야후 원자료 → [(날짜, 종가)] 최신순 (dday까지)."""
    ts = res.get("timestamp") or []
    close = ((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    kst = dt.timezone(dt.timedelta(hours=9))
    rows = [(dt.datetime.fromtimestamp(t, kst).date().isoformat(), float(c)) for t, c in zip(ts, close) if c is not None]
    rows = [x for x in rows if x[0] <= _d(dday).isoformat()]
    rows.sort(reverse=True)
    return rows


def prices_yahoo(code, market, dday, months=14):
    res, suffix = yahoo_chart(code, market, dday, months)
    return chart_rows(res, dday), f"야후 파이낸스 직접 ({code}.{suffix})", (res.get("meta") or {}).get("longName")


def vol_temp(rows, dday, window=180):
    """Temp S_vol: rows = [(날짜, 종가)] 최신순."""
    if len(rows) < 3:
        raise ValueError("주가 데이터가 부족합니다.")
    rets = [math.log(a[1] / b[1]) for a, b in zip(rows, rows[1:]) if a[1] > 0 and b[1] > 0]
    use = rets[:window]
    mu = sum(use) / len(use)
    sd = math.sqrt(sum((x - mu) ** 2 for x in use) / (len(use) - 1))
    lo = edate(dday, -12).isoformat()
    n_year = sum(1 for d, _ in rows if lo < d <= _d(dday).isoformat())
    return {"daily": sd, "vol": sd * math.sqrt(n_year), "n_returns": len(use), "n_year": n_year}


def _quartile_inc(x, q):
    """엑셀 QUARTILE.INC"""
    s = sorted(x)
    h = (len(s) - 1) * q
    lo = math.floor(h)
    return s[lo] + (h - lo) * (s[min(lo + 1, len(s) - 1)] - s[lo])


def vol_iqr(rows, dday, annual=250):
    """평가사(KAP) backdata '상장 아웃라이어제거' 방식: 평가기준일 이전 1년 일간 로그수익률을
    Q1−1.5×IQR ~ Q3+1.5×IQR 밖이면 경계값으로 바꾼 뒤 STDEV.S × √250."""
    lo = edate(dday, -12).isoformat()
    d0 = _d(dday).isoformat()
    rets = [math.log(a[1] / b[1]) for a, b in zip(rows, rows[1:]) if lo < a[0] <= d0 and a[1] > 0 and b[1] > 0]
    if len(rets) < 20:
        raise ValueError("1년 수익률이 부족합니다.")
    q1, q3 = _quartile_inc(rets, 0.25), _quartile_inc(rets, 0.75)
    a, b = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
    c = [min(max(x, a), b) for x in rets]
    mu = sum(c) / len(c)
    sd = math.sqrt(sum((x - mu) ** 2 for x in c) / (len(c) - 1))
    return {"vol": sd * math.sqrt(annual), "daily": sd, "n": len(c), "clipped": sum(1 for x in rets if x < a or x > b),
            "lo": a, "hi": b, "annual": annual}


def vol_q180(rows, dday, n=180, annual=250):
    """외부평가사 '4분위법' 엑셀과 같은 방식 (평가사 변동성 파일 152개 시트와 소수점까지 일치 확인):
    평가기준일 이전 최근 n개 일간 로그수익률 → 2분위 = MEDIAN(전체), 1분위 = MEDIAN(2분위보다 작은 값),
    3분위 = MEDIAN(2분위보다 큰 값) (2분위와 같은 값은 양쪽 다 빠짐) → 1분위 − 1.5×(3분위−1분위) ~ 3분위 + 1.5×(…)
    밖의 수익률은 '비경상'으로 빼고 STDEV.S × √250."""
    d0 = _d(dday).isoformat()
    px = [p for d, p in rows if d <= d0]
    rets = [math.log(a / b) for a, b in zip(px, px[1:]) if a > 0 and b > 0][:n]
    if len(rets) < 20:
        raise ValueError("수익률이 부족합니다.")
    q2 = _median(rets)
    low, high = [x for x in rets if x < q2], [x for x in rets if x > q2]
    if not low or not high:
        raise ValueError("사분위를 구할 수 없습니다.")
    q1, q3 = _median(low), _median(high)
    a, b = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
    k = [x for x in rets if a <= x <= b]
    mu = sum(k) / len(k)
    sd = math.sqrt(sum((x - mu) ** 2 for x in k) / (len(k) - 1))
    return {"vol": sd * math.sqrt(annual), "daily": sd, "n": len(rets), "kept": len(k), "excluded": len(rets) - len(k),
            "q1": q1, "q2": q2, "q3": q3, "lo": a, "hi": b, "annual": annual}


NAVER = "https://fchart.stock.naver.com/sise.nhn"


def prices_naver(code, dday):
    """네이버 일별 종가(거래소 종가, 액면분할 등은 소급조정 · 배당은 조정 안 함) → [(날짜, 종가)] 최신순 (dday까지).
    외부평가사 변동성 파일의 주가와 같은 값이다."""
    import re
    back = (dt.date.today() - _d(dday)).days
    r = requests.get(NAVER, params={"symbol": code, "timeframe": "day", "count": max(0, back) * 5 // 7 + 400, "requestType": 0},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=40)
    r.raise_for_status()
    rows = []
    for m in re.finditer(r'data="(\d{4})(\d\d)(\d\d)\|[^|]*\|[^|]*\|[^|]*\|([0-9.]+)\|', r.text):
        rows.append((f"{m.group(1)}-{m.group(2)}-{m.group(3)}", float(m.group(4))))
    rows = [x for x in rows if x[0] <= _d(dday).isoformat()]
    rows.sort(reverse=True)
    if len(rows) < 30:
        raise RuntimeError("네이버 시세가 없습니다.")
    return rows


def q180(code, dday, rows):
    """4분위법(180개) — 평가사와 같은 네이버 종가로, 안 되면 이미 받은 주가(rows)로 계산하고 그 사실을 note에 적는다."""
    try:
        v = vol_q180(prices_naver(code, dday), dday)
        v["source"] = "네이버 종가"
    except Exception as ex:
        try:
            v = vol_q180(rows, dday)
        except Exception:
            return None
        v["source"] = "기본 주가 자료"
        v["note"] = f"네이버 종가를 받지 못해({ex}) 위 주가 자료로 계산 — 평가사 값과 소수점이 조금 다를 수 있음"
    return v


MAD_K = 1.4826


def _median(x):
    s = sorted(x)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def vol_mad(rows, dday):
    """MAD(중앙값 절대편차) 방식: 평가기준일 이전 1년 일간 로그수익률의 median(|r − median(r)|) × 1.4826 = 일 변동성,
    × √(1년 관측일수) (Temp S_vol과 같은 연환산). 급등락일 몇 개에 거의 영향을 받지 않는 추정치."""
    lo = edate(dday, -12).isoformat()
    d0 = _d(dday).isoformat()
    rets = [math.log(a[1] / b[1]) for a, b in zip(rows, rows[1:]) if lo < a[0] <= d0 and a[1] > 0 and b[1] > 0]
    if len(rets) < 20:
        raise ValueError("1년 수익률이 부족합니다.")
    med = _median(rets)
    mad = _median([abs(x - med) for x in rets])
    n_year = sum(1 for d, _ in rows if lo < d <= d0)
    return {"vol": MAD_K * mad * math.sqrt(n_year), "daily": MAD_K * mad, "mad": mad, "median": med, "n": len(rets),
            "annual": n_year, "k": MAD_K}


def _fetch(code, dday, market=None, period_type="1년", maturity=None, window=180, ras=None):
    """주가를 출처 순서(법인 서버 → 야후)대로 받아, Temp 방식 변동성이 계산되는 첫 출처의 것을 돌려준다.
    → (rows [(날짜, 종가)] 최신순, 출처, 종목명, vol_temp 결과, 앞선 출처의 실패 사유)"""
    errors = []
    sources = []
    if ras is not None:
        sources.append(("법인 서버", lambda: ras.prices_ras(code, dday, period_type, maturity)))
    if market in ("Y", "K"):
        sources.append(("야후", lambda: prices_yahoo(code, market, dday)))
    else:
        sources.append(("야후(KS)", lambda: prices_yahoo(code, "Y", dday)))
        sources.append(("야후(KQ)", lambda: prices_yahoo(code, "K", dday)))
    for label, fetch in sources:
        try:
            rows, src, name = fetch()
            if not rows:
                raise RuntimeError("시세가 비어 있습니다.")
            return rows, src, name, vol_temp(rows, dday, window), errors
        except Exception as ex:
            errors.append(f"{label}: {ex}")
    raise RuntimeError(" / ".join(errors))


def _others(rows, dday):
    """Temp 방식 말고 나머지 두 방식 (1년 수익률이 모자라면 None)."""
    try:
        vi = vol_iqr(rows, dday)
    except Exception:
        vi = None
    try:
        vm = vol_mad(rows, dday)
    except Exception:
        vm = None
    return vi, vm


def stock(code, dday, market=None, period_type="1년", maturity=None, window=180, ras=None, q4=False):
    """ras: 사내 전용 법인 서버 모듈(ras.py). 주면 먼저 쓰고, 안 되면 야후.
    q4: 4분위법(180개)도 계산 (네이버 종가를 한 번 더 받으므로 화면에서 부를 때만)."""
    rows, src, name, v, errors = _fetch(code, dday, market, period_type, maturity, window, ras)
    vi, vm = _others(rows, dday)
    out = {"price": rows[0][1], "price_date": rows[0][0], "vol": v["vol"], "daily_vol": v["daily"],
           "n_returns": v["n_returns"], "n_year": v["n_year"], "vol_iqr": vi, "vol_mad": vm, "source": src, "name": name,
           "series": rows[:260], "errors": errors}
    if q4:
        out["vol_q180"] = q180(code, dday, rows)
    return out


def history(code, dday, market=None, period_type="1년", maturity=None, window=180, ras=None):
    """변동성 계산 과정 엑셀용: stock()과 같은 출처의 주가 전체와 세 방식의 계산값."""
    rows, src, name, v, errors = _fetch(code, dday, market, period_type, maturity, window, ras)
    vi, vm = _others(rows, dday)
    return {"rows": rows, "source": src, "fetched": name, "errors": errors,
            "calc": {"temp": v["vol"], "iqr": vi and vi["vol"], "mad": vm and vm["vol"]}}


GRADE_ORDER = ["AAA", "AA+", "AA0", "AA-", "A+", "A0", "A-", "BBB+", "BBB0", "BBB-", "BB+", "BB0", "BB-",
               "B+", "B0", "B-", "CCC+", "CCC0", "CCC-", "CC", "C", "D"]


def grade_asof(rows, val_date):
    """평가기준일 이전 가장 최근 등급."""
    vd = _d(val_date).isoformat()
    past = [r for r in rows if (r.get("평가일자") or "") <= vd and r.get("신용등급")]
    return past[0] if past else None


def curve_code(grade, private=True):
    """나이스 기업신용등급 → 곡선 등급코드 (Temp DU·EL열).
    사모(사모무보증) = 등급 그대로('B0','BBB-'), 공모(공모무보증) = '공모부' + 등급."""
    if not grade:
        return None
    g = grade.strip().upper()
    return g if private else "공모부" + g


def city_from_address(adres):
    """DART 회사 주소 → 소재시군 ('경기도 화성시 …' → '화성', '서울특별시 …' → '서울')."""
    if not adres:
        return None
    parts = adres.replace("(", " ").split()
    big = {"서울": "서울", "부산": "부산", "대구": "대구", "인천": "인천", "광주": "광주", "대전": "대전", "울산": "울산", "세종": "세종"}
    for k, v in big.items():
        if parts and parts[0].startswith(k):
            return v
    if len(parts) >= 2:
        t = parts[1]
        for suf in ("특별자치시", "시", "군"):
            if t.endswith(suf) and len(t) > len(suf):
                return t[: -len(suf)]
        return t
    return None
