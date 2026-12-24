"""지표 계산: L2KDJ, MACD, RSI, OBV.

L2KDJ 정의 (이 프로젝트 기준, README에 명시):
  RSV = (종가 - N일 최저가) / (N일 최고가 - N일 최저가) * 100
  K1 = RSV의 EMA(alpha=1/3),  K = K1의 EMA(alpha=1/3)   <- 2겹 평활(L2)
  D1 = K의 EMA(alpha=1/3),    D = D1의 EMA(alpha=1/3)
  J  = 3K - 2D
표준 KDJ(1겹 평활)보다 노이즈가 적고 신호가 조금 늦다.
"""
from __future__ import annotations
import numpy as np
import pandas as pd


def _ema(s: pd.Series, alpha: float) -> pd.Series:
    return s.ewm(alpha=alpha, adjust=False, min_periods=1).mean()


def l2kdj(df: pd.DataFrame, period: int = 9) -> pd.DataFrame:
    low_n = df["Low"].rolling(period).min()
    high_n = df["High"].rolling(period).max()
    rng = (high_n - low_n).replace(0, np.nan)
    rsv = ((df["Close"] - low_n) / rng * 100).fillna(50.0)
    k = _ema(_ema(rsv, 1 / 3), 1 / 3)
    d = _ema(_ema(k, 1 / 3), 1 / 3)
    return pd.DataFrame({"K": k, "D": d, "J": 3 * k - 2 * d}, index=df.index)


def macd(df: pd.DataFrame, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    ema_fast = df["Close"].ewm(span=fast, adjust=False).mean()
    ema_slow = df["Close"].ewm(span=slow, adjust=False).mean()
    line = ema_fast - ema_slow
    sig = line.ewm(span=signal, adjust=False).mean()
    return pd.DataFrame({"MACD": line, "Signal": sig, "Hist": line - sig}, index=df.index)


def rsi(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Wilder RSI. 하락이 전혀 없는 구간은 100, 상승이 전혀 없으면 0."""
    delta = df["Close"].diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    out = out.where(avg_loss != 0, 100.0)   # 손실 0 + 이익 있음 -> 100
    out = out.where(~((avg_loss == 0) & (avg_gain == 0)), 50.0)  # 둘 다 0 -> 50
    return out.rename("RSI")


def obv(df: pd.DataFrame) -> pd.DataFrame:
    direction = np.sign(df["Close"].diff()).fillna(0)
    line = (direction * df["Volume"]).cumsum()
    sig = line.ewm(span=20, adjust=False).mean()
    return pd.DataFrame({"OBV": line, "OBV_Signal": sig}, index=df.index)


def cmf(df: pd.DataFrame, period: int = 20) -> pd.Series:
    """Chaikin Money Flow. 수급 '추정' 지표일 뿐 실제 기관 매매가 아니다."""
    rng = (df["High"] - df["Low"]).replace(0, np.nan)
    mfm = ((df["Close"] - df["Low"]) - (df["High"] - df["Close"])) / rng
    return (mfm.fillna(0) * df["Volume"]).rolling(period).sum() / df["Volume"].rolling(period).sum()


def signal_state(fast: pd.Series, slow: pd.Series, bottom_value: float | None = None) -> str:
    """마지막 완성 봉 기준 신호 상태.

    GC: 이번 봉 골든크로스 / B: 바닥권(K<35 등)에서 발생한 골든크로스 /
    IM: 크로스 임박(아래에서 간격 축소 + fast 상승) / UP: fast>slow / DN: fast<=slow
    """
    if len(fast) < 3 or pd.isna(fast.iloc[-1]) or pd.isna(slow.iloc[-1]):
        return "-"
    f, s, pf, ps = fast.iloc[-1], slow.iloc[-1], fast.iloc[-2], slow.iloc[-2]
    if pf <= ps and f > s:
        if bottom_value is not None and bottom_value < 35:
            return "B"
        return "GC"
    if f <= s and f > pf and (s - f) < (ps - pf):
        return "IM"
    return "UP" if f > s else "DN"


def timeframe_snapshot(df: pd.DataFrame, cfg) -> dict:
    """한 타임프레임(일/주/월)의 마지막 완성 봉 지표 스냅샷."""
    kdj = l2kdj(df, cfg.kdj_period)
    mac = macd(df, cfg.macd_fast, cfg.macd_slow, cfg.macd_signal)
    r = rsi(df, cfg.rsi_period)
    o = obv(df)
    return {
        "bars": len(df),
        "last_date": str(df.index[-1].date()),
        "close": float(df["Close"].iloc[-1]),
        "K": float(kdj["K"].iloc[-1]), "D": float(kdj["D"].iloc[-1]), "J": float(kdj["J"].iloc[-1]),
        "kdj_state": signal_state(kdj["K"], kdj["D"], bottom_value=float(kdj["K"].iloc[-1])),
        "MACD": float(mac["MACD"].iloc[-1]), "MACD_Hist": float(mac["Hist"].iloc[-1]),
        "macd_state": signal_state(mac["MACD"], mac["Signal"],
                                   bottom_value=0 if mac["MACD"].iloc[-1] <= 0 else 100),
        "RSI": float(r.iloc[-1]) if pd.notna(r.iloc[-1]) else None,
        "rsi_state": signal_state(r, pd.Series(50.0, index=r.index)),
        "OBV": float(o["OBV"].iloc[-1]),
        "obv_state": signal_state(o["OBV"], o["OBV_Signal"]),
        "obv_slope_5": float(o["OBV"].iloc[-1] - o["OBV"].iloc[-6]) if len(o) > 5 else 0.0,
    }
