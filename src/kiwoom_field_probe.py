"""[탐색용] ka10001(종목기본정보요청)이 실제로 어떤 필드를 주는지 원본 그대로 확인.

blog.jackerlab.com 에 정리된 예전 OpenAPI+ TR(OPT10001, ka10001 의 구버전)의 출력
필드 목록을 보면 PER, EPS, ROE, PBR, EV, BPS, 매출액, 영업이익, 당기순이익 이 포함돼
있어서, 컨센서스(추정치)는 아니어도 "최근 실적 기준" 재무 정보는 키움 API로 받을 수
있을 걸로 보입니다. 다만 REST API(JSON) 응답의 정확한 필드 키 이름(예: cur_prc, mac
같은 영문 키)까지는 문서로 확인이 안 돼서, daily_report.py 와 똑같은 방식으로 로그인한
뒤 ka10001 응답을 가공하지 않고 그대로 출력/저장합니다. 이 결과를 보고 정확한 필드
매핑으로 최종 스크립트를 만듭니다.

실행:
    python kiwoom_field_probe.py           # STOCKS 목록 첫 번째 종목
    python kiwoom_field_probe.py 005930    # 특정 종목코드 하나만
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from kiwoom_client import KiwoomAPI

from stocks import STOCKS

load_dotenv()

APP_KEY = os.environ.get("KIWOOM_APP_KEY", "")
APP_SECRET = os.environ.get("KIWOOM_APP_SECRET", "")
IS_MOCK = os.environ.get("KIWOOM_IS_MOCK", "true").strip().lower() in ("1", "true", "yes", "y")

if not APP_KEY or not APP_SECRET:
    print("KIWOOM_APP_KEY / KIWOOM_APP_SECRET 이 .env 에 설정되지 않았습니다.")
    sys.exit(1)

RESULTS_DIR = Path(__file__).resolve().parent.parent / "결과값"


def main() -> None:
    code = sys.argv[1] if len(sys.argv) > 1 else STOCKS[0][1]

    api = KiwoomAPI(app_key=APP_KEY, app_secret=APP_SECRET, is_mock=IS_MOCK, rate_limit=1.0)
    print(f"서버: {'모의투자(mock)' if IS_MOCK else '실전투자'}")
    api.login()
    print("로그인 성공\n")

    print(f"[{code}] ka10001 종목기본정보요청(basic_stock_info) 원본 응답:\n")
    resp = api.stock_info.basic_stock_info(stk_cd=code)
    dumped = json.dumps(resp, ensure_ascii=False, indent=2)
    print(dumped)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = RESULTS_DIR / f"kiwoom_field_probe_{code}.json"
    out_path.write_text(dumped, encoding="utf-8")
    print(f"\n-> 저장: {out_path}")

    api.logout()
    api.close()


if __name__ == "__main__":
    main()
