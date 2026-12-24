"""바닥권 1·2·3단계 분류와 점수.

단계 정의 (사용자 설명서 v7 구조를 단순화해 계승):
  1단계 바닥포착: KDJ/MACD 매수 신호가 아직 안 터진 바닥 매집 구간
  2단계 KDJ출발 : L2KDJ가 바닥에서 먼저 출발, MACD는 아직 0선 아래/임박
  3단계 MACD확인: MACD가 0선 아래에서 B/GC를 찍어 반등 확인
  above0        : 이미 0선 위 추세 (바닥 후보와 섞지 않음)

점수는 경험적 가중합이다. 패턴 성적표(tracking)로 검증되기 전까지
'추천 근거'가 아니라 '정렬 기준'으로만 쓴다.
"""
from __future__ import annotations

TFS = ("daily", "weekly", "monthly")
ACTIVE = {"B", "GC", "IM"}


def classify(snaps: dict, extra: dict) -> dict:
    """snaps: {daily/weekly/monthly: timeframe_snapshot}, extra: 거래량비·CMF 등"""
    active_tfs = [tf for tf in TFS
                  if snaps[tf]["kdj_state"] in ACTIVE or snaps[tf]["macd_state"] in ACTIVE]
    below_tfs = [tf for tf in active_tfs if snaps[tf]["MACD"] <= 0]
    above_tfs = [tf for tf in active_tfs if snaps[tf]["MACD"] > 0]
    ref_k = snaps["monthly"]["K"] if snaps["monthly"]["bars"] >= 12 else \
        snaps["weekly"]["K"] if snaps["weekly"]["bars"] >= 12 else snaps["daily"]["K"]
    wm_high = snaps["weekly"]["K"] >= 72 or snaps["monthly"]["K"] >= 72
    wm_both_above = snaps["weekly"]["MACD"] > 0 and snaps["monthly"]["MACD"] > 0

    is_bottom = (not wm_both_above) and (
        (bool(below_tfs) and not wm_high)
        or (any(snaps[tf]["K"] < 42 for tf in TFS) and any(snaps[tf]["MACD"] <= 0 for tf in TFS))
    )

    stage = None
    if is_bottom:
        if snaps["monthly"]["K"] <= 30 \
                and snaps["monthly"]["RSI"] is not None and snaps["monthly"]["RSI"] <= 40 \
                and snaps["monthly"]["MACD"] <= 0 \
                and snaps["weekly"]["K"] <= 20 \
                and snaps["weekly"]["RSI"] is not None and snaps["weekly"]["RSI"] <= 40 \
                and snaps["weekly"]["kdj_state"] not in {"B", "GC"} \
                and snaps["daily"]["kdj_state"] in {"B", "IM", "DN"} \
                and snaps["daily"]["K"] <= 30:
            # 1단계 바닥포착: 월봉 바닥권 + 주봉 바닥(골든크로스 전) 상태에서
            # 일봉 L2KDJ B 신호가 나올 때쯤인 종목. (한전KPS 2026-11-26,
            # 롯데정밀화학 2026-11-23 사례 기준)
            stage = "step1"
        elif snaps["monthly"]["K"] <= 30 \
                and snaps["monthly"]["RSI"] is not None and snaps["monthly"]["RSI"] <= 40 \
                and snaps["monthly"]["MACD"] <= 0 \
                and snaps["weekly"]["K"] <= 20 \
                and snaps["weekly"]["RSI"] is not None and snaps["weekly"]["RSI"] <= 40 \
                and snaps["weekly"]["kdj_state"] not in {"B", "GC"}:
            # 0단계 바닥: 월봉·주봉 바닥권이지만 일봉이 이미 출발한 종목.
            stage = "step0"
        elif any(snaps[tf]["macd_state"] in {"B", "GC"} and snaps[tf]["MACD"] <= 0 for tf in TFS):
            stage = "step3"
        elif any(snaps[tf]["kdj_state"] in {"B", "GC"} for tf in TFS) and \
                (any(snaps[tf]["MACD"] <= 0 for tf in TFS)
                 or any(snaps[tf]["macd_state"] == "IM" and snaps[tf]["MACD"] <= 0 for tf in TFS)):
            stage = "step2"
    elif above_tfs or wm_both_above:
        stage = "above0"

    score, reasons = _score(snaps, extra, stage, ref_k, below_tfs)
    return {"stage": stage, "score": score, "score_reasons": reasons,
            "ref_k": round(ref_k, 1), "below_tfs": below_tfs, "active_tfs": active_tfs}


def _score(snaps, extra, stage, ref_k, below_tfs):
    score, reasons = 0, []
    def add(points, label):
        nonlocal score
        score += points
        reasons.append(f"{label}{points:+d}")

    # 수급 추정 (실제 기관/고래 매매가 아님)
    if extra.get("cmf", 0) > 0:
        add(8, "CMF>0 ")
    vr = extra.get("volume_ratio", 0)
    if vr >= 1.3:
        add(8, "거래량비≥1.3 ")
    elif vr >= 1.0:
        add(3, "거래량비≥1.0 ")

    # 멀티 타임프레임 신호
    weights = {"monthly": {"GC": 14, "B": 15, "IM": 11},
               "weekly": {"GC": 12, "B": 13, "IM": 9},
               "daily": {"GC": 8, "B": 10, "IM": 6}}
    for tf in TFS:
        for kind in ("kdj_state", "macd_state"):
            st = snaps[tf][kind]
            if st in weights[tf]:
                add(weights[tf][st], f"{tf[:1].upper()}-{kind.split('_')[0].upper()} {st} ")

    if stage in {"step1", "step2", "step3"}:
        if ref_k < 25:
            add(12, "기준K<25 ")
        elif ref_k < 40:
            add(7, "기준K<40 ")
        if len(below_tfs) >= 2:
            add(6, "0선아래 2개+ ")
        dk, bb = snaps["daily"]["K"], extra.get("bb_mid_pct", 0)
        if dk < 25 and bb <= 0:
            add(15, "일봉바닥 ")
        elif dk < 35 and bb <= 0:
            add(10, "일봉바닥 ")
        if bb >= 8.0 or dk >= 70:
            add(-12, "과열 ")

    # RSI·OBV: 위험 감점 / 돌파 가점
    rsi_d = snaps["daily"]["RSI"]
    if rsi_d is not None and rsi_d >= 70:
        add(-10, "RSI과매수 ")
    if rsi_d is not None and rsi_d <= 30 and stage in {"step1", "step2"}:
        add(6, "RSI과매도 ")
    bonus = 0
    for tf in ("daily", "weekly"):
        for kind in ("rsi_state", "obv_state"):
            if snaps[tf][kind] in {"GC", "IM"} and bonus < 15:
                bonus += 5
    if bonus:
        add(bonus, "RSI·OBV돌파/임박 ")
    return score, "; ".join(reasons)
