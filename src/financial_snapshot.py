"""ka10001(종목기본정보요청)에 들어있는 "최근 결산 기준" 재무 스냅샷을 모아
STOCKS 전 종목에 대해 저장하는 스크립트.

daily_report.py 와는 별도 파일이다. 시세/공매도/수급 리포트(daily_report.py)와
재무 스냅샷(이 파일)은 목적이 달라서 분리했다 -- 다만 둘 다 내부적으로는 같은
ka10001 TR을 쓴다.

※ 주의: 여기서 가져오는 값은 "가장 최근 결산 기준" 실적 스냅샷 하나씩뿐이다.
   2025E/2026E/2027E 처럼 연도별로 여러 개가 나오거나 1Q/2Q/3QE/4QE 처럼
   분기별로 나오는 게 아니다. 그런 컨센서스(추정치) 데이터는 키움 REST API에
   없다 (증권사 API가 아니라 에프앤가이드 같은 외부 데이터 벤더가 파는 데이터).

수집 항목 (ka10001 raw 필드명 -> 의미):
    sale_amt  -> 매출액(억원)
    bus_pro   -> 영업이익(억원)
    cup_nga   -> 당기순이익(억원)
    per       -> PER
    pbr       -> PBR
    eps       -> EPS(원)
    bps       -> BPS(원)
    roe       -> ROE(%)
    ev        -> EV

실행:
    python financial_snapshot.py
"""

from __future__ import annotations

import csv
import os
import sys
import time
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Side
from openpyxl.utils import get_column_letter

from kiwoom_client import KiwoomAPI, KiwoomAPIError

from stocks import STOCKS

load_dotenv()

APP_KEY = os.environ.get("KIWOOM_APP_KEY", "")
APP_SECRET = os.environ.get("KIWOOM_APP_SECRET", "")
IS_MOCK = os.environ.get("KIWOOM_IS_MOCK", "true").strip().lower() in ("1", "true", "yes", "y")

if not APP_KEY or not APP_SECRET or APP_KEY.startswith("여기에"):
    print("KIWOOM_APP_KEY / KIWOOM_APP_SECRET 이 .env 에 설정되지 않았습니다.")
    print(".env.example 을 .env 로 복사한 뒤 발급받은 값을 입력하세요.")
    sys.exit(1)

TODAY_STR = date.today().strftime("%Y%m%d")

# 스크레이핑/kiwoom_daily/financial_snapshot.py 기준 한 단계 위 -> 스크레이핑/결과값
RESULTS_DIR = Path(__file__).resolve().parent.parent / "결과값"


def num(v):
    """Kiwoom 문자열 숫자를 float 으로 변환 (실패/빈값이면 None).

    daily_report.py 의 num() 과 동일한 로직: 앞쪽 부호 문자를 개수 상관없이
    벗겨내고, 그 안에 '-' 가 하나라도 있으면 음수로 처리한다.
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
    "종목명", "코드",
    "매출액(억원)", "영업이익(억원)", "당기순이익(억원)",
    "PER", "PBR", "EPS(원)", "BPS(원)", "ROE(%)", "EV",
]

LABEL_COLUMNS = ("종목명", "코드")

UNIFORM_COL_WIDTH = 10

HEADER_ALIGNMENT = Alignment(horizontal="center", vertical="center", wrap_text=True)
LABEL_ALIGNMENT = Alignment(horizontal="center", vertical="center", wrap_text=True)
DATA_ALIGNMENT = Alignment(horizontal="right", vertical="center", wrap_text=True)

NO_BORDER = Border(
    left=Side(style=None), right=Side(style=None),
    top=Side(style=None), bottom=Side(style=None),
)

NUMBER_FORMATS = {
    "매출액(억원)": "#,##0",
    "영업이익(억원)": "#,##0",
    "당기순이익(억원)": "#,##0",
    "PER": "0.00",
    "PBR": "0.00",
    "EPS(원)": "#,##0",
    "BPS(원)": "#,##0",
    "ROE(%)": "0.00",
    "EV": "0.00",
}


def save_xlsx(path: Path, columns: list[str], rows: list[dict]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "재무스냅샷"

    ws.append(columns)
    for c in range(1, len(columns) + 1):
        cell = ws.cell(row=1, column=c)
        cell.alignment = HEADER_ALIGNMENT
        cell.border = NO_BORDER

    for row in rows:
        code = str(row.get("코드", "")).zfill(6)
        values = [code if col == "코드" else row.get(col) for col in columns]
        ws.append(values)

    last_row = len(rows) + 1
    for r in range(2, last_row + 1):
        for c, col in enumerate(columns, start=1):
            cell = ws.cell(row=r, column=c)
            cell.alignment = LABEL_ALIGNMENT if col in LABEL_COLUMNS else DATA_ALIGNMENT
            cell.border = NO_BORDER
            if col == "코드":
                cell.number_format = "@"  # 텍스트 서식 -> 앞자리 0 유지
            else:
                fmt = NUMBER_FORMATS.get(col)
                if fmt:
                    cell.number_format = fmt

    for c in range(1, len(columns) + 1):
        ws.column_dimensions[get_column_letter(c)].width = UNIFORM_COL_WIDTH

    wb.save(path)


def main() -> None:
    api = KiwoomAPI(app_key=APP_KEY, app_secret=APP_SECRET, is_mock=IS_MOCK, rate_limit=1.0)
    print(f"서버: {'모의투자(mock)' if IS_MOCK else '실전투자'}")
    api.login()
    print("로그인 성공\n")

    results: list[dict] = []
    for i, (name, code) in enumerate(STOCKS, 1):
        print(f"[{i}/{len(STOCKS)}] {name} ({code}) 조회 중...")
        row = {"종목명": name, "코드": str(code).zfill(6)}
        try:
            info = api.stock_info.basic_stock_info(stk_cd=code)
            row["매출액(억원)"] = num(info.get("sale_amt"))
            row["영업이익(억원)"] = num(info.get("bus_pro"))
            row["당기순이익(억원)"] = num(info.get("cup_nga"))
            row["PER"] = num(info.get("per"))
            row["PBR"] = num(info.get("pbr"))
            row["EPS(원)"] = num(info.get("eps"))
            row["BPS(원)"] = num(info.get("bps"))
            row["ROE(%)"] = num(info.get("roe"))
            row["EV"] = num(info.get("ev"))
        except KiwoomAPIError as e:
            print(f"  경고 - API 오류: {e}")
        except Exception as e:  # noqa: BLE001
            print(f"  경고 - 예외: {type(e).__name__}: {e}")

        results.append(row)
        time.sleep(0.25)

    api.logout()
    api.close()

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = unique_path(RESULTS_DIR / f"kiwoom_financial_snapshot_{TODAY_STR}.csv")
    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        for row in results:
            writer.writerow(row)
    print(f"\nCSV 저장 완료: {out_path}")

    xlsx_path = unique_path(RESULTS_DIR / f"kiwoom_financial_snapshot_{TODAY_STR}.xlsx")
    save_xlsx(xlsx_path, COLUMNS, results)
    print(f"엑셀 저장 완료: {xlsx_path}")


if __name__ == "__main__":
    main()
