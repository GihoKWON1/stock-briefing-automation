#!/bin/bash
# 평일 저녁 자동 실행용. launchd 가 이 파일을 호출한다.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENV="${VENV:-$HOME/.venvs/kiwoom_daily}"

export KIWOOM_ALLOW_TODAY=true       # 당일 수급 사용
export KIWOOM_SKIP_NON_TRADING=1     # 휴장일 건너뜀
export KIWOOM_NOTIFY=1               # macOS 알림

cd "$ROOT/src"
exec "$VENV/bin/python" daily_report.py
