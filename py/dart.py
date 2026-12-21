"""DART 공시 수집 · 원문 파싱 · 잔액 추적 · 유의 포인트.

모든 자동 입력값은 근거(evidence)를 함께 돌려준다.
  evidence = {rcept_no, label(원문에서 먼저 찾을 항목명), text(형광펜 칠할 문구), src}
화면은 원문에서 label을 찾고 그 뒤에 나오는 text에 형광펜을 칠한다.
"""
import calendar
import contextlib
import datetime as dt
import math
import html
import io
import json
import os
import re
import threading
import time
import zipfile
import xml.etree.ElementTree as ET

import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
CACHE = os.path.join(DATA, "cache")
os.makedirs(CACHE, exist_ok=True)
API = "https://opendart.fss.or.kr/api"
DATE = r"(\d{4}\s*[-.]\s*\d{1,2}\s*[-.]\s*\d{1,2}|\d{4}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일?)"


def api_keys():
    """DART 인증키 목록 (앞의 것부터 쓴다): 환경변수 DART_API_KEY·DART_API_KEY2·DART_API_KEY3, 그다음 .env의
    DART_API_KEY·DART_API_KEY2… 줄 순서. 두 번째부터는 여유 키 — 앞 키가 하루 호출 한도(020)에 걸리면 쓴다."""
    keys = []
    for n in ("DART_API_KEY", "DART_API_KEY2", "DART_API_KEY3"):
        v = (os.environ.get(n) or "").strip()
        if v and v not in keys:
            keys.append(v)
    p = os.path.join(ROOT, ".env")
    if os.path.exists(p):
        for line in open(p, encoding="utf-8"):
            m = re.match(r"\s*DART_API_KEY\d*\s*=\s*(\S+)", line)
            if m and m.group(1) not in keys:
                keys.append(m.group(1))
    if not keys:
        raise RuntimeError(".env 파일에 DART_API_KEY가 없습니다.")
    return keys


_KST = dt.timezone(dt.timedelta(hours=9))
_LIMIT = re.compile(rb'"status"\s*:\s*"020"|<status>\s*020\s*</status>')
_spent = {}


def _key_order():
    today = dt.datetime.now(_KST).date().isoformat()
    ks = api_keys()
    return [k for k in ks if _spent.get(k) != today] or ks


def api_key():
    """지금 먼저 쓸 키 (그날 한도에 걸린 키는 건너뛴다)."""
    return _key_order()[0]


_REQ_ERR = getattr(requests, "RequestException", None)
_KEY_IN = re.compile(r"(crtfc_key=)[^&\s'\")]+")


def scrub(text):
    """글에 섞인 인증키(crtfc_key=…)를 ***로 가린다 — 화면·로그에 남기는 오류 글에 쓴다."""
    return _KEY_IN.sub(r"\1***", str(text))


def _get(path, **params):
    order = _key_order()
    for i, k in enumerate(order):
        params["crtfc_key"] = k
        try:
            r = requests.get(f"{API}/{path}", params=params, timeout=60)
            r.raise_for_status()
        except Exception as ex:
            if _REQ_ERR is None or not isinstance(ex, _REQ_ERR):
                raise
            code = getattr(getattr(ex, "response", None), "status_code", None)
            raise RuntimeError(f"DART 서버 오류 (HTTP {code}) — 잠시 뒤 다시 해 보세요." if code else
                               "DART에 접속하지 못했습니다 — 인터넷 연결과 DART 서버 상태를 확인하세요.") from None
        if _LIMIT.search(r.content[:300]):
            _spent[k] = dt.datetime.now(_KST).date().isoformat()
            if i + 1 < len(order):
                continue
        return r
    return r


def _json(path, **params):
    j = _get(path, **params).json()
    if j.get("status") not in ("000", "013"):
        raise RuntimeError(f"DART {path}: {j.get('status')} {j.get('message')}")
    if asof_date() and isinstance(j.get("list"), list):
        j["list"] = [r for r in j["list"] if _by_asof(r.get("rcept_no"), r.get("rcept_dt"))]
    return j


_view = threading.local()


class AfterAsOf(RuntimeError):
    """기준일 뒤에 접수된 공시를 읽으려 했다."""


@contextlib.contextmanager
def asof(date, market=None):
    """with dart.asof("2023-01-13", market="K"): — 이 안에서는 그날까지 접수된 공시만 보인다 (다른 요청에는 영향 없음).
    목록·구조화 자료는 뒤의 것을 빼고, 원문은 뒤의 것이면 AfterAsOf 오류를 낸다 (조용히 섞이지 않게).
    market = 그때의 시장 구분(Y·K·N). DART 기업개황은 지금 것만 주므로(상장폐지되면 E) 모르면 None으로 둔다. date=None이면 잠깐 푼다."""
    if date is not None:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(date)):
            raise ValueError("기준일 형식 오류 (예: 2023-01-13)")
        dt.date.fromisoformat(date)
    old = getattr(_view, "at", None), getattr(_view, "market", None)
    _view.at, _view.market = date, market or (old[1] if date else None)
    try:
        yield
    finally:
        _view.at, _view.market = old


def asof_date():
    """지금 보는 기준일 ('YYYY-MM-DD'). 기준일 보기가 아니면 None."""
    return getattr(_view, "at", None)


def company_market():
    """기준일 보기에서 쓰는 그때의 시장 구분 (모르면 None)."""
    return getattr(_view, "market", None)


def _today():
    return dt.date.fromisoformat(asof_date()) if asof_date() else dt.date.today()


def _by_asof(*days):
    """접수번호·접수일(YYYYMMDD…)이 모두 기준일까지인가."""
    at = asof_date()
    return not at or all(str(d)[:8] <= at.replace("-", "") for d in days if d)


def num(s):
    if s is None:
        return None
    s = str(s).replace(",", "").strip()
    if s in ("", "-"):
        return None
    m = re.search(r"-?\d+(\.\d+)?", s)
    return float(m.group()) if m else None


def kdate(s):
    """'2026년 11월 12일' · '2026-11-12' · '2026.11.12' · '20261112' → '2026-11-12'"""
    if not s:
        return None
    m = re.search(r"(\d{4})\s*[년.\-/]?\s*(\d{1,2})\s*[월.\-/]?\s*(\d{1,2})", str(s))
    if not m:
        return None
    try:
        return dt.date(*map(int, m.groups())).isoformat()
    except ValueError:
        return None


def add_months(iso, months):
    d = dt.date.fromisoformat(iso)
    y, m = divmod(d.month - 1 + months, 12)
    y += d.year
    m += 1
    return dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1])).isoformat()


def months_between(a, b):
    a, b = dt.date.fromisoformat(a), dt.date.fromisoformat(b)
    return (b.year - a.year) * 12 + (b.month - a.month) + (b.day - a.day) / 30.0


def ev(rcept_no, label, text, src="공시"):
    return {"rcept_no": rcept_no, "label": label, "text": text, "src": src}


_corps = None


def corps():
    global _corps
    if _corps is not None:
        return _corps
    p = os.path.join(DATA, "corp_codes.json")
    if not os.path.exists(p) or (dt.datetime.now().timestamp() - os.path.getmtime(p)) > 7 * 86400:
        z = zipfile.ZipFile(io.BytesIO(_get("corpCode.xml").content))
        root = ET.fromstring(z.read(z.namelist()[0]))
        rows = [{"corp_code": e.findtext("corp_code"), "corp_name": e.findtext("corp_name"),
                 "stock_code": (e.findtext("stock_code") or "").strip()} for e in root.iter("list")]
        json.dump(rows, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    _corps = json.load(open(p, encoding="utf-8"))
    return _corps


_NAME_JUNK = re.compile(r"\(주\)|㈜|주식회사|\s+")
_names_memo = (None, 0, [])


def _norm(s):
    """찾기용 이름 — '(주)'·'㈜'·'주식회사'·띄어쓰기를 뗀다 ('가상전자(주)'·'가상 전자' → '가상전자')."""
    return _NAME_JUNK.sub("", s or "")


def _names():
    """회사 목록 이름을 _norm으로 바꾼 것 (목록과 같은 순서). 목록이 바뀌면 다시 만든다 — 웹은 비상장사를 나중에 뒤에 더한다."""
    global _names_memo
    cs = corps()
    if _names_memo[0] is not cs or _names_memo[1] != len(cs):
        _names_memo = (cs, len(cs), [_norm(c["corp_name"]) for c in cs])
    return _names_memo[2]


def search(q, limit=20):
    """회사 찾기: 넣은 이름(_norm)이 회사 목록 이름 안에 있거나 종목코드가 같은 회사. 상장사 → 이름이 똑같은 것 → 짧은 이름 순."""
    q = (q or "").strip()
    n = _norm(q)
    if not n:
        return []
    hits = [c for c, x in zip(corps(), _names()) if n in x or c["stock_code"] in (q, n)]
    hits.sort(key=lambda c: (not c["stock_code"], _norm(c["corp_name"]) != n, len(c["corp_name"])))
    return hits[:limit]


def near(q, limit=3):
    """search가 못 찾은 이름에 붙일 후보 — 회사 목록 이름(두 글자 이상)이 넣은 이름 안에 들어 있는 회사, 긴 이름·상장사 먼저.
    DART 공시 회사명(회사 목록)과 기업개황 정식명칭이 다른 회사를 정식명칭으로 넣었을 때 공시 회사명을 알려 주려는 것.
    화면은 후보를 알리기만 하고 고르지 않는다 — 넣은 이름 안에 다른 회사 이름이 들어 있을 수 있어서."""
    n = _norm(q)
    if len(n) < 2:
        return []
    hits = [c for c, x in zip(corps(), _names()) if len(x) >= 2 and x in n]
    hits.sort(key=lambda c: (-len(_norm(c["corp_name"])), not c["stock_code"], c["corp_name"]))
    return hits[:limit]


_company_cache = {}


def company(corp_code):
    """DART 기업개황 (주소·법인구분 등). 화면에는 필요한 값만 쓴다."""
    if corp_code not in _company_cache:
        j = _json("company.json", corp_code=corp_code)
        _company_cache[corp_code] = {k: j.get(k) for k in ("corp_name", "corp_cls", "stock_code", "adres", "est_dt", "acc_mt", "induty_code")}
    if asof_date():
        return dict(_company_cache[corp_code], corp_cls=company_market())
    return _company_cache[corp_code]


def latest(corp_code, since_days=45):
    """최근 공시 목록 (새 공시 확인용). DART는 접수 즉시 목록에 올라온다."""
    end = _today()
    j = _json("list.json", corp_code=corp_code, bgn_de=(end - dt.timedelta(days=since_days)).strftime("%Y%m%d"),
              end_de=end.strftime("%Y%m%d"), page_count=100)
    return [{"rcept_no": d["rcept_no"], "date": _iso(d["rcept_dt"]), "report_nm": d["report_nm"].strip()} for d in j.get("list") or []]


class NoFile(RuntimeError):
    """DART에 원문 파일이 없다 (status 014 — 옛 정정 공시에서 가끔 있다)."""


def document_xml(rcept_no):
    if not re.fullmatch(r"\d{14}", str(rcept_no)):
        raise ValueError("접수번호 형식 오류")
    if not _by_asof(rcept_no):
        raise AfterAsOf(f"기준일({asof_date()}) 뒤인 {_iso(rcept_no[:8])}에 접수된 공시라 읽지 않았습니다.")
    p = os.path.join(CACHE, f"{rcept_no}.xml")
    if os.path.exists(p):
        return open(p, encoding="utf-8").read()
    body = _get("document.xml", rcept_no=rcept_no).content
    try:
        z = zipfile.ZipFile(io.BytesIO(body))
    except zipfile.BadZipFile:
        st = re.search(rb'"status"\s*:\s*"(\d+)"|<status>\s*(\d+)\s*</status>', body[:400])
        code = (st.group(1) or st.group(2)).decode() if st else "?"
        raise (NoFile if code == "014" else RuntimeError)("DART 하루 호출 한도(020)에 걸려 원문을 받지 못했습니다 — 내일 다시 하거나 여유 키를 넣으세요."
                                                          if code == "020" else f"DART가 원문 대신 오류 답을 보냈습니다 (status {code})") from None
    names = sorted(z.namelist(), key=lambda n: (len(n), n))
    raw = z.read(names[0])
    t = None
    for enc in ("utf-8", "cp949", "euc-kr"):
        try:
            t = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if t is None:
        t = raw.decode("utf-8", "replace")
    open(p, "w", encoding="utf-8").write(t)
    return t


def document_html(rcept_no):
    """DART 원문을 화면에 띄울 HTML로 바꾼다. 스크립트·이벤트 속성은 지운다."""
    x = document_xml(rcept_no)
    m = re.search(r"<BODY[^>]*>(.*)</BODY>", x, re.S | re.I)
    body = m.group(1) if m else x
    body = re.sub(r"<script.*?</script>", "", body, flags=re.S | re.I)
    body = re.sub(r"<(iframe|object|embed|link|meta)[^>]*>", "", body, flags=re.I)
    body = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", body, flags=re.I)
    body = re.sub(r"(href|src)\s*=\s*(\"\s*javascript:[^\"]*\"|'\s*javascript:[^']*')", "", body, flags=re.I)
    body = body.replace("&cr;", "<br>")
    body = re.sub(r"<(/?)(TE|TU)(\s[^>]*)?>", r"<\1td>", body)
    body = re.sub(r"\s(WIDTH|HEIGHT)\s*=\s*\"?\d+\"?", "", body, flags=re.I)
    body = re.sub(r"<(/?)TITLE(\s[^>]*)?>", r"<\1h3>", body)
    body = re.sub(r"<PGBRK[^>]*/?>", "<hr>", body)
    body = re.sub(r"</?(LIBRARY|SECTION-\d|TABLE-GROUP|COMPANY-NAME|DOCUMENT-NAME|FORMULA-VERSION|EXTRACTION|COVER[^>]*)>", "", body)
    title = re.search(r"<DOCUMENT-NAME[^>]*>(.*?)</DOCUMENT-NAME>", x, re.S)
    css = ("body{font:13px/1.65 'Noto Sans KR','Malgun Gothic',sans-serif;color:#3E4757;margin:14px;background:#FDFCF9}"
           "table{border-collapse:collapse;width:100%!important;margin:8px 0;table-layout:auto!important}"
           "td,th{border:1px solid #D3CEC4;padding:4px 6px;vertical-align:top;width:auto!important;white-space:normal!important}"
           "col{width:auto!important}"
           "h2,h3{color:#15233B}mark.ev{background:#FFE45C;color:#15233B;padding:0 1px;border-radius:2px;box-shadow:0 0 0 2px #F5B700}"
           "mark.lab{background:#FFF1B3;color:inherit}")
    t = (title.group(1).strip() if title else "")
    return (f"<!doctype html><html><head><meta charset='utf-8'><style>{css}</style></head><body>"
            f"<h2>{t}</h2>{body}</body></html>")


def plain(rcept_no):
    t = document_xml(rcept_no)
    t = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", t, flags=re.S | re.I)
    t = t.replace("&cr;", " ")
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    t = re.sub(r"\.xforms[^{}]*\{[^}]*\}", " ", t)
    return re.sub(r"\s+", " ", t)


_squashed, _sq_fail = {}, {}


def _sq(s):
    return re.sub(r"\s+", "", str(s or ""))


def _variants(text):
    t = _sq(text)
    out = [t]
    d = kdate(text)
    if d and re.fullmatch(r"[\d년월일.\-/()]+", t):
        y, m, dd = d.split("-")
        mi, di = int(m), int(dd)
        out += [f"{y}.{m}.{dd}", f"{y}.{mi}.{di}", f"{y}-{m}-{dd}", f"{y}년{mi}월{di}일", f"{y}년{m}월{dd}일",
                f"{y}/{m}/{dd}", f"{y}{m}{dd}"]
    v = num(text)
    if v is not None and re.fullmatch(r"[-\d,.%원주]+", t):
        if float(v).is_integer():
            out += [f"{int(v):,}", str(int(v))]
        else:
            out += [f"{v:,}", f"{v:g}", str(v)]
    return list(dict.fromkeys(x for x in out if x))


def locate_evidence(e):
    """근거를 원문에서 찾는다 (화면 형광펜과 같은 방식: 공백 무시, 항목명 뒤 6,000자 안 우선).
    → (찾음 여부, 원문에 있는 표기)"""
    rc = e.get("rcept_no")
    if not rc:
        return False, e.get("text")
    if rc not in _squashed:
        if time.time() - _sq_fail.get(rc, 0) < 120:
            return False, e.get("text")
        try:
            _squashed[rc] = _sq(plain(rc))
        except Exception:
            _sq_fail[rc] = time.time()
            return False, e.get("text")
    s = _squashed[rc]
    lab = _sq(e.get("label"))
    for v in _variants(e.get("text")):
        if lab:
            p = s.find(lab)
            while p >= 0:
                q = s.find(v, p + len(lab))
                if 0 <= q and q - p < 6000:
                    return True, v
                p = s.find(lab, p + 1)
        if v in s or (len(v) > 18 and v[:18] in s):
            return True, v
    return False, e.get("text")


PRICE_KEY = {"CB": "cv_prc", "BW": "ex_prc", "EB": "ex_prc"}
PERIOD_KEYS = {"CB": ("cvrqpd_bgd", "cvrqpd_edd"), "BW": ("expd_bgd", "expd_edd"), "EB": ("exrqpd_bgd", "exrqpd_edd")}
SHARES_KEY = {"CB": ("cvisstk_cnt", "cvisstk_tisstk_vs"), "BW": ("nstk_isstk_cnt", "nstk_isstk_tisstk_vs"),
              "EB": ("extg_stkcnt", "extg_tisstk_vs")}
LABEL = {"CB": ("전환가액", "전환청구기간"), "BW": ("행사가액", "권리행사기간"), "EB": ("교환가액", "교환청구기간")}


_DECIDE = {"CB": re.compile(r"전환사채권?\s*발행\s*결정"), "BW": re.compile(r"신주인수권부\s*사채권?\s*발행\s*결정"), "EB": re.compile(r"교환사채권?\s*발행\s*결정")}
_DOC_CODE = re.compile(r'<(T[DEUH])\b[^>]*\bA(?:CODE|UNIT)="([A-Z0-9_]+)"[^>]*>(.*?)</\1>', re.S)
_RAW_ALL = {"bd_tm": "SEQ_NO", "bd_knd": "PL_KND", "bd_fta": "DNM_SUM", "fdpp_fclt": "FND_USE1", "fdpp_bsninh": "FND_USE_SQ", "fdpp_op": "FND_USE2",
            "fdpp_dtrp": "FND_USE_RD", "fdpp_ocsa": "ANC_ACQ_PRC", "fdpp_etc": "FND_USE3", "bd_intr_ex": "PRFT_RATE", "bd_intr_sf": "LST_RTN_RT",
            "bd_mtd": "EXP_DT", "bdis_mthn": "ISSU_MTH", "sbd": "SBSC_DT", "pymd": "PYM_DT", "rpmcmp": "CHF_AGN", "grint": "WTY_ORG", "bddd": "DRC_DT"}
_RAW_KIND = {"CB": {"cv_rt": "EXE_RT", "cv_prc": "EXE_PRC", "cvisstk_knd": "STK_KND", "cvisstk_cnt": "STK_CNT", "cvisstk_tisstk_vs": "STK_RT",
                    "cvrqpd_bgd": "SB_BGN_DT", "cvrqpd_edd": "SB_END_DT", "act_mktprcfl_cvprc_lwtrsprc": "MIN_PRC"},
             "BW": {"ex_rt": "EXE_RT", "ex_prc": "EXE_PRC", "nstk_isstk_knd": "STK_KND", "nstk_isstk_cnt": "STK_CNT", "nstk_isstk_tisstk_vs": "STK_RT",
                    "expd_bgd": "SB_BGN_DT", "expd_edd": "SB_END_DT", "act_mktprcfl_cvprc_lwtrsprc": "MIN_PRC"},
             "EB": {"ex_rt": "EXE_RT", "ex_prc": "EXE_PRC", "extg": "STK_KND", "extg_stkcnt": "STK_CNT", "extg_tisstk_vs": "STK_RT",
                    "exrqpd_bgd": "SB_BGN_DT", "exrqpd_edd": "SB_END_DT"}}


def decision_raw(rcept_no, kind):
    """발행결정 원문의 꼬리표 붙은 칸 → 구조화 자료(cvbdIsDecsn 등)와 같은 모양. 구조화 자료는 최종 정정본만 줘서,
    발행 당시에 알 수 있던 판이 필요할 때 쓴다."""
    x, g = document_xml(rcept_no), {}
    for _, code, body in _DOC_CODE.findall(x):
        g.setdefault(code, re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", body.replace("&cr;", " ")))).strip())
    nm = re.search(r'<COMPANY-NAME[^>]*AREGCIK="(\d+)"[^>]*>(.*?)</COMPANY-NAME>', x, re.S)
    raw = {"rcept_no": rcept_no, "corp_code": nm and nm.group(1), "corp_name": nm and re.sub(r"<[^>]+>|\s+", " ", nm.group(2)).strip()}
    raw.update({k: g.get(c) for k, c in {**_RAW_ALL, **_RAW_KIND[kind]}.items()})
    return raw


def attach_only(title):
    """첨부만 고치거나 더한 공시('[첨부정정]…' · '[첨부추가]…')인가 — 본문은 앞 판 그대로이고, DART가 원문 파일을 주지 않는 일이 많다(status 014)."""
    return bool(re.match(r"\s*\[\s*첨부\s*(?:정정|추가)\s*\]", title or ""))


def _cb_list_asof(corp_code):
    """기준일까지 나온 CB·BW·EB 발행결정의 모든 판 (cb_list와 같은 모양, 최신순)."""
    rows, page = [], 1
    while True:
        j = _json("list.json", corp_code=corp_code, bgn_de="20150101", end_de=_today().strftime("%Y%m%d"), pblntf_ty="B", page_no=page, page_count=100)
        rows += j.get("list") or []
        if page >= min(int(j.get("total_page") or 1), 10):
            break
        page += 1
    out, skipped = Listing(), []
    for d in rows:
        for kind in (k for k, pat in _DECIDE.items() if pat.search(d["report_nm"]) and own(d["report_nm"]) and not attach_only(d["report_nm"])):
            try:
                raw = dict(decision_raw(d["rcept_no"], kind), corp_cls=None)
            except NoFile:
                skipped.append((d["rcept_no"], d["report_nm"].strip()))
                continue
            out.append({"kind": kind, "rcept_no": d["rcept_no"], "bd_tm": (raw.get("bd_tm") or "").strip(), "corp_cls": None, "bd_knd": raw.get("bd_knd"),
                        "bd_fta": raw.get("bd_fta"), "bddd": raw.get("bddd"), "price": raw.get(PRICE_KEY[kind]), "mtd": raw.get("bd_mtd"), "raw": raw})
    out.sort(key=lambda r: r["rcept_no"], reverse=True)
    out.skipped = skipped
    return out


def skip_note(items):
    """기준일 발행결정 목록에서 원문 파일이 없어 뺀 판이 있으면 알릴 글, 아니면 None."""
    s = getattr(items, "skipped", None)
    if not s:
        return None
    return (f"DART가 원문 파일을 주지 않아(status 014) 읽지 못한 발행결정 공시 {len(s)}건은 빼고 보았습니다: "
            + " · ".join(f"{_iso(rc[:8])} {t}" for rc, t in s[:5]) + (" 외" if len(s) > 5 else ""))


def cb_list(corp_code):
    if asof_date():
        return _cb_list_asof(corp_code)
    out = []
    for kind, path in (("CB", "cvbdIsDecsn.json"), ("BW", "bdwtIsDecsn.json"), ("EB", "exbdIsDecsn.json")):
        try:
            j = _json(path, corp_code=corp_code, bgn_de="20150101", end_de=dt.date.today().strftime("%Y%m%d"))
        except Exception as ex:
            if re.search(r":\s*0(?:20|10|11|12)\b|사용한도|인증키", str(ex)):
                n = len(api_keys())
                raise RuntimeError("DART 조회가 막혔습니다 — " + str(ex).split(": ", 1)[-1]
                                   + ((f" (여유 키까지 키 {n}개 모두. " if n > 1 else " (") + "하루 호출 한도는 자정에 풀립니다)"
                                      if "사용한도" in str(ex) else "")) from None
            raise RuntimeError(f"DART에서 {kind} 발행결정 목록을 받지 못했습니다 — {scrub(ex)}") from None
        for r in j.get("list", []) or []:
            out.append({"kind": kind, "rcept_no": r["rcept_no"], "bd_tm": (r.get("bd_tm") or "").strip(),
                        "corp_cls": r.get("corp_cls"),
                        "bd_knd": r.get("bd_knd"), "bd_fta": r.get("bd_fta"), "bddd": r.get("bddd"),
                        "price": r.get(PRICE_KEY[kind]), "mtd": r.get("bd_mtd"), "raw": r})
    out.sort(key=lambda r: r["rcept_no"], reverse=True)
    return out


def sections_at(p):
    """원문 평문을 Put 구간 / Call 구간으로 나눈다 → [(시작 위치, 구간)].
    'Put Option'·'조기상환청구권(Put Option)' 머리부터 다음 Call 머리(최대 3,500자)까지가 Put 구간이고, Call도 같다.
    '※ 세부내용은 ... 참고' 같은 안내 문장(소문자 option)은 머리로 보지 않는다."""
    heads = []
    for mm in re.finditer(r"Put Option|(?:조기상환\s*청구권|풋\s*옵션)\s*(?:\((?![^)]*Call)[^)]{0,20}\))?\s*에\s*관한"
                          r"|Put\s*option\s*에\s*관한\s*사항", p):
        heads.append((mm.start(), "put"))
    for mm in re.finditer(r"Call Option|(?:(?:매도|중도상환)\s*청구권|콜\s*옵션)\s*(?:\((?![^)]*Put)[^)]{0,20}\))?\s*에\s*관한"
                          r"|Call\s*option\s*에\s*관한\s*사항", p):
        heads.append((mm.start(), "call"))
    for kind, word in (("put", r"조기\s*상환\s*청구권"), ("call", r"(?:매도|중도상환)\s*청구권")):
        if any(k == kind for _, k in heads):
            continue
        for mm in re.finditer(word, p):
            cut = [x.end() for x in re.finditer(r"다\.\s|\.\s", p[max(0, mm.start() - 300):mm.start()])]
            q = max(0, mm.start() - 300) + cut[-1] if cut else mm.start()
            sent = re.split(r"다\.\s|\.\s", p[q:mm.end() + 300], maxsplit=1)[0]
            if kind == "put" and (re.search(r"발행\s*회사의?\s*조기\s*상환", sent) or not re.search(r"사채\s*권자|Put", sent, re.I)):
                continue
            heads.append((q, kind))
            break
    heads = [h for h in heads if not _no_option(re.split(r"(?<=다)\.\s|\.\s", p[h[0]:h[0] + 160], maxsplit=1)[0], h[1])]
    heads.sort()
    puts, calls = [], []
    for k, (pos, kind) in enumerate(heads):
        nxt = next((q for q, kd in heads[k + 1:] if kd != kind and q > pos + 30), None)
        end = min(nxt if nxt is not None else len(p), pos + 3500)
        same = _SUB_PUT if kind == "put" else _SUB_CALL
        for stop in re.finditer(r"\s(?:다|라)\.\s|\s\d{2}\.\s[가-힣]|\[발행회사의", p[pos + 20:end]):
            if re.match(r"\s(?:다|라)\.\s", stop.group(0)) and same.match(p, pos + 20 + stop.end()):
                continue
            end = pos + 20 + stop.start()
            break
        (puts if kind == "put" else calls).append((pos, p[pos:end]))
    return puts, calls


_NO_OPT = re.compile(r"(?:청구권|옵션|Op\w*on)\s*(?:\([^)]{0,20}\)|\))?\s*(?:등\s*옵션에\s*관한\s*사항)?\s*(?:은|는|이)\s*(?:해당\s*사항\s*)?없"
                     r"|에\s*관한\s*사항\s*(?:은|:)?\s*(?:해당\s*사항\s*없|없음|미해당)", re.I)
_BARE = r"\s*(?:\([^)]{0,20}\)|\))?\s*"
_CANNOT = {"put": re.compile(rf"(?:조기\s*상환\s*청구권|풋\s*옵션|Put\s*Option){_BARE}(?:(?:을|를|이|은)?\s*(?:행사\s*할\s*수\s*없|부여(?:되지|하지)\s*않)|및[^.]{{0,60}}?부여(?:되지|하지)\s*않)"
                              r"|중도\s*상환을?\s*요구할\s*수\s*없", re.I),
           "call": re.compile(rf"(?:매도\s*청구권|콜\s*옵션|Call\s*Option){_BARE}(?:을|를|이|은)?\s*(?:행사\s*할\s*수\s*없|(?:부여되지|부여하지|정하지)\s*않)", re.I)}
_CANNOT_YET = re.compile(r"까지|이전|동안|기간|초과|이내|한도|경우에는|경우\s*(?!에도)")


def _no_option(sent, kind):
    """그 문장이 '이 권리(put · call)는 없다'는 말인가."""
    return bool(_NO_OPT.search(sent) or (_CANNOT[kind].search(sent) and not _CANNOT_YET.search(sent)))


_PUT_KW = re.compile(r"조기\s*상환|Put|풋\s*옵션", re.I)
_CALL_KW = re.compile(r"매도\s*청구|매매\s*(?:일|대금|완결)|매수\s*(?:대금|일|청구)|중도\s*상환|콜\s*옵션|Call", re.I)


def table_runs(p):
    """원문 전체의 일정표 덩어리 → [(시작 위치, 'put'|'call'|None, 표)]. 종류는 표 바로 앞 200자 표머리에서 표에 가장 가까운
    옵션 낱말로 정한다 ('구분 조기상환 청구기간 조기상환일 조기상환율' → put, '매도청구권 행사기간 매매일 수익율' → call).
    구간 나누기로 표를 못 찾았을 때 쓴다 (표가 '※ 조기상환기일 및 조기상환율' 같은 소제목 아래나 머리에서 먼 곳에 있는 경우)."""
    rows = sorted([m for pat in (TABLE_ROW, TABLE_ROW_LOOSE, TABLE_ROW_WHOLE) for m in pat.finditer(p)], key=lambda m: m.start())
    groups, cur = [], []
    for m in rows:
        if cur and m.start() - cur[-1].end() > 250:
            groups.append(cur)
            cur = []
        cur.append(m)
    if cur:
        groups.append(cur)
    out = []
    for g in groups:
        s, e = g[0].start(), g[-1].end() + 5
        t = exercise_table(p[s:e])
        if len(t) < 2:
            t = exercise_table(p[s:e], loose=True)
        if len(t) < 2:
            continue
        head = p[max(0, s - 200):s]
        lp = max((m.end() for m in _PUT_KW.finditer(head)), default=-1)
        lc = max((m.end() for m in _CALL_KW.finditer(head)), default=-1)
        out.append((s, "put" if lp > lc else "call" if lc > lp else None, t))
    return out


_SUB_PUT = re.compile(r"[^.。]{0,12}?(?:조기\s*상환|Put|풋\s*옵션)")
_SUB_CALL = re.compile(r"[^.。]{0,12}?(?:매도\s*청구|중도\s*상환|Call|콜\s*옵션|매수\s*청구|매매\s*대금|매수\s*대금)")


def sections(p):
    puts, calls = sections_at(p)
    return [s for _, s in puts], [s for _, s in calls]


_BODY_HEAD = re.compile(r"금융위원회[^가-힣]{0,5}(?:한국거래소)?\s*귀\s*중")
_DROP_TAIL = r"(?:\s*\(\s*(?:Put|Call)\s*Option\s*\))?(?:\s*에\s*관한\s*사항)?(?:\s*(?:관련\s*)?(?:조항|내용))?\s*(?:삭제|소멸|폐지)(?![가-힣])"
_PUT_AFTER = re.compile(r"발행일\s*(?:의?\s*(?:다음\s*날|익일))?\s*(?:로부터|부터|이후)\s*(?:기산하여\s*)?(?:(?=\d)(?:(\d+)\s*년)?\s*(?:(\d+)\s*개월)?\s*(?:이|가)?\s*"
                        r"(?:되는|경과한|경과하는|경과된|지난)\s*날|매\s*(\d+)\s*개월\s*(?:이|에)?\s*(?:되는|해당되는|해당하는)\s*날)([^.]{0,220})")
_PUT_DROPPED = re.compile(r"(?:조기\s*상환\s*청구권|풋\s*옵션|Put\s*Option)" + _DROP_TAIL, re.I)
_CALL_DROPPED = re.compile(r"(?:매도\s*청구권|중도\s*상환\s*청구권|콜\s*옵션|Call\s*Option)" + _DROP_TAIL, re.I)


def quoted(word):
    """'…'라고 · '…'이라고 — 끝 글자의 받침에 맞춘다 (글 안의 빈칸은 하나로)."""
    w = re.sub(r"\s+", " ", word or "").strip()
    last = w[-1:] or " "
    return f"'{w}'" + ("이라고" if "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 else "라고")


TABLE_ROW = re.compile(rf"((?:\d+\s*차\s+)?(?:{DATE}[\s:]+){{1,3}}(?:[가-힣()]{{0,12}}의\s*)?)(\d{{2,3}}\.\d+)\s*%")
TABLE_ROW_LOOSE = re.compile(rf"(\d+\s*차\s+(?:{DATE}[\s:]+){{1,3}})(\d{{2,3}}\.\d+)(?![\d.])(?!\s*%)")
TABLE_ROW_WHOLE = re.compile(rf"(\d+\s*차\s+(?:{DATE}[\s:]+){{1,3}}(?:[가-힣()]{{0,12}}의\s*)?)(\d{{3}})\s*%")
_TABLE_LINE = re.compile(r"\d+\s*차\s+\d{4}[^%]{0,200}?%")


def _after_correction(sec, corrected):
    """정정 공시 본문에 '[정정 전] … [정정 후] …'가 함께 실리면(corrected) 구간 안 마지막 '정정 후' 뒤만
    (조기상환 일정이 두 번 섞이지 않게 — '정정 전' 표시는 구간 바로 앞에 있을 수도 있다)."""
    ms = list(re.finditer(r"정\s*정\s*후", sec)) if corrected else []
    if ms and re.search(r"\d{4}\s*[-.년]", sec[ms[-1].end():]):
        return sec[ms[-1].end():]
    return sec


def exercise_table(sec, loose=False):
    """행사 일정표 → [(지급일, 상환율, 원문)]. 아래 형식을 모두 읽는다.
      '1차 2025-12-13 2025-12-29 2026-01-12 102.3532%'   (청구기간 → 지급일 순)
      '2030-10-27 2030-08-28 2030-09-27 100.0000%'       (지급일 → 청구기간 순)
      '2023-11-26 : 권면금액의 100.0000%'
    loose: 수익률에 '%'가 없는 'N차 …' 줄 (부르는 쪽에서 '%' 표가 없을 때만, 2줄 이상일 때만 쓴다).
    청구기간은 지급일보다 앞서므로 한 줄에서 가장 늦은 날짜를 지급일로 본다."""
    rows = []
    sec = re.sub(r"(?<![\d,.])(\d{3})\s+(\d)(?=\s*[-.]\s*\d{1,2}\s*[-.]\s*\d)", r"\1\2", sec)
    found = list((TABLE_ROW_LOOSE if loose else TABLE_ROW).finditer(sec))
    whole = [] if loose else list(TABLE_ROW_WHOLE.finditer(sec))
    for mm in found + (whole if len(found) + len(whole) >= 2 else []):
        ds = [kdate(x) for x in re.findall(DATE, mm.group(1))]
        ds = [d for d in ds if d]
        rate = float(mm.group(mm.lastindex))
        if not ds or not (90 <= rate <= 250) or (mm.re is TABLE_ROW_WHOLE and max(ds) not in (ds[0], ds[-1])):
            continue
        rows.append((max(ds), rate / 100, mm.group(0).strip()))
    seen, out = set(), []
    for r in sorted(rows):
        if r[0] not in seen:
            seen.add(r[0])
            out.append(r)
    return out if len(out) >= 1 else []


RATE_RE = re.compile(r"((?:(?:\d+\s*개월|분기)\s*(?:단위|마다)\s*)?(?:연\s*)?(?:복리|단리)?\s*(?:연\s*)?\d+(?:\.\d+)?\s*%"
                     r"(?:\s*\((?:연)?\s*(?:복리|단리)\))?(?:\s*\(\s*(?:\d+\s*개월|분기)\s*단위[^)]{0,8}\))?)")


_REDEM = (r"만기일에[^.]{0,80}?(\d{2,3}{d})\s*%", r"원금상환방법[^.]{0,160}?(\d{2,3}{d})\s*%")


def redem_match(p):
    """원금상환방법의 만기 상환율 문구. 소수점 있는 값('106.1678%')을 먼저 찾고, 없으면 정수('원금의 100%')를 90~200%에서만.
    (예전엔 소수점만 찾아서 '전자등록금액의 100%'를 놓치고 연복리로 계산 — 이자 있는 회차는 99.87%처럼 어긋났다)"""
    for d in (r"\.\d+", ""):
        for pat in _REDEM:
            m = re.search(pat.replace("{d}", d), p)
            if m and (d or 90 <= int(m.group(1)) <= 200):
                return m
    return None


def rate_text(sec):
    """'3개월 단위 연복리 2.0%' · '연 2.0%(연복리)' 같은 이율 문구 (복리·단리·'연 x%' 표시가 있는 첫 문구)"""
    for m in RATE_RE.finditer(sec):
        t = m.group(1).strip()
        if re.search(r"복리|단리|연\s*\d", t):
            return t
    return None


_OPT_RATE = re.compile(r"(\s*\d+(?:\.\d+)?\s*%\s*의?\s*(?:금리|이자율|이율)\s*(?:를|을)?\s*(?:\d+\s*개월|분기)\s*(?:단위|마다)\s*(?:연\s*)?(?:복리|단리)"
                       r"|(?:(?:\d+\s*개월|분기)\s*(?:(?:단위|마다)\s*|(?=(?:연\s*)?(?:복리|단리))))?(?:연\s*)?(?:복리|단리)?\s*(?:연\s*)?[\[［]?\s*\d+(?:\.\d+)?\s*%\s*[\]］]?"
                       r"(?:\s*\((?:연)?\s*(?:복리|단리)\))?(?:\s*\(\s*(?:\d+\s*개월|분기)\s*(?:단위|복리|단리)[^)]{0,8}\))?)")
_LATE = re.compile(r"연체|지연\s*(?:이자|배상|손해)|지체|지급하지\s*(?:아니|않)\S{0,3}\s*(?:경우|때)|실제[^.]{0,20}지급하는\s*날|기한\s*의?\s*이익")


def option_rate(sec):
    """Put · Call 조항의 이율 문구 — 일정표의 상환율(102.35%)과 늦게 줄 때 무는 이자는 빼고 찾는다."""
    s, good, late = _TABLE_LINE.sub(" ", sec), [], set()
    for m in _OPT_RATE.finditer(s):
        t = m.group(1).strip()
        if not re.search(r"복리|단리|연\s*[\[［]?\s*\d", t):
            continue
        a = max(0, m.start() - 300)
        cut = [x.end() for x in re.finditer(r"다\.|\.\s", s[a:m.start()])]
        said, y = s[a + (cut[-1] if cut else 0):m.start()], parse_rate(t)[0]
        if _LATE.search(said) or re.match(r"[^,.]{0,24}?(?:연체|지연)", s[m.end():]):
            late.add(y)
        else:
            good.append((t, y, bool(re.search(r"상환|매매|매도|매수|수익률|가산|YT[PC]", said + s[m.end():m.end() + 12]))))
    return next((t for t, y, own_ in good if own_ or y not in late), None)


_DEAL = re.compile(r"(?:매매|매도|매수)\s*(?:금액|대금|가격|가액)\s*(?:은|는|:|：)")


def deal_rate(p):
    """'마. 매매금액: … 연 2.5%의 이율을 적용한 금액' — 조항을 나누다 잘려 나간 뒤쪽 문장에 적힌 매도청구 이율 (구간에서 못 찾았을 때만 쓴다)."""
    return next((t for m in _DEAL.finditer(p) if (t := option_rate(re.split(r"다\.", p[m.start():m.start() + 400], maxsplit=1)[0]))), None)


def table_rate(tab, issue):
    """일정표의 상환율에서 거꾸로 센 연복리 이율 — 첫 줄과 마지막 줄이 같은 이율(0.25%p 안)일 때만. 한 이율로 셀 수 없으면 None."""
    if not tab or not issue:
        return None
    years = lambda d: (dt.date.fromisoformat(d) - dt.date.fromisoformat(issue)).days / 365
    ys = [r ** (1 / years(d)) - 1 for d, r, *_ in (tab[0], tab[-1]) if years(d) > 0]
    return ys[0] if len(ys) == 2 and abs(ys[0] - ys[1]) <= 0.0025 else None


def parse_rate(t):
    """이율 문구 → (명목 연이율, 복리 방식, 복리 단위 개월, 메모).
    복리 방식은 Temp 목록(분복리·연복리·단리·고정율)으로 맞춘다: 3개월 단위 복리 → '분복리'."""
    y = num(re.sub(r"\d+\s*개월", "", t)) / 100
    comp = "단리" if "단리" in t else "연복리"
    mm = re.search(r"(\d+)\s*개월", t)
    months = int(mm.group(1)) if mm else (3 if "분기" in t else 12)
    note = None
    if comp == "연복리" and months == 3:
        comp = "분복리"
        note = f"계약은 3개월 단위 복리 {y:.2%} → Temp '분복리'. 상환율 표가 있으면 표 값을 그대로 씁니다."
    elif comp == "연복리" and months != 12:
        eff = (1 + y * months / 12) ** (12 / months) - 1
        note = f"계약은 {months}개월 단위 복리 {y:.2%} (연 환산 {eff:.4%}) — Temp 목록에 없어 연복리로 두었습니다. 상환율 표가 있으면 표 값을 씁니다."
    if "복리" not in t and "단리" not in t:
        note = "복리·단리 표시 없음 → 연복리(기본값)"
    return y, comp, months, note


def parse_cb(raw, kind="CB", text=None):
    """발행결정 API 값 + 원문 파싱 → Temp DW 입력 필드 {키: {value, evidence, note, conf}}
    text를 주면 공시 원문을 받아 오지 않고 그 글을 원문으로 읽는다 (같은 규칙으로 다른 문서를 읽을 때)."""
    rc = raw["rcept_no"]
    f = {}
    lab_price, lab_period = LABEL[kind]

    def put(key, value, evid=None, note=None, conf="high"):
        f[key] = {"value": value, "evidence": [evid] if evid else [], "note": note, "conf": conf}

    put("회차", (raw.get("bd_tm") or "").strip(), ev(rc, "회차", (raw.get("bd_tm") or "").strip()))
    put("발행총액", num(raw.get("bd_fta")), ev(rc, "권면", raw.get("bd_fta") or ""))
    put("잔여총액", num(raw.get("bd_fta")), ev(rc, "권면", raw.get("bd_fta") or ""),
        note="발행 당시 금액입니다. 이후 전환·상환·취득 공시를 확인해 평가기준일 잔액으로 바꿉니다.", conf="mid")
    put("표면이자율", (num(raw.get("bd_intr_ex")) or 0) / 100, ev(rc, "표면이자율", raw.get("bd_intr_ex") or ""))
    put("만기이자율", (num(raw.get("bd_intr_sf")) or 0) / 100, ev(rc, "만기이자율", raw.get("bd_intr_sf") or ""))
    put("만기일", kdate(raw.get("bd_mtd")), ev(rc, "사채만기일", raw.get("bd_mtd") or ""))
    put("발행일", kdate(raw.get("pymd")) or kdate(raw.get("sbd")), ev(rc, "납입일", raw.get("pymd") or ""))
    pk = PRICE_KEY[kind]
    put("최초전환가격", num(raw.get(pk)), ev(rc, lab_price, raw.get(pk) or ""))
    put("현조정행사가격", num(raw.get(pk)), ev(rc, lab_price, raw.get(pk) or ""),
        note="발행 당시 가액입니다. 이후 조정 공시가 있으면 그 값으로 바꿉니다.", conf="mid")
    sk, ek = PERIOD_KEYS[kind]
    put("전환초일", kdate(raw.get(sk)), ev(rc, "시작일", raw.get(sk) or ""))
    put("전환말일", kdate(raw.get(ek)), ev(rc, "종료일", raw.get(ek) or ""))
    put("사모여부", "사모" if "사모" in (raw.get("bdis_mthn") or "") else "공모", ev(rc, "사채발행방법", raw.get("bdis_mthn") or ""))
    nk, rk = SHARES_KEY[kind]
    put("전환주식수", num(raw.get(nk)), ev(rc, "주식수", raw.get(nk) or ""), conf="high")
    put("주식총수대비", (num(raw.get(rk)) or 0) / 100, ev(rc, "주식총수", raw.get(rk) or ""), conf="high")
    put("연간이자지급횟수", 1, None, note="표면이자가 없거나 지급 주기 표시가 없으면 1 (Temp 기준)", conf="mid")

    try:
        p = plain(rc) if text is None else text
    except Exception as ex:
        f["_doc_error"] = {"value": str(ex)}
        return f

    if (f["표면이자율"]["value"] or 0) > 0:
        m = re.search(r"매\s*(\d+)\s*개월\s*마다[^.]{0,40}이자", p) or re.search(r"이자[^.]{0,60}?매\s*(\d+)\s*개월", p)
        if m:
            put("연간이자지급횟수", 12 / int(m.group(1)), ev(rc, "이자지급방법", m.group(0)[:60]))

    m = redem_match(p)
    skip_note = None
    if m and "." not in m.group(1):
        c_, y_ = f["표면이자율"]["value"] or 0, f["만기이자율"]["value"] or 0
        if abs(y_ - c_) > 1e-9 or re.search(r"각각|더한|가산", p[m.start():m.end() + 60]):
            skip_note = (f"원문에 '전자등록금액의 {m.group(1)}%' 문구가 있지만 만기보장수익률({y_:.2%})이 표면이자율({c_:.2%})과 다르거나 "
                         "'수익률을 더한 금액'이라 원금만 뜻하는 것으로 보고 연복리로 계산했습니다. 원문의 만기 상환 금액을 확인하세요.")
            m = None
    if m:
        ratio = float(m.group(1)) / 100
        put("상환활증방식", "고정율", ev(rc, "원금상환방법", m.group(1) + "%"),
            note=f"계약상 만기 상환율 {m.group(1)}%를 그대로 씁니다 (Temp AL=고정율, AM=상환율).")
        put("RedemR", ratio, ev(rc, "원금상환방법", m.group(1) + "%"))
    else:
        put("상환활증방식", "연복리", None, note=skip_note or "만기 상환율 표시 없음 → 연복리(기본값)", conf="mid")
        put("RedemR", None, None)

    puts_at, calls_at = sections_at(p)
    fixed = bool(re.search(r"정\s*정\s*전", p) and re.search(r"정\s*정\s*후", p))
    b0 = 0
    if fixed:
        hb = list(_BODY_HEAD.finditer(p))
        b0 = hb[-1].start() if hb else 0
    puts, calls = [s for _, s in puts_at], [s for _, s in calls_at]
    bputs = [s for q, s in puts_at if q >= b0] if fixed else puts
    bcalls = [s for q, s in calls_at if q >= b0] if fixed else calls

    def latest(sec):
        return _after_correction(sec, fixed)

    def table(sec, loose=False):
        cut = latest(sec)
        t = (exercise_table(cut, loose) if cut is not sec else []) or exercise_table(sec, loose)
        return t if (not loose or len(t) >= 2) else []

    def pick_table(secs, with_sec=False):
        order = sorted(secs, key=len, reverse=True)
        for loose in (False, True):
            for sec in order:
                t = table(sec, loose)
                if t:
                    return (t, sec) if with_sec else t
        return ([], None) if with_sec else []

    def first_rule(secs, pat, with_sec=False, bad=None):
        for sec in secs:
            for s in ((latest(sec), sec) if fixed else (sec,)):
                for mm_ in re.finditer(pat, s):
                    if bad and re.search(bad, s[max(0, mm_.start() - 80):mm_.start()]):
                        continue
                    return (mm_, sec) if with_sec else mm_
        return (None, None) if with_sec else None

    runs = []

    def run_table(kind_, lo=None, hi=None):
        if not runs:
            runs.append(table_runs(p))
        lo = lo or f["발행일"]["value"]
        hi = hi or f["만기일"]["value"]
        pad = lambda d, k: (dt.date.fromisoformat(d) + dt.timedelta(days=k)).isoformat()
        ok = [(s, t) for s, kd, t in runs[0] if kd == kind_
              and (not lo or t[0][0] >= pad(lo, -31)) and (not hi or t[-1][0] <= pad(hi, 31))]
        cand = ([x for x in ok if x[0] >= b0] if fixed else []) or ok
        return max(cand, key=lambda x: len(x[1]))[1] if cand else []

    def put_after(secs):
        """날짜 없이 '발행일로부터 N년이 되는 날'로만 적힌 시작일 → (시작일, 주기 개월·모르면 None, 원문 글, 원문에 날짜가 있나) 또는 None."""
        d0, d1 = f["발행일"]["value"], f["만기일"]["value"]
        for sec in secs if d0 and d1 else []:
            for s in ((latest(sec), sec) if fixed else (sec,)):
                for q in _PUT_AFTER.finditer(s):
                    y, n, each, tail = q.groups()
                    if not re.search(r"상환", tail) or re.match(r"\s*까지", tail) or re.search(r"전환\s*청구|전환권\s*(?:을|은|의|행사)|매도\s*청구|교환\s*청구", s[max(0, q.start() - 60):q.start()] + tail[:60]):
                        continue
                    every = re.search(r"매\s*(\d+)\s*개월", tail[:90])
                    wrote = re.match(rf"\s*(?:\(|인\s*)?\s*{DATE}", tail)
                    start = kdate(wrote.group(1)) if wrote else add_months(d0, int(each) if each else int(y or 0) * 12 + int(n or 0))
                    if start and d0 < start < d1:
                        return start, int(each) if each else int(every.group(1)) if every else None, (q.group(0)[:q.start(4) - q.start()] + tail[:60]).strip(), bool(wrote)
        return None

    put_rule = rf"{DATE}[^.]{{0,40}}?이후\s*매\s*(\d+)\s*개월"
    ptab = pick_table(bputs)
    m = first_rule(bputs, put_rule)
    put_cut = None
    if fixed and not ptab and not m:
        put_cut = _PUT_DROPPED.search(p[:b0])
        if not put_cut:
            ptab = pick_table(puts)
            m = first_rule(puts, put_rule)
    if not ptab and not put_cut and (puts or re.search(r"조기\s*상환", p)):
        ptab = run_table("put")
    if put_cut:
        why = ("정정 공시에 " + quoted(put_cut.group(0)) + " 적혀 있고 정정 후 본문에 조기상환 조항이 없어 Put을 넣지 않았습니다. "
               "정정 전 조건(Put)이 평가에 남아 있지 않은지 원문을 확인하세요.")
        put("Put삭제", True, ev(rc, "정정사유", put_cut.group(0)), note=why, conf="mid")
        put("Put초일", None, ev(rc, "정정사유", put_cut.group(0)), note=why, conf="mid")
    elif ptab:
        lab = "조기상환율"
        put("Put초일", ptab[0][0], ev(rc, lab, ptab[0][2]))
        put("Put말일", ptab[-1][0], ev(rc, lab, ptab[-1][2]))
        close = [b for a, b in zip(ptab, ptab[1:]) if months_between(a[0], b[0]) < 0.6]
        put("Put일정", [[d, r] for d, r, _ in ptab], ev(rc, lab, ptab[0][2]),
            note=f"공시의 조기상환 일정표 {len(ptab)}회 (지급일·상환율)를 그대로 씁니다."
                 + (f" ⚠ 앞 날짜와 한 달도 안 떨어졌거나 거꾸로 가는 날({close[0][0]} 등)이 있어 정정 전·후 표가 섞였을 수 있습니다"
                    " — 원문과 대조하세요." if close else ""),
            conf="mid" if close else "high")
        gap = months_between(ptab[0][0], ptab[1][0]) if len(ptab) > 1 else None
        if m:
            put("Put연회수", 12 / int(m.group(2)), ev(rc, "Put Option", m.group(0)[:80]))
        elif gap and round(gap) >= 1:
            put("Put연회수", 12 / round(gap), None, note=f"일정표 간격 {round(gap)}개월", conf="mid")
    elif m:
        put("Put초일", kdate(m.group(1)), ev(rc, "Put Option", m.group(0)[:80]))
        put("Put연회수", 12 / int(m.group(2)), ev(rc, "Put Option", m.group(0)[:80]))
        last, d = None, f["Put초일"]["value"]
        step = int(m.group(2))
        while d and f["만기일"]["value"] and d < f["만기일"]["value"]:
            last, d = d, add_months(d, step)
        put("Put말일", last, None, note="Put 초일부터 주기대로 셌을 때 만기 전 마지막 날(자동 계산). 원문과 대조하세요.", conf="mid")
    elif puts and (found := put_after(bputs) or (put_after(puts) if fixed else None)):
        start, every, said, wrote = found
        if wrote:
            put("Put초일", start, ev(rc, "Put Option", said))
        else:
            put("Put초일", start, ev(rc, "Put Option", said), conf="mid",
                note=f"원문에 날짜 없이 {quoted(said[:60])} 적혀 있어 발행일({f['발행일']['value']})에서 세었습니다. 하루 이틀 다를 수 있으니 원문과 대조하세요.")
        if every:
            put("Put연회수", 12 / every, ev(rc, "Put Option", said))
        last, d = None, start
        while d < f["만기일"]["value"]:
            last, d = d, add_months(d, every or 1)
        put("Put말일", last, None, note="Put 초일부터 주기대로 셌을 때 만기 전 마지막 날(자동 계산). 원문과 대조하세요.", conf="mid")
    elif puts:
        put("Put초일", None, None, note="조기상환 조항은 있는데 시작일을 찾지 못했습니다. 원문을 확인하세요.", conf="low")
    if "Put연회수" not in f and puts and not put_cut:
        put("Put연회수", 12, None, note="주기 표시 없음 → 12 (Temp 기준)", conf="low")

    t = None
    for sec in [] if put_cut else sorted(bputs, key=len, reverse=True) + (sorted(puts, key=len, reverse=True) if fixed else []):
        for s in ((latest(sec), sec) if fixed else (sec,)):
            t = option_rate(s)
            if t:
                break
        if t:
            break
    if t:
        y, comp, months, note = parse_rate(t)
        put("YTP", y, ev(rc, "조기상환", t), note=note)
        put("YTP복리", comp, ev(rc, "조기상환", t), note=note)
    elif puts and not put_cut:
        mi = f["만기이자율"]["value"]
        note = "조기상환수익률 문구가 없어 만기이자율(명목)과 같다고 두었습니다."
        if ptab and f["발행일"]["value"]:
            tau = months_between(f["발행일"]["value"], ptab[-1][0]) / 12
            if tau > 0:
                note += f" 일정표 마지막 상환율 {ptab[-1][1]:.4%}에서 역산한 연복리 수익률은 {ptab[-1][1] ** (1 / tau) - 1:.4%}입니다."
        put("YTP", mi, None, note=note, conf="mid" if ptab else "low")
        put("YTP복리", "연복리", None, note="복리·단리 표시 없음 → 연복리(기본값)", conf="mid" if ptab else "low")

    call_cut = None
    if fixed and calls and not bcalls and not any(mm_.start() >= b0 for mm_ in re.finditer(r"Call Option|매도청구권에\s*관한", p)):
        call_cut = _CALL_DROPPED.search(p[:b0])
    if call_cut:
        why = ("정정 공시에 " + quoted(call_cut.group(0)) + " 적혀 있고 정정 후 본문에 매도청구권 조항이 없어 Call을 넣지 않았습니다. "
               "정정 전 조건(Call)이 평가에 남아 있지 않은지 원문을 확인하세요.")
        put("Call삭제", True, ev(rc, "정정사유", call_cut.group(0)), note=why, conf="mid")
        put("Call초일", None, ev(rc, "정정사유", call_cut.group(0)), note=why, conf="mid")
        put("Call한도", 0, None, note="정정으로 Call 조항 없음 → 0", conf="mid")
    elif calls:
        heads_c = [mm_.start() for mm_ in re.finditer(r"Call Option|매도청구권에\s*관한", p)]
        r1 = rf"{DATE}\s*\)?\s*(?:으로|로)?\s*(?:부터|~)\s*{DATE}\s*까지"
        r2 = rf"{DATE}\s*\)?\s*(?:으로|로)?\s*부터[^.]{{0,40}}?{DATE}[^.]{{0,60}}?까지"

        def call_dates(secs, qs):
            ct, ts = pick_table(secs, with_sec=True)
            order = sorted(secs, key=len, reverse=True) + [p[q:q + 2500] for q in qs]
            not_call = r"전환\s*청구|교환\s*청구|전환\s*기간|교환\s*기간|신주인수권\s*행사\s*기간|마지막"
            mr, ms = first_rule(order, r1, with_sec=True, bad=not_call)
            if not mr:
                mr, ms = first_rule(order, r2, with_sec=True, bad=not_call)
            if not mr:
                mr, ms = first_rule(order, rf"{DATE}\s*\)?\s*(?:으로|로)?\s*부터[^.]{{0,40}}?까지\s*\(?\s*{DATE}",
                                    with_sec=True, bad=not_call)
            return ct, ts, mr, (ms if ms in secs else None)

        body = fixed
        heads_b = [q for q in heads_c if q >= b0] if fixed else heads_c
        ctab, tsec, mm, msec = call_dates(bcalls, heads_b)
        if fixed and not ctab and not mm:
            body, heads_b = False, heads_c
            ctab, tsec, mm, msec = call_dates(calls, heads_c)
        if not ctab:
            ctab = run_table("call")
        cwins = [p[q:q + 2500] for q in heads_b]
        cands = ([x for x in (tsec, msec) if x] + sorted(bcalls, key=len, reverse=True)) if body else []
        cands.append(max(calls, key=len))
        cs = cands[0]
        csl = latest(cs)

        def find_in(fn):
            for c in cands:
                for s in ((latest(c), c) if fixed else (c,)):
                    r = fn(s)
                    if r:
                        return r
            return None
        m = re.search(DATE, csl) or re.search(DATE, cs)
        if ctab:
            put("Call초일", ctab[0][0], ev(rc, "매도청구권", ctab[0][2]))
            put("Call말일", ctab[-1][0], ev(rc, "매도청구권", ctab[-1][2]))
            put("Call일정", [[d, r] for d, r, _ in ctab], ev(rc, "매도청구권", ctab[0][2]),
                note=f"공시의 매도청구 일정표 {len(ctab)}회 (매매일·상환율)를 그대로 씁니다.")
        elif mm:
            put("Call초일", kdate(mm.group(1)), ev(rc, "Call Option", mm.group(1)))
            put("Call말일", kdate(mm.group(2)), ev(rc, "Call Option", mm.group(2)))
        elif m:
            put("Call초일", kdate(m.group(1)), ev(rc, "Call Option", m.group(1)))
            put("Call말일", kdate(m.group(1)), ev(rc, "Call Option", m.group(1)), note="행사일이 하루로 보입니다.", conf="mid")
        else:
            put("Call초일", None, None, note="매도청구권(Call) 조항은 있는데 행사 시작일을 찾지 못했습니다 "
                                            "('발행일로부터 N개월이 되는 날' 등). 원문을 확인하세요.", conf="low")
        mf = re.search(r"매\s*(\d+)\s*개월", csl) or re.search(r"매\s*(\d+)\s*개월", cs)
        cgap = round(months_between(ctab[0][0], ctab[1][0])) if len(ctab) > 1 else 0
        if mf and int(mf.group(1)) > 0:
            put("Call연회수", 12 / int(mf.group(1)), ev(rc, "Call Option", mf.group(0)))
        elif cgap >= 1:
            put("Call연회수", 12 / cgap, None, note=f"일정표 간격 {cgap}개월로 계산", conf="mid")
        else:
            put("Call연회수", 12, None, note="주기 표시 없음 → 12 (Temp 기준)", conf="low")
        t = find_in(option_rate) or (deal_rate(p[b0:]) if fixed else None) or (deal_rate(p[heads_c[0]:]) if heads_c else None)
        if t:
            y, comp, months, note = parse_rate(t)
            put("YTC", y, ev(rc, "매매가액", t), note=note)
            put("YTC복리", comp, ev(rc, "매매가액", t), note=note)
        elif (y := table_rate(ctab, f["발행일"]["value"])) is not None:
            note = f"이율 문구가 없어 일정표의 상환율({ctab[0][0]} {ctab[0][1]:.4%})에서 거꾸로 센 연복리입니다. 원문과 대조하세요."
            put("YTC", y, ev(rc, "매도청구권", ctab[0][2]), note=note, conf="mid")
            put("YTC복리", "연복리", None, note=note, conf="mid")
        else:
            put("YTC", 0, None, note="매도청구 이율 문구가 없습니다 (내용 없으면 0).", conf="low")
            put("YTC복리", "연복리", None, conf="low")
        lim = None
        for sec in (bcalls if body else calls) + cwins + ((calls + [p[q:q + 2500] for q in heads_c]) if body else []):
            sec = re.sub(r"(\d+)\.\s+(\d+)(?=\s*%)", r"\1.\2", sec)
            m2 = (re.search(r"\(\s*Call\s*Option\s*(\d+(?:\.\d+)?)\s*%\s*\)", sec)
                  or re.search(r"(?:권면|전자등록)\s*(?:총액|금액)의\s*(\d+(?:\.\d+)?)\s*%\s*(?:를|을)?\s*(?:초과|한도)", sec)
                  or re.search(r"(?:본\s*사채|사채)의\s*(\d+(?:\.\d+)?)\s*%\s*(?:를|을)\s*초과하여", sec)
                  or re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:를|을)?\s*(?:초과하여|한도로|범위\s*내)", sec))
            if m2:
                lim = m2
                break
        if not lim:
            for sec in (bcalls if body else calls) + cwins + ((calls + [p[q:q + 2500] for q in heads_c]) if body else []):
                sec = re.sub(r"(\d+)\.\s+(\d+)(?=\s*%)", r"\1.\2", sec)
                m2 = re.search(r"(?:원금|권면|전자등록|발행가액|사채)[^.%]{0,40}?(\d+(?:\.\d+)?)\s*%\s*(?:를|을)?\s*(?:초과하지|넘지|이내|이하|에\s*해당하는\s*금액[^.]{0,30}?(?:매도|매수))", sec)
                if m2 and 0 < float(m2.group(1)) <= 100:
                    lim = m2
                    break
        size = None
        if not lim:
            m3 = re.search(r"취득\s*규모\s*[:：]?\s*(?:최대\s*)?(?:금\s*)?([\d,]{9,})\s*원", p)
            tot = num(raw.get("bd_fta"))
            if m3 and tot and 0 < float(m3.group(1).replace(",", "")) <= tot:
                size = (m3, float(m3.group(1).replace(",", "")) / tot)
        if lim:
            put("Call한도", float(lim.group(1)) / 100, ev(rc, "Call Option", lim.group(0)))
        elif size:
            put("Call한도", size[1], ev(rc, "취득규모", size[0].group(0)), note="‘취득규모 최대 금액’ ÷ 발행총액", conf="mid")
        else:
            put("Call한도", 1.0, None, note="한도 비율 표시 없음 → 100% (Temp 기준)", conf="low")
        third = find_in(lambda s: re.search(r"발행회사가\s*지정하는\s*(?:자|제3자)", s))
        if third:
            put("Call3자배정", "Y", ev(rc, "매도청구권", third.group(0)))
        else:
            put("Call3자배정", "N", None, note='"발행회사가 지정하는 자" 문구 없음 → N (추정)', conf="mid")
        sub = re.search(r"[^.。\n]{0,40}후순위[^.。\n]{0,20}", cs)
        if sub:
            put("Call순위", "후순위", ev(rc, "매도청구권", sub.group(0).strip()))
        else:
            put("Call순위", "선순위", None, note='"후순위" 표현 없음 → 선순위 (Temp 기준, 추정)', conf="mid")
    else:
        put("Call초일", None, None, note="매도청구권(Call) 조항을 찾지 못했습니다 → Call 없음으로 둡니다. 원문을 확인하세요.", conf="mid")
        put("Call한도", 0, None, note="Call 조항 없음 → 0", conf="mid")

    floor_api = raw.get("act_mktprcfl_cvprc_lwtrsprc")
    floor_doc = re.search(r"최저\s*조정\s*가액\s*\(원\)\s*([\d,]{2,})", p)
    none_doc = re.search(r"시가\s*하락에\s*따른\s*(?:전환|행사|교환)?\s*(?:가격|가액)?\s*조정\s*:?\s*없음", p)
    refix_m = re.search(r"매\s*(\d+)\s*개월\s*(?:마다|이\s*되는\s*날|에\s*해당하는\s*날)[^.]{0,60}?(?:전환|행사|교환)\s*(?:가격|가액)\s*조정일"
                        r"|매\s*(\d+)\s*개월\s*(?:경과일|이\s*경과한\s*날)?[^.]{0,90}?마다[^.]{0,30}?(?:전환|행사|교환)\s*가(?:격|액)?(?:을|를)?\s*조정"
                        r"|(?:전환|행사|교환)\s*가(?:격|액)?\s*[\"“”']?\s*조정일\s*[\"“”']?\s*전일을\s*기산일", p)
    deny_m = re.search(r"시가\s*(?:의\s*)?(?:하락|변동)(?:\s*(?:또는|및)\s*상승)?에\s*따른\s*(?:전환|행사|교환)?\s*(?:가격|가액)?\s*의?\s*"
                       r"조정(?:은|을)?\s*(?:없|하지\s*않)", p)
    has_floor = bool((floor_api and num(floor_api)) or floor_doc)
    if (has_floor or refix_m) and not none_doc and not deny_m:
        put("상하향조정", "하", ev(rc, "전환가액 조정", refix_m.group(0)[:40]) if refix_m else None)
        seg = p[refix_m.start():refix_m.start() + 2500] if refix_m else ""
        up = seg and re.search(
            r"(?:높은|상회하는)\s*경우에는?\s*[^.]{0,40}?(?:을|를)\s*새로운\s*(?:전환|행사|교환)\s*가(?:액|격)"
            r"|(?:전환|행사|교환)가(?:액|격)을\s*상향\s*조정하는\s*경우"
            r"|(?:높은|상회하는)\s*경우[^.]{0,80}상향"
            r"|조정\s*후\s*(?:전환|행사|교환)\s*가(?:액|격)은\s*최초\s*(?:전환|행사|교환)\s*가(?:액|격)", seg)
        if up:
            put("상하향조정", "상하", ev(rc, "전환가액 조정", up.group(0)[:60]),
                note="시가가 오르면 다시 올리는(상향) 조정 조항이 있습니다 — Temp 입력례 '상하' (최초 전환가까지).")
        mf = re.search(r"매\s*(\d+)\s*개월", refix_m.group(0)) if refix_m else None
        if not mf and refix_m:
            mf = re.search(r"매\s*(\d+)\s*개월", p[max(0, refix_m.start() - 300):refix_m.start()])
        if not mf and refix_m:
            mf = re.search(r"매\s*(\d+)\s*개월\s*(?:마다|이\s*되는\s*날|에\s*해당하는\s*날)", p[max(0, refix_m.start() - 200):refix_m.end() + 80])
        if mf:
            put("전환가조정연회수", 12 / int(mf.group(1)), ev(rc, "전환가격 조정일", mf.group(0)))
            if f["발행일"]["value"]:
                put("전환가격조정시작일", add_months(f["발행일"]["value"], int(mf.group(1))), None,
                    note=f"발행일 + {mf.group(1)}개월 (첫 조정일, 자동 계산)", conf="mid")
        mp = re.search(r"(?:최초|발행\s*당시(?:의)?)\s*(?:전환|행사|교환)\s*(?:가격|가액)\s*(?:\([^)]{0,200}\))?\s*의\s*"
                       r"(?:100분의\s*(\d+)|(\d+)\s*%)\s*(?:이상|에\s*해당하는\s*가액)", seg or p)
        fp = f["최초전환가격"]["value"] or 0
        if mp and fp:
            pct = int(mp.group(1) or mp.group(2))
            note = f"최초 전환가 {fp:,.0f} × {pct}% (Temp 입력례: '최초전환가*70%'는 수식)"
            if has_floor:
                note += f" / 공시 표의 최저 조정가액 {num(floor_api) or num(floor_doc.group(1)):,.0f}원"
            put("Refix최소", round(fp * pct / 100, 4), ev(rc, "최저 조정한도", mp.group(0)), note=note)
        elif has_floor:
            v = num(floor_api) if floor_api and num(floor_api) else num(floor_doc.group(1))
            put("Refix최소", v, ev(rc, "최저 조정가액", floor_doc.group(1) if floor_doc else floor_api))
        else:
            put("Refix최소", None, None, note="리픽싱 하한을 찾지 못했습니다. 원문을 확인하세요.", conf="low")
    elif deny_m or none_doc:
        m_ = deny_m or none_doc
        put("상하향조정", "일반", ev(rc, "시가하락 조정 없음", m_.group(0)),
            note=f"원문: '{m_.group(0)[:40]}…' → 시가하락 리픽싱 없음 ('일반'). 증자·병합 등에 따른 조정만 있습니다.", conf="high")
        f["상하향조정"]["no_market_refix"] = True
        put("전환가조정연회수", 12, None, note="리픽싱 없음 → 12 (Temp 기준)", conf="mid")
    else:
        put("상하향조정", "일반", None, note="시가하락 리픽싱 조항이 없어 '일반' (Temp 실무 입력례와 같음)", conf="mid")
        put("전환가조정연회수", 12, None, note="리픽싱 없음 → 12 (Temp 기준)", conf="mid")
    if "전환가조정연회수" not in f:
        put("전환가조정연회수", 12, None, note="주기 표시 없음 → 12 (Temp 기준)", conf="low")
    return f


class Listing(list):
    """공시 목록 (최신순). cut = (전체 건수, 받은 것 가운데 가장 이른 접수일) — 8쪽(800건)에서 잘랐을 때만.
    skipped = [(접수번호, 제목)] — 기준일 발행결정 목록에서 원문 파일이 없어 뺀 판."""
    cut = None
    skipped = ()


def disclosures(corp_code, years=6):
    """최근 years년 공시 목록 (최신순). 하루 호출 한도 때문에 8쪽(800건)까지만 받고, 자르면 .cut에 적는다 (cut_note로 알린다)."""
    end = _today()
    bgn = end - dt.timedelta(days=365 * years)
    out, page = Listing(), 1
    while True:
        j = _json("list.json", corp_code=corp_code, bgn_de=bgn.strftime("%Y%m%d"), end_de=end.strftime("%Y%m%d"),
                  page_no=page, page_count=100)
        out += j.get("list", []) or []
        last = int(j.get("total_page", 1) or 1)
        if page >= last:
            break
        if page >= 8:
            out.cut = (int(j.get("total_count") or 0) or last * 100, _iso(out[-1]["rcept_dt"]) if out else None)
            break
        page += 1
    return out


def cut_note(items):
    """disclosures()가 공시 목록을 잘랐으면 알릴 글, 아니면 None."""
    c = getattr(items, "cut", None)
    if not c:
        return None
    n, since = c
    return (f"공시가 {n:,}건이라 최근 {len(items):,}건" + (f"({since} 이후)" if since else "")
            + "만 읽었습니다 — 그보다 앞선 공시(전환가 조정 · 전환청구 · 지출 공시 등)는 보지 못했습니다.")


def _iso(d8):
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}"


def _tm_re(bd_tm):
    return rf"(?<![\d,.])0*{re.escape(str(bd_tm))}\s*(?:회차|회)?"


_A = r"(?:전환|행사|교환)\s*가[액격]"
_V = r"([\d,]{2,}(?:\.\d+)?)"
X_BASE = (r"조정\s*후\s*최초\s*" + _A + r"\s*:?\s*" + _V,
          r"최대\s*조정\s*한도\s*(?:\[[^\]]{0,60}\])?\s*:?\s*" + _V,
          _A + r"\s*최고\s*한도\s*액?\s*:?\s*" + _V,
          r"최고\s*" + _A + r"\s*한도\s*액?\s*:?\s*" + _V,
          r"상향\s*조정\s*한도\s*:?\s*" + _V,
          r"리픽싱\s*상한\s*:?\s*" + _V)
X_FLOOR = (r"조정\s*후\s*최저\s*" + _A + r"\s*:?\s*" + _V,
           r"최소\s*조정\s*한도\s*(?:\[[^\]]{0,60}\])?\s*:?\s*" + _V,
           r"조정\s*후\s*최초\s*" + _A + r"의\s*70\s*%\s*:?\s*" + _V,
           _A + r"\s*최저\s*한도\s*액?\s*:?\s*" + _V,
           r"최저\s*" + _A + r"\s*한도\s*액?\s*:?\s*" + _V,
           r"하향\s*조정\s*한도\s*:?\s*" + _V,
           r"최저\s*조정\s*가액\s*한도\s*(?:\([^)]{0,40}\))?\s*:?\s*" + _V,
           r"리픽싱\s*하한\s*:?\s*" + _V,
           r"(?:최저\s*조정\s*(?:한도|가액)|" + _A + r"\s*조정\s*한도)\s*:?\s*(?:액면가\s*)?" + _V + r"\s*원",
           r"최초\s*" + _A + r"의\s*70\s*%\s*:?\s*" + _V)
_POST = re.compile(r"\s*원?\s*\(\s*(?:액병후|액면\s*병합\s*후|병합\s*후|감자\s*후|분할\s*후)\s*:?\s*" + _V)
_PRE = re.compile(r"조정\s*전\s*" + _A + r"\s*(?:\(\s*원\s*\))?\s*(?:의\s*금액은|[\d,.]+\s*원은|은|는)(?:[^.]|\.(?=\d)){0,80}?"
                  r"(?:유상\s*증자|무상\s*증자|주주\s*배정|일반\s*공모|제\s*3\s*자\s*배정|신주\s*발행|준비금|주식\s*배당)")
_SETW = re.compile(_A + r"을?\s*하회하는\s*(?:발행\s*)?(?:가액|가격|" + _A + r")")


def _series_seg(p, bd_tm, rows):
    """여러 회차를 함께 조정한 공시면 '(1) 8회차 …' 단락만 본다. 단락 구분이 없으면 회차가 하나뿐이거나
    모든 회차의 조정 전·후 가액이 같을 때만 본문 전체를 쓴다 (다른 회차 값을 잘못 가져오지 않게)."""
    ms = list(re.finditer(r"\(\s*\d+\s*\)\s*(?:제\s*)?(\d+)\s*회차", p))
    for i, m in enumerate(ms):
        if m.group(1) == str(bd_tm):
            return p[m.start():ms[i + 1].start() if i + 1 < len(ms) else len(p)]
    inl = list(re.finditer(rf"(?<![\d,])(?:제\s*)?{re.escape(str(bd_tm))}\s*회차?\s*:\s*[\d,]+\s*원?\s*\(([^)]{{0,120}})\)", p))
    if inl:
        return inl[-1].group(1)
    if len(rows) <= 1 or len({(r[1], r[2]) for r in rows}) == 1:
        return p
    return ""


class _Hit:
    """정규식 결과 대신: 값 문자열(병합 후 괄호 값이 있으면 그것)과 근거 문구."""
    def __init__(self, val, text):
        self.val, self.text = val, text

    def group(self, i=1):
        return self.val


def _first_match(seg, pats):
    """패턴 우선순위대로, 한 패턴이 여러 번 나오면 마지막 값(조정 후 값이 뒤에 온다).
    '조정 전 …' 값은 건너뛴다 (예: '조정전 최초 행사가액의 70% : 808원')."""
    seg = seg or ""
    for pat in pats:
        hit = None
        for m in re.finditer(pat, seg):
            if re.search(r"조정\s*전\s*$", seg[max(0, m.start() - 8):m.start()]) or not num(m.group(1)):
                continue
            post = _POST.match(seg, m.end())
            hit = _Hit(post.group(1) if post else m.group(1), m.group(0))
        if hit:
            return hit
    return None


def history(corp_code, bd_tm, kind="CB", items=None, val_date=None, missed=None):
    """회차별 전환가액 조정·잔액 변동 이력 (최신순). 각 항목에 근거를 붙인다.
    missed(목록)를 주면 원문을 읽지 못한 공시를 거기에 담는다 — 그 공시가 이 회차 것인지는 읽어야 알 수 있어 빠졌을 수 있다."""
    items = items if items is not None else disclosures(corp_code)
    word = {"CB": "전환", "BW": "신주인수권|행사", "EB": "교환"}[kind]
    out = []
    for d in items:
        nm = d["report_nm"]
        if not own(nm) or not re.search(r"전환가액|행사가액|교환가액|전환청구권행사|신주인수권행사|교환청구권행사|만기전사채취득|사채취득", nm):
            continue
        if not re.search(word, nm) and "사채취득" not in nm:
            continue
        if re.search(r"전환주식|종류주식|우선주|조건부자본|자기전환주식", nm):
            continue
        try:
            p = plain(d["rcept_no"])
        except Exception as ex:
            if missed is not None:
                missed.append({"rcept_no": d["rcept_no"], "date": _iso(d["rcept_dt"]), "report_nm": nm.strip(), "why": scrub(ex)})
            continue
        rc, date = d["rcept_no"], _iso(d["rcept_dt"])
        if re.search(r"가액의?\s*조정", nm):
            m = re.search(r"조정\s*후\s*(?:전환|행사|교환)\s*가액\s*\(원\)\s*((?:\d+\s+(?:비상장|상장|-)?\s*[\d,]+\s+[\d,]+\s*)+)", p)
            rows = re.findall(r"(\d+)\s+(?:비상장|상장|-)?\s*([\d,]+)\s+([\d,]+)", m.group(1)) if m else []
            row = next((r for r in rows if r[0] == str(bd_tm)), None)
            if not row:
                continue
            ap = re.search(rf"조정가액\s*적용일\s*{DATE}", p)
            seg = _series_seg(p, bd_tm, rows)
            xb = _first_match(seg, X_BASE)
            fl = _first_match(seg, X_FLOOR)
            why = re.search(r"조정\s*사유\s*(.+?)\s*4\.\s*조정", p)
            why = why.group(1).strip() if why else ""
            pre = ("set" if _SETW.search(p) else "formula") if _PRE.search(p) else None
            bal = re.search(rf"미전환사채의\s*권면\s*\(전자등록\)\s*총액.*?주식수\s*\(주\)\s*{row[0]}\s+([\d,]+)\s*KRW[^0-9]*?([\d,]+)\s+([\d,]+)", p) \
                or re.search(rf"미전환사채의\s*권면\s*\(전자등록\)\s*총액.*?주식수\s*\(주\)\s*{row[0]}\s+([\d,]+)\s*KRW", p)
            out.append({"type": "refix", "date": kdate(ap.group(1)) if ap else date, "rcept_no": rc, "report_nm": nm.strip(),
                        "before": num(row[1]), "after": num(row[2]),
                        "floor": num(fl.group(1)) if fl else None, "base": num(xb.group(1)) if xb else None,
                        "balance": num(bal.group(1)) if bal else None,
                        "reason": why[:120], "reason_kind": refix_reason_kind(why), "flags": refix_reason_flags(why),
                        "pre_dilution": pre,
                        "shares_after": num(bal.group(3)) if bal and bal.lastindex and bal.lastindex >= 3 else None,
                        "ev_price": ev(rc, "조정후", row[2]), "ev_floor": ev(rc, "조정 한도", fl.group(1)) if fl else None,
                        "ev_base": ev(rc, "조정 후 최초 전환가", xb.group(1)) if xb else None,
                        "ev_balance": ev(rc, "미전환사채의 권면", bal.group(1)) if bal else None})
        elif re.search(r"청구권행사|신주인수권행사", nm):
            k = p.find("사채 잔액 회차")
            seg = p[k:] if k >= 0 else (p[p.find("잔액"):] if "잔액" in p else p)
            rows = re.findall(r"(\d+)\s+([\d,]{5,})\s*KRW[^0-9]{0,40}?([\d,]{1,}|-)\s*KRW", seg)
            row = next((r for r in rows if r[0] == str(bd_tm)), None)
            if not row:
                continue
            out.append({"type": "conversion", "date": date, "rcept_no": rc, "report_nm": nm.strip(),
                        "balance": num(row[2]) or 0.0, "ev_balance": ev(rc, "미전환사채 잔액", row[2])})
        elif "사채취득" in nm:
            if not re.search(rf"\s{re.escape(str(bd_tm))}\s*회차", p[:600]):
                continue
            got = re.search(r"취득한\s*사채의\s*권면\s*\(전자등록\)\s*총액\s*\(통화단위\)\s*([\d,]+)", p)
            aft = re.search(r"취득\s*후\s*사채의\s*권면\s*\(전자등록\)\s*총액\s*\(통화단위\)\s*([\d,]+|-)", p)
            when = re.search(rf"취득일자\s*{DATE}", p)
            why = re.search(r"취득사유\s*:\s*(.+?)\s*-\s*(?:향후\s*)?처리방법\s*:\s*(.+?)\s*\d\.\s", p)
            out.append({"type": "buyback", "date": kdate(when.group(1)) if when else date, "rcept_no": rc, "report_nm": nm.strip(),
                        "amount": num(got.group(1)) if got else None,
                        "balance": (num(aft.group(1)) or 0.0) if aft else None,
                        "reason": why.group(1).strip() if why else None, "after_use": why.group(2).strip() if why else None,
                        "ev_balance": ev(rc, "취득후 사채의 권면", aft.group(1)) if aft else None})
    out.sort(key=lambda x: (x["date"] or "", x["rcept_no"]), reverse=True)
    return out


def refix_reason_flags(why):
    """조정사유 플래그 (한 공시에 여러 사유가 섞일 수 있다 — 예: '유상증자 및 시가하락에 따른 조정').
    dilution: 증자·사채 발행 등 희석 조정 / set: 그중 '(직전) 전환가액을 하회하는 가액으로 발행 → 그 가액으로 조정'
    (아니면 '시가를 하회' 산식형 = 비율 조정) / market: 시가하락 리픽싱 / up: 시가상승(상향) / capital: 병합·감자·분할·무상"""
    w = re.sub(r"\s+", "", why or "")
    f = {"capital": bool(re.search(r"병합|감자|분할|무상", w)),
         "dilution": bool(re.search(r"하회|할인발행|유상증자|주식배당|(?:전환|교환)사채(?:를|의)?발행|신주인수권부사채(?:를|의)?발행|신주발행", w)),
         "market": bool(re.search(r"시가(?:의)?(?:하락|변동)|주가(?:의)?하락|매\d+개월", w)),
         "up": bool(re.search(r"상향|시가(?:의)?상승|주가(?:의)?상승", w))}
    f["set"] = f["dilution"] and bool(re.search(r"(?:전환|행사|교환)가(?:액|격)을?하회", w))
    return f


def refix_reason_kind(why):
    """조정사유 분류: market(시가하락 리픽싱) / dilution(직전 전환가 하회 유상증자·CB 발행 등 — 기준가가 바뀜) /
    capital(병합·감자·분할 — 비율 조정) / up(상향) / other."""
    w = re.sub(r"\s+", "", why or "")
    if not w:
        return "other"
    if re.search(r"병합|감자|분할|무상", w):
        return "capital"
    if re.search(r"하회|할인발행|유상증자|주식배당|(?:전환|교환)사채를?발행|신주인수권부사채를?발행|신주발행", w):
        return "dilution"
    if re.search(r"시가하락|시가변동|매\d+개월", w):
        return "market"
    if re.search(r"상향|시가상승", w):
        return "up"
    return "other"


def apply_history(fields, hist, val_date):
    """평가기준일 이전 최신 이력으로 현조정행사가격·잔여총액·리픽싱 하한을 바꾼다."""
    vd = val_date or dt.date.today().isoformat()
    past = [h for h in hist if (h["date"] or "") <= vd]
    rf = next((h for h in past if h["type"] == "refix"), None)
    if rf:
        fields["현조정행사가격"] = {"value": rf["after"], "evidence": [rf["ev_price"]], "conf": "high",
                              "note": f"{rf['date']} 적용 '{rf['report_nm']}' 공시의 조정 후 가액 (조정 전 {rf['before']:,.0f})"}
    cur_t = fields.get("상하향조정") or {}

    def _mk(h):
        fl = h.get("flags") or {}
        return fl.get("market") or fl.get("up") or not any(fl.values())
    mk = next((h for h in past if h["type"] == "refix" and _mk(h)), None)
    if mk and cur_t.get("value") == "일반" and not cur_t.get("no_market_refix"):
        fields["상하향조정"] = cur_t = {"value": "하", "evidence": [mk["ev_price"]], "conf": "mid",
                                    "note": f"{mk['date']} 시가하락 조정 공시가 있어 '하' (발행 공시에서 리픽싱 조항을 못 찾음 — 원문 확인)"}
    up = next((h for h in past if h["type"] == "refix" and (h.get("flags") or {}).get("up") and h.get("before")
               and h["after"] > h["before"] + 0.5), None)
    if up and cur_t.get("value") == "하":
        fields["상하향조정"] = {"value": "상하", "evidence": [up["ev_price"]], "conf": "high",
                            "note": f"{up['date']} 시가상승 상향 조정 공시({up['before']:,.0f} → {up['after']:,.0f}원)가 있어 '상하' "
                                    "(발행 공시에서 상향 조항을 못 찾음 — 원문 확인)"}
    bal = next((h for h in past if h.get("balance") is not None), None)
    if bal:
        what = {"refix": "조정 공시의 미전환 잔액", "conversion": "전환청구 공시의 신고일 현재 미전환 잔액",
                "buyback": "만기전 취득 공시의 취득 후 권면총액"}[bal["type"]]
        note = f"{bal['date']} {what}. 이후 재매각(자기사채 매도)·추가 전환이 있으면 달라집니다."
        if bal.get("shares_after") and bal.get("after"):
            note += (f" 참고: 조정 후 전환가능주식수 {bal['shares_after']:,.0f}주 × {bal['after']:,.0f}원 = "
                     f"{bal['shares_after'] * bal['after']:,.0f}원 (주식수 기준으로 입력하는 경우)")
        fields["잔여총액"] = {"value": bal["balance"], "evidence": [bal["ev_balance"]] if bal.get("ev_balance") else [],
                          "conf": "high" if bal["type"] != "buyback" else "mid", "note": note}
    return fields


SUBSIDIARY = re.compile(r"종속회사|자회사")


def own(report_nm):
    """이 회사 자신의 공시인가 (자회사의 감자·전환가 조정·주식선택권 행사 등은 회차·주식 수와 무관)."""
    return not SUBSIDIARY.search(report_nm or "")


_BONUS_N = re.compile(r"1\s*주당\s*신주\s*배정\s*주식\s*수\s*(?:\(\s*주\s*\)\s*)?(?:보통\s*주식?\s*(?:\(\s*주\s*\)\s*)?)?(\d+(?:\.\d+)?)")
_CANCEL = re.compile(r"정정\s*사유[\s\S]{0,200}?(?:부결|철회|무산|(?:결의|결정|안건|의안|승인의\s*건)[^.]{0,20}?취소)|부결\s*되었|철회\s*사유")


def _prev_weekday(d):
    x = dt.date.fromisoformat(d) - dt.timedelta(days=1)
    while x.weekday() >= 5:
        x -= dt.timedelta(days=1)
    return x.isoformat()


def _ex_date(items, base):
    """무상증자 권리락일 = 거래소 '권리락(무상증자)' 공시의 실시일, 없으면 신주배정기준일 전 평일.
    결제가 T+2라 기준일 전 영업일부터 신주 없이 거래되고, 야후 주가도 이날 분할로 소급조정돼 있다."""
    lo = (dt.date.fromisoformat(base) - dt.timedelta(days=20)).strftime("%Y%m%d")
    near = (dt.date.fromisoformat(base) - dt.timedelta(days=10)).isoformat()
    for d in items:
        if "권리락" in d["report_nm"] and "무상" in d["report_nm"] and lo <= d["rcept_dt"] <= base.replace("-", ""):
            try:
                m = re.search(r"권리락\s*실시일[\s\S]{0,150}?" + DATE, plain(d["rcept_no"]))
            except Exception:
                m = None
            x = kdate(m.group(1)) if m else None
            if x and near <= x <= base:
                return x
    return _prev_weekday(base)


def corporate_actions(corp_code, items=None, missed=None):
    """주식 수가 바뀌는 사건. price_factor = 같은 회사 가치에서 주가가 몇 배가 되는지 (병합 5:1 → 5, 분할 1:5 → 0.2,
    무상증자 1주당 0.3주 → 1/1.3). 같은 이사회결의일의 정정 공시는 최신 것만 쓴다 (목록이 최신순).
    최신 정정이 부결·철회를 알리면 그 결정은 뺀다. 무상증자는 effective = 신주배정기준일(전환가 조정),
    listing = 권리락일(주가 단위가 바뀌는 날). 유무상증자결정은 무상 부분(Ⅱ)만 읽는다 — 유상 부분은 새 돈이 들어오는
    증자라 주가 배율이 아니고, 전환가는 희석 조정 조항(다음 조정 공시)으로 반영된다 (rights_issue에 납입일만 남긴다).
    missed(목록)를 주면 원문을 읽지 못한 공시를 거기에 담는다."""
    items = items if items is not None else disclosures(corp_code)
    acts = {}
    for d in items:
        m = re.search(r"주식병합결정|주식분할결정|무상증자결정|감자결정", d["report_nm"])
        if not m or not own(d["report_nm"]):
            continue
        try:
            p = plain(d["rcept_no"])
        except Exception as ex:
            if missed is not None:
                missed.append({"rcept_no": d["rcept_no"], "date": _iso(d["rcept_dt"]), "report_nm": d["report_nm"].strip(), "why": scrub(ex)})
            continue
        kind = m.group(0).replace("결정", "")
        board = re.search(rf"이사회\s*결의일\s*(?:\(결정일\))?\s*{DATE}", p)
        key = (kind, kdate(board.group(1)) if board else d["rcept_dt"])
        if key in acts:
            continue
        if "철회" in d["report_nm"] or _CANCEL.search(p):
            acts[key] = None
            continue
        rc = d["rcept_no"]

        def last(pattern, text=p):
            ms = list(re.finditer(pattern, text))
            return ms[-1] if ms else None
        eff = last(rf"신주의\s*효력\s*발생일\s*{DATE}") or last(rf"(?:감자|병합|분할)\s*기준일\s*{DATE}")
        lst = last(rf"신주권?\s*상장\s*예정일\s*{DATE}")
        eff_d, lst_d = (kdate(eff.group(1)) if eff else None), (kdate(lst.group(1)) if lst else None)
        factor, evid, rights = None, None, None
        if kind in ("주식병합", "주식분할", "감자"):
            r = re.search(r"(?:병합|분할|감자)\s*비율은?\s*(\d+(?:\.\d+)?)\s*[:：]\s*(\d+(?:\.\d+)?)", p)
            sh = re.search(r"발행주식\s*총수\s*보통주식?\s*\(주\)\s*([\d,]+)\s+([\d,]+)", p) \
                or re.search(r"(?:감자\s*전|병합\s*전)[^0-9]{0,40}([\d,]{4,})[^0-9]{1,40}?([\d,]{4,})", p)
            if r:
                factor, evid = float(r.group(1)) / float(r.group(2)), ev(rc, "비율", r.group(0))
            elif sh and num(sh.group(2)):
                factor, evid = num(sh.group(1)) / num(sh.group(2)), ev(rc, "발행주식", sh.group(1))
        elif kind == "무상증자":
            q = p
            if "유무상" in d["report_nm"]:
                hs = list(re.finditer(r"(?:Ⅱ|II)\s*\.?\s*무상\s*증자", p))
                q = p[hs[-1].start():] if hs else p
                pay = last(rf"납\s*입\s*일\s*{DATE}", p[:hs[-1].start()] if hs else p)
                rights = kdate(pay.group(1)) if pay else "?"
            n = last(_BONUS_N.pattern, q)
            base = last(rf"신주\s*배정\s*기준일\s*{DATE}", q)
            if n and float(n.group(1)) > 0 and base:
                factor, evid = 1 / (1 + float(n.group(1))), ev(rc, "1주당 신주배정", n.group(1))
                eff_d = kdate(base.group(1))
                lst_d = _ex_date(items, eff_d)
        if not factor or abs(factor - 1) < 1e-9:
            continue
        acts[key] = {"kind": kind, "board": key[1], "effective": eff_d, "listing": lst_d, "factor": factor, "rcept_no": rc,
                     "report_nm": d["report_nm"].strip(), "evidence": evid}
        if rights:
            acts[key]["rights_issue"] = rights
    out = sorted([a for a in acts.values() if a], key=lambda a: a["effective"] or a["listing"] or a["board"] or "")
    for a in out:
        try:
            _verify_shares(corp_code, a)
        except Exception:
            a["check"] = None
    return out


_REPRT = {3: "11013", 6: "11012", 9: "11014", 12: "11011"}
_shares_cache = {}


def shares_total(corp_code, period_end):
    """정기보고서 '주식의 총수' — 보통주 발행주식총수 (없으면 합계). 보고서가 아직 없으면 None."""
    key = (corp_code, period_end)
    if key not in _shares_cache:
        j = _json("stockTotqySttus.json", corp_code=corp_code, bsns_year=period_end[:4], reprt_code=_REPRT[int(period_end[5:7])])
        rows = {r.get("se"): num(r.get("istc_totqy")) for r in (j.get("list") or [])}
        _shares_cache[key] = rows.get("보통주") or rows.get("합계")
    return _shares_cache[key]


def _quarter_ends(d):
    """d 직전 분기말(< d)과 d 이후 첫 분기말(≥ d)."""
    y, m = int(d[:4]), int(d[5:7])
    q = ((m - 1) // 3 + 1) * 3
    end = lambda yy, mm: f"{yy}-{mm:02d}-{calendar.monthrange(yy, mm)[1]:02d}"
    after = end(y, q)
    pq, py = (q - 3, y) if q > 3 else (12, y - 1)
    return end(py, pq), after


def _verify_shares(corp_code, a):
    """병합·감자·분할·무상증자가 실제로 이 회사 주식 수를 바꿨는지 정기보고서 발행주식총수로 확인.
    a["check"]: True(확인) / False(주식 수가 그대로 → 이 회사 사건이 아님 · 반영 안 함) / None(아직 보고서 없음 · 작은 비율)."""
    a["check"] = None
    f = a["factor"]
    eff = a["effective"] or a["listing"]
    if not eff or 0.67 < f < 1.5:
        return
    before, after = _quarter_ends(eff)
    if after > dt.date.today().isoformat():
        return
    s0, s1 = shares_total(corp_code, before), shares_total(corp_code, after)
    if not (s0 and s1):
        return
    a["shares"] = {"before": (before, s0), "after": (after, s1)}
    seen = math.log(s0 / s1)
    a["check"] = abs(seen) >= abs(math.log(f)) / 3 and seen * math.log(f) > 0


def _fmt_ratio(f):
    return f"{f:g}:1" if f >= 1 else f"1:{1 / f:g}"


def exchange_other(it):
    """EB 교환대상이 다른 회사 주식이면 그 회사명, 발행회사 주식(자기주식)이면 None.
    다른 회사 주식이면 발행회사의 병합·무상증자는 교환가와 무관하다 (교환대상 회사의 주식 수 변동을 따른다).
    이름이 회사 목록에 정확히 있는 다른 회사일 때만 다른 회사로 본다 (사명 변경 전 이름은 목록에 없다)."""
    raw = it.get("raw") or {}
    if it.get("kind") != "EB":
        return None
    t = raw.get("extg") or ""
    nm = re.sub(r"\(\s*주\s*\)|㈜|주식회사|(?:무)?기명식|(?:보통|우선|종류)\s*주식?|\s", "", t)
    me = re.sub(r"\(\s*주\s*\)|㈜|주식회사|\s", "", raw.get("corp_name") or "")
    if not nm or not me or me in nm or nm in me or "자기" in t:
        return None
    hit = next((c for c in search(nm, 5) if re.sub(r"\s", "", c["corp_name"]) == nm), None)
    return nm if hit and hit["corp_code"] != raw.get("corp_code") else None


def price_set_date(it):
    """발행 공시의 전환가가 어느 날 주가 단위인지: 이사회 결의일과 청약일(없으면 납입일) 중 늦은 날.
    전환가는 '결의일 전일 기준 주가'와 '청약일 3거래일 전 주가' 중 높은 값으로 정하므로, 결의 뒤 병합·분할이 있고
    청약이 그 뒤면(발행이 미뤄져 정정 공시로 전환가를 다시 정한 경우) 공시 전환가는 이미 병합 후 단위다."""
    raw = it.get("raw") or {}
    ds = [kdate(it.get("bddd")), kdate(raw.get("sbd")) or kdate(raw.get("pymd"))]
    ds = [d for d in ds if d]
    return max(ds) if ds else None


def reconcile_terms(fields, hist, acts, price_date, val_date):
    """평가기준일 기준 현 전환가 · 기준(최초) 전환가 · 리픽싱 하한을 같은 주식 단위로 맞춘다.

    조정 공시를 날짜순으로 따라가며
      · 주식 단위: 발행 공시 전환가를 정한 날(price_date) ~ 평가기준일의 병합·감자·분할·무상증자를 공시마다 반영 여부로 추적한다.
        효력일 ~ 신주 상장일 사이에 나온 조정 공시가 직전 공시와 같은 단위(조정 전 가액 = 직전 조정 후 가액)면
        아직 옛 단위로 본다. 평가기준일에는 모든 사건을 반영한다.
      · 하회 발행 조정(희석): '(직전) 전환가액을 하회하는 가액으로 발행 → 그 가액으로' = 기준가 = 조정 후 가액,
        '시가를 하회' 산식형 = 기준가·하한에 같은 비율. 가액이 안 바뀐 공시는 건너뛴다.
        증자와 시가하락이 한 공시에 섞여 나뉘지 않으면 바꾸지 않고 확인 메모를 남긴다.
      · 조정 공시에 기준가·하한이 적혀 있으면 그 값 (원 단위 반올림 차이(1원 × 병합 배율) 이내면 Temp 수식(최초×70%) 값을 유지).
    리픽싱이 없으면(일반) 기준가·하한은 바꾸지 않는다 (병합 등 단위만).
    끝으로 하한 > 현 전환가면 하한을 현 전환가로 둔다 (그대로 두면 격자에서 전환가가 하한까지 올라간다).
    반환: (반영한 병합·감자·분할 목록, 확인 메모 목록)."""
    vd = val_date or dt.date.today().isoformat()
    dec = price_date or "0000-00-00"
    acts_v = [a for a in (acts or []) if a.get("check") is not False and (a.get("effective") or "") and dec <= a["effective"] <= vd]
    chain = sorted([h for h in hist if h["type"] == "refix" and (h["date"] or "") <= vd],
                   key=lambda h: (h["date"] or "", h["rcept_no"]))
    rtype = (fields.get("상하향조정") or {}).get("value") or "일반"
    refix = rtype not in ("일반", "")
    f_first, f_floor, f_cur = fields.get("최초전환가격") or {}, fields.get("Refix최소") or {}, fields.get("현조정행사가격") or {}
    first0, floor0 = f_first.get("value"), f_floor.get("value")
    r0 = (floor0 / first0) if first0 and floor0 else None
    warns, base_note, floor_note = [], [], []
    base_ev, floor_ev = [], []

    def pending(a, h, prev_after):
        e = a["effective"]
        lst = a.get("listing") or (dt.date.fromisoformat(e) + dt.timedelta(days=20)).isoformat()
        if not (e <= (h["date"] or "") < lst) or (h.get("flags") or {}).get("capital"):
            return False
        return bool(prev_after) and bool(h.get("before")) and abs(h["before"] / prev_after - 1) < 0.02

    base, floor = first0, floor0
    u_cur, prev_after = 1.0, first0
    u_prev, gaps = 1.0, []
    for h in chain:
        uh = 1.0
        for a in acts_v:
            if a["effective"] <= (h["date"] or "") and not pending(a, h, prev_after):
                uh *= a["factor"]
        fl = h.get("flags") or {}
        dil_done = False
        if abs(uh / u_cur - 1) > 1e-12:
            r = uh / u_cur
            cap_only = fl.get("capital") and not (fl.get("market") or fl.get("up") or fl.get("dilution"))
            cap_dil = refix and fl.get("capital") and fl.get("dilution") and not (fl.get("market") or fl.get("up") or fl.get("set"))
            if h.get("before") and h.get("after"):
                q = h["after"] / h["before"] / r
                if (cap_only and abs(q - 1) < 0.05) or (cap_dil and 0.5 <= q < 1.05):
                    nominal = r
                    r, dil_done = h["after"] / h["before"], bool(cap_dil)
                    if abs(r / nominal - 1) > 1e-3:
                        base_note.append(f"{h['date']} 조정 공시 비율 × {r:.5f} (주식 수 배율 {nominal:g} 대신"
                                         + (" — 증자 산식 조정 포함)" if cap_dil else ")"))
                        base_ev.append(h["ev_price"])
            base = base * r if base else base
            floor = floor * r if floor else floor
            u_cur = uh
        if prev_after and h.get("before") and not fl.get("capital"):
            exp = prev_after * u_cur / u_prev
            if abs(h["before"] - exp) > max(1.0, 0.003 * h["before"]):
                g = h["before"] / exp
                said = h.get("pre_dilution") == "formula" and 0.5 <= g < 1
                small = 0.9 <= g < 1 and not h.get("base")
                if small and h.get("floor"):
                    imp = h["floor"] / r0 if r0 else None
                    small = bool(imp and base and abs(base * g - imp) < min(abs(base - imp), 0.05 * base))
                if refix and (said or small):
                    base = base * g if base else base
                    floor = floor * g if floor else floor
                    base_note.append(f"{h['date']} " + ("공시가 밝힌 증자 조정(조정 전 가액)" if said else "공시 없이 반영된 조정 추정")
                                     + f" × {g:.4f}")
                if not said:
                    gaps.append(f"{h['date']} 조정 전 {h['before']:,.0f}원 ≠ 직전 조정 후 {exp:,.0f}원")
        if refix and fl.get("dilution") and not dil_done and h.get("before") and h["after"] < h["before"] - 0.5 and not h.get("base"):
            if fl.get("market") or fl.get("up"):
                warns.append(f"{h['date']} 조정은 증자·발행 조정과 시가 조정이 한 공시에 섞여 있어 기준(최초) 전환가·하한을 나눠 계산할 수 없습니다"
                             f" ({h['before']:,.0f} → {h['after']:,.0f}원). 공시 원문으로 확인하세요.")
            elif fl.get("set"):
                base = h["after"]
                base_note.append(f"{h['date']} 하회 발행 조정 → 기준 {h['after']:,.0f}원")
                base_ev.append(h["ev_price"])
                if r0:
                    floor = base * r0
                    floor_note.append(f"기준 {base:,.0f} × {r0:.0%}")
            else:
                k = h["after"] / h["before"]
                base = base * k if base else base
                floor = floor * k if floor else floor
                base_note.append(f"{h['date']} 증자 산식 조정 × {k:.5f}")
                base_ev.append(h["ev_price"])
        if refix and h.get("base") and base and abs(h["base"] - base) > max(1.0, abs(u_cur)):
            base_note.append(f"{h['date']} 공시 기준(최초) 전환가 {h['base']:,.0f}원")
            base = h["base"]
            base_ev.append(h.get("ev_base"))
        if refix and h.get("floor"):
            if not floor or abs(h["floor"] - floor) > max(1.0, abs(u_cur)):
                floor_note.append(f"{h['date']} 공시 하한 {h['floor']:,.0f}원" + (f" (계산값 {floor:,.1f}원 대신)" if floor else ""))
                floor = h["floor"]
            else:
                floor_note.append(f"{h['date']} 공시 하한 {h['floor']:,.0f}원 (계산값 유지)")
            floor_ev.append(h.get("ev_floor"))
        prev_after, u_prev = h["after"], u_cur

    cur = chain[-1]["after"] if chain else f_cur.get("value")
    alive = cur is not None and (fields.get("잔여총액") or {}).get("value") != 0 \
        and ((fields.get("만기일") or {}).get("value") or "9999") >= vd
    for a in acts_v if alive else []:
        since = a.get("rights_issue")
        if since and not any((h["date"] or "") >= (since if since != "?" else a["effective"]) for h in chain):
            warns.append(f"{a['effective']} 유무상증자 — 무상 비율({_fmt_ratio(a['factor'])})만 반영했습니다. 유상 부분(납입 {since})의 "
                         "시가 하회 발행 조정은 그 뒤 첫 전환가 조정 공시에 나오는데 평가기준일까지 그 공시가 없습니다. "
                         "현 전환가·기준가·하한이 더 낮을 수 있으니 조정 조항으로 확인하세요.")
    u_vd = 1.0
    for a in acts_v:
        u_vd *= a["factor"]
    k = u_vd / u_cur
    why = ", ".join(f"{a['kind']} {_fmt_ratio(a['factor'])} ({a['effective']} 효력)" for a in acts_v)
    cur_v = cur * k if cur else cur
    base_v = base * k if base else base
    floor_v = floor * k if floor else floor
    if refix and floor_v and cur_v and cur_v < floor_v - 0.5:
        warns.append(f"현 전환가 {cur_v:,.0f}원이 하한 {floor_v:,.0f}원보다 낮습니다 — 하한을 현 전환가로 둡니다. "
                     "조정 공시의 하한(최저 조정가액)을 확인하세요."
                     + (" 조정 이력이 끊긴 곳이 있어 대시보드가 읽지 못한 조정(증자 등)이 있을 수 있습니다: " + "; ".join(gaps[:3]) if gaps else ""))
        floor_note.append(f"하한 {floor_v:,.0f}원 > 현 전환가 → 현 전환가로")
        floor_v = cur_v
    if rtype == "상하" and base_v and cur_v and cur_v > base_v + 0.5:
        warns.append(f"현 전환가 {cur_v:,.0f}원이 상향 상한(기준 전환가) {base_v:,.0f}원보다 높습니다 — 상한을 현 전환가로 둡니다.")
        base_v = cur_v

    if cur_v is not None and f_cur:
        if abs(k - 1) > 1e-9:
            f_cur["note"] = (f_cur.get("note") or "") + f" → 병합·분할 반영 {cur:,.0f} × {k:g} ({why})"
        f_cur["value"] = round(cur_v, 4)
    if first0:
        issue_v = first0 * u_vd
        f_first["value"] = round(base_v, 4)
        notes_ = []
        if abs(u_vd - 1) > 1e-9:
            notes_.append(f"공시 {first0:,.0f}원 × {u_vd:g} ({why})")
        if base_note:
            notes_.append(" → ".join(base_note) + f" (상향 상한·하한 기준. 발행 당시 값 {issue_v:,.0f}원)")
            f_first["issue_value"] = round(issue_v, 4)
        if notes_:
            f_first["note"] = ((f_first.get("note") or "") + " " + " / ".join(notes_)).strip()
        f_first.setdefault("evidence", []).extend([a["evidence"] for a in acts_v if a.get("evidence")] + [e for e in base_ev if e])
    if floor_v is not None:
        if not f_floor:
            fields["Refix최소"] = f_floor = {"value": None, "evidence": [], "conf": "high", "note": ""}
        if abs(u_vd - 1) > 1e-9 and floor0:
            floor_note.insert(0, f"× {u_vd:g} ({why})")
        f_floor["value"] = round(floor_v, 4)
        if floor_note:
            f_floor["note"] = ((f_floor.get("note") or "") + " → " + " / ".join(floor_note)).strip(" →")
        f_floor.setdefault("evidence", []).extend([e for e in floor_ev if e])
    return acts_v, warns


def actions_now(corp_code):
    """기준일 보기에서 주가 단위를 맞출 때만 쓴다 — 야후·네이버 종가는 오늘까지의 병합·분할로 소급돼 있어, 기준일 뒤의 사건도 알아야 그때 종가로 되돌린다."""
    years = max(6, dt.date.today().year - int((asof_date() or dt.date.today().isoformat())[:4]) + 1)
    with asof(None):
        return corporate_actions(corp_code, disclosures(corp_code, years=years))


def price_divisor_after(acts, val_date, today=None):
    """평가기준일 뒤에 상장(권리락)된 병합·분할 → 야후·RAS 주가는 소급조정돼 있으므로 나눌 배율."""
    today = today or dt.date.today().isoformat()
    after = [a for a in acts if val_date < (a["listing"] or a["effective"] or "9999") <= today and a.get("check") is not False]
    div = 1.0
    for a in after:
        div *= a["factor"]
    return div, after


def fin_audit(corp_code, val_date=None):
    """사업보고서 주요계정·감사의견 → {year, div, acc, rcept_no, audit}. 그해 보고서가 없으면(013) 한 해 앞을 본다.
    받지 못한 것(접속 실패 · 020 등)은 '없음'으로 두지 않고 오류를 낸다 — 감사의견만 못 받으면 audit_error에 적는다."""
    vd = dt.date.fromisoformat(val_date) if val_date else dt.date.today()
    out = {}
    y0 = min(vd.year, dt.date.today().year)
    for y in (y0, y0 - 1, y0 - 2):
        try:
            j = _json("fnlttSinglAcnt.json", corp_code=corp_code, bsns_year=str(y), reprt_code="11011")
        except Exception as ex:
            raise RuntimeError(f"{y}년 사업보고서 주요계정을 받지 못했습니다 — {scrub(ex)}") from None
        rows = j.get("list") or []
        if not rows:
            continue
        div = "CFS" if any(r.get("fs_div") == "CFS" for r in rows) else "OFS"
        acc = {}
        for r in rows:
            if r.get("fs_div") == div and r["account_nm"] not in acc:
                acc[r["account_nm"]] = (num(r.get("thstrm_amount")), num(r.get("frmtrm_amount")), num(r.get("bfefrmtrm_amount")))
        out = {"year": y, "div": "연결" if div == "CFS" else "별도", "acc": acc, "rcept_no": rows[0].get("rcept_no")}
        try:
            a = _json("accnutAdtorNmNdAdtOpinion.json", corp_code=corp_code, bsns_year=str(y), reprt_code="11011")
            first = next((r for r in (a.get("list") or []) if r.get("adt_opinion")), None)
            if first:
                out["audit"] = {k: (first.get(k) or "").replace("\n", " ").strip()
                                for k in ("adtor", "adt_opinion", "emphs_matter", "core_adt_matter", "adt_reprt_spcmnt_matter")}
        except Exception as ex:
            out["audit_error"] = f"{y}년 감사의견을 받지 못했습니다 — {scrub(ex)}"
        break
    return out


RULES = [
    (r"관리종목|상장적격성|상장폐지|투자주의환기", "bad", "관리종목·상장적격성", "주가·변동성의 신뢰성과 신용등급(할인율) 하향 필요성을 검토하세요."),
    (r"소송|횡령|배임|회생|파산", "bad", "소송·횡령·배임·회생", "우발부채와 신용위험(할인율), 기한이익상실 조항을 검토하세요."),
    (r"^(?!.*(?:종속회사|자회사)).*?(?:부도\s*발생|기한\s*의?\s*이익\s*상실|원리금\s*(?:의\s*)?미지급|채권\s*은행\s*등의\s*관리|영업\s*정지|해산\s*사유|자본\s*잠식|자기\s*자본\s*50)",
     "bad", "부도·기한이익상실·자본잠식",
     "신용등급(Rd)을 낮춰야 하는지, 사채의 기한이익상실·조기상환(Put) 사유인지 확인하세요. 자본잠식은 관리종목·상장폐지 사유가 될 수 있고, "
     "RCPS는 배당가능이익이 없으면 상환할 수 없습니다(상법 제345조)."),
    (r"불성실공시", "warn", "불성실공시법인 지정", "공시 신뢰성과 지배구조 위험을 확인하세요."),
    (r"거래정지", "warn", "매매거래정지", "정지 사유·기간을 확인하세요. 평가기준일 주가·변동성 산정 구간에 걸리면 영향이 있어요."),
    (r"가액의?\s*조정", "warn", "전환·행사가액 조정(리픽싱)", "현조정행사가격(Temp AN열)이 평가기준일 직전 조정값인지 확인하세요."),
    (r"만기전\s*사채\s*취득|사채취득", "warn", "만기 전 사채 취득", "Put·Call 행사로 잔여총액(Temp AB열)이 줄었는지, 소각인지 재매각 예정인지 확인하세요."),
    (r"자기\s*(?:전환|교환)?사채\s*매도|자기전환사채", "warn", "자기 사채 재매각", "취득했던 사채를 다시 팔면 잔여총액이 늘어납니다. 매도 후 잔액을 확인하세요."),
    (r"청구권\s*행사|신주인수권\s*행사|추가상장", "info", "전환·행사 청구", "잔여총액이 줄었을 수 있습니다. 평가기준일 현재 미전환 잔액을 확인하세요."),
    (r"최대주주\s*변경", "warn", "최대주주 변경", "콜옵션 3자 지정 대상, 경영권 변동, 주가 급변 여부를 확인하세요."),
    (r"유상증자|무상증자|주식배당|감자|합병|분할|주식\s*병합", "warn", "자본 변동(증자·감자·합병 등)", "전환가액 조정 사유인지, 희석 효과가 반영됐는지 확인하세요."),
    (r"(?:전환|교환|신주인수권부)사채권\s*발행결정", "info", "CB·BW·EB 발행결정 (여러 회차)", "회차별로 조건이 다릅니다. 평가 대상 회차를 맞게 골랐는지 확인하세요."),
    (r"손익구조|매출액또는손익", "info", "매출·손익구조 30% 이상 변동", "영업손실 전환·확대 여부를 보고 신용등급 판단에 반영하세요."),
    (r"감사보고서", "info", "감사보고서 제출", "감사의견·계속기업 불확실성 문단을 확인하세요 (아래 재무·감사 요약)."),
    (r"조회공시", "info", "조회공시 요구", "주가 급등락 사유를 확인하세요. 평가기준일 주가의 대표성 문제예요."),
    (r"대표이사\s*(?:\([^)]*\))?\s*변경", "info", "대표이사 변경", "지배구조 변동이 주가·신용에 미친 영향을 참고하세요."),
]


def _reg_alerts(add, issue, issues, f, items, vd):
    """발행결정 정정·납입·리픽싱 하한·상향 의무·Call 행사자·전환 제한 등 규정 대조.
    규정: 증권의 발행 및 공시 등에 관한 규정 (2021.12 사모 CB 상향조정 의무·최대주주 Call 지분율 한도,
    2024.12.1 리픽싱 70% 예외는 건별 주총 특별결의만·Call 행사자 지정 공시·만기전 취득 공시·사모 전환가 산정 기준일 명확화)."""
    rc0, tm = issue["rcept_no"], (issue.get("bd_tm") or "").lstrip("0")
    bddd = kdate(issue.get("bddd")) or _iso(rc0[:8])
    since = (dt.date.fromisoformat(bddd) - dt.timedelta(days=365)).isoformat()
    disc = lambda d: {"rcept_no": d["rcept_no"], "date": _iso(d["rcept_dt"]), "report_nm": d["report_nm"].strip()}

    same = [x for x in issues if x["kind"] == issue["kind"] and (x.get("bd_tm") or "").lstrip("0") == tm]
    newer = [x for x in same if x["rcept_no"] > rc0]
    as_item = lambda xs: [{"rcept_no": x["rcept_no"], "date": kdate(x.get("bddd")) or _iso(x["rcept_no"][:8]),
                           "report_nm": f"{x['kind']} 발행결정 (제{x['bd_tm']}회) 접수 {_iso(x['rcept_no'][:8])}"} for x in xs]
    if newer:
        add("bad", f"같은 회차의 더 최신 발행결정 공시 {len(newer)}건 (정정본)",
            "지금 불러온 공시보다 뒤에 접수된 같은 회차 발행결정이 있습니다. 평가보고서가 최신 정정 조건(전환가·Put·Call·리픽싱)을 썼는지 확인하고, 회차 목록에서 최신 공시를 불러오세요.",
            as_item(newer), "규제")
    elif len(same) > 1:
        add("info", f"같은 회차 발행결정 {len(same)}건 — 최신 정정본 기준으로 불러옴",
            "정정 전 조건이 평가보고서에 남아 있지 않은지 확인하세요.", as_item(same), "규제")
    corr = [d for d in items if re.search(r"정정", d["report_nm"]) and re.search(r"사채권?\s*발행\s*결정", d["report_nm"])
            and _iso(d["rcept_dt"]) >= bddd]
    if corr and not newer:
        add("info", f"발행결정 [정정] 공시 {len(corr)}건 (결의일 이후)",
            "어느 회차의 정정인지 원문에서 확인하세요. 평가 대상 회차라면 정정 후 조건으로 평가했는지 봐야 합니다.", [disc(d) for d in corr[:6]], "규제")

    bad_pay = [d for d in items if _iso(d["rcept_dt"]) >= bddd
               and re.search(r"철회|발행\s*(?:취소|중단)|납입\s*(?:지연|연기|일\s*변경)|미납", d["report_nm"])]
    if bad_pay:
        add("bad", f"발행 철회·납입 지연/변경 공시 {len(bad_pay)}건",
            "실제로 납입(발행)됐는지, 납입일이 바뀌었는지 확인하세요. 미납·철회된 사채를 평가하거나 바뀐 납입일(=발행일·Put/Call 기산일)을 놓친 경우가 있습니다.",
            [disc(d) for d in bad_pay[:6]], "규제")

    private = f.get("사모여부") == "사모"
    fp, flo = f.get("최초전환가격"), f.get("Refix최소")
    if f.get("상하향조정") in ("하", "상하", "상향") and fp and flo and flo < fp * 0.7 - 0.5:
        agm = [d for d in items if re.search(r"주주총회", d["report_nm"]) and since <= _iso(d["rcept_dt"]) <= bddd]
        add("bad" if not agm else "warn", f"리픽싱 하한 {flo / fp:.0%} — 최초 전환가의 70% 미만",
            "규정상 하향 한도는 최초 전환가의 70%이고, 예외는 주주총회 특별결의가 있어야 합니다 (2024.12.1부터 정관 근거 삭제, 건별 특별결의만). "
            + ("결의일 전 1년 안의 주주총회 공시를 확인하세요." if agm else "결의일 전 1년 안에 주주총회 공시가 보이지 않습니다. 근거를 확인하세요."),
            [disc(d) for d in agm[:5]], "규제")
    if private and f.get("상하향조정") == "하" and bddd >= "2021-12-01":
        add("warn", "사모 CB인데 상향 조정 조항을 찾지 못함",
            "2021.12 이후 하향 리픽싱이 있는 사모 CB는 주가 상승 시 최초 전환가까지 상향 조정이 의무입니다. 원문의 상향 조항을 확인해 있으면 '상하'로 바꿔 평가하고, "
            "없으면 규정 위반 가능성을 감사팀에 알리세요. 평가보고서가 상향을 반영했는지도 보세요.", cat="규제")

    callx = [d for d in items if _iso(d["rcept_dt"]) >= bddd and own(d["report_nm"]) and re.search(r"매수선택권|콜옵션|매도청구권", d["report_nm"])]
    if callx:
        add("warn", f"Call(매도청구권) 행사자 지정·양도·행사 공시 {len(callx)}건",
            "행사자가 바뀌었거나 일부 행사됐으면 평가보고서의 Call 한도·잔액이 맞는지 확인하세요 (2024.12부터 행사자 지정 공시 의무).",
            [disc(d) for d in callx[:6]], "규제")
    if f.get("Call초일"):
        try:
            _, calls = sections(plain(rc0))
            cs = " ".join(calls)
        except Exception:
            cs = ""
        m = re.search(r"[^.]{0,40}(?:최대주주|특수관계인)[^.]{0,40}", cs)
        if m:
            add("warn", "최대주주 등이 Call 행사 가능 (발행 당시 지분율 한도 조항)",
                f"규정상 최대주주·특수관계인의 Call 행사는 발행 당시 지분율 이내입니다 (2021.12~). 평가의 Call 한도({f.get('Call한도') or 0:.0%})가 "
                f"실제 행사 가능 물량과 맞는지, 특수관계자 거래로 공시·회계 처리됐는지 확인하세요. 원문: “{m.group(0).strip()[:90]}”", cat="규제")

    iss = f.get("발행일")
    if private and issue["kind"] == "CB" and iss and f.get("전환초일") and f["전환초일"] < add_months(iss, 12):
        add("warn", f"사모 CB 전환 시작일이 발행 후 1년 이내 ({f['전환초일']})",
            "사모 CB는 발행 후 1년이 지나야 전환할 수 있습니다. 공시 오류인지, 평가에 1년 이전 전환을 허용했는지 확인하세요.", cat="규제")
    if private and bddd >= "2024-12-01":
        add("info", "사모 CB 최초 전환가 산정 기준",
            "2024.12부터 실제 납입일 전 제3거래일 가중평균주가 등을 반영하도록 명확화됐습니다. 납입일이 바뀐 경우 전환가를 다시 산정했는지 확인하세요.", cat="규제")


def alerts(corp_code, fields=None, items=None, val_date=None, hist=None, fa=None, kind="CB", issue=None, issues=None):
    items = items if items is not None else disclosures(corp_code)
    vd = val_date or dt.date.today().isoformat()
    f = {k: (v or {}).get("value") for k, v in (fields or {}).items()}
    out = []

    def add(lvl, title, why, its=None, cat="공시"):
        out.append({"level": lvl, "title": title, "why": why, "items": its or [], "cat": cat})

    if f.get("잔여총액") is not None and f.get("잔여총액") == 0:
        add("bad", "평가기준일 현재 잔액 0", "이 회차는 평가기준일 전에 전액 상환·취득·전환됐습니다. 평가 대상인지 다시 확인하세요.", cat="회차")
    for h in (hist or []):
        it = [{"rcept_no": h["rcept_no"], "date": h["date"], "report_nm": h["report_nm"]}]
        after = (h["date"] or "") > vd
        tag = " (평가기준일 이후 · 후속사건)" if after else ""
        if h["type"] == "buyback":
            reason = h.get("reason") or "사유 미기재"
            add("warn" if not after else "info", f"{h['date']} 만기전 취득 {h['amount'] or 0:,.0f}원{tag}",
                f"사유: {reason} / 처리: {h.get('after_use') or '-'} / 취득 후 잔액 {h['balance'] or 0:,.0f}원", it, "회차")
        elif h["type"] == "refix":
            add("info", f"{h['date']} 가액 조정 {h['before']:,.0f} → {h['after']:,.0f}원{tag}",
                "조정 후 가액이 현조정행사가격에 반영됐는지 확인하세요." + (f" 최저 한도 {h['floor']:,.0f}원." if h.get("floor") else ""), it, "회차")
        elif h["type"] == "conversion":
            add("info", f"{h['date']} 전환청구 → 미전환 잔액 {h['balance']:,.0f}원{tag}", "잔여총액에 반영됐는지 확인하세요.", it, "회차")

    for pat, lvl, title, why in RULES:
        hits = [d for d in items if re.search(pat, d["report_nm"])]
        if hits:
            add(lvl, f"{title} ({len(hits)}건)", why,
                [{"rcept_no": d["rcept_no"], "date": _iso(d["rcept_dt"]), "report_nm": d["report_nm"].strip()} for d in hits[:8]])

    if f.get("사모여부") == "사모":
        add("info", "사모 발행", "할인율은 사모 시가평가기준수익률(사모부 등급)이 원칙이에요. Temp DU열 등급 표기를 확인하세요 (KICPA 가이드 3.7).", cat="조건")
    if f.get("상하향조정") in ("하", "상향", "상하"):
        cur, flo = f.get("현조정행사가격"), f.get("Refix최소")
        kind_txt = "하향만" if f.get("상하향조정") == "하" else "하향·상향(최초 전환가까지)"
        if not flo:
            add("warn", "리픽싱 하한 없음", "하한이 비어 있으면 Temp처럼 리픽싱을 계산하지 않습니다 (Refix=N). 하한을 확인하세요 (KICPA 3.6).", cat="조건")
        elif cur and cur > flo + 1:
            add("warn", f"리픽싱 여력 있음 ({kind_txt})",
                f"현 전환가 {cur:,.0f}원 > 하한 {flo:,.0f}원. 계산에 Temp 경로확률 방식 리픽싱을 반영합니다. 조정 주기·첫 조정일을 확인하세요 (KICPA 3.6).", cat="조건")
        else:
            add("info", f"리픽싱 조항 ({kind_txt})",
                (f"현 전환가가 하한({flo:,.0f}원)이라 추가 하향 여지는 없습니다." + (" 주가가 오르면 다시 올라갈 수 있습니다." if f.get("상하향조정") != "하" else ""))
                + " (KICPA 3.6)", cat="조건")
    if f.get("Call초일"):
        if f.get("Call한도") and f["Call한도"] < 1:
            add("info", f"Call 한도 {f['Call한도']:.0%}", "Call 대상이 일부라 Call 가치는 한도 비율만큼만 반영해요. Temp BH열 확인.", cat="조건")
        if f.get("Call3자배정") == "Y":
            add("warn", "발행회사가 지정하는 제3자 Call", "제3자 지정 콜은 회계 분류(별도 파생자산)와 특수관계자 거래 여부를 함께 검토하세요.", cat="조건")
        if f.get("Call말일") and f["Call말일"] < vd:
            add("info", "Call 행사기간 종료", f"Call 말일 {f['Call말일']}이 평가기준일 전이라 Call 가치는 0입니다.", cat="조건")
    if f.get("Put말일") and f["Put말일"] < vd:
        add("info", "Put 행사기간 종료", f"Put 말일 {f['Put말일']}이 평가기준일 전입니다.", cat="조건")
    if (f.get("표면이자율") or 0) == 0 and (f.get("만기이자율") or 0) > 0 and not f.get("RedemR"):
        add("info", "표면 0% · 만기보장 이율 있음", "상환할증 방식(연복리/단리)을 확인하세요. 표시가 없으면 연복리가 기본이에요.", cat="조건")
    if f.get("전환초일") and vd < f["전환초일"]:
        add("info", "평가기준일이 전환청구기간 전", "전환 시작 전 구간이 반영됐는지 확인하세요.", cat="조건")
    if f.get("주식총수대비") and f["주식총수대비"] >= 0.1:
        add("info", f"전환 시 희석 {f['주식총수대비']:.1%}", "발행주식총수 대비 비율이 큽니다. 희석효과 검토 대상인지 보세요 (KICPA 3.4).", cat="조건")
    if kind == "EB":
        add("info", "교환사채(EB)", "교환 대상이 자기주식이면 신주 희석이 없습니다. 교환 대상 주식과 수량을 확인하세요.", cat="조건")
    if kind == "BW":
        add("warn", "신주인수권부사채(BW)", "대시보드 계산은 전환사채(비분리형) 방식입니다. 분리형이면 사채와 신주인수권을 따로 평가하세요.", cat="조건")

    if issue:
        _reg_alerts(add, issue, issues or [], f, items, vd)

    if fa and fa.get("acc"):
        a = fa["acc"]
        g = lambda k, i=0: (a.get(k) or (None, None, None))[i]
        eq, cap, debt = g("자본총계"), g("자본금"), g("부채총계")
        op0, op1 = g("영업이익"), g("영업이익", 1)
        ni0 = g("당기순이익(손실)") if a.get("당기순이익(손실)") else g("당기순이익")
        lab = f"{fa['year']} 사업보고서({fa['div']})"
        if eq is not None and cap and eq < cap:
            add("bad", "자본잠식" + (" (완전)" if eq <= 0 else " (부분)"), f"{lab}: 자본총계 {eq/1e8:,.0f}억 < 자본금 {cap/1e8:,.0f}억. 신용등급·계속기업 검토.", cat="재무")
        if op0 is not None and op0 < 0 and op1 is not None and op1 < 0:
            add("warn", "2년 연속 영업손실", f"{lab}: 영업손실 {op0/1e8:,.1f}억 (전기 {op1/1e8:,.1f}억). 신용등급(Rd 곡선) 판단에 반영하세요.", cat="재무")
        elif op0 is not None and op0 < 0:
            add("info", "영업손실", f"{lab}: 영업손실 {op0/1e8:,.1f}억.", cat="재무")
        if eq and debt is not None and eq > 0 and debt / eq > 2:
            add("warn", f"부채비율 {debt/eq:.0%}", f"{lab}: 부채 {debt/1e8:,.0f}억 / 자본 {eq/1e8:,.0f}억.", cat="재무")
        au = fa.get("audit") or {}
        if au:
            op = au.get("adt_opinion", "")
            em = au.get("emphs_matter", "")
            if op and "적정" not in op:
                add("bad", f"감사의견: {op}", f"{fa['year']} 감사인 {au.get('adtor')}.", cat="감사")
            if re.search(r"계속기업", em + au.get("adt_reprt_spcmnt_matter", "")):
                add("bad", "계속기업 불확실성 강조사항", f"{fa['year']} 감사보고서 강조사항: {em[:120]}", cat="감사")
        summary = {"lab": lab, "rcept_no": fa.get("rcept_no"), "자산총계": g("자산총계"), "부채총계": debt, "자본총계": eq,
                   "자본금": cap, "매출액": g("매출액"), "영업이익": op0, "영업이익(전기)": op1, "당기순이익": ni0,
                   "감사인": au.get("adtor"), "감사의견": au.get("adt_opinion"), "강조사항": au.get("emphs_matter"),
                   "핵심감사사항": au.get("core_adt_matter")}
    else:
        summary = None
    order = {"bad": 0, "warn": 1, "info": 2}
    out.sort(key=lambda x: (order[x["level"]], {"회차": 0, "규제": 1, "재무": 2, "감사": 2, "조건": 3, "공시": 4}.get(x["cat"], 5)))
    return out, summary
