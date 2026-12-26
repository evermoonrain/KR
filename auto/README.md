# 한국 주식 스캐너 (자동화 버전)

GitHub Actions에서 자동 실행하기 위한 버전. 기존 PC 키움 전용 스캐너
(`stock-scanner-kr`)의 지표·분류·보고서 로직을 그대로 재사용하고,
데이터 공급자만 교체했다.

## 데이터 공급자

- `auto` (기본): 환경변수 `KRX_API_KEY`가 있으면 KRX OPEN API, 없으면 Yahoo
- `yahoo`: Yahoo Finance chart API 일봉 (코스피 .KS / 코스닥 .KQ, 수정종가 기준)
- `krx`: KRX OPEN API 유가증권·코스닥 일별매매정보
  (basDd 전 종목 스냅샷을 날짜별 호출해 조립, 다음 영업일 08:00 공개,
  비수정 가격). 키는 환경변수에서만 읽고 코드/로그에 남기지 않는다.
- `kiwoom`, `yfinance`: 기존 공급자 (PC용, 자동화에서는 미사용)

## 유니버스

`universe.csv` 고정 목록 300종목: 네이버증권 시가총액 순위 기준
코스피 시총 상위 200 + 코스닥 시총 상위 100 근사 (2026-12-26 확보,
우선주 제외). 실제 코스피200/코스닥150 구성종목과 다를 수 있다.

## 실행

```bash
pip install -r requirements.txt
python scanner_kr.py scan                    # auto
python scanner_kr.py scan --provider yahoo --as-of 2026-12-24   # 검증용 기준일
KRX_API_KEY=... python scanner_kr.py scan --provider krx
```

결과: `output/KR_Scanner_<기준일>.xlsx`, 추적 DB `data/tracking.db`.

## 자동 실행 (초안)

`.github/workflows/scan.yml`: 평일 16:10 KST 미리보기 실행,
엑셀 아티팩트 업로드. KRX 키 등록 후 다음 영업일 08:05 확정 실행으로
전환 검토 (워크플로 주석 참조).

## 검증 기록

2026-12-24 기준 Yahoo 스캔: 성공 293/300, 0단계 9 · 1단계 7 · 2단계 8 ·
0선 위 169 · 미분류 100. 기존 키움 결과(298/300, 10·10·7·173·98)와
단계별 ±3 이내. 차이는 유니버스 구성 차이와 신규 상장 종목 일봉 부족이
주원인으로 보인다.
