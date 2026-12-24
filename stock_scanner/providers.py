"""데이터 공급자와 통일된 신선도·완성 봉 검사.

모든 공급자는 같은 형태의 일봉 DataFrame을 반환한다:
  index=날짜(DatetimeIndex, 오름차순), columns=Open/High/Low/Close/Volume
검사(validate_daily)는 공급자와 무관하게 동일하게 적용된다.
"""
from __future__ import annotations
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pandas as pd

KST = ZoneInfo("Asia/Seoul")
COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


class DataQualityError(Exception):
    pass


def validate_daily(df: pd.DataFrame, cfg, now: datetime | None = None) -> pd.DataFrame:
    """완성 봉만 남기고 신선도를 검사한다. 기준 미달이면 DataQualityError."""
    now = now or datetime.now(KST)
    if df is None or df.empty:
        raise DataQualityError("데이터 없음")
    df = df.copy()
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna(subset=COLUMNS)                      # 미완성/결측 봉 제거
    df = df[(df["Close"] > 0) & (df["Volume"] >= 0)]
    # 장중(마감+버퍼 전)에는 당일 봉을 미완성으로 보고 제외
    today = now.date()
    close_ready = now.replace(hour=15, minute=30) + timedelta(minutes=cfg.market_close_buffer_min)
    if len(df) and df.index[-1].date() == today and now < close_ready:
        df = df.iloc[:-1]
    if len(df) < cfg.min_daily_bars:
        raise DataQualityError(f"일봉 부족: {len(df)} < {cfg.min_daily_bars}")
    last = df.index[-1].date()
    if last > today:
        raise DataQualityError(f"미래 날짜 봉: {last}")
    if (today - last).days > cfg.max_stale_calendar_days:
        raise DataQualityError(f"데이터 오래됨: 마지막 봉 {last}, 오늘 {today}")
    return df


def resample_completed(daily: pd.DataFrame, rule: str) -> pd.DataFrame:
    """주봉(W-FRI)/월봉(ME) 리샘플링. 기간이 끝나지 않은 마지막 봉은 제외한다."""
    agg = {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
    out = daily.resample(rule).agg(agg).dropna(subset=COLUMNS)
    if len(out) and out.index[-1].date() > daily.index[-1].date():
        out = out.iloc[:-1]   # 아직 끝나지 않은 주/월
    return out


# ---------------------------------------------------------------- yfinance
def fetch_yfinance(tickers: list[dict], period: str = "5y") -> dict[str, pd.DataFrame]:
    """tickers: [{'code':'005930','market':'KOSPI'}, ...] -> {code: 일봉}"""
    import yfinance as yf
    symbols = {t["code"]: t["code"] + (".KS" if t["market"] == "KOSPI" else ".KQ") for t in tickers}
    raw = yf.download(list(symbols.values()), period=period, auto_adjust=True,
                      group_by="ticker", progress=False, threads=True)
    result: dict[str, pd.DataFrame] = {}
    for code, sym in symbols.items():
        try:
            sub = raw[sym][COLUMNS] if len(symbols) > 1 else raw[COLUMNS]
        except Exception:
            continue
        if sub.dropna(how="all").empty:
            continue
        result[code] = sub
    return result


# ---------------------------------------------------------------- 키움 REST
class KiwoomProvider:
    """키움증권 REST API. 키는 환경변수에서만 읽는다 (config.kiwoom_credentials).

    주의: 실제 키로 검증하지 못한 코드다. 엔드포인트/응답 필드는 키움 개발자
    문서(ka10081 주식일봉차트조회요청)로 한 번 대조한 뒤 사용할 것.
    """
    def __init__(self, base_url: str | None = None, min_interval_sec: float = 0.25):
        import os
        from .config import kiwoom_credentials
        self.app_key, self.app_secret = kiwoom_credentials()
        if base_url is None:
            # 모의투자 키는 KIWOOM_MOCK=1 로 mockapi 도메인 사용
            mock = os.getenv("KIWOOM_MOCK", "").strip() in ("1", "true", "True")
            base_url = "https://mockapi.kiwoom.com" if mock else "https://api.kiwoom.com"
        self.base_url = base_url.rstrip("/")
        self.min_interval_sec = min_interval_sec  # 호출 간격 (rate limit 방지)
        self._token: str | None = None
        self._last_call = 0.0

    def _throttle(self):
        import time
        wait = self.min_interval_sec - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    def _get_token(self) -> str:
        import requests
        if self._token:
            return self._token
        self._throttle()
        r = requests.post(f"{self.base_url}/oauth2/token", timeout=15, json={
            "grant_type": "client_credentials",
            "appkey": self.app_key, "secretkey": self.app_secret,
        })
        r.raise_for_status()
        body = r.json()
        if str(body.get("return_code", "0")) != "0" or not body.get("token"):
            # IP 미등록·지정단말 인증 실패 등이 여기로 온다 (키 값은 로그에 남기지 않음)
            raise DataQualityError(
                f"키움 토큰 발급 실패: {body.get('return_msg', '사유 없음')} "
                "(실전 키는 실행 IP 등록 여부, 모의 키는 KIWOOM_MOCK=1 확인)")
        self._token = body["token"]
        return self._token

    def fetch_daily(self, code: str, base_date: str | None = None,
                    years: int = 5) -> pd.DataFrame:
        """ka10081 일봉. cont-yn/next-key 연속조회로 years년치까지 과거로 수집한다.

        수정주가(upd_stkpc_tp=1)는 기준일(base_dt)에서 연속조회해야
        액면분할 이전 구간까지 수정주가로 나온다.
        """
        import requests
        base_date = base_date or datetime.now(KST).strftime("%Y%m%d")
        cutoff = (datetime.strptime(base_date, "%Y%m%d")
                  - timedelta(days=365 * years + 30)).strftime("%Y%m%d")
        rows, cont_yn, next_key = [], "N", ""
        for _ in range(20):  # 안전 상한: 최대 20페이지
            self._throttle()
            r = requests.post(f"{self.base_url}/api/dostk/chart", timeout=15,
                              headers={"authorization": f"Bearer {self._get_token()}",
                                       "api-id": "ka10081",
                                       "cont-yn": cont_yn, "next-key": next_key},
                              json={"stk_cd": code, "base_dt": base_date,
                                    "upd_stkpc_tp": "1"})
            r.raise_for_status()
            body = r.json()
            if str(body.get("return_code", "0")) != "0":
                raise DataQualityError(
                    f"키움 일봉 조회 실패 {code}: {body.get('return_msg', '사유 없음')}")
            page = body.get("stk_dt_pole_chart_qry", [])
            if not page:
                break
            rows.extend(page)
            oldest = min(str(p.get("dt", "99999999")) for p in page)
            cont_yn = r.headers.get("cont-yn", "N")
            next_key = r.headers.get("next-key", "")
            if cont_yn != "Y" or oldest <= cutoff:
                break
        if not rows:
            raise DataQualityError(f"키움 응답에 일봉 없음: {code}")
        df = pd.DataFrame(rows)
        df["date"] = pd.to_datetime(df["dt"], format="%Y%m%d")
        df = df.set_index("date").sort_index()
        out = pd.DataFrame({
            "Open": df["open_pric"].astype(float).abs(),
            "High": df["high_pric"].astype(float).abs(),
            "Low": df["low_pric"].astype(float).abs(),
            "Close": df["cur_prc"].astype(float).abs(),
            "Volume": df["trde_qty"].astype(float),
        })
        return out


# ---------------------------------------------------------------- CSV (테스트/백테스트용)
def fetch_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=["date"], index_col="date")
    return df[COLUMNS]
