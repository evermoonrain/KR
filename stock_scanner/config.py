"""설정. 비밀값은 코드에 넣지 않고 환경변수로만 받는다."""
from __future__ import annotations
import os
from dataclasses import dataclass


@dataclass
class Config:
    # 데이터 품질 (모든 스캐너/타임프레임 공통 기준)
    max_stale_calendar_days: int = 5      # 마지막 완성 봉이 이보다 오래되면 실패 처리
    min_success_rate: float = 0.85        # 종목 수집 성공률이 이 미만이면 비정상 종료
    min_daily_bars: int = 260             # 월봉 지표까지 계산할 최소 일봉 수
    market_close_buffer_min: int = 40     # 15:30 장 마감 + 40분 뒤부터 당일 봉을 완성으로 봄

    # 지표 파라미터
    kdj_period: int = 9
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    rsi_period: int = 14

    # 유니버스
    kosdaq_count: int = 100               # 코스닥150 구성종목 중 시총 상위 N (근사, README 참조)

    @classmethod
    def from_env(cls) -> "Config":
        c = cls()
        if v := os.getenv("SCANNER_MIN_SUCCESS_RATE"):
            c.min_success_rate = float(v)
        if v := os.getenv("SCANNER_MAX_STALE_DAYS"):
            c.max_stale_calendar_days = int(v)
        if v := os.getenv("SCANNER_KOSDAQ_COUNT"):
            c.kosdaq_count = int(v)
        return c


def kiwoom_credentials() -> tuple[str, str]:
    """키움 REST API 키. 환경변수 KIWOOM_APP_KEY / KIWOOM_APP_SECRET 에서만 읽는다."""
    key = os.getenv("KIWOOM_APP_KEY", "").strip()
    secret = os.getenv("KIWOOM_APP_SECRET", "").strip()
    if not key or not secret:
        raise RuntimeError(
            "키움 API 키가 없습니다. 환경변수 KIWOOM_APP_KEY, KIWOOM_APP_SECRET 를 설정하세요. "
            "(코드에 키를 직접 적지 마세요)"
        )
    return key, secret
