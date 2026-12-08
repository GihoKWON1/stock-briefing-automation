"""매일 아침(또는 원하는 시각) 수동 실행용 공매도/수급 리포트 스크립트.

수집 항목 (요청하신 컬럼 그대로):
    현재주가(원), 시가총액(억원), 수익률(1D/1W/1M/YTD),
    공매도수량(1D)/비중, 전일수급(억원: 외국인/개인/기관/연기금),
    5일 누적수급(억원: 외국인/개인/기관/연기금)

사용한 키움 REST API TR:
    ka10001 종목기본정보요청      -> 현재가, 시가총액
    ka10081 주식일봉차트조회요청  -> 수익률 계산용 종가 히스토리
    ka10014 공매도추이요청        -> 공매도 수량/비중
    ka10061 종목별투자자기관별합계요청 -> 투자자별 순매수 금액(수급)

실행:
    python daily_report.py
"""

from __future__ import annotations

import csv
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from kiwoom_client import KiwoomAPI, KiwoomAPIError, extract_records

from stocks import STOCKS

load_dotenv()

# KIWOOM_NOTIFY=1 이면 실행 결과(성공/경고/실패/휴장 건너뜀)를 macOS 알림으로 보낸다.
NOTIFY = os.environ.get("KIWOOM_NOTIFY", "").strip().lower() in ("1", "true", "yes", "y")
# KIWOOM_NOTIFY_REMINDER=1 이면 같은 내용을 애플 미리알림(알람 포함)으로도 만들어
# iCloud 동기화를 통해 아이폰으로 푸시 알림이 가게 한다. (기본 목록에 추가됨)
NOTIFY_REMINDER = os.environ.get("KIWOOM_NOTIFY_REMINDER", "").strip().lower() in ("1", "true", "yes", "y")


def _osascript(script: str, timeout: int = 30) -> None:
    import subprocess

    subprocess.run(["osascript", "-e", script], timeout=timeout, check=False)


def notify(title: str, message: str, phone: bool = True) -> None:
    """맥 알림센터 알림 + (옵션) 애플 미리알림. 실패해도 본 작업에는 영향이 없다."""
    if not NOTIFY:
        return
    import json

    q_title = json.dumps(title, ensure_ascii=False)
    q_msg = json.dumps(message, ensure_ascii=False)
    try:
        _osascript(f'display notification {q_msg} with title {q_title} sound name "Glass"', timeout=10)
    except Exception:  # noqa: BLE001
        pass
    if phone and NOTIFY_REMINDER:
        try:
            # 알람 시각(remind me date)을 1분 뒤로 명시해야 아이폰에서 실제로 울린다.
            _osascript(
                "set d to (current date) + 60\n"
                'tell application "Reminders" to make new reminder with properties '
                f"{{name:{q_title}, body:{q_msg}, remind me date:d}}"
            )
        except Exception:  # noqa: BLE001
            pass

APP_KEY = os.environ.get("KIWOOM_APP_KEY", "")
APP_SECRET = os.environ.get("KIWOOM_APP_SECRET", "")
IS_MOCK = os.environ.get("KIWOOM_IS_MOCK", "true").strip().lower() in ("1", "true", "yes", "y")

# 기본값(false)은 "오늘" 날짜를 전일수급/공매도 조회에 쓰지 않는 안전장치를 켜둔다
# (장중/장마감 직후 실행 시 당일 수급이 아직 집계되지 않아 빈 값이 나오는 걸 방지).
# 저녁 등 당일 수급이 이미 집계된 시간에 실행해서 "오늘" 데이터를 받고 싶으면
# .env 에 KIWOOM_ALLOW_TODAY=true 를 추가하거나, 실행 전에
#   $env:KIWOOM_ALLOW_TODAY = "1"   (PowerShell)
# 로 켜면 된다.
ALLOW_TODAY = os.environ.get("KIWOOM_ALLOW_TODAY", "").strip().lower() in ("1", "true", "yes", "y")

if not APP_KEY or not APP_SECRET or APP_KEY.startswith("여기에"):
    print("KIWOOM_APP_KEY / KIWOOM_APP_SECRET 이 .env 에 설정되지 않았습니다.")
    print(".env.example 을 .env 로 복사한 뒤 발급받은 값을 입력하세요.")
    notify("키움 일일 리포트 실패", "APP_KEY/APP_SECRET 이 .env 에 없습니다.")
    sys.exit(1)

SKIP_NON_TRADING = os.environ.get("KIWOOM_SKIP_NON_TRADING", "").strip().lower() in ("1", "true", "yes", "y")

TODAY = date.today()
TODAY_STR = TODAY.strftime("%Y%m%d")

# KIWOOM_DEBUG=1 로 실행하면 첫 번째 종목에 한해 공매도/수급 API의 원본(raw) 응답을
# 그대로 출력한다. 파싱 결과가 여전히 이상할 때 실제 필드명/포맷을 직접 확인하기 위한 것.
DEBUG = os.environ.get("KIWOOM_DEBUG", "").strip() == "1"

# 스크레이핑/kiwoom_daily/daily_report.py 기준 한 단계 위 -> 스크레이핑/결과값
RESULTS_DIR = Path(__file__).resolve().parent.parent / "결과값"


def num(v):
    """Kiwoom 문자열 숫자를 float 으로 변환 (실패/빈값이면 None).

    kiwoom_rest_api 의 to_number() 는 부호(+/-) 뒤에 0-패딩이 붙은 문자열을
    식별자로 오인하는 문제가 있어 자체 파서를 쓰는데, 실제 raw 응답을 찍어보니
    (KIWOOM_DEBUG=1) 그보다 더 결정적인 문제가 있었다: ka10061(투자자별 수급)
    응답은 순매도 값에 부호가 "--1606", "-0" 처럼 부호 문자가 겹쳐서 온다
    (순매수는 "+3411"처럼 홑부호). 이전 버전은 맨 앞 부호 하나만 벗겨내서
    "--1606" -> "-1606" 이 남아 숫자로 인식되지 못하고 전부 None(빈칸) 처리됐다
    -- 이게 전일수급/5일누적수급 개인·기관·연기금 칸이 유독 많이 비었던 실제 원인.
    여기서는 앞쪽 부호 문자를 개수 상관없이 전부 벗겨내고, 그 안에 '-'가
    하나라도 있었으면 음수로 처리한다.
    """
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    if not s:
        return None
    idx = 0
    negative = False
    while idx < len(s) and s[idx] in "+-":
        if s[idx] == "-":
            negative = True
        idx += 1
    core = s[idx:]
    if not core or not core.replace(".", "", 1).isdigit():
        return None
    n = float(core)
    return -n if negative else n


def fetch_daily_chart(api: KiwoomAPI, stk_cd: str) -> list[tuple[str, float]]:
    """일봉 차트를 연속조회로 모아 (일자, 종가) 리스트를 오래된순으로 반환.

    YTD 수익률 계산을 위해 최소 올해 1월 초까지는 확보한다.
    """
    rows: list[tuple[str, float]] = []
    cont_yn, next_key = "N", ""
    for _ in range(8):  # 안전장치: 최대 8페이지
        resp = api.chart.stock_daily_chart(
            stk_cd=stk_cd,
            base_dt=TODAY_STR,
            upd_stkpc_tp="1",
            cont_yn=cont_yn,
            next_key=next_key,
        )
        _, records = extract_records(resp)
        for r in records:
            price = num(r.get("cur_prc"))
            # 차트 종가에도 등락부호가 실려오는 경우를 대비한 안전장치(가격은 항상 양수).
            if price is not None:
                price = abs(price)
            dt = r.get("dt")
            if dt and price is not None:
                rows.append((dt, price))

        cont_yn = resp.get("cont-yn") or resp.get("cont_yn") or "N"
        next_key = resp.get("next-key") or resp.get("next_key") or ""

        oldest_so_far = min((r[0] for r in rows), default="99999999")
        if oldest_so_far <= f"{TODAY.year}0101":
            break
        if cont_yn != "Y" or not next_key:
            break

    rows.sort(key=lambda x: x[0])  # 오래된 -> 최신
    return rows


def compute_returns(rows: list[tuple[str, float]]):
    """rows: (일자, 종가) 오래된순 정렬. 반환: (1D, 1W, 1M, YTD) % 수익률."""
    if len(rows) < 2:
        return (None, None, None, None)

    latest_dt, latest_price = rows[-1]
    latest_date = datetime.strptime(latest_dt, "%Y%m%d").date()

    def price_asof(target_date: date):
        best = None
        for dt_str, price in rows:
            d = datetime.strptime(dt_str, "%Y%m%d").date()
            if d <= target_date:
                best = price
            else:
                break
        return best

    prev_close = rows[-2][1]
    ret_1d = (latest_price - prev_close) / prev_close * 100 if prev_close else None

    p_1w = price_asof(latest_date - timedelta(days=7))
    ret_1w = (latest_price - p_1w) / p_1w * 100 if p_1w else None

    p_1m = price_asof(latest_date - timedelta(days=30))
    ret_1m = (latest_price - p_1m) / p_1m * 100 if p_1m else None

    ytd_base_date = date(latest_date.year - 1, 12, 31)
    p_ytd = price_asof(ytd_base_date)
    ret_ytd = (latest_price - p_ytd) / p_ytd * 100 if p_ytd else None

    return (ret_1d, ret_1w, ret_1m, ret_ytd)


def fetch_short_selling(api: KiwoomAPI, stk_cd: str, strt_dt: str, end_dt: str, debug: bool = False):
    resp = api.short_selling.short_selling_trend(
        stk_cd=stk_cd, tm_tp="1", strt_dt=strt_dt, end_dt=end_dt,
    )
    if DEBUG and debug:
        print(f"\n[DEBUG] short_selling_trend({stk_cd}, {strt_dt}~{end_dt}) raw response:\n{resp!r}\n")
    _, records = extract_records(resp)
    if not records:
        return (None, None)
    records.sort(key=lambda r: r.get("dt", ""))
    last = records[-1]
    qty = num(last.get("shrts_qty"))
    wght = num(last.get("trde_wght"))
    return (
        abs(qty) if qty is not None else None,
        abs(wght) if wght is not None else None,
    )


def fetch_investor_flow(api: KiwoomAPI, stk_cd: str, strt_dt: str, end_dt: str, debug: bool = False):
    """ka10061 합계 API -> (외국인, 개인, 기관계, 연기금등) 억원 단위 순매수."""
    resp = api.stock_info.investor_institution_aggregate(
        stk_cd=stk_cd, strt_dt=strt_dt, end_dt=end_dt,
        amt_qty_tp="1", trde_tp="0", unit_tp="1000",
    )
    if DEBUG and debug:
        print(f"\n[DEBUG] investor_institution_aggregate({stk_cd}, {strt_dt}~{end_dt}) raw response:\n{resp!r}\n")
    key, records = extract_records(resp)
    row = records[0] if records else None
    if row is None:
        # 응답이 리스트가 아니라 단일 dict 로 오는 경우 대비
        for v in resp.values():
            if isinstance(v, dict):
                row = v
                break
    if row is None:
        return (None, None, None, None)

    def mw_to_eok(v):  # 백만원 -> 억원
        n = num(v)
        return n / 100 if n is not None else None

    return (
        mw_to_eok(row.get("frgnr_invsr")),   # 외국인투자자
        mw_to_eok(row.get("ind_invsr")),     # 개인투자자
        mw_to_eok(row.get("orgn")),          # 기관계
        mw_to_eok(row.get("penfnd_etc")),    # 연기금등
    )


def unique_path(path: Path) -> Path:
    """path 가 이미 있으면 덮어쓰지 않고 "이름(1).csv", "이름(2).csv" ... 로 비켜준다."""
    if not path.exists():
        return path
    n = 1
    while True:
        candidate = path.with_name(f"{path.stem}({n}){path.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


COLUMNS = [
    "종목명", "코드", "현재주가(원)", "시가총액(억원)",
    "수익률_1D(%)", "수익률_1W(%)", "수익률_1M(%)", "수익률_YTD(%)",
    "공매도수량_1D(주)", "공매도비중_1D(%)",
    "전일수급_외국인(억원)", "전일수급_개인(억원)", "전일수급_기관(억원)", "전일수급_연기금(억원)",
    "5일누적수급_외국인(억원)", "5일누적수급_개인(억원)", "5일누적수급_기관(억원)", "5일누적수급_연기금(억원)",
]


def main() -> None:
    api = KiwoomAPI(app_key=APP_KEY, app_secret=APP_SECRET, is_mock=IS_MOCK, rate_limit=1.0)
    print(f"서버: {'모의투자(mock)' if IS_MOCK else '실전투자'}")
    api.login()
    print("로그인 성공\n")

    # 자동 실행(launchd)용 휴장일 건너뛰기: KIWOOM_SKIP_NON_TRADING=1 일 때만 동작한다.
    # 일봉 차트에 "오늘" 일자가 없으면 휴장일(주말/공휴일/임시휴장)로 보고 종료한다.
    # 확인 자체가 실패하면(API 오류 등) 안전하게 그냥 계속 진행한다.
    if SKIP_NON_TRADING and STOCKS:
        try:
            probe_rows = fetch_daily_chart(api, STOCKS[0][1])
            if probe_rows and probe_rows[-1][0] != TODAY_STR:
                print(f"오늘({TODAY_STR})은 휴장일로 보여 실행을 건너뜁니다. (최근 거래일: {probe_rows[-1][0]})")
                notify("키움 일일 리포트", f"오늘({TODAY_STR})은 휴장일이라 건너뛰었습니다.", phone=False)
                api.logout()
                api.close()
                return
        except Exception as e:  # noqa: BLE001
            print(f"휴장일 확인 실패, 계속 진행합니다: {type(e).__name__}: {e}")

    results: list[dict] = []
    errors: list[str] = []  # 조회 중 예외가 난 종목명
    for i, (name, code) in enumerate(STOCKS, 1):
        print(f"[{i}/{len(STOCKS)}] {name} ({code}) 조회 중...")
        row = {"종목명": name, "코드": code}
        try:
            info = api.stock_info.basic_stock_info(stk_cd=code)
            cur_prc = num(info.get("cur_prc"))
            # cur_prc 의 부호는 "가격이 음수"가 아니라 전일대비 등락방향(하락종목 "-")을
            # 나타내는 키움 관례이므로, 현재주가 표시에는 절대값을 쓴다.
            row["현재주가(원)"] = abs(cur_prc) if cur_prc is not None else None
            mac = num(info.get("mac"))
            row["시가총액(억원)"] = abs(mac) if mac is not None else None

            chart_rows = fetch_daily_chart(api, code)
            r1d, r1w, r1m, rytd = compute_returns(chart_rows)
            row["수익률_1D(%)"] = r1d
            row["수익률_1W(%)"] = r1w
            row["수익률_1M(%)"] = r1m
            row["수익률_YTD(%)"] = rytd

            trading_dates = [d for d, _ in chart_rows]
            # 장중/장마감 직후에 실행하면 일봉 차트의 마지막 항목이 "오늘"(아직 수급/공매도
            # 통계가 집계되지 않은 날)일 수 있다. "전일수급"이 실수로 "당일"이 되어 0으로
            # 비어버리는 걸 막기 위해, end_dt 는 TODAY_STR 보다 엄격히 이전인 날짜 중
            # 가장 최근 값으로 고정한다.
            settled_dates = trading_dates if ALLOW_TODAY else [d for d in trading_dates if d < TODAY_STR]
            if settled_dates:
                end_dt = settled_dates[-1]
                idx = trading_dates.index(end_dt)
                window = trading_dates[max(0, idx - 4): idx + 1]  # end_dt 포함 최근 5거래일
                strt_dt_5d = window[0] if window else end_dt
            else:
                end_dt = trading_dates[-1] if trading_dates else TODAY_STR
                strt_dt_5d = trading_dates[-5] if len(trading_dates) >= 5 else (
                    trading_dates[0] if trading_dates else TODAY_STR
                )

            is_debug_target = i <= 2  # 목록 앞의 두 종목만 원본 응답을 찍어본다.
            ss_qty, ss_wght = fetch_short_selling(
                api, code, strt_dt=end_dt, end_dt=end_dt, debug=is_debug_target,
            )
            row["공매도수량_1D(주)"] = ss_qty
            row["공매도비중_1D(%)"] = ss_wght

            f1, i1, o1, p1 = fetch_investor_flow(
                api, code, strt_dt=end_dt, end_dt=end_dt, debug=is_debug_target,
            )
            row["전일수급_외국인(억원)"] = f1
            row["전일수급_개인(억원)"] = i1
            row["전일수급_기관(억원)"] = o1
            row["전일수급_연기금(억원)"] = p1

            f5, i5, o5, p5 = fetch_investor_flow(
                api, code, strt_dt=strt_dt_5d, end_dt=end_dt, debug=is_debug_target,
            )
            row["5일누적수급_외국인(억원)"] = f5
            row["5일누적수급_개인(억원)"] = i5
            row["5일누적수급_기관(억원)"] = o5
            row["5일누적수급_연기금(억원)"] = p5

        except KiwoomAPIError as e:
            print(f"  경고 - API 오류: {e}")
            errors.append(name)
        except Exception as e:  # noqa: BLE001
            print(f"  경고 - 예외: {type(e).__name__}: {e}")
            errors.append(name)

        results.append(row)
        time.sleep(0.25)

    api.logout()
    api.close()

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = unique_path(RESULTS_DIR / f"kiwoom_daily_report_{TODAY_STR}.csv")
    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        for row in results:
            writer.writerow(row)
    print(f"\nCSV 저장 완료: {out_path}")

    # 가격까지 비어 있는 종목도 실패로 센다.
    empty = [r["종목명"] for r in results if r.get("현재주가(원)") is None]
    bad = sorted(set(errors) | set(empty))
    if bad:
        shown = ", ".join(bad[:5]) + (" 외" if len(bad) > 5 else "")
        notify("키움 일일 리포트 일부 실패", f"{len(results) - len(bad)}/{len(results)}종목 성공. 실패: {shown}")
    else:
        notify("키움 일일 리포트 완료", f"{len(results)}종목 저장 완료 ({TODAY_STR})")

    paste_columns = COLUMNS[2:]  # 종목명/코드 제외, 요청하신 컬럼만
    print("\n--- 아래부터 스프레드시트에 붙여넣기 (탭 구분) ---")
    for row in results:
        vals = ["" if row.get(c) is None else row.get(c) for c in paste_columns]
        print("\t".join(str(v) for v in vals))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        notify("키움 일일 리포트 실패", f"{type(e).__name__}: {str(e)[:120]}")
        raise
