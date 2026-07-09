# stock-valuation

동종기업(피어그룹)의 EV/EBITDA 배수를 활용해 한국 상장사의 기업가치를 추정하고
엑셀로 출력하는 CLI 도구.

## 설치

pip install -r requirements.txt

## 설정

DART_API_KEY 환경변수 또는 프로젝트 루트의 .env 파일에 발급받은 DART Open API 키를 설정한다.

    DART_API_KEY=발급받은_키

## 실행

    python main.py --target 005930 --peer-count 15 --output result.xlsx

- --target: 평가 대상 한국 상장사 6자리 종목코드 (필수)
- --peer-count: 동종기업 개수, 기본값 15
- --output: 결과 엑셀 파일 경로, 기본값 valuation_<종목코드>_<날짜>.xlsx

## 테스트

    pytest -v

## 알려진 제약

- yfinance는 비공식 라이브러리로 Yahoo Finance 내부 API를 사용하므로 스펙 변경이나
  호출 차단 위험이 있다.
- DART 재무제표의 감가상각비 계정 태깅이 기업마다 상이해 EBITDA 산출 정확도에
  편차가 있을 수 있다.
