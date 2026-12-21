"""㉙ 투자 케이스 사이트의 요청 처리 — 브라우저 안 파이썬이 화면의 /api/… 요청을 여기로 보낸다 (web/boot.py가 api.route를 부른다).

받는 길은 셋뿐이다: /api/invest/… (㉙) · /api/search(·/near) (회사 찾기) · /api/doc (근거 공시 원문).
대시보드 api.py와 같은 함수(dart.search · dart.near · dart.document_html · invest.route)를 부른다.
빌드(build_web.py --site=invest)가 이 파일을 사이트의 py/api.py로 쓰면서, 계산 입력을 만드는 engine_params · _flat을 대시보드 api.py에서 그대로 옮겨 붙인다
(screen.value_state가 실행 때 api.engine_params를 부른다).
"""
import re
from urllib.parse import parse_qs

import dart
import invest

JSON = "application/json; charset=utf-8"


def route(method, path, query="", body=None):
    """요청 한 건 → (상태코드, 내용, 콘텐츠타입, 추가헤더)."""
    q = {k: v[0] for k, v in parse_qs(query or "").items()}
    if path.startswith("/api/invest/"):
        return invest.route(method, path, q, body)
    if method == "GET" and path == "/api/search":
        return 200, dart.search(q.get("q")), JSON, None
    if method == "GET" and path == "/api/search/near":
        return 200, dart.near(q.get("q")), JSON, None
    if method == "GET" and path == "/api/doc":
        if not re.fullmatch(r"\d{14}", q.get("rcept_no", "")):
            raise ValueError("접수번호 형식 오류")
        return 200, dart.document_html(q["rcept_no"]), "text/html; charset=utf-8", None
    return 404, {"error": "not found"}, JSON, None


def _flat(c):
    """곡선 칸에 값이 하나만 있으면 그 금리로 평평한 곡선을 만든다 (주석의 '무위험이자율 3.35%' 같은 단일값)."""
    xs = [x for x in (c or []) if x not in (None, "")]
    return [xs[0]] * 16 if len(xs) == 1 else c


def engine_params(st):
    halt = st["fields"].get("_stop") or {}
    if halt.get("value") and not halt.get("ok"):
        raise ValueError("계산을 멈췄습니다 — " + " / ".join(halt["value"]) + ". [다시 불러오기]를 누르거나, 원문을 직접 확인해 "
                         "빈 칸을 채운 뒤 [평가 계산] 위의 '원문을 직접 확인함'에 표시하세요.")
    f = {k: (v or {}).get("value") for k, v in st["fields"].items()}
    m = st["meta"]
    st = dict(st, curves={"rf": _flat(st["curves"]["rf"]), "rd": _flat(st["curves"]["rd"])})
    need = {"발행일": f.get("발행일"), "만기일": f.get("만기일"), "잔여총액": f.get("잔여총액"),
            "현조정행사가격": f.get("현조정행사가격"), "평가기준일": m.get("val_date"),
            "주가": st["market"].get("S"), "변동성": st["market"].get("sigma")}
    miss = [k for k, v in need.items() if v in (None, "", 0)]
    if miss:
        raise ValueError("계산에 필요한 값이 비어 있습니다: " + ", ".join(miss))
    if len([x for x in st["curves"]["rf"] if x not in (None, "")]) < 2 or len([x for x in st["curves"]["rd"] if x not in (None, "")]) < 2:
        raise ValueError("Rf·Rd 금리 곡선을 붙여넣어 주세요 (Temp DW의 DV~EK, EM~EZ 열).")
    call_on = bool(f.get("Call초일") or f.get("Call일정"))
    return dict(
        val_date=m["val_date"], issue_date=f["발행일"], maturity=f["만기일"], face=f["잔여총액"],
        coupon=f.get("표면이자율") or 0, coupon_freq=f.get("연간이자지급횟수") or 1,
        ytm=f.get("만기이자율") or 0, ytm_comp=f.get("상환활증방식") or "연복리", redem_ratio=f.get("RedemR"),
        conv_price=f["현조정행사가격"], conv_start=f.get("전환초일") or f["발행일"], conv_end=f.get("전환말일"),
        put_start=(max(f["Put초일"], f["배당가능초일"]) if f.get("Put초일") and f.get("배당가능초일") else
                   f.get("Put초일") or ((f.get("Put일정") or [[None]])[0][0])),
        put_end=f.get("Put말일"), put_freq=f.get("Put연회수") or 12,
        put_schedule=f.get("Put일정") if m.get("use_tables", True) else None,
        ytp=f.get("YTP") or 0, ytp_comp=f.get("YTP복리") or "연복리",
        call_start=f.get("Call초일"), call_end=f.get("Call말일"), call_freq=f.get("Call연회수") or 12,
        call_schedule=f.get("Call일정") if m.get("use_tables", True) else None,
        ytc=f.get("YTC") or 0, ytc_comp=f.get("YTC복리") or "연복리", call_rank=f.get("Call순위") or "선순위",
        call_ratio=(f.get("Call한도") if f.get("Call한도") is not None else 1.0) if call_on else 0,
        first_conv_price=f.get("최초전환가격") or f["현조정행사가격"],
        refix_type=f.get("상하향조정") or "일반", refix_floor=f.get("Refix최소"),
        refix_freq=f.get("전환가조정연회수") or 12, refix_start=f.get("전환가격조정시작일"),
        S=st["market"]["S"], sigma=st["market"]["sigma"], steps_per_year=m.get("steps_per_year") or 52,
        rf_curve=st["curves"]["rf"], rd_curve=st["curves"]["rd"],
    )
