"""Excel/CSV 보고서."""
from __future__ import annotations
import pandas as pd

STAGE_LABEL = {"step0": "0단계 바닥", "step1": "1단계 바닥포착", "step2": "2단계 KDJ출발",
               "step3": "3단계 MACD확인", "above0": "0선 위", None: "미분류"}


def to_frame(rows: list[dict]) -> pd.DataFrame:
    flat = []
    for r in rows:
        f = {"code": r["code"], "name": r["name"], "market": r["market"],
             "stage": STAGE_LABEL.get(r["stage"], r["stage"]), "score": r["score"],
             "close": r["close"], "ref_k": r["ref_k"],
             "volume_ratio": r.get("volume_ratio"), "cmf": r.get("cmf"),
             "score_reasons": r.get("score_reasons", "")}
        for tf in ("daily", "weekly", "monthly"):
            s = r[tf]
            p = tf[0].upper()
            f[f"{p}_K"] = round(s["K"], 1)
            f[f"{p}_KDJ"] = s["kdj_state"]
            f[f"{p}_MACD"] = round(s["MACD"], 2)
            f[f"{p}_MACD상태"] = s["macd_state"]
            f[f"{p}_RSI"] = round(s["RSI"], 1) if s["RSI"] is not None else None
            f[f"{p}_OBV상태"] = s["obv_state"]
        flat.append(f)
    return pd.DataFrame(flat).sort_values(["stage", "score"], ascending=[True, False])


def write_excel(rows: list[dict], path: str, meta: dict) -> str:
    df = to_frame(rows)
    with pd.ExcelWriter(path, engine="openpyxl") as xl:
        pd.DataFrame([meta]).T.to_excel(xl, sheet_name="요약", header=False)
        df.to_excel(xl, sheet_name="전체", index=False)
        for stage, label in STAGE_LABEL.items():
            if stage is None:
                continue
            sub = df[df["stage"] == label]
            sub.to_excel(xl, sheet_name=label[:20], index=False)
    return path
