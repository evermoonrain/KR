#!/usr/bin/env python3
"""한국 주식 스캐너 실행 진입점.

사용법:
  python scanner_kr.py scan [--provider yfinance|kiwoom] [--limit N]
  python scanner_kr.py pattern-report [--horizon 10]

종료 코드: 0 정상 / 2 데이터 품질·성공률 기준 미달 / 1 기타 오류
기준 미달 시 보고서를 만들지 않고 비정상 종료한다 (조용한 실패 방지).
"""
from __future__ import annotations
import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from stock_scanner import indicators, providers, tracking  # noqa: E402
from stock_scanner.classify import classify  # noqa: E402
from stock_scanner.config import Config  # noqa: E402
from stock_scanner.report import STAGE_LABEL, write_excel  # noqa: E402
from stock_scanner.universe import load_universe_csv  # noqa: E402

ROOT = Path(__file__).parent


def scan_one(item: dict, daily, cfg: Config) -> dict:
    daily = providers.validate_daily(daily, cfg)
    weekly = providers.resample_completed(daily, "W-FRI")
    monthly = providers.resample_completed(daily, "ME")
    if len(weekly) < 30 or len(monthly) < 12:
        raise providers.DataQualityError(f"주/월봉 부족: 주{len(weekly)} 월{len(monthly)}")
    snaps = {"daily": indicators.timeframe_snapshot(daily, cfg),
             "weekly": indicators.timeframe_snapshot(weekly, cfg),
             "monthly": indicators.timeframe_snapshot(monthly, cfg)}
    vol20 = daily["Volume"].iloc[-21:-1].mean()
    extra = {
        "volume_ratio": round(float(daily["Volume"].iloc[-1] / vol20), 2) if vol20 else 0,
        "cmf": round(float(indicators.cmf(daily).iloc[-1]), 3),
        "bb_mid_pct": round(float((daily["Close"].iloc[-1] / daily["Close"].rolling(20).mean().iloc[-1] - 1) * 100), 2),
    }
    result = classify(snaps, extra)
    return {**item, "close": snaps["daily"]["close"], "last_date": snaps["daily"]["last_date"],
            **snaps, **extra, **result}


def cmd_scan(args) -> int:
    cfg = Config.from_env()
    universe, note = load_universe_csv(ROOT / "universe.csv")
    if args.limit:
        universe = universe[: args.limit]
    print(f"유니버스: {note} / 대상 {len(universe)}종목 / 공급자 {args.provider}")

    provider = args.provider
    if provider == "auto":
        import os
        provider = "krx" if os.getenv("KRX_API_KEY", "").strip() else "yahoo"
        print(f"자동 공급자 선택: {provider}")
    if provider == "krx":
        raw = providers.KrxProvider().fetch_universe(universe)
    elif provider == "yahoo":
        raw = providers.fetch_yahoo_chart(universe)
    elif provider == "kiwoom":
        provider = providers.KiwoomProvider()
        raw = {}
        for item in universe:
            try:
                raw[item["code"]] = provider.fetch_daily(item["code"])
            except Exception as e:
                print(f"  수집 실패 {item['code']}: {e}", file=sys.stderr)
    else:
        raw = providers.fetch_yfinance(universe)
    if args.as_of:
        import pandas as pd
        cutoff = pd.Timestamp(args.as_of)
        raw = {c: df[df.index <= cutoff] for c, df in raw.items()}

    rows, failures = [], []
    for item in universe:
        df = raw.get(item["code"])
        if df is None:
            failures.append((item["code"], "수집 실패"))
            continue
        try:
            rows.append(scan_one(item, df, cfg))
        except Exception as e:
            failures.append((item["code"], str(e)))

    rate = len(rows) / len(universe) if universe else 0
    print(f"성공 {len(rows)}/{len(universe)} ({rate:.1%}), 실패 {len(failures)}")
    for code, why in failures[:10]:
        print(f"  실패 {code}: {why}", file=sys.stderr)
    if rate < cfg.min_success_rate:
        print(f"성공률 {rate:.1%} < 기준 {cfg.min_success_rate:.0%} -> 비정상 종료, 보고서 없음",
              file=sys.stderr)
        return 2

    scan_date = max(r["last_date"] for r in rows)
    counts = {label: sum(1 for r in rows if r["stage"] == stage)
              for stage, label in STAGE_LABEL.items() if stage}
    print(f"기준일 {scan_date} / 단계별 {counts}")

    out = ROOT / "output" / f"KR_Scanner_{scan_date}.xlsx"
    out.parent.mkdir(exist_ok=True)
    write_excel(rows, str(out), {"기준일": scan_date, "유니버스": note,
                                 "대상": len(universe), "성공": len(rows), **counts})
    print(f"보고서: {out}")

    conn = tracking.connect(ROOT / "data" / "tracking.db")
    n = tracking.record_scan(conn, scan_date, note, len(universe), rows)
    print(f"패턴 추적 저장: {n}종목 (전 종목, Top N 아님)")
    return 0


def cmd_pattern_report(args) -> int:
    conn = tracking.connect(ROOT / "data" / "tracking.db")
    report = tracking.pattern_report(conn, args.horizon)
    if not report:
        print("아직 성과가 채워진 표본이 없습니다. 스캔을 쌓고 update_outcomes를 실행하세요.")
        return 0
    for r in report:
        flag = "" if r["sample_ok"] else " (표본 부족)"
        print(f"{r['stage']} 점수{r['score_bucket']}: n={r['n']} 승률{r['win_rate_pct']}% "
              f"평균{r['avg_return_pct']}% MFE{r['avg_mfe_pct']}% MAE{r['avg_mae_pct']}%{flag}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="한국 주식 스캐너")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--provider", choices=["auto", "yahoo", "krx", "yfinance", "kiwoom"], default="auto")
    s.add_argument("--as-of", default="", help="기준일 상한 YYYY-MM-DD (검증용)")
    s.add_argument("--limit", type=int, default=0, help="테스트용 종목 수 제한")
    s.set_defaults(fn=cmd_scan)
    r = sub.add_parser("pattern-report")
    r.add_argument("--horizon", type=int, default=10)
    r.set_defaults(fn=cmd_pattern_report)
    args = p.parse_args()
    try:
        return args.fn(args)
    except Exception as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
