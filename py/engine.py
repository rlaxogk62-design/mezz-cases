"""CB·EB·BW 이항모형 (쓰베리오티스-페르난데스, TF 방식) — 기본 격자(grid='temp')는 Temp_v530 계산을 그대로 따른다.

Temp_v530 그대로 (Temp Input·격자 시트 수식과 VBA Module2를 해독해 옮김, 실제 Temp 저장값과 소수 10자리까지 일치)
- 금리: 3개월 이표 par YTM 분기 부트스트랩 → 단계별 연복리 현물금리(분기점 사이 단계 선형 보간, Input EG~FB)
    격자 할인 = 한 단계 늦은 연속 선도금리 (i단계 = (i−1, i] 구간, 0·1단계 = (1, 2] 구간, Input AX·BG)
    일반사채·Put 현가 = 현물 할인계수 (1+현물)^(−단계/연간step) (Input AF)
- 이자: Mod = ROUNDDOWN(MOD(단계 + 경과단계, 연간step/연간이자지급횟수), 0)이 0인 단계와 만기 (0단계 이자는 없음)
    경과단계 = ROUND(YEARFRAC(평가기준일, 발행일) × 연간step). 원본 Temp의 월 이자 규칙(분기마다 한 번 더)은 temp_coupon_rule='v530'
- 만기: 원금 = 권면 × 만기상환할증R(고정율=RedemR / 연복리 (1+y)^T − c·ROUNDUP(Tn)/n / 분복리 / 단리, T = ROUND(일수/365, 1)).
    격자 만기 열은 최종전환 단계가 만기면 IF(전환가치>원금, 전환, 원금+마지막 쿠폰), 아니면 원금만 (마지막 쿠폰 없음)
- 일반사채 = 현금흐름 현가 (Input P24), Put = MAX(첫 Put일 행사 현가 − 일반사채, 0) (O28·O29),
    전환권 = 전체 − 일반사채 − Put − Call (R26), Call = Call한도 × (V(Call 있음) − V(Call 없음)) (간접법)
- 노드: 선순위 MIN(Call, MAX(전환, Put+쿠폰, 보유)) / 후순위 MAX(전환, Put+쿠폰, MIN(Call, 보유)), 귀속 순서 전환 → Put → Call → 보유.
    최종전환 단계(전환말일)는 Put·Call 없이 전환 vs 채권 보유(쿠폰 포함)만. 전환은 1단계부터 (평가기준일 당일 제외).
    선순위 Call이면 Call 말step까지 전환 불가 (CrS 19행)
- Put 금액: 26번째까지 Put 표(없으면 YTP 공식), 27번째부터 (1+YTP)^t − 표면r×t (Input G40~). Call 금액: (1+YTC)^경과연수 (이자 가감 없음)
- 격자: Δt = 1/연간step 고정, 단계 수 = ROUND(잔존일수/365 × 연간step), u = ROUND(EXP(ROUND(σ√Δt, 9)), 9)
- 리픽싱: Temp X 시트(경로확률반영X) — 조정일 아닌 노드는 두 부모 전환가의 경로 수 가중평균, 조정일 노드는
  하향: MAX(MIN(직전 전환가, 노드 주가), 하한) / 상하: 노드 주가를 [하한, 최초 전환가]로 자른 값. 전환주식수 = 권면/전환가.
- grid가 'temp'가 아니면(딜 스크리닝의 월 격자 등) 예전 방식: 영 곡선 구간 선도금리, 실제 이자일, 일반사채·Put도 격자.

검증: tests/verify_cases.py (Temp 저장값 대조).
"""
import calendar
import math
import datetime as dt

RF_TENORS = [0.25, 0.5, 0.75, 1, 1.5, 2, 2.5, 3, 4, 5, 7, 10, 15, 20, 30, 50]
RD_TENORS = [0.25, 0.5, 0.75, 1, 1.5, 2, 2.5, 3, 4, 5, 7, 10, 15, 20]


def _d(s):
    return dt.date.fromisoformat(s) if isinstance(s, str) else s


def yf(a, b):
    return (_d(b) - _d(a)).days / 365.0


def add_months(d, months):
    d = _d(d)
    y, m = divmod(d.month - 1 + months, 12)
    y += d.year
    m += 1
    return dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def years_between(a, b):
    """월 단위로 딱 떨어지면 개월수/12, 아니면 실제일수/365."""
    a, b = _d(a), _d(b)
    months = (b.year - a.year) * 12 + (b.month - a.month)
    if add_months(a, months) == b:
        return months / 12.0
    return yf(a, b)


def schedule(start, end, per_year):
    if not start or not per_year:
        return []
    step = max(1, int(round(12 / float(per_year))))
    out, end = [], (_d(end) if end else None)
    for k in range(0, 600):
        d = add_months(start, step * k)
        if end and d > end:
            break
        out.append(d)
        if not end:
            break
    return out


def _interp(pts, t):
    if t <= pts[0][0]:
        return pts[0][1]
    for (t0, r0), (t1, r1) in zip(pts, pts[1:]):
        if t <= t1:
            return r0 + (r1 - r0) * (t - t0) / (t1 - t0)
    return pts[-1][1]


def curve(tenors, rates_pct, kind="par"):
    """연 % 곡선 → 연속복리 zero 금리 함수 z(t).
    kind='zero': 입력을 연복리 zero로 본다.
    kind='par' : 입력을 3개월 이표 par YTM으로 보고 부트스트랩한다 (장기 구간이 깨지면 마지막 zero로 평탄 연장)."""
    pts = [(t, float(r)) for t, r in zip(tenors, rates_pct) if r is not None and str(r).strip() != ""]
    if not pts:
        raise ValueError("금리 곡선이 비어 있습니다.")
    if kind == "par":
        zp, dfs, acc = [], [], 0.0
        for k in range(1, int(pts[-1][0] * 4) + 1):
            t = k / 4
            y = _interp(pts, t) / 100
            df = (1 - y / 4 * acc) / (1 + y / 4)
            if df <= 0 or (dfs and df >= dfs[-1]):
                break
            dfs.append(df)
            acc += df
            zp.append((t, -math.log(df) / t))
    else:
        zp = [(t, math.log(1 + r / 100)) for t, r in pts]
    return lambda t: _interp(zp, t)


def trunc6(x):
    return math.floor(x * 1e6 + 1e-9) / 1e6


COMP_M = {"분복리": 4, "반복리": 2, "월복리": 12}


def ratio_for(y, comp, tau, m=1):
    """발행 후 tau년에 받는 상환율(원금 대비). comp: 연복리·분복리(3개월)·단리 (Temp 목록). m: 연복리일 때 연 복리 횟수."""
    if tau <= 0:
        return 1.0
    if comp == "단리":
        return 1 + y * tau
    m = COMP_M.get(comp, max(1.0, float(m or 1)))
    return (1 + y / m) ** (m * tau)


def coupon_dates(issue, mat, cf):
    return schedule(add_months(issue, int(round(12 / cf))), mat, cf) if cf else []


def accreted(F, ratio, tau, c, cf, y, comp, m):
    """상환율 ratio로 받는 금액에서 이미 받은 표면이자(만기보장수익률로 불린 값)를 뺀다."""
    R = F * ratio
    if c > 0 and cf:
        paid = math.floor(tau * cf + 1e-9)
        for k in range(1, paid + 1):
            R -= F * c / cf * ratio_for(y, comp, tau - k / cf, m)
    return R


def xround(x):
    """엑셀 ROUND(x, 0) — 0.5는 0에서 먼 쪽으로."""
    return math.floor(x + 0.5) if x >= 0 else -math.floor(-x + 0.5)


def datedif_m(a, b):
    """엑셀 DATEDIF(a, b, "m"): 꽉 찬 개월 수."""
    a, b = _d(a), _d(b)
    return (b.year - a.year) * 12 + (b.month - a.month) - (1 if b.day < a.day else 0)


def refix_flags(N, s0, interval):
    """X!17·18행 그대로. 17행 = IF(AND(오른쪽 칸 17행=0, D7=E6), D7, ROUNDDOWN(MOD(step, D6), 0)), 18행 = step>=조정초step이고 17행이 조정초step의 값과 같음.
    마지막 열의 오른쪽은 빈 칸(0)이다."""
    d7 = 0 if s0 == interval else s0
    e6 = math.floor(interval)
    mod = [0] * (N + 2)
    for n in range(N, -1, -1):
        mod[n] = d7 if (mod[n + 1] == 0 and d7 == e6) else int(n - interval * math.floor(n / interval))
    return [n >= s0 and s0 <= N and mod[n] == mod[s0] for n in range(N + 1)]


def refix_schedule(p, N, spy, val):
    """조정초step과 단계별 조정일 여부. Temp Input!C31·C33, X!D6~D8·F7·17~18행을 그대로 따른다.
    전환가격조정시작일이 비어 있으면 Temp처럼 엑셀 날짜 0(1900-01-00 = 1899-12-31)을 기준으로 삼는다."""
    freq = float(p.get("refix_freq") or 12)
    m_step = months_per(freq)
    anchor = _d(p["refix_start"]) if p.get("refix_start") else dt.date(1899, 12, 31)
    if val >= anchor:
        k = math.ceil((datedif_m(anchor, val) + 1) / m_step - 1e-12) * m_step
        first = add_months(anchor, int(k + 1e-9))
    else:
        first = anchor
    s0 = max(xround((first - val).days / 365 * spy), 1) + int(p.get("refix_adjust") or 0)
    interval = round_half_up(spy / freq, 1)
    return s0, refix_flags(N, s0, interval), first


def x_lattice(p, N, S0, u, adj, s0):
    """노드별 전환가 X (경로확률반영X).
    조정일 아님: 두 부모의 경로 수(COMBIN) 가중평균 = (j·X위 + (n−j)·X아래)/n
    조정일, 하향: MAX(IF(S<하한, 하한, MIN(직전X, S)), 하한)   직전X = 위쪽 부모(없으면 아래쪽)
    조정일, 상하: S를 [하한, 최초전환가] 안으로 자른 값"""
    x0 = float(p["conv_price"])
    floor = float(p["refix_floor"])
    down_only = (p.get("refix_type") or "하") == "하"
    cap = x0 if down_only else float(p.get("first_conv_price") or x0)
    X = [[x0]]
    for n in range(1, N + 1):
        prev = X[-1]
        row = [x0] * (n + 1)
        if n >= s0:
            for j in range(n + 1):
                if adj[n]:
                    s = S0 * u ** (2 * j - n)
                    if down_only:
                        px = prev[j - 1] if j >= 1 else prev[0]
                        x = floor if s < floor else min(px, s)
                    else:
                        x = cap if s >= cap else (floor if s <= floor else s)
                else:
                    x = ((j * prev[j - 1] if j >= 1 else 0.0) + ((n - j) * prev[j] if j <= n - 1 else 0.0)) / n
                row[j] = max(x, floor) if down_only else x
        X.append(row)
    return X


def months_per(freq):
    """연 횟수 → 개월 간격. 계약 주기는 정수 개월이라 1.7143(12/7 반올림)처럼 들어와도 7개월로 본다.
    (Temp에 1.7143을 넣으면 12/1.7143 = 6.99994개월이 돼 CEILING·EDATE에서 한 주기가 밀린다)"""
    m = 12.0 / float(freq)
    return float(round(m)) if abs(m - round(m)) < 1e-3 else m


def excel_ceiling(x, sig):
    """엑셀 CEILING(x, sig) (양수)."""
    return math.ceil(x / sig - 1e-12) * sig


def temp_put_steps(p, N, spy, val):
    """Temp Input 시트 Put 열 그대로 — [(step, 상환율 표 순번 0부터)].
    G5  Put초일   = IF(Put_start>=평가기준일, Put_start, EDATE(Put_start, CEILING(DATEDIF(Put_start,평가기준일,"m")+0.1, 12/연회수)))
                    → 평가기준일 당일 행사분은 빠진다
    G8  Put간격   = 연간step/연회수 (L2='y'면 1)
    G11 Put초step = ROUND((Put초일−평가기준일)/365×연간step) (0이면 ROUND(연간step/연회수))
    G12 Put말step = MAX(ROUND((Put말일−평가기준일)/365×연간step), 0)
    F14 = Put초step (Put초일 ≤ Put말일일 때), F15~ = ROUND(Put초step + Put간격×L) (말step 넘으면 내림, 내림도 넘으면 끝)
    G14 = Put_Table의 (L + IF(Put_start>평가기준일, 0, Put초step/ROUND(Put간격) + ROUND((평가기준일−Put_start)/365×연회수)))번째"""
    start = _d(p["put_start"])
    end = _d(p.get("put_end") or p["maturity"])
    freq = float(p.get("put_freq") or 12)
    if start >= val:
        first = start
    else:
        first = add_months(start, int(excel_ceiling(datedif_m(start, val) + 0.1, months_per(freq)) + 1e-9))
    if first > end:
        return []
    gap = 1.0 if p.get("put_every_step") else spy / freq
    s1 = xround((first - val).days / 365 * spy)
    if s1 == 0:
        s1 = xround(spy / freq)
    s_end = max(xround((end - val).days / 365 * spy), 0)
    off = 0.0 if start > val else s1 / xround(gap) + xround((val - start).days / 365 * freq)
    out = [(s1, int(off + 1e-9))]
    for L in range(1, 2000):
        x = s1 + gap * L
        if math.floor(x + 1e-9) > s_end:
            break
        out.append((xround(math.floor(x + 1e-9) if x > s_end else x), int(L + off + 1e-9)))
    return [(s, k) for s, k in out if 0 <= s <= N]


def yearfrac0(a, b):
    """엑셀 YEARFRAC(a, b) 기본값(basis 0, US 30/360)."""
    a, b = _d(a), _d(b)
    if a > b:
        a, b = b, a
    feb_end = lambda d: d.month == 2 and d.day == calendar.monthrange(d.year, 2)[1]
    d1, d2 = a.day, b.day
    if feb_end(a) and feb_end(b):
        d2 = 30
    if feb_end(a):
        d1 = 30
    if d2 == 31 and d1 >= 30:
        d2 = 30
    if d1 == 31:
        d1 = 30
    return ((b.year - a.year) * 360 + (b.month - a.month) * 30 + (d2 - d1)) / 360


def round_half_up(x, k=0):
    """엑셀 ROUND(x, k)."""
    q = 10 ** k
    return math.floor(abs(x) * q + 0.5) / q * (1 if x >= 0 else -1)


def temp_spots(tenors, rates_pct, spy, N):
    """Temp Input EG~EU: 분기점(3개월 이표 par YTM, 만기 사이는 선형) 부트스트랩 → 연복리 현물금리(DSPOTY)
    → 단계마다 선형 보간(첫 분기 전은 평탄). 반환 EU[k] (k = 1..N, 연복리)."""
    pts = [(t, float(r) / 100) for t, r in zip(tenors, rates_pct) if r is not None and str(r).strip() != ""]
    if not pts:
        raise ValueError("금리 곡선이 비어 있습니다.")
    nq = max(40, math.ceil(N / spy * 4) + 2)
    EP, EH, acc = [], [], 0.0
    for n in range(1, nq + 1):
        ek = _interp(pts, n / 4) / 4
        em = ((ek + 1) / (1 - ek * acc)) ** (1 / n) - 1
        acc += 1 / (1 + em) ** n
        EP.append((1 + em) ** 4 - 1)
        EH.append(spy * n / 4)
    EU = [0.0] * (N + 2)
    EU[1] = EP[0]
    j = -1
    for k in range(1, N + 1):
        while j + 1 < len(EH) and EH[j + 1] <= k:
            j += 1
        EU[k + 1] = EU[k] + (0.0 if j < 0 or j + 1 >= len(EP) else (EP[j + 1] - EP[j]) / (EH[j + 1] - EH[j]))
    return EU


def temp_rates(EU, N):
    """Temp AX·BG열(version 3): i단계에서 할인할 때 (i−1, i] 구간 연속 선도금리(EW·FB)를 쓴다 — 0·1단계는 (1, 2] 구간."""
    M = max(N, 2)
    EV = [0.0] + [math.log(1 + EU[k]) for k in range(1, M + 1)]
    EW = [0.0, EV[1]] + [k * EV[k] - (k - 1) * EV[k - 1] for k in range(2, M + 1)]
    return [EW[2] if i <= 1 else EW[i] for i in range(N)]


def temp_coupon_steps(N, K23, spy, freq, rule="fixed"):
    """Temp Input AB·AC열. Mod = ROUNDDOWN(MOD(step + 경과step, 연간step/연간이자지급횟수), 0).
    fixed(기본): Mod = 0인 단계와 만기에 이자 (월 이자는 사용자가 고친 Temp — 원본은 분기마다 한 번 더 들어감).
    v530: 고치기 전 원본 — 월 이자는 0.5 ≤ Mod < 3.9가 아닌 단계 전부."""
    gap, out = spy / freq, []
    for z in range(1, N + 1):
        x = z + K23
        ab = math.floor(x - gap * math.floor(x / gap))
        if rule == "v530":
            pay = (ab == 0 or z == N) if freq in (4, 2, 1) else (not 0.5 <= ab < 3.9) if freq == 12 else True
        else:
            pay = ab == 0 or z == N
        if pay:
            out.append(z)
    return out


def temp_redemption_ratio(p, issue, mat, c, cf):
    """Temp Input C13 (만기상환할증R). 최초T = ROUND((만기−발행)/365, 1).
    고정율 = RedemR / 분복리 = (1+y/n)^(Tn) − c/n·nT / 단리 = 1 + (y − c)·T / 연복리 = (1+y)^T − c·ROUNDUP(Tn)/n (n = 연간이자지급횟수)"""
    y, comp = float(p.get("ytm") or 0), p.get("ytm_comp") or "연복리"
    T0 = round_half_up((_d(mat) - _d(issue)).days / 365, 1)
    if comp == "고정율":
        return float(p.get("redem_ratio") or 1)
    if comp == "분복리":
        return (1 + y / cf) ** (T0 * cf) - c / cf * (cf * T0)
    if comp == "단리":
        return 1 + y / cf * (T0 * cf) - c * (cf * T0) / cf
    return (1 + y) ** T0 - c * math.ceil(T0 * cf - 1e-9) / cf


def temp_call_schedule(p, N, spy, val, issue):
    """Temp Input H·I열 — [(step, 상환율)]. Call 금액은 표를 쓰지 않고 (1+YTC)^(Call초일 경과연수 + (step−초step)/연간step),
    이자를 빼지도 더하지도 않는다.
    I5 Call초일 = IF(Call_start>=평가기준일, Call_start, EDATE(평가기준일+DAY(Call_start), MOD(MONTH(Call_start)−1, 12/연회수)))
    I11 Call초step = 연회수>12이고 이미 시작했으면 1, ROUND((Call초일−평가기준일)/365×연간step)이 0이면 ROUND(연간step/연회수)
    I10 경과연수 = ROUND((Call초일−발행일)/365, 2)"""
    cst = _d(p["call_start"])
    cend = _d(p.get("call_end") or p["call_start"])
    freq = float(p.get("call_freq") or 12)
    if cst >= val:
        first = cst
    else:
        first = add_months(val + dt.timedelta(days=cst.day), int(math.fmod(cst.month - 1, 12.0 / freq) + 1e-9))
    if first > cend:
        return []
    gap = spy / freq
    if freq > 12 and val > cst:
        s1 = 1
    else:
        s1 = xround((first - val).days / 365 * spy)
        if s1 == 0:
            s1 = xround(spy / freq)
    s_end = max(xround((cend - val).days / 365 * spy), 0)
    t1 = round_half_up((first - _d(issue)).days / 365, 2)
    steps = [s1]
    for L in range(1, 2000):
        x = s1 + gap * L
        if math.floor(x + 1e-9) > s_end:
            break
        steps.append(xround(math.floor(x + 1e-9) if x > s_end else x))
    y = float(p.get("ytc") or 0)
    return [(s, (1 + y) ** ((t1 * spy + (s - s1)) / spy)) for s in steps if 0 <= s <= N]


def refix_on(p):
    """Temp Input!Q18: 상하향이 '일반'이 아니고 '공모'가 들어가지 않으며 최저행사가가 숫자일 때만 리픽싱."""
    t = str(p.get("refix_type") or "일반")
    try:
        fl = float(p.get("refix_floor"))
    except (TypeError, ValueError):
        return False
    return t not in ("일반", "") and "공모" not in t and fl > 0


def lattice(p, use_put, use_conv, use_call, record=None, trace=None, nodes=None):
    """trace(dict)를 주면 격자에 쓴 값(단계별 금리·쿠폰·행사가·전환 가능 여부·리픽싱 조정일 등)을 담아 준다 — 계산 과정 엑셀용.
    nodes(dict)를 주면 단계별 노드 값을 담아 준다 — Backdata 엑셀용. E 지분·D 부채(행사 판단 뒤)·H 보유가치(판단 전, 최종전환일·만기 열은 판단 뒤),
    각각 {단계: [상승 횟수 0..단계]}, X = 전환가 격자(리픽싱이 없으면 None). 결과 값은 바뀌지 않는다."""
    val, mat, issue = _d(p["val_date"]), _d(p["maturity"]), _d(p["issue_date"])
    T = yf(val, mat)
    if T <= 0:
        raise ValueError("평가기준일이 만기일 이후입니다.")
    spy = float(p.get("steps_per_year") or 52)
    temp_grid = p.get("grid", "temp") == "temp"
    N = int(xround(T * spy)) if temp_grid else max(8, int(round(T * spy)))
    if N < 1:
        raise ValueError(f"만기까지 남은 기간이 짧아 단계 수가 0입니다 (Temp C12 = ROUND(잔존일수 {(mat - val).days}일 ÷ 365 × 연간 step {spy:g}, 0)) — "
                         "계산하지 않았습니다. 만기 상환액을 현가로 직접 확인하세요.")
    dtt = 1.0 / spy if temp_grid else T / N
    zf, zd = p["_zf"], p["_zd"]

    def fwd(z, i):
        t0, t1 = i * dtt, (i + 1) * dtt
        return (z(t1) * t1 - (z(t0) * t0 if i else 0.0)) / dtt

    temp_rate = temp_grid and (p.get("rf_kind") or p.get("curve_kind") or "par") == "par" and (p.get("curve_kind") or "par") == "par"
    if temp_rate:
        key = ("_trates", N, spy)
        if p.get("_tcache", {}).get("key") != key:
            EUf = temp_spots(RF_TENORS, p["rf_curve"], spy, N)
            EUd = temp_spots(RD_TENORS, p["rd_curve"], spy, N)
            p["_tcache"] = {"key": key, "rf": temp_rates(EUf, N), "rd": temp_rates(EUd, N),
                            "DF": [1.0] + [(1 + EUd[k]) ** (-k / spy) for k in range(1, N + 1)]}
        rf, rd, DFd = list(p["_tcache"]["rf"]), list(p["_tcache"]["rd"]), p["_tcache"]["DF"]
    else:
        rf = [fwd(zf, i) for i in range(N)]
        rd = [fwd(zd, i) for i in range(N)]
        DFd = [1.0]
        for i in range(N):
            DFd.append(DFd[-1] * math.exp(-rd[i] * dtt))
    sig = float(p["sigma"])
    if temp_grid:
        u = round(math.exp(round(sig * math.sqrt(dtt), 9)), 9)
    else:
        u = math.exp(sig * math.sqrt(dtt))
    dn = 1 / u
    F = float(p["face"])
    c, cf = float(p.get("coupon") or 0), float(p.get("coupon_freq") or 1)
    CR = F / float(p["conv_price"])
    S0 = float(p["S"])

    def idx(d):
        t = yf(val, d)
        if t < -1e-9 or t > T + 1e-9:
            return None
        return min(N, max(0, int(xround(t * spy)) if temp_grid else int(round(t / dtt))))

    K23 = int(xround(yearfrac0(val, issue) * spy)) if temp_grid else 0
    coupon = [0.0] * (N + 1)
    if c > 0:
        if temp_grid:
            for z in temp_coupon_steps(N, K23, spy, cf, p.get("temp_coupon_rule") or "fixed"):
                coupon[z] += F * c / cf
        else:
            for d in coupon_dates(issue, mat, cf):
                i = idx(d)
                if i is not None and d > val:
                    coupon[i] += F * c / cf

    def temp_put_prices():
        """Temp 방식 Put: 행사 step은 temp_put_steps, 상환율은 표(공시 일정표 = Temp Put_Table p1~)의 순번.
        표의 칸이 비어 있으면 Temp처럼 (1+YTP)^t − 표면r×t, t = (경과step + step)/연간step (step 수 기준)."""
        sched = p.get("put_schedule")
        tbl = [float(r) if r else None for _, r in sched] if sched else (p.get("put_table") or [])
        y = float(p.get("ytp") or 0)
        comp = p.get("ytp_comp") or "연복리"
        freq = float(p.get("put_freq") or 12)
        start = _d(p["put_start"])
        out = {}
        for L, (s, k) in enumerate(temp_put_steps(p, N, spy, val)):
            if L >= 26:
                t = (K23 + s) / spy
                out[s] = F * ((1 + y) ** t - c * t) + coupon[s]
                continue
            r = tbl[k] if k < len(tbl) else None
            if sched and r is None:
                continue
            if r:
                out[s] = F * float(r) + coupon[s]
            else:
                t = (K23 + s) / spy
                out[s] = F * ((1 + y) ** t - c * t) + coupon[s]
        return out

    def exercise_prices(kind):
        if kind == "put" and temp_grid and p.get("put_mode", "temp") == "temp" and p.get("put_start"):
            return temp_put_prices()
        if kind == "call" and temp_grid and p.get("call_start"):
            return {s: F * r for s, r in temp_call_schedule(p, N, spy, val, issue)}
        sched = p.get(f"{kind}_schedule")
        y = float(p.get("ytp" if kind == "put" else "ytc") or 0)
        comp = p.get("ytp_comp" if kind == "put" else "ytc_comp") or "연복리"
        m = float(p.get(f"{kind}_freq") or 12)
        if sched:
            dates = [(_d(d), r) for d, r in sched]
        else:
            if not p.get(f"{kind}_start"):
                return {}
            tbl = p.get(f"{kind}_table") or []
            end = p.get(f"{kind}_end") or (mat if kind == "put" else p[f"{kind}_start"])
            ds = schedule(p[f"{kind}_start"], end, m)
            dates = [(d, tbl[k] if k < len(tbl) and tbl[k] else None) for k, d in enumerate(ds)]
        out = {}
        for d, r in dates:
            i = idx(d)
            if i is None or d < val:
                continue
            tau = years_between(issue, d)
            if r:
                out[i] = F * float(r) + coupon[i]
            else:
                ratio = trunc6(ratio_for(y, comp, tau, 1))
                out[i] = accreted(F, ratio, tau, c, cf, y, comp, 1) + coupon[i]
        return out

    put_px = exercise_prices("put") if use_put else {}
    call_px = exercise_prices("call")

    if use_conv and temp_grid:
        conv_from = max(xround((_d(p.get("conv_start") or issue) - val).days / 365 * spy), 1)
        conv_to = min(max(xround((_d(p.get("conv_end") or mat) - val).days / 365 * spy), 0), N)
    else:
        conv_from = idx(max(_d(p.get("conv_start") or issue), val)) if use_conv else None
        conv_to = idx(min(_d(p.get("conv_end") or mat), mat)) if use_conv else None
        if use_conv and conv_from is None:
            conv_from = 0

    Tm = years_between(issue, mat)
    if temp_grid:
        rm = temp_redemption_ratio(p, issue, mat, c, cf)
        R = F * rm
        thr = R
        Rm = R + coupon[N] if (use_conv and conv_to == N) else R
    else:
        if p.get("ytm_comp") == "고정율" and p.get("redem_ratio"):
            rm = float(p["redem_ratio"])
            Rm = F * rm + coupon[N]
        else:
            rm = ratio_for(float(p.get("ytm") or 0), p.get("ytm_comp") or "연복리", Tm, 1)
            Rm = accreted(F, rm, Tm, c, cf, float(p.get("ytm") or 0), p.get("ytm_comp") or "연복리", 1) + coupon[N]
        R, thr = Rm - coupon[N], Rm

    block_to = -1
    if use_call and call_px and p.get("cv_on_call", "N") == "N":
        if temp_grid and p.get("call_end"):
            block_to = max(xround((_d(p["call_end"]) - val).days / 365 * spy), 0)
        else:
            block_to = max(call_px)
    senior = p.get("cv_on_call", "N") == "N"

    def conv_ok(i):
        return (use_conv and conv_from is not None and conv_from <= i <= (conv_to if conv_to is not None else N)
                and i > block_to)

    Xl = None
    if use_conv and refix_on(p):
        key = ("_xl", N, round(u, 12), round(S0, 6))
        if p.get("_xcache", {}).get("key") != key:
            s0, adj, first = refix_schedule(p, N, spy, val)
            p["_xcache"] = {"key": key, "X": x_lattice(p, N, S0, u, adj, s0), "s0": s0, "first": first,
                            "n_adj": sum(adj)}
        Xl = p["_xcache"]["X"]

    def cvalue(i, j):
        s = S0 * u ** (2 * j - i)
        return (F / Xl[i][j]) * s if Xl is not None else CR * s

    bond_pv = sum((coupon[z] + (R if z == N else 0.0)) * DFd[z] for z in range(1, N + 1))
    put_first = 0.0
    if put_px:
        s1 = min(put_px)
        pv1 = DFd[s1] * (put_px[s1] - coupon[s1]) + sum((coupon[z] + (R if z == N else 0.0)) * DFd[z] for z in range(1, s1 + 1))
        put_first = max(pv1 - bond_pv, 0.0)
    q = float(p.get("div_yield") or 0) if temp_grid else 0.0
    qs = ((1 + q) ** dtt - 1) if q else 0.0

    if trace is not None:
        trace.update(N=N, dt=dtt, u=u, S0=S0, F=F, sigma=sig, spy=spy, temp_grid=temp_grid, temp_rate=bool(temp_rate), rf=list(rf), rd=list(rd),
                     coupon=list(coupon), put_px=dict(put_px), call_px=dict(call_px) if use_call else {},
                     conv=[bool(conv_ok(i)) for i in range(N + 1)], Rm=Rm, R=R, thr=thr, redem_ratio=rm,
                     x0=float(p["conv_price"]), s_fc=conv_to if (use_conv and temp_grid) else None, DF=list(DFd),
                     K23=K23, senior=senior, qs=qs, bond_pv=bond_pv, put_first=put_first,
                     refix=Xl is not None, mode=p.get("call_mode") or "temp",
                     use=(bool(use_put), bool(use_conv), bool(use_call)))
        if Xl is not None:
            s0, adj, first = refix_schedule(p, N, spy, val)
            trace.update(refix_s0=s0, refix_adj=list(adj), refix_first=first.isoformat(), refix_floor=float(p["refix_floor"]),
                         refix_down=(p.get("refix_type") or "하") == "하",
                         refix_cap=float(p["conv_price"]) if (p.get("refix_type") or "하") == "하"
                         else float(p.get("first_conv_price") or p["conv_price"]))

    E, D = [0.0] * (N + 1), [0.0] * (N + 1)
    for j in range(N + 1):
        cv = cvalue(N, j) if conv_ok(N) else 0.0
        if cv > thr:
            E[j], D[j] = cv, 0.0
        else:
            E[j], D[j] = 0.0, Rm
    if record is not None and N in record:
        record[N] = [E[j] + D[j] for j in range(N + 1)]

    def keep(i, H=None):
        nodes["E"][i], nodes["D"][i] = E[:i + 1], D[:i + 1]
        nodes["H"][i] = H if H is not None else [E[j] + D[j] for j in range(i + 1)]

    if nodes is not None:
        nodes.update(E={}, D={}, H={}, X=Xl)
        keep(N)

    mode = p.get("call_mode") or "temp"
    s_fc = conv_to if (use_conv and temp_grid and conv_to is not None and 0 < conv_to < N) else None
    for i in range(N - 1, -1, -1):
        pu = (math.exp(rf[i] * dtt - qs) - dn) / (u - dn)
        if not 0 < pu < 1:
            raise ValueError("격자 확률이 0~1을 벗어났습니다. 연 Step 수를 늘리거나 변동성을 확인하세요.")
        pd = 1 - pu
        dfr, dfd = math.exp(-rf[i] * dtt), math.exp(-rd[i] * dtt)
        can_conv = conv_ok(i)
        cp = call_px.get(i) if use_call else None
        pp = put_px.get(i)
        if i == s_fc and (mode == "temp" or cp is None):
            for j in range(i + 1):
                d_ = dfd * (pu * D[j + 1] + pd * D[j]) + coupon[i]
                cv = cvalue(i, j) if can_conv else 0.0
                E[j], D[j] = (cv, 0.0) if cv > d_ else (0.0, d_)
            if record is not None and i in record:
                record[i] = [E[j] + D[j] for j in range(i + 1)]
            if nodes is not None:
                keep(i)
            continue
        H = ([dfr * (pu * E[j + 1] + pd * E[j]) + (dfd * (pu * D[j + 1] + pd * D[j]) + coupon[i]) for j in range(i + 1)]
             if nodes is not None else None)
        for j in range(i + 1):
            e = dfr * (pu * E[j + 1] + pd * E[j])
            d_ = dfd * (pu * D[j + 1] + pd * D[j]) + coupon[i]
            hold = e + d_
            cv = cvalue(i, j) if can_conv else 0.0
            if mode == "temp" or cp is None:
                if cp is not None and temp_grid and not senior:
                    v = max(cv, pp or 0.0, min(cp, hold))
                else:
                    v = max(cv, pp or 0.0, hold)
                    if cp is not None:
                        v = min(cp, v)
                if can_conv and v == cv and cv > 0:
                    e, d_ = cv, 0.0
                elif pp is not None and v == pp:
                    e, d_ = 0.0, pp
                elif cp is not None and v == cp:
                    e, d_ = 0.0, cp
            elif mode == "embedded_escape":
                v = hold
                if v > max(cp, cv):
                    e, d_ = (cv, 0.0) if cv >= cp else (0.0, cp)
                    v = e + d_
                if pp is not None and pp > v:
                    e, d_, v = 0.0, pp, pp
                if can_conv and cv > v:
                    e, d_, v = cv, 0.0, cv
            else:
                v = hold
                if v > cp:
                    e, d_, v, cv = 0.0, cp, cp, 0.0
                if pp is not None and pp > v:
                    e, d_, v = 0.0, pp, pp
                if can_conv and cv > v:
                    e, d_, v = cv, 0.0, cv
            E[j], D[j] = e, d_
        if record is not None and i in record:
            record[i] = [E[j] + D[j] for j in range(i + 1)]
        if nodes is not None:
            keep(i, H)
    ctx = {"N": N, "dt": dtt, "rf": rf, "rd": rd, "u": u, "call_px": call_px, "put_px": put_px,
           "bond_pv": bond_pv, "put_first": put_first}
    info = {"N": N, "T": T, "rf_T": math.exp(zf(T)) - 1, "rd_T": math.exp(zd(T)) - 1,
            "put_dates": len(put_px), "call_dates": len(call_px), "redem_ratio": rm,
            "refix": bool(Xl is not None), "temp": temp_grid}
    if Xl is not None:
        xc = p["_xcache"]
        info.update({"refix_first": xc["first"].isoformat(), "refix_s0": xc["s0"], "refix_nodes": xc["n_adj"]})
    return E[0] + D[0], info, ctx


def _call_option(ctx, rec, rates):
    """기록해 둔 CB 가치에 대해, 매매가액으로 사는 미국형 옵션의 가치."""
    u, dtt = ctx["u"], ctx["dt"]
    dn = 1 / u
    O = None
    for i in range(max(rec), -1, -1):
        if O is not None:
            pu = (math.exp(ctx["rf"][i] * dtt) - dn) / (u - dn)
            df = math.exp(-rates[i] * dtt)
            O = [df * (pu * O[j + 1] + (1 - pu) * O[j]) for j in range(i + 1)]
        if i in rec:
            ex = [max(v - ctx["call_px"][i], 0.0) for v in rec[i]]
            O = ex if O is None else [max(a, b) for a, b in zip(O, ex)]
    return O[0]


def prepare(p):
    """금리 곡선(영구간)·Call 순위 기본값을 채운 입력 사본과 (Put 있음, Call 있음, Call 한도, Call 방식)."""
    p = dict(p)
    p["_zf"] = curve(RF_TENORS, p["rf_curve"], p.get("rf_kind") or p.get("curve_kind") or "par")
    p["_zd"] = curve(RD_TENORS, p["rd_curve"], p.get("curve_kind") or "par")
    has_put = bool(p.get("put_start") or p.get("put_schedule"))
    h = float(p.get("call_ratio") or 0)
    has_call = bool(p.get("call_start") or p.get("call_schedule")) and h > 0
    if p.get("cv_on_call") is None:
        p["cv_on_call"] = "N" if (p.get("call_rank") or "선순위") == "선순위" else "Y"
    return p, has_put, has_call, h, p.get("call_mode") or "temp"


def value(p):
    p, has_put, has_call, h, mode = prepare(p)
    temp_grid = p.get("grid", "temp") == "temp"

    bp, _, ctx = lattice(p, has_put, False, False)
    if temp_grid:
        bond, put = ctx["bond_pv"], (ctx["put_first"] if has_put else 0.0)
    else:
        bond = lattice(p, False, False, False)[0]
        put = bp - bond
    rec = {i: None for i in ctx["call_px"]} if (has_call and mode.startswith("option")) else None
    bpc, info, ctx2 = lattice(p, has_put, True, False, record=rec)
    if has_call and not ctx["call_px"]:
        has_call = False
    if has_call and mode.startswith("option"):
        full = bpc - h * _call_option(ctx2, rec, ctx2["rd"] if mode == "option_rd" else ctx2["rf"])
    elif has_call:
        full = bpc + h * (lattice(p, has_put, True, True)[0] - bpc)
    else:
        full = bpc
    res = {"전체가치": full, "일반사채": bond, "Put": put, "전환권": bpc - bond - put, "Call": full - bpc}
    res["파생상품 합계"] = res["Put"] + res["전환권"] + res["Call"]
    info["call_mode"] = mode
    return {"result": res, "info": info}


def _ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs_option(S, K, T, r, sigma, q=0.0, put=False):
    """블랙-숄즈 유럽형 (r: 연속복리 무위험, q: 연속 배당수익률). 참고값."""
    if T <= 0 or sigma <= 0:
        return max((K - S) if put else (S - K), 0.0)
    v = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / v
    d2 = d1 - v
    if put:
        return K * math.exp(-r * T) * _ncdf(-d2) - S * math.exp(-q * T) * _ncdf(-d1)
    return S * math.exp(-q * T) * _ncdf(d1) - K * math.exp(-r * T) * _ncdf(d2)


def so_value(p):
    """주식선택권 1개당 공정가치 — Temp SO 시트(Americal Call): 행사기간(행사시작일~행사종료일) 안의 노드에서만
    조기행사(MAX(S−K, 계속보유)), 만기 노드는 MAX(S−K, 0). 격자·금리는 CB 격자와 같다:
    Δt = 1/연간step, 단계 = ROUND(잔존×연간step), u = ROUND(EXP(ROUND(σ√Δt,5)),5), Rf 선도금리, 단계 할인 EXP(−rf·Δt).
    배당수익률 q가 있으면 위험중립 확률에 반영한다 (Temp는 배당 없음)."""
    val, mat = _d(p["val_date"]), _d(p["maturity"])
    T = yf(val, mat)
    if T <= 0:
        raise ValueError("측정일(부여일 또는 평가기준일)이 행사종료일 이후입니다.")
    spy = float(p.get("steps_per_year") or 52)
    N = max(8, int(round(T * spy)))
    dtt = 1.0 / spy
    zf = curve(RF_TENORS, p["rf_curve"], p.get("rf_kind") or "par")

    def fwd(i):
        t0, t1 = i * dtt, (i + 1) * dtt
        return (zf(t1) * t1 - (zf(t0) * t0 if i else 0.0)) / dtt

    rf = [fwd(i) for i in range(N)]
    use_rd = p.get("discount") == "Rd" and p.get("rd_curve")
    if use_rd:
        zd = curve(RD_TENORS, p["rd_curve"], p.get("curve_kind") or "par")
        rd = [(zd((i + 1) * dtt) * (i + 1) * dtt - (zd(i * dtt) * i * dtt if i else 0.0)) / dtt for i in range(N)]
    sig = float(p["sigma"])
    q = float(p.get("div_yield") or 0)
    u = round(math.exp(round(sig * math.sqrt(dtt), 5)), 5)
    dn = 1 / u
    S0, K0 = float(p["S"]), float(p["strike"])
    is_put = p.get("option_type") == "Put"
    ky, kcomp = float(p.get("strike_rate") or 0), p.get("strike_comp") or "연복리"
    kbase = _d(p.get("strike_base") or val)

    def strike_at(i):
        if not ky:
            return K0
        d = val + dt.timedelta(days=round(i * dtt * 365))
        return K0 * ratio_for(ky, kcomp, max(0.0, years_between(kbase, d) if d > kbase else 0.0), 1)

    def idx(d):
        return min(N, max(0, int(round(yf(val, d) * spy))))

    ex_from = idx(max(_d(p.get("ex_start") or val), val))
    ex_to = idx(min(_d(p.get("ex_end") or mat), mat))

    def pay(s, i):
        k = strike_at(i)
        return max((k - s) if is_put else (s - k), 0.0)

    V = [pay(S0 * u ** (2 * j - N), N) for j in range(N + 1)]
    for i in range(N - 1, -1, -1):
        pu = (math.exp((rf[i] - q) * dtt) - dn) / (u - dn)
        if not 0 < pu < 1:
            raise ValueError("격자 확률이 0~1을 벗어났습니다. 연 Step 수를 늘리거나 변동성을 확인하세요.")
        df = math.exp(-(rd[i] if use_rd else rf[i]) * dtt)
        exercisable = ex_from <= i <= ex_to
        for j in range(i + 1):
            cont = df * (pu * V[j + 1] + (1 - pu) * V[j])
            V[j] = max(pay(S0 * u ** (2 * j - i), i), cont) if exercisable else cont
    bs = bs_option(S0, strike_at(N), T, zf(T), sig, q, is_put)
    if use_rd:
        bs *= math.exp(-(zd(T) - zf(T)) * T)
    info = {"N": N, "T": T, "rf_T": math.exp(zf(T)) - 1, "u": u, "ex_from": ex_from, "ex_to": ex_to, "kind": "SO",
            "discount": "Rd" if use_rd else "Rf", "strike_T": strike_at(N), "option_type": "Put" if is_put else "Call"}
    return {"result": {"옵션1개당": V[0], "BS유럽형": bs}, "info": info}


def implied_conv_at_issue(res, issue_amount):
    """발행일 평가(전체FV = 발행금액 기준): 전환권을 끼워맞춤 값으로 바꾼다 (리뷰 양식 1.2)."""
    r = dict(res)
    r["전환권"] = issue_amount - r["일반사채"] - r["Put"] - r["Call"]
    r["전체가치"] = issue_amount
    r["파생상품 합계"] = r["Put"] + r["전환권"] + r["Call"]
    return r
