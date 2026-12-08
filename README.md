# 주식 데이터 수집 · 아침 브리핑 자동화

국내 주식의 가격·수급 데이터를 매일 저녁 수집하고, 다음 날 아침 Claude 예약 작업이 그 데이터와 미국장 뉴스를 묶어 브리핑하는 개인용 시스템입니다.

## 흐름

```
평일 20:00  launchd → run_daily.sh → daily_report.py → 결과값/*.csv
                                                          │ (Google Drive 동기화)
매일 06:30  Claude 예약 작업: 미국장 요약 + CSV 수급 스크리닝 → 브리핑 .md
매일 08:30  Claude 예약 작업: 개장 전 업데이트
저녁        사용자가 브리핑 파일에 수급 관찰 메모 → 다음 날 브리핑에 반영
```

아침 브리핑이 CSV를 읽으려면 저장소 폴더(또는 `결과값/`)가 Google Drive에 동기화되어 있어야 합니다.

## 구성

| 경로 | 내용 |
|---|---|
| `src/daily_report.py` | 현재가, 시가총액, 수익률, 공매도, 투자자별 수급 수집 |
| `src/stocks.py` | 수집 종목 목록 (예시 3개) |
| `src/update_google_sheet.py` | CSV를 구글 시트의 날짜별 탭으로 반영 (선택) |
| `src/financial_snapshot.py` | 최근 결산 기준 재무지표 수집 (선택) |
| `src/kiwoom_field_probe.py` | API 원본 응답 확인용 |
| `scripts/run_daily.sh` | 자동 실행용 셸 스크립트 |
| `launchd/` | macOS 평일 20시 실행 설정 예시 |
| `prompts/` | Claude 예약 작업 지시문 |

## 설치

Python 3.10 이상과 키움증권 REST API 앱키가 필요합니다.

```bash
python3 -m venv ~/.venvs/kiwoom_daily
~/.venvs/kiwoom_daily/bin/pip install -r requirements.txt
cp .env.example .env    # 앱키 입력
~/.venvs/kiwoom_daily/bin/python src/daily_report.py
```

가상환경은 클라우드 동기화 폴더 밖에 만듭니다. 다른 컴퓨터로 동기화된 가상환경은 경로가 달라 작동하지 않습니다.

## 자동 실행 (macOS)

plist의 `YOUR_NAME`과 경로를 고친 뒤 등록합니다.

```bash
cp launchd/com.example.kiwoom-daily.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.example.kiwoom-daily.plist
```

## 구현하면서 겪은 것

- 수급 API의 순매도 값은 `--1606`처럼 부호가 겹쳐 올 수 있어 별도 파서를 두었습니다.
- 장중에는 당일 수급이 집계되지 않아 기본값은 전일 기준입니다. 저녁 실행 때만 `KIWOOM_ALLOW_TODAY`를 켭니다.
- Claude 예약 작업의 시각은 UTC 기준이므로 지시문에 날짜 확인 절차를 넣었습니다.

## 알려진 한계

- `update_google_sheet.py`는 CSV에 빈 값이 있으면 업로드에 실패할 수 있습니다.
- 컨센서스(추정치) 데이터는 키움 REST API가 제공하지 않습니다.

## 주의

개인 학습·기록용이며 투자 조언이 아닙니다. 데이터 이용은 키움증권 API 약관을 따라야 하고, 수집 결과는 저장소에 포함하지 않습니다.
[kiwoom-client](https://github.com/younghwan91/kiwoom-client)는 별도의 비공식 오픈소스 패키지입니다.

## 라이선스

이 저장소의 코드와 문서는 [MIT 라이선스](LICENSE)를 따릅니다. 외부 패키지에는 각자의 라이선스가 적용됩니다.
