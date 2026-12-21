"""중점 이슈 판정 — 금융감독원 「2026년 재무제표에 대한 중점심사 회계이슈 사전예고」의 네 이슈에 회사가 드는지 가른다 (감사팀용 탭 ⑪).

  ① 국외 매출·매출채권 회계처리   ② 재고자산 평가손실 인식   ③ 투자부동산 회계처리   ④ 충당부채 인식·측정과 우발부채 공시
  금감원은 2026 회계연도 재무제표를 대상으로 2027년 중 이슈마다 심사 대상 회사를 고른다.

읽는 것: DART 기업개황(업종 코드), 최근 3년 정기공시 목록, 정기보고서 원문 1건 — 가장 최근 정기보고서(분기·반기·사업) 또는
        고르면 가장 최근 사업보고서. 회사 한 곳에 DART 조회 3회 안팎 (받아 둔 원문은 다시 받지 않는다).
판정: 해당 · 살펴볼 것 · 해당 없음 · 읽지 못함. 조건은 금감원이 이슈마다 적은 '심사대상 선정' 문구의 업종과 계정이다.
  업종 이름을 한국표준산업분류(제11차) 중분류에 맞춘 것은 이 화면의 해석이다 (금감원은 코드를 적지 않았다).
  '크게 움직임'은 처음 맡는 회사 요약(⑦)과 같은 어림 — 전기 대비 30% 넘게 변하고 증감액이 자산총계(국외 매출은 매출)의 1% 이상.
숫자는 원문 표에 적힌 값만 옮긴다. 국외 매출은 지역별 표의 합이 손익계산서 매출(없으면 그 표의 합계 칸)과 맞을 때만 쓴다.
칸을 찾지 못하거나 합이 맞지 않으면 '읽지 못함'으로 두고 어디를 볼지 적는다 (기본값·미루어 본 값으로 채우지 않는다).
계획 단계에서 살펴볼 자리를 찾는 도구이며, 금감원의 실제 심사 대상 선정이나 회계처리 위반 여부를 뜻하지 않는다.
"""
import datetime as dt
import re

import balance
import dart
import notes
import onboard
import screen
from listing import _ev, _mark, _try
from onboard import _amount, _clip, _eok, _sq

CHECKED = "2026-12-10"
REFS = [
    {"t": "금융감독원 보도자료 「2026년 재무제표에 대한 중점심사 회계이슈 사전예고」 (2026.6.22. 조간, 회계감리2국 기획감리팀)",
     "url": "https://www.fss.or.kr/fss/bbs/B0000188/view.do?nttId=218710&menuNo=200218"},
    {"t": "K-IFRS 기준서 원문 (kifrs.com)", "url": "https://www.kifrs.com/"},
]
V = {"hit": "해당", "look": "살펴볼 것", "none": "해당 없음", "unread": "읽지 못함"}
IND = {
    "fx": [("21", "21", "제조업(의약품)"), ("26", "26", "제조업(전자 부품)"), ("29", "29", "제조업(기계·장비)"),
           ("58", "63", "정보통신업"), ("70", "73", "전문·과학·기술 서비스업")],
    "inv": [("10", "34", "제조업"), ("45", "47", "도·소매업")],
}
KSIC = ("업종은 DART 기업개황의 업종 코드(한국표준산업분류) 앞 두 자리(중분류)로 봅니다. 금감원이 적은 업종 이름을 중분류에 맞춘 것은 이 화면의 해석입니다 — "
        "의약품 = 21 의료용 물질 및 의약품 제조업, 전자 부품 = 26 전자 부품, 컴퓨터, 영상, 음향 및 통신장비 제조업, 기계·장비 = 29 기타 기계 및 장비 제조업, "
        "정보통신업 = 58~63, 전문·과학·기술 서비스업 = 70~73, 제조업 = 10~34, 도·소매업 = 45~47 (통계청 고시 제2024-2호 제11차 한국표준산업분류, 2024.7.1. 시행).")
ISSUES = [
    {"no": 1, "key": "fx", "name": "국외 매출·매출채권 회계처리",
     "select": "수출 비중이 높은 제조업 등*을 대상으로 국외 매출 규모 등을 고려하여 선정 (* 제조업(의약품, 전자 부품, 기계·장비), 정보통신업, 전문·과학·기술 서비스업)",
     "care": ["선적·인도 조건에 따라 고객이 통제를 얻는 시점을 정해 그때 수익을 인식",
              "매출채권의 신용위험이 유의적으로 늘었는지 보고 전체기간 또는 12개월 기대신용손실로 손실충당금을 측정",
              "지정학적 위험·수출입 제한·환율 같은 미래 전망 정보를 손실충당금에 반영"],
     "std": ["K-IFRS 제1115호 문단 31·38 (통제가 넘어갈 때 수익 인식, 통제 이전의 지표)",
             "K-IFRS 제1109호 문단 4.1.2·4.1.2A (금융자산 분류), 5.5.3·5.5.5 (전체기간·12개월 기대신용손실), 5.5.15 (매출채권 간편법), 5.5.17 (미래 전망 정보 반영)",
             "K-IFRS 제1107호 문단 35A·35H·35M (신용위험 공시 — 손실충당금 변동, 신용위험 익스포저)"]},
    {"no": 2, "key": "inv", "name": "재고자산 평가손실 인식",
     "select": "재고자산 비중이 높은 제조업, 도·소매업을 대상으로 재고자산 평가손실 인식 현황 등을 고려하여 선정",
     "care": ["순실현가능가치가 원가보다 낮으면 평가손실을 그 기간의 비용으로 인식",
              "저가법은 항목별로, 추정일 현재 가장 신뢰성 있는 증거로 적용",
              "확정판매계약을 이행하려고 보유한 재고는 계약가격으로 순실현가능가치를 추정"],
     "std": ["K-IFRS 제1002호 문단 9 (저가법), 29 (항목별 적용), 30 (가장 신뢰성 있는 증거), 31 (확정판매계약 — 계약가격, 초과분 충당부채는 제1037호), "
             "34 (평가손실 비용 인식), 36 (공시)"]},
    {"no": 3, "key": "ip", "name": "투자부동산 회계처리",
     "select": "全 업종을 대상으로 투자부동산 및 유형자산 규모 등을 감안하여 선정",
     "care": ["임대수익·시세차익 목적의 부동산을 자가사용부동산(유형자산)과 나눠 분류 — 일부만 임대하면 부분별로 나눠 회계처리",
              "최초에는 원가로 측정하고, 그 뒤 원가모형과 공정가치모형 가운데 하나를 골라 모든 투자부동산에 적용",
              "원가모형이어도 투자부동산의 공정가치를 주석에 공시"],
     "std": ["K-IFRS 제1040호 문단 5 (정의), 10 (부분별 분리), 30 (모형 선택), 32 (모든 기업의 공정가치 측정), 53 (공정가치를 신뢰성 있게 측정하기 어려운 경우), "
             "75 (주석), 79 (원가모형 — 공정가치 공시)"]},
    {"no": 4, "key": "prov", "name": "충당부채 인식·측정과 우발부채 공시",
     "select": "全 업종을 대상으로 충당부채 규모 및 변동 현황, 관련 공시 사항 등을 감안하여 선정",
     "care": ["손실부담계약·보증 같은 금융거래·소송에서 생기는 의무가 충당부채 인식 요건을 채우는지 판단",
              "최선의 추정치로 측정하고, 화폐의 시간가치가 중요하면 현재가치로 평가",
              "자원 유출 가능성이 희박하지 않으면 우발부채를 주석에 공시"],
     "std": ["K-IFRS 제1037호 문단 14 (인식 요건), 36 (최선의 추정치), 45 (현재가치), 66 (손실부담계약), 84·85 (충당부채 공시), 86 (우발부채 공시)"]},
]
RULE = f"어림: 전기 대비 {onboard.BIG_MOVE:.0%} 넘게 변하고 증감액이 자산총계(국외 매출은 매출)의 {onboard.BIG_BASE:.0%} 이상"
SKIPPED = [
    "금감원의 실제 심사 대상 선정 — 공개되지 않습니다. 이 화면의 '해당'은 금감원이 적은 업종·계정 조건에 든다는 뜻일 뿐입니다.",
    "'수출 비중이 높은', '재고자산 비중이 높은'의 높고 낮음 — 금감원이 문턱을 밝히지 않아 가르지 않고 비중 숫자만 보여 줍니다.",
    "재고자산 평가손실(당기 비용) 금액, 손실충당금 변동표, 투자부동산 공정가치의 평가 방법 — 주석의 정해진 표 모양이 없어 평가충당금·손실충당금·공정가치는 읽을 수 있는 표 모양일 때만 옮깁니다.",
    "사업의 내용(II장)의 수출·내수 매출 표, 우발부채 등에 관한 사항(XI장) — 읽지 않습니다. 국외 매출은 영업부문·수익(매출) 주석의 지역별 표에서만 읽습니다.",
    "금감원 2025년 예고 이슈(투자자 약정, 전환사채 발행·투자, 공급자금융약정, 종속·관계기업 투자주식 손상) — 2026년 중 심사 대상이라 이 화면에 넣지 않았습니다.",
]
JUDGE = {
    "fx": {"hit": ["업종이 금감원 목록에 들고, 영업부문·수익(매출) 주석의 지역별 매출 표에 국외 매출이 있음"],
           "look": ["국외 매출은 있지만 업종이 목록 밖"],
           "none": ["지역별 매출 표에 국내 매출만 있음"],
           "unread": ["업종 코드가 없음", "영업부문·수익(매출) 주석에서 국내·국외로 나눈 매출 표를 찾지 못했거나 믿고 읽을 수 없음"
                      " (금액 단위가 없음, 연결조정 칸이 있어 외부 매출을 가를 수 없음, 지역별 합이 매출과 맞지 않음 등)"]},
    "inv": {"hit": ["업종이 제조업·도소매업이고, 재무상태표에 당기말 재고자산이 있음"],
            "look": ["재고자산은 있지만 업종이 목록 밖", "당기말에는 없고 전기말에만 있음"],
            "none": ["재무상태표에 재고자산이 없음"],
            "unread": ["업종 코드가 없음"]},
    "ip": {"hit": ["재무상태표에 당기말 투자부동산이 있음"],
           "look": ["당기말에는 없고 전기말에만 있음",
                    "투자부동산은 없지만(줄이 없거나 0·'-') 손익계산서(없으면 주석 표)에 금액이 적힌 임대수익·임대료 줄이 있음"],
           "none": ["투자부동산도 임대수익 줄도 없음"],
           "unread": ["투자부동산은 없는데 주석 절이나 주석 제목을 읽지 못해 주석 표의 임대수익을 확인하지 못함"]},
    "prov": {"hit": ["재무상태표에 당기말 충당부채가 있음 (종업원급여·퇴직급여 충당부채는 뺌 — 제1019호 대상)"],
             "look": ["당기말에는 없고 전기말에만 있음", "재무상태표 줄은 없지만 다른 주석의 표에 충당부채 줄이 있음", "재무상태표 줄은 없지만 충당부채 주석이 있음"],
             "none": ["재무상태표에도 주석에도 충당부채가 없음"],
             "unread": ["재무상태표에 충당부채 줄은 없는데 주석 절이나 주석 제목을 읽지 못함"]},
}
UNREAD_ALL = "정기보고서 원문이 없거나 재무제표 본문 표를 읽지 못함"


def _ind_text(key):
    """기준표의 업종 칸 — 금감원이 적은 업종 이름과 이 화면이 맞춘 산업분류 중분류 번호."""
    if key not in IND:
        return "전 업종"
    codes = "·".join(lo if lo == hi else f"{lo}~{hi}" for lo, hi, _ in IND[key])
    return f"{', '.join(n for _, _, n in IND[key])} (중분류 {codes})"


def criteria():
    """화면에 바로 보여 주는 기준표 (탭 ④ listing.criteria와 같은 자리) — 이슈마다 금감원 '심사대상 선정' 원문과 이 화면의 판정 조건.
    글은 판정이 쓰는 상수(ISSUES·IND·KSIC·RULE·SKIPPED·JUDGE)에서 만들어 판정과 어긋나지 않게 한다."""
    rows = [{"no": I["no"], "key": I["key"], "name": I["name"], "ind": _ind_text(I["key"]), "select": I["select"],
             "hit": JUDGE[I["key"]]["hit"], "look": JUDGE[I["key"]]["look"], "none": JUDGE[I["key"]]["none"],
             "unread": JUDGE[I["key"]]["unread"], "care": I["care"], "std": I["std"]} for I in ISSUES]
    return {"checked": CHECKED, "refs": REFS, "labels": V, "rows": rows, "unread_all": UNREAD_ALL,
            "cols": ["금감원 심사대상 선정 (보도자료 원문)", V["hit"], V["look"], V["none"]],
            "when": "금감원은 2026 회계연도 재무제표를 대상으로 2027년 중 이슈마다 심사 대상 회사를 고릅니다.",
            "ksic": KSIC, "rule": f"{RULE} — 이 화면이 정한 기준이며 금감원의 문턱이 아닙니다.", "skipped": SKIPPED}

_PER = re.compile(r"^(BPFY|PFY|CFY)\d{4}([de])([A-Z0-9]*)")
_DIMP = re.compile(r"(?:^|_)[a-z][a-z0-9\-]*_([A-Z][A-Za-z0-9]*)")
_CS, _GEO = "ConsolidatedAndSeparateFinancialStatementsAxis", "GeographicalAreasAxis"
_SEGX, _SEGOK = "SegmentConsolidationItemsAxis", "OperatingSegmentsMember"
_HOME = re.compile(r"^(?:CountryOfDomicile|KR|Korea|SouthKorea|RepublicOfKorea|Domestic)Member")
_RECON = re.compile(r"Reconcil|Eliminat|Adjust", re.I)
_INTER = re.compile(r"Inter-?Segment", re.I)
_HOME_TXT = re.compile(r"국내|대한민국|한국|내수")
_HOMET = re.compile(r"^(?:국내|내수|대한민국|한국|국내매출|내수매출|국내판매|국내수익|korea|southkorea)$", re.I)
_ADJT = re.compile(r"조정|제거|내부|상계")
_TOT = re.compile(r"^(?:합계|총계|계|합|총합계|지역합계|매출합계|매출액합계|수익합계|총매출|총매출액)$")
_PCT = re.compile(r"%|비율|비중|구성비|점유율")
_SPAN = re.compile(r'(COLSPAN|ROWSPAN)="(\d+)"', re.I)
_UNIT_ONLY = re.compile(r"^\(?\s*단위\s*[:：]")
_SEG = re.compile(r"영업\s*부문|부문\s*(?:별\s*)?(?:정보|보고)|보고\s*부문")
_REVN = re.compile(r"^(?:매출|수익|영업\s*수익)|고객과의\s*계약")
_REVX = re.compile(r"금융|기타|영업\s*외|이자|배당|임대|법인세|원가\s*$")
_INV = re.compile(r"재고\s*자산")
_IPN = re.compile(r"투자\s*부동산")
_PROVN = re.compile(r"충당\s*부채")
_ARN = re.compile(r"매출\s*채권|수취\s*채권")
_INV_ALLOW = re.compile(r"평가(?:손실)?충당금")
_FAIR = re.compile(r"공정가치")
_IP_ROWS = re.compile(r"^(?:합계|총계|계|투자부동산)$")
_AR_ROW = re.compile(r"^(?:매출채권|매출채권\(총액\)|매출채권총액|매출채권총장부금액)$")
_AR_ONLY = re.compile(r"^(?:매출채권|단기매출채권|매출채권\(총액\))$")
_AR_ALLOW = re.compile(r"(?:손실|대손)충당금|손상차손누계액")
_ALLOW_ROW = re.compile(r"^(?:\(?차감\)?:?)?(?:손실|대손)충당금$")
_COST_TXT = re.compile(r"원가\s*모형|원가에서\s*감가\s*상각\s*누계액")
_FV_TXT = re.compile(r"공정\s*가치\s*모형|공정\s*가치로\s*(?:측정|평가)하[^.。]{0,80}?(?:변동|평가\s*손익)")
_FV_SENT = re.compile(r"((?:당|전)\s*(?:기|분기|반기)\s*말?|보고\s*기간\s*(?:종료일|말))[^.。]{0,60}?투자\s*부동산의?\s*공정\s*가치는\s*([\d,]{3,})\s*(천\s*원|백만\s*원|억\s*원|원)"
                      r"(?:\s*\(\s*전\s*(?:기|분기|반기)\s*말?\s*[:：]?\s*([\d,]{3,})\s*(천\s*원|백만\s*원|억\s*원|원)\s*\))?")
_RENT = re.compile(r"(?:^|[:：·])(?:임대(?:료)?수익|임대료(?:수입|수익)?|수입임대료|임대수입|임대매출)$")
_PROV_CODE = re.compile(r"Provisions?(?:Current|Noncurrent)?$")
_PROV_SKIP = re.compile(r"EmployeeBenefit|Retirement|PostEmployment|DefinedBenefit|Pension|퇴직|종업원|급여")
_KIND_SKIP = re.compile(r"^(?:충당부채|구분|과목|계정과목|내역|금액|장부금액|기초|기말|증가|감소|전입|환입|사용|설정|기타)$")
_KIND_JUNK = re.compile(r"공시|변동|합계|총계|소계|금액|구성|내역|성격|기술|설명|\d{4}|전입|환입|증가|감소|증감|대체|상계|환산|사용(?:액)?$|설정(?:액)?$")
_PROV_MOVE = re.compile(r"증가|감소|증감|전입|환입|사용|설정|대체|상계|환산|비용|손익")
_PROV_NOTE_SKIP = re.compile(r"현금\s*흐름|퇴직|종업원|급여|특수\s*관계|법인세|충당")
_CAP = re.compile(r"(당\s*(?:기|분기|반기)\s*말?|전\s*(?:기|분기|반기)\s*말?)\s*[)\]>）】]?\s*(?:[(（]\s*단위\s*[:：][^)）]*[)）])?\s*[-–—:：]*\s*$")
_TITLE_CUT = re.compile(r"(?:연결실체|연결회사|당사|회사|지배기업|지배회사|(?:연결)?재무제표)(?:의|는|은|가)\s|한국채택국제")
_BS = {
    "inv": ([r"ifrs-full_(?:Current)?Inventories$"], [r"^재고자산$"]),
    "ip": ([r"ifrs-full_InvestmentProperty$"], [r"^투자부동산$"]),
    "ppe": ([r"ifrs-full_PropertyPlantAndEquipment$"], [r"^유형자산$"]),
    "ar": ([r"(?:dart_ShortTermTradeReceivable|ifrs-full_CurrentTradeReceivables|ifrs-full_TradeReceivables)$", r"ifrs-full_TradeAndOtherCurrentReceivables$"],
           [r"^매출채권$", r"^매출채권및기타(?:유동)?채권$", r"^매출채권및기타수취채권$"]),
}


def _lab(s):
    """줄·칸 이름 — 각주 표시('(*1)', '(주1)', '*')를 떼고 빈칸 없이."""
    return _sq(re.sub(r"\(\s*\*\s*\d*\s*\)|\(\s*주\s*\d+\s*\)|[*※]\d*", "", s or ""))


def _show(s):
    """화면에 보일 과목 이름 — 주석 번호 '(주5,6,8)'·각주 '(*1)'를 떼고 빈칸 하나로."""
    s = re.sub(r"\(\s*주(?:석)?\s*[\d,\s.]+\)|\(\s*\*\s*\d*\s*\)", "", s or "")
    return re.sub(r"\s+", " ", s).strip()


def _caption(x, a, pos):
    """표 바로 앞 글이 기간 이름으로 끝나면 ('1) 당기말', '② 전기말', '당분기말 (단위 : 천원)', '(전기)') → (0 당기 · 1 전기, 그 글), 아니면 (None, None).
    기간을 표 밖에 적고 기간마다 표를 따로 둔 주석을 읽으려고 쓴다. '당기 및 전기'처럼 두 기간을 잇는 글은 치지 않는다."""
    s = re.sub(r"\s+", " ", notes._cell(x[max(a, pos - 800):pos])).strip()[-70:]
    m = _CAP.search(s)
    if not m or re.search(r"(?:및|와|과|,|·|ㆍ)\s*$", s[:m.start()]):
        return None, None
    return _when(m.group(1)), m.group(1).strip()


def _undated(paths):
    """칸 머리에 기간이 없는 표 → True, 있으면 False. 다만 변동표(기초·…·기말 칸)는 잔액 표가 아니라서 None (읽지 않는다)."""
    if any(_when(p) is not None for p in paths[1:]):
        return False
    heads = [_lab(p.split("/")[-1]) for p in paths[1:]]
    return None if any(h.startswith("기초") for h in heads) and any(h.startswith("기말") for h in heads) else True


def _ends(term, s):
    """s가 term으로 끝나는가 ('평가충당금' O, '평가충당금환입' X)."""
    last = None
    for last in term.finditer(s):
        pass
    return bool(last) and last.end() == len(s)


def _hasterm(term, path):
    """칸 머리('당기말/평가손실충당금')의 한 토막이 term으로 끝나고, 그 아래 토막은 기간 이름뿐인가."""
    segs = [_lab(t) for t in path.split("/") if t.strip()]
    for k, seg in enumerate(segs):
        if _ends(term, seg):
            return all(_when(t) is not None for t in segs[k + 1:])
    return False


def _val(t):
    """칸 글 → 숫자 ('-'는 0, 숫자가 아니면 None)."""
    t = (t or "").strip()
    return 0.0 if re.fullmatch(r"[-–—]", t) else _amount(t)


def _when(path):
    """칸 머리 → 0 당기(당분기·당반기) · 1 전기 · 2 전전기 · None."""
    p = _sq(path)
    if "전전기" in p:
        return 2
    if re.search(r"당(?:기|분기|반기)", p):
        return 0
    if re.search(r"전(?:기|분기|반기)", p):
        return 1
    return None


def _ctx(s):
    """ACONTEXT → (CFY·PFY·BPFY, 기간 종류 'FY'·'TQA' 등, {축: 멤버}) 또는 None."""
    m = _PER.match(s or "")
    if not m:
        return None
    names, dims, i = _DIMP.findall(s[m.end():]), {}, 0
    while i < len(names):
        if names[i].endswith("Axis") and i + 1 < len(names):
            dims[names[i]] = names[i + 1]
            i += 2
        else:
            i += 1
    return m.group(1), m.group(3), dims


def _kind(kinds):
    """한 기간에 칸 종류가 여럿이면 연간(FY) 또는 누적(끝이 A)을 고른다 — 3개월 칸은 쓰지 않는다."""
    ks = sorted(set(kinds))
    if "FY" in ks:
        return "FY"
    acc = [k for k in ks if k.endswith("A")]
    if len(acc) == 1:
        return acc[0]
    return ks[0] if len(ks) == 1 else None


def _grid(t):
    """표 → 칸 격자 (COLSPAN·ROWSPAN을 펼쳐 같은 칸을 되풀이). 칸 = {t 글, c ACODE, th 머리 칸인가}."""
    out, hold = [], {}
    for tr in onboard._TR.findall(t):
        cells = onboard._TC.findall(tr)
        row, col, k = [], 0, 0
        while k < len(cells) or any(c >= col for c in hold):
            if col in hold:
                left, cell = hold[col]
                row.append(cell)
                if left <= 1:
                    del hold[col]
                else:
                    hold[col][0] = left - 1
                col += 1
                continue
            if k >= len(cells):
                row.append(None)
                col += 1
                continue
            tag, attrs, inner = cells[k]
            k += 1
            sp = {a.upper(): int(v) for a, v in _SPAN.findall(attrs)}
            cs, rs = max(1, min(sp.get("COLSPAN", 1), 60)), max(1, min(sp.get("ROWSPAN", 1), 300))
            code = re.search(r'A(?:CODE|UNIT)="([^"]*)"', attrs)
            cell = {"t": notes._cell(inner).strip(), "c": code.group(1) if code else None, "th": tag.upper() == "TH"}
            for _ in range(cs):
                row.append(cell)
                if rs > 1:
                    hold[col] = [rs - 1, cell]
                col += 1
        out.append(row)
    return out


def _split(g):
    """머리 줄 수 — 맨 위에서부터 첫 칸 밖에 금액(숫자가 든 칸)이 없는 줄. TH 칸은 금액으로 치지 않는다."""
    n = 0
    for row in g:
        if any(c and j > 0 and not c["th"] and re.search(r"\d", c["t"]) and _amount(c["t"]) is not None for j, c in enumerate(row)):
            break
        n += 1
    return n


def _paths(g, nh):
    """칸마다 머리 줄 글을 위에서부터 이은 것 ('당기말/평가손실충당금')."""
    width = max((len(r) for r in g), default=0)
    out = []
    for j in range(width):
        seen = []
        for r in g[:nh]:
            c = r[j] if j < len(r) else None
            t = re.sub(r"\s+", " ", c["t"]).strip() if c else ""
            if t and not _UNIT_ONLY.match(t) and (not seen or seen[-1] != t):
                seen.append(t)
        out.append("/".join(seen))
    return out


def _cellv(row, j):
    """줄의 j번째 칸 → (글, 숫자) — 금액이 아니면 None."""
    c = row[j] if j < len(row) else None
    v = _val(c["t"]) if c else None
    return (c["t"], v) if v is not None else None


def _unit(x, a, pos, table):
    """주석 a자리부터 표 앞까지(표의 첫머리 포함)에서 마지막으로 적힌 금액 단위 → 곱할 수. 없으면 None."""
    u = list(onboard._UNIT.finditer(notes._cell(x[a:pos]) + " " + notes._cell(table[:1500])))
    return onboard._UNIT_K.get(_sq(u[-1].group(1))) if u else None


def _note(hs, b, pat, skip=None):
    """주석 제목이 pat에 맞는 첫 주석 → (제목 dict, 시작, 끝) 또는 None."""
    for k, h in enumerate(hs):
        if pat.search(h["title"]) and not (skip and skip.search(h["title"])):
            return h, h["pos"], hs[k + 1]["pos"] if k + 1 < len(hs) else b
    return None


def _anchor(x, hd):
    return onboard._anchor(x, hd["pos"], f"{hd['no']}. {hd['title']}")


def _hname(hd):
    """주석 이름 '7. 매출채권 및 기타채권' — 제목에 본문 첫머리가 붙어 온 것('영업부문 연결실체의 …')은 자른다."""
    t = hd["title"]
    m = next((m for m in _TITLE_CUT.finditer(t) if m.start() >= 4), None)
    return f"'{hd['no']}. {_clip(t[:m.start()].strip() if m else t, 26)}'"


def _big(cur, prev, base):
    """크게 움직였나 (어림) → (증감, 증감률 또는 None) 또는 None."""
    if cur is None or prev is None or not base:
        return None
    d = cur - prev
    if abs(d) < abs(base) * onboard.BIG_BASE or (prev and abs(d) / abs(prev) < onboard.BIG_MOVE):
        return None
    return d, (d / abs(prev) if prev else None)


def _delta(cur, prev):
    if cur is None or prev is None:
        return "-"
    d = cur - prev
    return ("+" if d > 0 else "") + _eok(d)


def _share(v, base):
    return f"{v / base:.1%}" if v is not None and base else "-"


def industry(code):
    """업종 코드(한국표준산업분류) → {code, div, fx: {in, name}, inv: {in, name}} — 코드가 없으면 None."""
    code = re.sub(r"\D", "", str(code or ""))
    if len(code) < 2:
        return None
    div = code[:2]

    def hit(key):
        name = next((n for lo, hi, n in IND[key] if lo <= div <= hi), None)
        return {"in": bool(name), "name": name}
    return {"code": code, "div": div, "fx": hit("fx"), "inv": hit("inv")}


def revenue(x, basis, full_is=None, annual=False):
    """손익계산서(연결 C · 별도 S)의 매출 줄 → {0: (글, 원), 1: (글, 원) 또는 None, label, title, kind}.
    표준 코드가 매출(ifrs-full_Revenue)인 줄, 없으면 과목 이름이 매출액·영업수익인 줄 (회사가 다른 코드를 단 줄도).
    분기·반기 보고서는 누적 칸(ACONTEXT 기간 끝이 A)을 쓴다. 칸에 ACONTEXT가 없으면 사업보고서만 칸 차례(당기·전기)로 읽는다. 못 찾으면 None."""
    found = []
    for m in onboard._GROUP.finditer(x or ""):
        cls = re.search(r'ACLASS="([^"]*)"', m.group(1))
        k = cls and onboard._XB.match(cls.group(1))
        if not k or k.group(1) != "IS" or k.group(2) != basis:
            continue
        tabs = onboard._TABLE.findall(m.group(2))
        if len(tabs) < 2:
            continue
        u = onboard._UNIT.search(notes._cell(tabs[0]))
        mult = onboard._UNIT_K.get(_sq(u.group(1)), 1.0) if u else 1.0
        tm = re.search(r"<TITLE[^>]*>(.*?)</TITLE>", m.group(2), re.S | re.I)
        title = notes._cell(tm.group(1)) if tm else ""
        for tab in tabs[1:]:
            for cells in onboard._rows(tab):
                if len(cells) < 2 or cells[0][0]:
                    continue
                code = next((cd for cd, _, _ in cells[1:] if cd), "")
                by_code = bool(re.search(r"ifrs-full_Revenue$", code))
                if by_code or re.match(onboard._LINES[0][4], _lab(onboard._NUMBERING.sub("", cells[0][1]))):
                    found.append((by_code, cells, title, mult))
    for by_code, cells, title, mult in sorted(found, key=lambda f: not f[0]):
        got = {}
        for _, t, attrs in cells[1:]:
            c = re.search(r'ACONTEXT="([^"]+)"', attrs)
            p = c and _ctx(c.group(1))
            v = _amount(t, bool(re.search(r'ANEGATED="Y"', attrs)))
            if p and v is not None:
                got.setdefault((p[0], p[1]), (t, v * mult))
        kc = _kind([kd for per, kd in got if per == "CFY"])
        if kc and ("CFY", kc) in got:
            return {0: got[("CFY", kc)], 1: got.get(("PFY", kc)), "label": cells[0][1], "title": title, "kind": kc}
    if annual:
        for r in sorted(full_is or [], key=lambda r: not (r["code"] and re.search(r"ifrs-full_Revenue$", r["code"]))):
            if (r["code"] and re.search(r"ifrs-full_Revenue$", r["code"]) or re.match(onboard._LINES[0][4], _lab(onboard._NUMBERING.sub("", r["label"]))))                     and r["vals"][0] is not None:
                t = r.get("texts") or [None, None]
                return {0: (t[0], r["vals"][0]), 1: (t[1], r["vals"][1]) if r["vals"][1] is not None else None,
                        "label": r["label"], "title": r.get("title") or "", "kind": "FY"}
    return None


def bs_rows(full, key):
    """재무상태표 전체 줄에서 계정 하나의 줄들 — 표준 코드(앞의 것부터), 없으면 과목 이름."""
    codes, labels = _BS[key]
    for cre in codes:
        rows = [r for r in full if r["code"] and re.search(cre, r["code"])]
        if rows:
            return rows
    for lre in labels:
        rows = [r for r in full if re.match(lre, _lab(onboard._NUMBERING.sub("", r["label"])))]
        if rows:
            return rows
    return []


def prov_rows(full):
    """재무상태표의 충당부채 줄 → (금액이 적힌 줄, 뺀 종업원급여·퇴직급여 충당부채 줄 — 제1019호 대상).
    당기·전기 모두 0이거나 비어 있는 줄('-')은 넣지 않는다."""
    hit = [r for r in full if r["code"] and _PROV_CODE.search(r["code"]) or "충당부채" in _sq(r["label"])]
    skip = [r for r in hit if _PROV_SKIP.search((r["code"] or "") + r["label"])]
    return [r for r in hit if r not in skip and any(r["vals"][:2])], skip


def _sum(rows, i):
    vs = [r["vals"][i] for r in rows if r["vals"][i] is not None]
    return sum(vs) if vs else None


def _xbrl_geo(x, a, b, basis, rev, anchor):
    """주석 [a, b)의 XBRL 지역별 수익 칸 → {0: 결과, 1: 결과} 또는 {why} 또는 None (그런 칸이 없음)."""
    want = "ConsolidatedMember" if basis == "C" else "SeparateMember"
    cells, home_txt = [], False
    for t in onboard._TABLE.finditer(x, a, b):
        got, geo_seen = [], False
        for r in onboard._rows(t.group(0)):
            label = r[0][1] if r else ""
            for code, txt, attrs in r:
                c = re.search(r'ACONTEXT="([^"]+)"', attrs)
                if not c or not code or "Revenue" not in code:
                    continue
                inter = bool(_INTER.search(code))
                if not inter and not code.endswith("_Revenue"):
                    continue
                p = _ctx(c.group(1))
                if not p or p[2].get(_CS, want) != want or p[2].get(_SEGX, _SEGOK) != _SEGOK or set(p[2]) - {_CS, _GEO, _SEGX}:
                    continue
                v = _val(txt)
                if v is None:
                    continue
                geo = p[2].get(_GEO)
                geo_seen = geo_seen or bool(geo)
                got.append({"per": p[0], "kind": p[1], "geo": geo, "inter": inter, "t": txt, "label": label,
                            "v": -v if re.search(r'ANEGATED="Y"', attrs) else v})
        if not geo_seen:
            continue
        mult = _unit(x, a, t.start(), t.group(0))
        if mult is None:
            return {"why": "지역별 수익 표에서 금액 단위를 찾지 못했습니다"}
        if _HOME_TXT.search(notes._cell(t.group(0))) and not any(g["geo"] and _HOME.match(g["geo"]) for g in got):
            home_txt = True
        for g in got:
            g["v"] *= mult
            g["mult"] = mult
        cells += got
    if not cells:
        return None
    if home_txt:
        return {"why": "지역별 수익 표에 '국내' 칸이 있지만 그 칸의 XBRL 이름을 알아보지 못했습니다"}
    out = {}
    kind = _kind([g["kind"] for g in cells if g["per"] == "CFY"])
    for i, per in enumerate(("CFY", "PFY")):
        seen = {}
        for g in cells:
            if g["per"] != per or g["kind"] != kind:
                continue
            k = (g["geo"], g["inter"])
            if k in seen and abs(seen[k]["v"] - g["v"]) > g["mult"]:
                return {"why": "지역별 수익 표에 같은 지역의 값이 둘 이상 서로 다르게 적혀 있습니다"}
            seen.setdefault(k, g)
        cs = list(seen.values())
        geo = [g for g in cs if g["geo"]]
        if not geo:
            continue
        mult = max(g["mult"] for g in cs)
        tol = lambda ref: max(mult * (len(cs) + 1), abs(ref) * 0.001)
        recon = sum(g["v"] for g in geo if _RECON.search(g["geo"]))
        if abs(recon) > tol(recon):
            return {"why": "지역별 수익 표에 연결조정 칸이 있어 국내·국외의 외부 매출을 가를 수 없습니다"}
        home = [g for g in geo if _HOME.match(g["geo"])]
        allf = [g for g in geo if g["geo"] == "ForeignCountriesMember"]
        far = allf or [g for g in geo if not _HOME.match(g["geo"]) and not _RECON.search(g["geo"])]
        hv, fv = sum(g["v"] for g in home), sum(g["v"] for g in far)
        whole = hv + fv + recon
        totals = [g for g in cs if not g["geo"]]
        if rev and rev.get(i):
            ref, src = rev[i][1], "손익계산서 매출"
        elif totals:
            ref, src = sum(g["v"] for g in totals), "지역별 표의 합계 칸"
        else:
            return {"why": "지역별 수익의 합을 맞춰 볼 매출 숫자(손익계산서 또는 표의 합계 칸)를 찾지 못했습니다"}
        if abs(whole - ref) > tol(ref):
            return {"why": f"지역별 수익의 합({_eok(whole)})이 {src}({_eok(ref)})과 맞지 않습니다"}
        out[i] = {"home": hv, "fx": fv, "whole": whole, "ratio": fv / whole if whole else None, "check": src,
                  "marks": [_mark(g["label"] or None, g["t"], sec=anchor) for g in (home + far)[:10]]}
    return out if 0 in out else None


def _plain_geo(x, a, b, rev, anchor):
    """XBRL 속성이 없는 지역별 표 (국내 줄·칸이 있는 표) → {0: 결과, 1: 결과} 또는 {why} 또는 None.
    표의 합계(합계 줄·칸, 없으면 지역을 다 더한 값)가 손익계산서 매출과 맞는 칸만 쓰고, 맞는 매출로 당기·전기를 가른다."""
    if not rev or not rev.get(0):
        return None
    out, why = {}, None
    for t in onboard._TABLE.finditer(x, a, b):
        h = t.group(0)
        if "ACONTEXT=" in h:
            continue
        g = _grid(h)
        nh = _split(g)
        body = g[nh:]
        if not body:
            continue
        paths = _paths(g, nh)
        labels = [_lab(r[0]["t"]) if r and r[0] else "" for r in body]
        money = [j for j in range(1, len(paths)) if not _PCT.search(paths[j]) and any(_cellv(r, j) for r in body)]
        cands = []
        home_rows = [i for i, s in enumerate(labels) if _HOMET.match(s)]
        home_cols = [j for j in money if _HOMET.match(_lab(paths[j].split("/")[-1]))]
        if len(home_rows) == 1:
            if any(_ADJT.search(s) for s in labels):
                why = "지역별 표에 연결조정·내부매출 줄이 있어 국내·국외의 외부 매출을 가를 수 없습니다"
                continue
            tot_rows = [i for i, s in enumerate(labels) if _TOT.match(s)]
            for j in money:
                col = [_cellv(r, j) for r in body]
                dv = col[home_rows[0]]
                if not dv:
                    continue
                if len(tot_rows) == 1 and col[tot_rows[0]]:
                    tv = (col[tot_rows[0]][0], col[tot_rows[0]][1], body[tot_rows[0]][0]["t"])
                elif not tot_rows and all(col):
                    tv = (None, sum(v for _, v in col), None)
                else:
                    continue
                cands.append(((dv[0], dv[1], body[home_rows[0]][0]["t"]), tv, paths[j]))
        elif len(home_cols) == 1:
            if any(_ADJT.search(paths[j]) for j in money):
                why = "지역별 표에 연결조정·내부매출 칸이 있어 국내·국외의 외부 매출을 가를 수 없습니다"
                continue
            hc = home_cols[0]
            tot_cols = [j for j in money if _TOT.match(_lab(paths[j].split("/")[-1]))]
            others = [j for j in money if j != hc and j not in tot_cols]
            for r in body:
                dv = _cellv(r, hc)
                if not dv:
                    continue
                if len(tot_cols) == 1 and _cellv(r, tot_cols[0]):
                    tc = _cellv(r, tot_cols[0])
                    tv = (tc[0], tc[1], paths[tot_cols[0]].split("/")[-1])
                elif not tot_cols and all(_cellv(r, j) for j in others):
                    tv = (None, dv[1] + sum(_cellv(r, j)[1] for j in others), None)
                else:
                    continue
                cands.append(((dv[0], dv[1], paths[hc].split("/")[-1]), tv, r[0]["t"] if r and r[0] else ""))
        if not cands:
            continue
        mult = _unit(x, a, t.start(), h)
        if mult is None:
            why = "지역별 표에서 금액 단위를 찾지 못했습니다"
            continue
        n_before = len(out)
        for (dt_, dv_, dl), (tt, tv, tl), head in cands:
            whole = tv * mult
            for i in (0, 1):
                ref = rev.get(i)
                if i in out or not ref or abs(whole - ref[1]) > max(mult * 2 * (len(body) + 1), abs(ref[1]) * 0.001):
                    continue
                w = _when(head)
                if w is not None and w != i:
                    continue
                marks = [_mark(dl, dt_, sec=anchor)] + ([_mark(tl, tt, sec=anchor)] if tt else [])
                out[i] = {"home": dv_ * mult, "fx": whole - dv_ * mult, "whole": whole, "ratio": (whole - dv_ * mult) / whole if whole else None,
                          "check": "손익계산서 매출", "marks": marks}
        if len(out) == n_before and not why:
            why = f"지역별 표의 합계({_eok(cands[0][1][1] * mult)})가 손익계산서 매출({_eok(rev[0][1])})과 맞지 않습니다"
        if 0 in out and 1 in out:
            break
    if 0 in out:
        return out
    return {"why": why} if why else None


def foreign(x, sec, hs, basis, rev):
    """국외 매출 — 영업부문 주석, 없으면 수익(매출) 주석의 지역별 표.
    → {ok: True, 0: {home, fx, whole, ratio, check, marks}, 1: … 또는 없음, hd} 또는 {ok: False, why, hd}."""
    if not sec:
        return {"ok": False, "why": "주석 절을 찾지 못했습니다", "hd": None}
    b = sec[1]
    cand = [h for h in hs if _SEG.search(h["title"])] + [h for h in hs if _REVN.search(h["title"]) and not _REVX.search(h["title"])]
    if not cand:
        return {"ok": False, "why": "영업부문·수익(매출) 주석을 찾지 못했습니다", "hd": None}
    whys = []
    for hd in cand:
        k = hs.index(hd)
        end = hs[k + 1]["pos"] if k + 1 < len(hs) else b
        anchor = _anchor(x, hd)
        for fn in (_xbrl_geo, _plain_geo):
            got = fn(x, hd["pos"], end, basis, rev, anchor) if fn is _xbrl_geo else fn(x, hd["pos"], end, rev, anchor)
            if got and 0 in got:
                return dict(got, ok=True, hd=hd)
            if got and got.get("why"):
                whys.append((hd, got["why"]))
    if whys:
        return {"ok": False, "why": whys[0][1], "hd": whys[0][0]}
    return {"ok": False, "why": "영업부문·수익(매출) 주석에서 국내·국외로 나눈 매출 표를 찾지 못했습니다", "hd": cand[0]}


def _pick(g, term, rows_ok, cap=None, layouts=(1, 2)):
    """격자에서 칸 머리가 term으로 끝나고 rows_ok 줄(합계 등)이 하나인 칸, 없으면 이름이 term으로 끝나는 한 줄의 기간 칸
    → {0: ((글, 값), 칸 머리, 줄 이름), 1: …}. 칸 머리에 기간이 없는 표는 표 앞 글의 기간(cap)을 쓴다.
    한 기간에 값이 둘 이상이면 None (가르지 않는다)."""
    nh = _split(g)
    body, paths = g[nh:], _paths(g, nh)
    if not body:
        return None
    labels = [_lab(r[0]["t"]) if r and r[0] else "" for r in body]
    und = _undated(paths)
    dated = und is False
    if und is None:
        cap = None
    when = (lambda p: _when(p)) if dated else (lambda p: cap)
    tries = []
    cols = [j for j, p in enumerate(paths) if j > 0 and _hasterm(term, p) and when(p) is not None]
    rows = [i for i, s in enumerate(labels) if rows_ok.match(s)]
    if 1 in layouts and cols and len(rows) == 1:
        tries.append((rows[0], cols, paths))
    rows = [i for i, s in enumerate(labels) if _ends(term, s)]
    if 2 in layouts and len(rows) == 1:
        cs = [j for j, p in enumerate(paths) if j > 0 and when(p) is not None and not _PCT.search(p) and _cellv(body[rows[0]], j)]
        if dated or len(cs) == 1:
            tries.append((rows[0], cs, None))
    for i, cs, named in tries:
        per = {}
        for j in cs:
            cv = _cellv(body[i], j)
            if cv:
                per.setdefault(when(paths[j]), []).append((cv, paths[j] if named else "", body[i][0]["t"]))
        if per and all(len(v) == 1 for v in per.values()):
            return {k: v[0] for k, v in per.items()}
    return None


def _note_pick(x, note, term, rows_ok, what, layouts=(1, 2)):
    """주석의 표들에서 _pick — 기간마다 표를 따로 둔 주석은 표 앞 글의 기간 이름으로 가른다.
    → {0: (원, 글), 1: …, name: 칸·줄 이름, marks} 또는 {why}."""
    hd, a, b = note
    anchor = _anchor(x, hd)
    out, marks = {}, []
    for t in onboard._TABLE.finditer(x, a, b):
        g = _grid(t.group(0))
        cap, capt = _caption(x, a, t.start()) if _undated(_paths(g, _split(g))) else (None, None)
        got = _pick(g, term, rows_ok, cap, layouts)
        if not got or not any(k in (0, 1) and k not in out for k in got):
            continue
        mult = _unit(x, a, t.start(), t.group(0))
        if mult is None:
            return {"why": f"주석 {_hname(hd)}의 {what} 표에서 금액 단위를 찾지 못했습니다"}
        for k, (cv, p, lab) in sorted(got.items()):
            if k not in (0, 1) or k in out:
                continue
            out[k] = (abs(cv[1]) * mult, cv[0])
            name = p.split("/")[-1] if p else lab
            out.setdefault("name", re.sub(r"\s+", " ", name).strip())
            marks.append(_mark([n for n in (_clip(p.split("/")[-1], 24) if p else None, _clip(lab, 24)) if n], cv[0],
                               sec=anchor + ([capt] if capt else [])))
        if 0 in out and 1 in out:
            break
    if 0 not in out:
        return {"why": f"주석 {_hname(hd)}에서 {what} 칸을 찾지 못했습니다 (표 모양이 달라 읽지 않음)"}
    out["marks"] = marks
    return out


def ar_allowance(x, note):
    """매출채권 주석의 손실(대손)충당금 — ① '매출채권' 줄 바로 아래의 손실(대손)충당금 줄 (유동·비유동·합계 칸이면 합계 칸),
    ② 칸 머리가 손실충당금·손상차손누계액인 표의 '매출채권' 줄 (DART 표준 주석). 기간마다 표를 따로 둔 주석은 표 앞 기간 이름으로.
    → {per: {0: [(글, 값(원), 칸 머리)], 1: …}, label, marks} 또는 {why}."""
    hd, a, b = note
    anchor = _anchor(x, hd)
    out, marks, lab0 = {}, [], None
    for t in onboard._TABLE.finditer(x, a, b):
        g = _grid(t.group(0))
        nh = _split(g)
        body, paths = g[nh:], _paths(g, nh)
        labels = [_lab(r[0]["t"]) if r and r[0] else "" for r in body]
        und = _undated(paths)
        if und is None:
            continue
        cap, capt = _caption(x, a, t.start()) if und else (None, None)
        for i in range(len(labels) - 1):
            if not (_AR_ROW.match(labels[i]) and _ALLOW_ROW.match(labels[i + 1])):
                continue
            per = {}
            for j, p in enumerate(paths):
                w = cap if und else _when(p)
                if j == 0 or _PCT.search(p) or w not in (0, 1) or w in out:
                    continue
                cv = _cellv(body[i + 1], j)
                if cv:
                    per.setdefault(w, []).append((cv[0], cv[1], p))
            for k, vs in per.items():
                tot = [v for v in vs if any(_TOT.match(_lab(sg)) for sg in v[2].split("/"))]
                if len(vs) > 1 and len(tot) == 1:
                    per[k] = tot
            if not per:
                break
            mult = _unit(x, a, t.start(), t.group(0))
            if mult is None:
                return {"why": f"주석 {_hname(hd)}의 손실충당금 표에서 금액 단위를 찾지 못했습니다"}
            lab0 = lab0 or body[i + 1][0]["t"]
            for k, vs in per.items():
                out[k] = [(tx, abs(v) * mult, p) for tx, v, p in vs]
                marks += [_mark(body[i + 1][0]["t"], tx, sec=anchor + ([capt] if capt else [])) for tx, _, _ in vs]
            break
        if 0 in out and 1 in out:
            break
    if 0 in out:
        return {"per": out, "label": lab0, "marks": marks[:6]}
    got = _note_pick(x, note, _AR_ALLOW, _AR_ONLY, "손실충당금", layouts=(1,))
    if "why" not in got:
        return {"per": {k: [(got[k][1], got[k][0], "")] for k in (0, 1) if k in got}, "label": got["name"], "marks": got["marks"]}
    return {"why": f"주석 {_hname(hd)}에서 '매출채권' 줄의 손실(대손)충당금 칸을 찾지 못했습니다 (표 모양이 달라 읽지 않음)"}


def ip_fair(x, note):
    """투자부동산 공정가치 — 주석 표의 '공정가치' 칸(합계 줄), 없으면 '…투자부동산의 공정가치는 N천원(전기: M천원)' 글.
    → {0: (원, 글), 1: …, marks} 또는 {why}."""
    got = _note_pick(x, note, _FAIR, _IP_ROWS, "공정가치")
    if "why" not in got:
        return got
    hd, a, b = note
    for t in onboard._TABLE.finditer(x, a, b):
        pre = re.sub(r"\s+", " ", notes._cell(x[max(a, t.start() - 400):t.start()]))[-120:]
        if not re.search(r"공정\s*가치(?:는|의\s*내역은)?\s*다음과", pre):
            continue
        g = _grid(t.group(0))
        nh = _split(g)
        body, paths = g[nh:], _paths(g, nh)
        und = _undated(paths)
        if und is None or any("장부" in _sq(p) for p in paths[1:]):
            continue
        labels = [_lab(r[0]["t"]) if r and r[0] else "" for r in body]
        rows = [i for i, s in enumerate(labels) if _IP_ROWS.match(s)] or ([0] if len(body) == 1 else [])
        if len(rows) != 1:
            continue
        cap, capt = _caption(x, a, t.start()) if und else (None, None)
        per = {}
        for j, p in enumerate(paths):
            w = _when(p) if und is False else cap
            cv = _cellv(body[rows[0]], j) if j and w is not None and not _PCT.search(p) else None
            if cv:
                per.setdefault(w, []).append(cv)
        if 0 not in per or any(len(v) > 1 for v in per.values()):
            continue
        mult = _unit(x, a, t.start(), t.group(0))
        if mult is None:
            return {"why": f"주석 {_hname(hd)}의 공정가치 표에서 금액 단위를 찾지 못했습니다"}
        out = {k: (abs(v[0][1]) * mult, v[0][0]) for k, v in per.items() if k in (0, 1)}
        out["marks"] = [_mark(body[rows[0]][0]["t"], v[0][0], sec=_anchor(x, hd) + ([capt] if capt else [])) for k, v in sorted(per.items()) if k in (0, 1)]
        return out
    txt = notes._cell(onboard._TABLE.sub(" ", x[a:b]))
    for m in _FV_SENT.finditer(txt):
        w = 0 if re.match(r"보고", m.group(1)) else _when(m.group(1))
        if w not in (0, 1):
            continue
        out = {w: (_amount(m.group(2)) * onboard._UNIT_K[_sq(m.group(3))], m.group(2) + _sq(m.group(3)))}
        marks = [_mark("공정가치는", m.group(2), sec=_anchor(x, hd))]
        if w == 0 and m.group(4):
            out[1] = (_amount(m.group(4)) * onboard._UNIT_K[_sq(m.group(5))], m.group(4) + _sq(m.group(5)))
            marks.append(_mark("전기", m.group(4), sec=_anchor(x, hd)))
        if 0 in out:
            out["marks"] = marks
            return out
    return got


def ip_model(x, sec, hs, note):
    """투자부동산 측정 모형 — 투자부동산 주석, 없으면 앞쪽 주석(회계정책)에서 '투자부동산'이 든 문장의
    '원가모형' · '원가에서 감가상각누계액(…을 차감)' 글 또는 '공정가치모형' · '공정가치로 측정하고 … 변동(평가손익)' 글.
    → {model: '원가모형'|'공정가치모형', phrase, hd, mark} 또는 {why}."""
    places = ([note] if note else []) + [(h, h["pos"], hs[k + 1]["pos"] if k + 1 < len(hs) else sec[1]) for k, h in enumerate(hs)]
    seen = set()
    for hd, a, b in places:
        if hd["pos"] in seen:
            continue
        seen.add(hd["pos"])
        txt = notes._cell(x[a:b])
        found = {}
        for s in re.split(r"(?<=다)\s*\.|。", txt):
            if not re.search(r"투자\s*부동산", s):
                continue
            c, f = _COST_TXT.search(s), _FV_TXT.search(s)
            if c and not f:
                found.setdefault("원가모형", c.group(0))
            elif f and not c:
                found.setdefault("공정가치모형", f.group(0))
        if len(found) == 1:
            model, phrase = next(iter(found.items()))
            return {"model": model, "phrase": re.sub(r"\s+", " ", phrase), "hd": hd, "mark": _mark("투자부동산", phrase, sec=_anchor(x, hd))}
        if len(found) > 1:
            return {"why": f"주석 {_hname(hd)}에 원가모형과 공정가치모형 글이 함께 있어 어느 모형인지 가르지 못했습니다", "hd": hd}
    return {"why": "주석에서 투자부동산의 측정 방법(원가모형·공정가치모형) 글을 찾지 못했습니다"}


def rent(x, sec, hs, full_is):
    """임대수익 줄 — 손익계산서 본문, 없으면 주석 표에서 '임대수익·임대료' 줄에 0이 아닌 값이 있는가 → {where, label, marks} 또는 None."""
    for r in full_is:
        if _RENT.search(_lab(onboard._NUMBERING.sub("", r["label"]))) and any(r["vals"][:2]):
            return {"where": "손익계산서", "label": r["label"], "marks": onboard._rmarks(r)}
    if not sec:
        return None
    for k, hd in enumerate(hs):
        end = hs[k + 1]["pos"] if k + 1 < len(hs) else sec[1]
        for t in onboard._TABLE.finditer(x, hd["pos"], end):
            for r in onboard._rows(t.group(0)):
                if r and _RENT.search(_lab(r[0][1])):
                    vals = [c[1] for c in r[1:] if _amount(c[1])]
                    if vals:
                        return {"where": f"주석 {_hname(hd)}", "label": r[0][1], "marks": [_mark(r[0][1], vals[0], sec=_anchor(x, hd))]}
    return None


def prov_kinds(x, note):
    """충당부채 주석 표에 적힌 충당부채 종류 (변동표의 칸 또는 줄 이름 가운데 '충당'이 든 것) — 최대 8개."""
    hd, a, b = note
    names = []
    for t in onboard._TABLE.finditer(x, a, b):
        g = _grid(t.group(0))
        nh = _split(g)
        body, paths = g[nh:], _paths(g, nh)
        labels = [_lab(r[0]["t"]) if r and r[0] else "" for r in body]
        heads = [_lab(p.split("/")[-1]) for p in paths]
        if any(s.startswith("기초") for s in labels) and any(s.startswith("기말") for s in labels):
            cand = [(p.split("/")[-1], p) for p in paths[1:]]
        elif any(s.startswith("기초") for s in heads) and any(s.startswith("기말") for s in heads):
            cand = [(r[0]["t"], r[0]["t"]) for r in body if r and r[0]]
        else:
            cand = [(r[0]["t"], r[0]["t"]) for r in body if r and r[0]] + [(p.split("/")[-1], p) for p in paths]
        for c, where in cand:
            s = re.sub(r"^(?:비?유동(?:성)?)\s*", "", _show(c))
            k = _lab(s)
            if (not k or "충당" not in _sq(where) or _TOT.match(k) or _KIND_SKIP.match(k) or _KIND_JUNK.search(k)
                    or _when(s) is not None or _amount(s) is not None or _UNIT_ONLY.match(s)):
                continue
            if k not in [_lab(n) for n in names]:
                names.append(s)
    return names[:8]


def prov_elsewhere(x, sec, hs):
    """재무상태표에 충당부채 줄이 없을 때 — 다른 주석(기타부채 등)의 표에 금액이 적힌 충당부채 줄 → [(보일 이름, 원문 글, 주석 머리)] (같은 이름은 한 번).
    금액은 옮기지 않는다 (그 주석 표의 기간·단위를 가려 읽지 않으므로) — 이름과 자리만 알린다."""
    if not sec:
        return []
    out, seen = [], set()
    for k, h in enumerate(hs):
        if _PROV_NOTE_SKIP.search(h["title"]):
            continue
        a, b = h["pos"], hs[k + 1]["pos"] if k + 1 < len(hs) else sec[1]
        for t in onboard._TABLE.finditer(x, a, b):
            for cells in onboard._rows(t.group(0)):
                if len(cells) < 2 or cells[0][0]:
                    continue
                raw = cells[0][1].strip()
                lab, code = _show(raw), next((cd for cd, _, _ in cells[1:] if cd), "") or ""
                if ("충당부채" not in _sq(lab) or _PROV_SKIP.search(code + lab) or _PROV_MOVE.search(lab)
                        or re.search(r"Adjustments|IncreaseDecrease", code)):
                    continue
                if not any(_amount(v) for _, v, _ in cells[1:]):
                    continue
                if _sq(lab) not in seen:
                    seen.add(_sq(lab))
                    out.append((lab, raw, h))
    return out


def contingent(topics):
    """우발부채·약정 주석 → (제목 dict, 앞부분 글) 또는 None — 처음 맡는 회사 요약(⑦)과 같은 주석 발췌
    (번호 하나짜리 제목에서 먼저, 없으면 DART 표준 주석의 작은 제목 '39-1. 우발부채 및 주요계약'에서 — onboard.note_topics)."""
    for n, h, body in topics or []:
        if n == "우발부채·약정" and h:
            return h, body
    return None


def _issue(meta):
    return {"no": meta["no"], "key": meta["key"], "name": meta["name"], "v": "unread", "label": V["unread"], "say": "",
            "why": [], "whyev": [], "table": {"head": [], "rows": [], "evs": []}, "lines": [], "evs": [], "tones": [], "alerts": [],
            "fss": {"select": meta["select"], "care": meta["care"], "std": meta["std"]}}


def _set(I, v, say):
    I["v"], I["label"], I["say"] = v, V[v], say


def _why(I, text, ev=None):
    I["why"].append(text)
    I["whyev"].append(ev)


def _line(I, text, ev=None, tone=None):
    I["lines"].append(text)
    I["evs"].append(ev)
    I["tones"].append(tone)


def _alert(I, text):
    I["alerts"].append({"tone": "warn", "text": text})


def _row(I, name, cur, prev, note, ev):
    I["table"]["rows"].append([name, _eok(cur), _eok(prev), _delta(cur, prev), note])
    I["table"]["evs"].append(ev)


def _moved(I, name, cur, prev, base, lab):
    b = _big(cur, prev, base)
    if b:
        d, p = b
        _alert(I, f"크게 움직임 — {name} {lab[0]} {_eok(cur)} · {lab[1]} {_eok(prev)}, "
                  f"{'+' if d > 0 else ''}{_eok(d)}" + (f" ({p:+.0%})" if p is not None else " (새로 생김)") + f" ({RULE})")


def _ind_say(ind, key):
    if not ind:
        return "업종: DART 기업개황에 업종 코드가 없어 업종 조건을 가르지 못했습니다."
    h = ind[key]
    return (f"업종 코드 {ind['code']} (중분류 {ind['div']}) — 금감원 목록의 '{h['name']}'에 듭니다 (업종 대응은 이 화면의 해석)." if h["in"]
            else f"업종 코드 {ind['code']} (중분류 {ind['div']}) — 금감원 목록의 업종이 아닙니다 (업종 대응은 이 화면의 해석).")


def issue_fx(c):
    I = _issue(ISSUES[0])
    ind, x, rc, title = c["ind"], c["x"], c["rc"], c["title"]
    _why(I, _ind_say(ind, "fx"))
    if not c["st"]:
        _set(I, "unread", c["no_st"])
        return I
    fx = foreign(x, c["sec"], c["hs"], c["basis"], c["rev"])
    lab, plab = c["ylab"], c["plab"]
    if fx["ok"]:
        f0, f1 = fx[0], fx.get(1)
        src = f"주석 {_hname(fx['hd'])}의 지역별 표 (합이 {f0['check']}과 맞음)"
        if f0["fx"]:
            _why(I, f"국외 매출 {plab[0]} {_eok(f0['fx'])} — 매출 {_eok(f0['whole'])}의 {_share(f0['fx'], f0['whole'])} · " + src,
                 _ev(rc, title, *f0["marks"]))
        else:
            _why(I, f"국외 매출 없음 — {plab[0]} 지역별 표에 국내 매출 {_eok(f0['home'])}만 있음 · " + src, _ev(rc, title, *f0["marks"]))
        _row(I, "국외 매출 (지역별 표, 국내를 뺀 값)", f0["fx"], f1 and f1["fx"], f"매출의 {_share(f0['fx'], f0['whole'])}"
             + (f" · 전기 {_share(f1['fx'], f1['whole'])}" if f1 else ""), _ev(rc, title, *(f0["marks"] + (f1["marks"] if f1 else []))))
        _row(I, "국내 매출", f0["home"], f1 and f1["home"], "", None)
        if f1:
            _moved(I, "국외 매출", f0["fx"], f1["fx"], f0["whole"], plab)
        else:
            _line(I, f"국외 매출 {plab[1]}: 지역별 표에서 같은 기간 칸을 찾지 못했습니다.")
    else:
        _why(I, f"국외 매출을 읽지 못함 — {fx['why']}. " + (f"원문 주석 {_hname(fx['hd'])}의 지역별 표를 직접 보세요." if fx.get("hd") else
                                                    "원문의 영업부문·수익 주석을 직접 보세요."),
             _ev(rc, title, onboard._head_mark(x, fx["hd"])) if fx.get("hd") else None)
    ar = bs_rows(c["full"], "ar")
    if ar:
        cur, prev = _sum(ar, 0), _sum(ar, 1)
        _row(I, f"{_show(ar[0]['label'])} (재무상태표)", cur, prev, f"자산총계의 {_share(cur, c['assets'])}", _ev(rc, title, *sum((onboard._rmarks(r) for r in ar), [])))
        _moved(I, "매출채권", cur, prev, c["assets"], lab)
        if re.search(r"기타", ar[0]["label"]):
            _line(I, f"재무상태표에 매출채권이 따로 없어 '{_show(ar[0]['label'])}' 줄을 옮겼습니다 (기타채권이 함께 든 금액).")
    else:
        _line(I, "재무상태표에서 매출채권 줄을 찾지 못했습니다.")
    note = c["notes"].get("ar")
    if note:
        al = ar_allowance(x, note)
        if "why" in al:
            _line(I, f"손실충당금: 읽지 못함 — {al['why']}.", _ev(rc, title, onboard._head_mark(x, note[0])))
        else:
            one = {k: vs[0] for k, vs in al["per"].items() if len(vs) == 1}
            if len(one) == len(al["per"]):
                _row(I, f"{_clip(_show(al['label']), 14)} (주석 {note[0]['no']})", one[0][1], one.get(1) and one[1][1], "매출채권 줄의 금액",
                     _ev(rc, title, *al["marks"]))
            else:
                parts = " / ".join(f"{lab[k]}: " + " · ".join(f"{_clip(p.split('/')[-1], 12)} {tx}" for tx, _, p in vs) for k, vs in sorted(al["per"].items()))
                _line(I, f"{_show(al['label'])} (주석 {_hname(note[0])}, 매출채권 줄 바로 아래, 칸이 나뉘어 원문 그대로): {parts}", _ev(rc, title, *al["marks"]))
    else:
        _line(I, "매출채권 주석을 제목으로 찾지 못해 손실충당금은 읽지 않았습니다.")
    if not ind:
        _set(I, "unread", "업종 코드가 없음")
    elif not fx["ok"]:
        _set(I, "unread", "국외 매출을 읽지 못함")
    elif fx[0]["fx"] > 0:
        _set(I, "hit" if ind["fx"]["in"] else "look", f"국외 매출 {_eok(fx[0]['fx'])} (매출의 {_share(fx[0]['fx'], fx[0]['whole'])})"
             + ("" if ind["fx"]["in"] else " · 업종은 목록 밖"))
    else:
        _set(I, "none", "국외 매출 없음 (지역별 표에 국내만)")
    return I


def issue_inv(c):
    I = _issue(ISSUES[1])
    ind, x, rc, title, lab = c["ind"], c["x"], c["rc"], c["title"], c["ylab"]
    _why(I, _ind_say(ind, "inv"))
    if not c["st"]:
        _set(I, "unread", c["no_st"])
        return I
    rows = bs_rows(c["full"], "inv")
    cur, prev = _sum(rows, 0), _sum(rows, 1)
    ev = _ev(rc, title, *sum((onboard._rmarks(r) for r in rows), [])) if rows else None
    if rows:
        _why(I, f"재고자산 {lab[0]} {_eok(cur)} — 자산총계의 {_share(cur, c['assets'])} (재무상태표)", ev)
        _row(I, "재고자산 (재무상태표)", cur, prev, f"자산총계의 {_share(cur, c['assets'])}" + (f" · 전기말 {_share(prev, c['assets1'])}" if prev is not None else ""), ev)
        _moved(I, "재고자산", cur, prev, c["assets"], lab)
    else:
        _why(I, "재무상태표에 재고자산 줄이 없습니다.")
    note = c["notes"].get("inv")
    if rows and note:
        al = _note_pick(x, note, _INV_ALLOW, _TOT, "평가충당금 합계")
        if "why" in al:
            _line(I, f"평가충당금: 읽지 못함 — {al['why']}.", _ev(rc, title, onboard._head_mark(x, note[0])))
        else:
            _row(I, f"평가충당금 (주석 {note[0]['no']}, 합계)", al[0][0], al.get(1) and al[1][0], "원가에서 차감된 금액", _ev(rc, title, *al["marks"]))
    elif rows:
        _line(I, "재고자산 주석을 제목으로 찾지 못해 평가충당금은 읽지 않았습니다.")
    if not ind:
        _set(I, "unread", "업종 코드가 없음")
    elif cur:
        _set(I, "hit" if ind["inv"]["in"] else "look", f"재고자산 {_eok(cur)} (자산총계의 {_share(cur, c['assets'])})" + ("" if ind["inv"]["in"] else " · 업종은 목록 밖"))
    elif prev:
        _set(I, "look", f"{lab[0]} 재고자산 없음 · {lab[1]} {_eok(prev)}")
    else:
        _set(I, "none", "재고자산 없음")
    return I


def issue_ip(c):
    I = _issue(ISSUES[2])
    x, rc, title, lab = c["x"], c["rc"], c["title"], c["ylab"]
    _why(I, "업종: 전 업종이 대상입니다.")
    if not c["st"]:
        _set(I, "unread", c["no_st"])
        return I
    ip, ppe = bs_rows(c["full"], "ip"), bs_rows(c["full"], "ppe")
    cur, prev = _sum(ip, 0), _sum(ip, 1)
    ev = _ev(rc, title, *sum((onboard._rmarks(r) for r in ip), [])) if ip else None
    if ip:
        _why(I, f"투자부동산 {lab[0]} {_eok(cur)} — 자산총계의 {_share(cur, c['assets'])} (재무상태표)", ev)
        _row(I, "투자부동산 (재무상태표)", cur, prev, f"자산총계의 {_share(cur, c['assets'])}", ev)
        _moved(I, "투자부동산", cur, prev, c["assets"], lab)
    else:
        _why(I, "재무상태표에 투자부동산 줄이 없습니다.")
    if ppe:
        pc, pp = _sum(ppe, 0), _sum(ppe, 1)
        _row(I, "유형자산 (재무상태표)", pc, pp, f"자산총계의 {_share(pc, c['assets'])}", _ev(rc, title, *sum((onboard._rmarks(r) for r in ppe), [])))
    else:
        _line(I, "재무상태표에서 유형자산 줄을 찾지 못했습니다.")
    note = c["notes"].get("ip")
    got_rent = None
    if cur or prev:
        md = ip_model(x, c["sec"], c["hs"], note) if c["sec"] else {"why": "주석 절을 찾지 못했습니다"}
        if "why" in md:
            _line(I, f"측정 모형: 읽지 못함 — {md['why']}." + ("" if c["kind"] == "사업보고서" else " 분기·반기 보고서는 회계정책을 다시 적지 않는 일이 많습니다 — '가장 최근 사업보고서'로 다시 보면 읽힐 수 있습니다."),
                  _ev(rc, title, onboard._head_mark(x, md["hd"])) if md.get("hd") else None)
        else:
            _line(I, f"측정 모형: {md['model']} — 주석 {_hname(md['hd'])}의 '투자부동산' 문장에 '{md['phrase']}' 글", _ev(rc, title, md["mark"]))
        if note:
            fv = ip_fair(x, note)
            if "why" in fv:
                _line(I, f"공정가치: 읽지 못함 — {fv['why']}.", _ev(rc, title, onboard._head_mark(x, note[0])))
                txt = notes._cell(x[note[1]:note[2]])
                if md.get("model") == "원가모형" and "공정가치" not in _sq(txt):
                    _alert(I, f"원가모형인데 투자부동산 주석 {_hname(note[0])}에 '공정가치' 글이 없습니다 — 제1040호 문단 79(5)의 공정가치 공시를 확인하세요.")
            else:
                _row(I, f"공정가치 (주석 {note[0]['no']})", fv[0][0], fv.get(1) and fv[1][0], f"장부금액의 {_share(fv[0][0], cur)}" if cur else "", _ev(rc, title, *fv["marks"]))
        else:
            _line(I, "투자부동산 주석을 제목으로 찾지 못했습니다 — 원문 주석 목차에서 확인하세요.")
    if not cur:
        got_rent = rent(x, c["sec"], c["hs"], c["full_is"])
        if got_rent:
            _why(I, f"투자부동산은 없지만 {got_rent['where']}에 '{_clip(got_rent['label'], 16)}' 줄이 있습니다 — 임대 중인 부동산의 분류(자가사용·투자부동산)를 살펴볼 자리입니다.",
                 _ev(rc, title, *got_rent["marks"]))
    if cur:
        _set(I, "hit", f"투자부동산 {_eok(cur)} (자산총계의 {_share(cur, c['assets'])})")
    elif prev:
        _set(I, "look", f"{lab[0]} 투자부동산 없음 · {lab[1]} {_eok(prev)}")
    elif got_rent:
        _set(I, "look", f"투자부동산 없음 · 임대수익 줄 있음")
    elif not c["sec"] or not c["hs"]:
        _why(I, "주석 절이나 주석 제목을 읽지 못해 주석 표의 임대수익·임대료 줄은 보지 못했습니다.")
        _set(I, "unread", "투자부동산 없음 · 주석을 읽지 못해 임대수익 확인 못 함")
    else:
        _set(I, "none", "투자부동산 없음")
    return I


def issue_prov(c):
    I = _issue(ISSUES[3])
    x, rc, title, lab = c["x"], c["rc"], c["title"], c["ylab"]
    _why(I, "업종: 전 업종이 대상입니다.")
    if not c["st"]:
        _set(I, "unread", c["no_st"])
        return I
    rows, skipped = prov_rows(c["full"])
    cur, prev = _sum(rows, 0), _sum(rows, 1)
    for r in rows:
        _row(I, f"{_show(r['label'])} (재무상태표)", r["vals"][0], r["vals"][1], "", _ev(rc, title, *onboard._rmarks(r)))
    if len(rows) > 1:
        _row(I, "충당부채 합계 (위 줄을 더함)", cur, prev, f"자산총계의 {_share(cur, c['assets'])}", None)
    left = f" — 종업원급여·퇴직급여 충당부채 {len(skipped)}줄은 뺌 (제1019호 대상)" if skipped else ""
    if rows:
        _why(I, f"충당부채 {lab[0]} {_eok(cur)} — 재무상태표 {len(rows)}줄" + left, _ev(rc, title, *sum((onboard._rmarks(r) for r in rows), [])))
        _moved(I, "충당부채", cur, prev, c["assets"], lab)
    else:
        _why(I, "재무상태표에 금액이 적힌 충당부채 줄이 없습니다" + left + ".")
    other = [] if rows else prov_elsewhere(x, c["sec"], c["hs"])
    if other:
        shown = other[:6]
        where = ", ".join(dict.fromkeys(_hname(h) for _, _, h in shown))
        _line(I, f"다른 주석의 표에 금액이 적힌 충당부채 줄: {', '.join(n for n, _, _ in shown)}"
                 + (f" 외 {len(other) - len(shown)}줄" if len(other) > len(shown) else "")
                 + f" — 주석 {where} (재무상태표에는 따로 적혀 있지 않음 — 어느 줄에 들었는지는 원문 확인)",
              _ev(rc, title, *[_mark(None, raw, sec=_anchor(x, h)) for _, raw, h in shown]), "warn")
    note = c["notes"].get("prov")
    if note:
        kinds = prov_kinds(x, note)
        _line(I, f"충당부채 주석 {_hname(note[0])}" + (f" — 표에 적힌 종류: {', '.join(kinds)}" if kinds else " — 종류 이름은 표에서 가려 읽지 못함 (근거로 원문 확인)"),
              _ev(rc, title, onboard._head_mark(x, note[0])))
    if not c["sec"]:
        _line(I, "우발부채·약정 주석: 주석 절을 찾지 못했습니다.")
    else:
        got = contingent(c["topics"])
        if got:
            hd, body = got
            _line(I, f"우발부채·약정 주석 {_hname(hd)} — " + (body.strip() or onboard.TABLE_ONLY), _ev(rc, title, hd["mark"]))
        else:
            _line(I, "우발부채·약정 주석을 제목으로 찾지 못했습니다 — 원문 주석 목차에서 확인하세요.")
    if cur:
        _set(I, "hit", f"충당부채 {_eok(cur)} (자산총계의 {_share(cur, c['assets'])})")
    elif prev:
        _set(I, "look", f"{lab[0]} 충당부채 없음 · {lab[1]} {_eok(prev)}")
    elif other:
        _set(I, "look", "재무상태표 줄은 없지만 주석 표에 충당부채 줄이 있음")
    elif note:
        _set(I, "look", f"재무상태표 줄은 없지만 충당부채 주석이 있음")
    elif not c["sec"] or not c["hs"]:
        _why(I, "주석 절이나 주석 제목을 읽지 못해 충당부채 주석·다른 주석 표의 충당부채 줄은 보지 못했습니다.")
        _set(I, "unread", "재무상태표에 충당부채 줄 없음 · 주석을 읽지 못함")
    else:
        _set(I, "none", "충당부채 없음")
    return I


_LAB = {"사업보고서": (["당기말", "전기말"], ["당기", "전기"]), "반기보고서": (["당반기말", "전기말"], ["당반기 누적", "전년 같은 기간"]),
        "분기보고서": (["당분기말", "전기말"], ["당분기 누적", "전년 같은 기간"])}


def _safe(meta, fn):
    try:
        return fn()
    except Exception as ex:
        I = _issue(meta)
        _set(I, "unread", "판정 중 문제가 생김")
        _why(I, f"이 이슈를 가르는 중 문제가 생겼습니다 ({type(ex).__name__}: {_clip(str(ex), 80)}).")
        return I


def _check(corp_code, rep, today):
    co = _try(("company", corp_code), lambda: dart.company(corp_code), 86400)
    if not co:
        raise RuntimeError("회사 정보를 받지 못했습니다.")
    memo = []
    since = (dt.date.fromisoformat(today) - dt.timedelta(days=3 * 366)).strftime("%Y%m%d")
    items = _try(("focus_list", corp_code, today), lambda: dart._json("list.json", corp_code=corp_code, bgn_de=since, end_de=today.replace("-", ""),
                                                                       pblntf_ty="A", page_count=100).get("list") or [], 1800) or []
    reps = balance.reports(corp_code, items) if items else []
    pick = next((r for r in reps if r["type"] == "사업보고서"), None) if rep == "annual" else (reps[0] if reps else None)
    x = None
    if not items:
        memo.append("최근 3년 정기공시 목록을 받지 못했거나 비어 있습니다.")
    elif not pick:
        memo.append("최근 3년 정기공시에 " + ("사업보고서가" if rep == "annual" else "정기보고서가") + " 없습니다.")
    else:
        try:
            x = dart.document_xml(pick["rcept_no"])
        except Exception:
            memo.append("정기보고서 원문을 받지 못했습니다.")
    return analyze(dict(co, corp_code=corp_code), pick, x, rep, today, memo)


def analyze(co, pick, x, rep="", today="", memo=None):
    """기업개황(co)·고른 정기보고서(pick)·그 원문(x) → 결과. DART를 부르지 않는다 (시험은 여기를 바로 부른다)."""
    memo = list(memo or [])
    corp_code = co.get("corp_code")
    rc, title = (pick["rcept_no"], f"{pick['report_nm']} — 접수 {pick['date']}") if pick else (None, None)
    st = onboard.statements(x) if x else {}
    basis = "C" if (st.get("C") or {}).get("rows", {}).get("assets") else "S" if (st.get("S") or {}).get("rows", {}).get("assets") else None
    kind = pick["type"] if pick else "사업보고서"
    ylab, plab = _LAB.get(kind, _LAB["사업보고서"])
    s = st.get(basis) if basis else None
    years = (s or {}).get("years") or []
    if years:
        ylab = [f"{ylab[i]} ({years[i]['end']})" if i < len(years) else ylab[i] for i in range(2)]
    sec = onboard.note_section(x, basis == "S") if x and basis else None
    hs = onboard.note_heads(x, sec[0], sec[1]) if sec else []
    if x and basis and not sec:
        memo.append(f"{'연결' if basis == 'C' else ''}재무제표 주석 절을 찾지 못해 주석에서 읽는 숫자(국외 매출·평가충당금·손실충당금·공정가치)는 비어 있습니다.")
    elif sec and not hs:
        memo.append("주석 절에서 번호 붙은 주석 제목을 찾지 못해 주석에서 읽는 숫자는 비어 있습니다.")
    full = (s or {}).get("full", {})
    assets = ((s or {}).get("rows", {}).get("assets") or {}).get("vals") or [None, None, None]
    ctx = {"x": x, "rc": rc, "title": title, "st": bool(s), "basis": basis, "kind": kind, "sec": sec, "hs": hs, "ylab": ylab, "plab": plab,
           "ind": industry(co.get("induty_code")), "full": full.get("BS", []), "full_is": full.get("IS", []),
           "assets": assets[0], "assets1": assets[1], "rev": revenue(x, basis, full.get("IS", []), kind == "사업보고서") if x and basis else None,
           "no_st": "재무제표 본문 표를 읽지 못함" if x else "정기보고서 원문이 없음",
           "notes": {k: _note(hs, sec[1], pat, skip) for k, pat, skip in (("inv", _INV, None), ("ip", _IPN, None), ("prov", _PROVN, re.compile(r"퇴직|종업원")),
                                                                          ("ar", _ARN, None))} if sec else {}}
    ctx["notes"] = {k: v for k, v in ctx["notes"].items() if v}
    ctx["topics"] = onboard.note_topics(x, basis == "S") if sec else None
    if x and not basis:
        memo.append("정기보고서에서 재무제표 본문 표(XBRL)를 찾지 못해 네 이슈 모두 읽지 못했습니다.")
    if x and basis and not ctx["rev"]:
        memo.append("손익계산서에서 매출 줄을 찾지 못해 국외 매출의 합을 맞춰 볼 수 없습니다 (지역별 표의 합계 칸이 있을 때만 읽음).")
    issues = [_safe(ISSUES[0], lambda: issue_fx(ctx)), _safe(ISSUES[1], lambda: issue_inv(ctx)),
              _safe(ISSUES[2], lambda: issue_ip(ctx)), _safe(ISSUES[3], lambda: issue_prov(ctx))]
    for I in issues:
        I["table"]["head"] = ["항목", "당기", "전기", "증감", "비고"]
        if not I["table"]["rows"]:
            I["table"] = None
    counts = {v: sum(1 for I in issues if I["v"] == v) for v in V}
    return {"corp": {"corp_code": corp_code, "corp_name": co.get("corp_name"), "stock_code": co.get("stock_code"), "corp_cls": co.get("corp_cls"),
                     "induty_code": co.get("induty_code")},
            "asof": today, "rep": rep or "",
            "report": pick and {"rc": rc, "t": title, "type": pick["type"], "period": pick["period"], "date": pick["date"], "read": bool(x)},
            "basis": {"C": "연결", "S": "별도"}.get(basis), "ylab": ylab, "plab": plab,
            "issues": issues, "counts": counts, "notes": memo, "skipped": SKIPPED, "refs": REFS, "checked": CHECKED, "ksic": KSIC, "rule": RULE}


def check(corp_code, rep=None, today=None):
    if not re.fullmatch(r"\d{8}", str(corp_code or "")):
        raise ValueError("회사 코드 형식 오류")
    rep = (rep or "").strip()
    if rep not in ("", "annual"):
        raise ValueError("보고서 고르기 값 오류")
    today = today or dt.datetime.now(dart._KST).date().isoformat()
    return screen._memo(("focus", corp_code, rep, today), lambda: _check(corp_code, rep, today), ttl=1800)
