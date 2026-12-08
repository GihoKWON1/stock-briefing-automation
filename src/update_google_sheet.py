"""
update_google_sheet.py

daily_report.py가 저장한 로컬 CSV를,
"국내주식_종합" 구글 시트에 날짜별 새 탭으로 자동 반영하는 스크립트.

동작 방식:
    1. 기존 탭 중 날짜 형식(YYYY-MM-DD) 이름을 가진 탭들 중 가장 최신 탭을 찾음
    2. 그 탭을 복제해서 오늘 날짜 이름으로 새 탭 생성 (서식/수식 그대로 유지)
    3. CSV를 종목코드 오름차순으로 정렬
    4. 새 탭의 A3셀부터 18개 컬럼(종목명~5일누적수급_연기금)만 덮어씀
       (뒤쪽 컨센서스 컬럼 S열 이후는 건드리지 않음)

사전 준비:
    1. pip3 install gspread google-auth pandas
    2. 서비스 계정 JSON을 CREDENTIALS_PATH 경로에 저장
    3. 시트를 서비스 계정 이메일(json 안의 client_email)에 편집자로 공유
    4. 아래 "설정값" 섹션 확인 (.env 에 SPREADSHEET_ID 입력)
"""

import os
import re
import sys
import datetime
from pathlib import Path
import pandas as pd
import gspread
from google.oauth2.service_account import Credentials
from dotenv import load_dotenv

# ========== 설정값 ==========

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent

CREDENTIALS_PATH = os.environ.get("GOOGLE_CREDENTIALS_PATH", str(ROOT / "credentials.json"))

# 대상 구글 시트 ID (.env 에 설정)
SPREADSHEET_ID = os.environ.get("SPREADSHEET_ID", "")

# daily_report.py가 CSV를 저장하는 폴더 (파일명은 매일 날짜가 바뀌므로 폴더만 지정)
SOURCE_FOLDER = str(ROOT / "결과값")

# 파일명 패턴: {접두사}{YYYYMMDD}.csv  (예: kiwoom_daily_report_20260904.csv)
SOURCE_FILENAME_PREFIX = "kiwoom_daily_report_"

# 데이터 붙여넣기 시작 셀 (헤더가 1~2행이라 3행부터 시작. 실제 구조와 다르면 수정)
PASTE_START_ROW = 3
PASTE_START_COL = "A"

# 정렬 기준 컬럼 (CSV 헤더명 그대로) — 종목코드 오름차순
SORT_COLUMN = "코드"
SORT_ASCENDING = True

# 새 탭 이름에 쓸 오늘 날짜
def get_today_sheet_name() -> str:
    return datetime.date.today().strftime("%Y-%m-%d")


def get_today_source_path() -> str:
    """오늘 날짜(YYYYMMDD)에 해당하는 CSV 경로를 조합. 없으면 폴더 내 가장 최근 파일을 안내."""
    today_str = datetime.date.today().strftime("%Y%m%d")
    expected_path = os.path.join(SOURCE_FOLDER, f"{SOURCE_FILENAME_PREFIX}{today_str}.csv")

    if os.path.exists(expected_path):
        return expected_path

    # 오늘자 파일이 아직 없으면(예: daily_report.py가 이 스크립트보다 늦게 끝난 경우),
    # 폴더 내 같은 접두사를 가진 파일 중 가장 최근 파일을 찾아 대체 사용
    candidates = [
        f for f in os.listdir(SOURCE_FOLDER)
        if f.startswith(SOURCE_FILENAME_PREFIX) and f.endswith(".csv")
    ]
    if not candidates:
        print(f"[오류] {SOURCE_FOLDER} 안에 '{SOURCE_FILENAME_PREFIX}*.csv' 파일이 없습니다.")
        sys.exit(1)

    candidates.sort()
    fallback_path = os.path.join(SOURCE_FOLDER, candidates[-1])
    print(f"[경고] 오늘자 파일({expected_path})이 없어 가장 최근 파일로 대체합니다: {fallback_path}")
    return fallback_path


# ========== 실행 로직 ==========

DATE_TAB_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def load_source_data(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, dtype={"코드": str})
    if SORT_COLUMN not in df.columns:
        print(f"[오류] 정렬 기준 컬럼 '{SORT_COLUMN}'이 CSV에 없습니다. 실제 컬럼: {list(df.columns)}")
        sys.exit(1)
    # 종목코드 오름차순 정렬 (앞자리 0 유지된 문자열 기준 정렬)
    df = df.sort_values(by=SORT_COLUMN, ascending=SORT_ASCENDING).reset_index(drop=True)
    return df


def get_client(credentials_path: str) -> gspread.Client:
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    creds = Credentials.from_service_account_file(credentials_path, scopes=scopes)
    return gspread.authorize(creds)


def find_latest_dated_tab(spreadsheet: gspread.Spreadsheet):
    dated_tabs = [ws for ws in spreadsheet.worksheets() if DATE_TAB_PATTERN.match(ws.title)]
    if not dated_tabs:
        print("[오류] 날짜 형식(YYYY-MM-DD) 탭을 찾지 못했습니다. 최소 하나는 기존 탭이 있어야 서식을 복제할 수 있습니다.")
        sys.exit(1)
    dated_tabs.sort(key=lambda ws: ws.title)
    latest = dated_tabs[-1]
    print(f"[정보] 템플릿으로 쓸 최신 탭: '{latest.title}'")
    return latest


def duplicate_as_today(spreadsheet: gspread.Spreadsheet, template_ws: gspread.Worksheet, new_name: str):
    existing_titles = [ws.title for ws in spreadsheet.worksheets()]
    if new_name in existing_titles:
        print(f"[정보] '{new_name}' 탭이 이미 존재합니다. 기존 탭을 재사용합니다.")
        return spreadsheet.worksheet(new_name)

    if template_ws.title == new_name:
        print("[정보] 템플릿 탭이 이미 오늘 날짜입니다. 그대로 사용합니다.")
        return template_ws

    new_ws = template_ws.duplicate(new_sheet_name=new_name)
    print(f"[완료] '{template_ws.title}' → '{new_name}' 탭 생성 (서식/수식 그대로 복제)")
    return new_ws


def paste_data(worksheet: gspread.Worksheet, df: pd.DataFrame):
    values = df.values.tolist()
    if not values:
        print("[경고] 붙여넣을 데이터가 비어 있습니다.")
        return

    n_cols = len(df.columns)
    end_col_letter = chr(ord(PASTE_START_COL) + n_cols - 1)  # 18개면 A~R
    end_row = PASTE_START_ROW + len(values) - 1
    cell_range = f"{PASTE_START_COL}{PASTE_START_ROW}:{end_col_letter}{end_row}"

    worksheet.update(cell_range, values)
    print(f"[완료] '{worksheet.title}' 탭 {cell_range}에 {len(values)}개 종목 데이터 붙여넣음 (종목코드 오름차순)")


def main():
    source_path = get_today_source_path()
    try:
        df = load_source_data(source_path)
    except FileNotFoundError:
        print(f"[오류] 소스 파일을 찾을 수 없습니다: {source_path}")
        sys.exit(1)

    client = get_client(CREDENTIALS_PATH)
    spreadsheet = client.open_by_key(SPREADSHEET_ID)

    template_ws = find_latest_dated_tab(spreadsheet)
    today_name = get_today_sheet_name()
    new_ws = duplicate_as_today(spreadsheet, template_ws, today_name)
    paste_data(new_ws, df)


if __name__ == "__main__":
    main()
