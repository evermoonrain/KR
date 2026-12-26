"""패턴 추적 저장소 (SQLite).

Top N만 추적하지 않는다. 스캔마다 분류된 '모든' 종목의 신호 스냅샷을
저장하고, 이후 가격으로 성과를 채워 패턴 성적표를 만든다.
표본이 쌓인 뒤에야 어떤 패턴이 실제로 먹히는지 판단할 수 있다.
"""
from __future__ import annotations
import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS scans (
  scan_date TEXT PRIMARY KEY, universe_note TEXT, total INTEGER, succeeded INTEGER
);
CREATE TABLE IF NOT EXISTS signals (
  scan_date TEXT, code TEXT, name TEXT, market TEXT,
  stage TEXT, score INTEGER, ref_k REAL, entry_close REAL,
  snapshot_json TEXT,
  PRIMARY KEY (scan_date, code)
);
CREATE TABLE IF NOT EXISTS outcomes (
  scan_date TEXT, code TEXT, horizon_days INTEGER,
  exit_close REAL, return_pct REAL, mfe_pct REAL, mae_pct REAL,
  PRIMARY KEY (scan_date, code, horizon_days)
);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    return conn


def record_scan(conn, scan_date: str, universe_note: str, total: int, rows: list[dict]) -> int:
    """분류된 전 종목 저장. 같은 날짜 재실행 시 덮어쓴다(중복 방지)."""
    conn.execute("INSERT OR REPLACE INTO scans VALUES (?,?,?,?)",
                 (scan_date, universe_note, total, len(rows)))
    conn.executemany(
        "INSERT OR REPLACE INTO signals VALUES (?,?,?,?,?,?,?,?,?)",
        [(scan_date, r["code"], r["name"], r["market"], r["stage"], r["score"],
          r["ref_k"], r["close"], json.dumps(r, ensure_ascii=False, default=str)) for r in rows])
    conn.commit()
    return len(rows)


def update_outcomes(conn, price_history: dict[str, "object"], horizons=(5, 10, 20)) -> int:
    """price_history: {code: 일봉 DataFrame}. 신호일 이후 horizon 거래일 성과 기록."""
    pending = conn.execute(
        "SELECT scan_date, code, entry_close FROM signals").fetchall()
    done = 0
    for scan_date, code, entry in pending:
        df = price_history.get(code)
        if df is None or not entry:
            continue
        future = df[df.index.strftime("%Y-%m-%d") > scan_date]
        for h in horizons:
            if len(future) < h:
                continue
            window = future.iloc[:h]
            exit_close = float(window["Close"].iloc[-1])
            conn.execute(
                "INSERT OR REPLACE INTO outcomes VALUES (?,?,?,?,?,?,?)",
                (scan_date, code, h, exit_close,
                 round((exit_close / entry - 1) * 100, 2),
                 round((window["High"].max() / entry - 1) * 100, 2),
                 round((window["Low"].min() / entry - 1) * 100, 2)))
            done += 1
    conn.commit()
    return done


def pattern_report(conn, horizon_days: int = 10) -> list[dict]:
    """단계별·점수구간별 성적. 표본 5개 미만은 sample_ok=False로 표시."""
    rows = conn.execute("""
        SELECT s.stage,
               CASE WHEN s.score>=75 THEN '75+' WHEN s.score>=65 THEN '65~74'
                    WHEN s.score>=55 THEN '55~64' ELSE '54-' END AS bucket,
               COUNT(*), AVG(o.return_pct), AVG(o.mfe_pct), AVG(o.mae_pct),
               AVG(CASE WHEN o.return_pct>0 THEN 1.0 ELSE 0 END)*100
        FROM signals s JOIN outcomes o
          ON s.scan_date=o.scan_date AND s.code=o.code AND o.horizon_days=?
        WHERE s.stage IS NOT NULL
        GROUP BY s.stage, bucket ORDER BY s.stage, bucket
    """, (horizon_days,)).fetchall()
    return [{"stage": r[0], "score_bucket": r[1], "n": r[2],
             "avg_return_pct": round(r[3], 2), "avg_mfe_pct": round(r[4], 2),
             "avg_mae_pct": round(r[5], 2), "win_rate_pct": round(r[6], 1),
             "sample_ok": r[2] >= 5} for r in rows]
