"""유니버스: 코스피200(실제 구성종목) + 코스닥100(근사).

- 코스피200: pykrx 지수 1028 구성종목 (실제 구성종목)
- 코스닥100: 공식 '코스닥100' 지수가 없어, 코스닥150(지수 2203) 실제
  구성종목 중 시가총액 상위 100종목으로 근사한다. 결과물에 근사임을 명시한다.
- pykrx를 쓸 수 없으면 universe.csv(코드,종목명,시장) 파일로 대체한다.
"""
from __future__ import annotations
import csv
import os


def load_universe(kosdaq_count: int = 100, csv_path: str | None = None) -> tuple[list[dict], str]:
    """(종목 목록, 유니버스 출처 설명) 반환. 종목: {code, name, market}"""
    try:
        return _from_pykrx(kosdaq_count)
    except Exception as e:
        # pykrx는 KRX 로그인(KRX_ID/KRX_PW)이 필요해질 수 있다.
        # 실패하면 FinanceDataReader 시총 상위로 근사하고, 그것도 안 되면 CSV.
        try:
            items, note = _from_fdr(kosdaq_count)
            return items, f"{note} (pykrx 실패: {e})"
        except Exception:
            pass
        path = csv_path or os.path.join(os.path.dirname(__file__), "..", "universe.csv")
        if os.path.exists(path):
            return _from_csv(path), f"universe.csv 파일 (pykrx 실패: {e})"
        raise RuntimeError(
            f"유니버스를 가져오지 못했습니다 (pykrx: {e}). "
            "KRX_ID/KRX_PW 환경변수를 설정하거나 universe.csv를 준비하세요."
        ) from e


def _from_fdr(kosdaq_count: int) -> tuple[list[dict], str]:
    """FinanceDataReader 상장 목록에서 시총 상위 종목으로 근사한다.

    실제 지수 구성종목이 아니므로 결과물에 근사임을 명시한다.
    우선주(종목코드 끝자리 0이 아님)는 제외한다.
    """
    import FinanceDataReader as fdr
    items = []
    for market, count in (("KOSPI", 200), ("KOSDAQ", kosdaq_count)):
        listing = fdr.StockListing(market)
        listing["Code"] = listing["Code"].astype(str).str.zfill(6)
        listing = listing[listing["Code"].str.endswith("0")]
        top = listing.sort_values("Marcap", ascending=False).head(count)
        if len(top) < count * 0.8:
            raise RuntimeError(f"{market} 종목 수 이상: {len(top)}")
        items += [{"code": r["Code"], "name": str(r["Name"]), "market": market}
                  for _, r in top.iterrows()]
    note = (f"코스피 시총 상위 200개 + 코스닥 시총 상위 {kosdaq_count}개 "
            "(FinanceDataReader 기준 근사, 실제 지수 구성종목 아님)")
    return items, note


def _from_pykrx(kosdaq_count: int) -> tuple[list[dict], str]:
    from pykrx import stock
    kospi200 = stock.get_index_portfolio_deposit_file("1028")
    kosdaq150 = stock.get_index_portfolio_deposit_file("2203")
    if len(kospi200) < 150 or len(kosdaq150) < 100:
        raise RuntimeError(f"구성종목 수 이상: 코스피200={len(kospi200)}, 코스닥150={len(kosdaq150)}")

    # 코스닥150 중 시총 상위 kosdaq_count 종목 (근사)
    kosdaq_top = _top_by_market_cap(kosdaq150, kosdaq_count)

    items = [{"code": c, "name": _name(stock, c), "market": "KOSPI"} for c in kospi200]
    items += [{"code": c, "name": _name(stock, c), "market": "KOSDAQ"} for c in kosdaq_top]
    note = (f"코스피200 실제 구성종목 {len(kospi200)}개 + "
            f"코스닥150 구성종목 중 시총 상위 {len(kosdaq_top)}개(코스닥100 근사)")
    return items, note


def _top_by_market_cap(codes: list[str], n: int) -> list[str]:
    try:
        import FinanceDataReader as fdr
        listing = fdr.StockListing("KOSDAQ")
        cap = {str(r["Code"]).zfill(6): r.get("Marcap", 0) for _, r in listing.iterrows()}
        return sorted(codes, key=lambda c: cap.get(c, 0), reverse=True)[:n]
    except Exception:
        return codes[:n]  # 시총 조회 실패 시 구성종목 순서 앞부분 (근사, 순서 보장 없음)


def _name(stock, code: str) -> str:
    try:
        return stock.get_market_ticker_name(code)
    except Exception:
        return code


def _from_csv(path: str) -> list[dict]:
    with open(path, encoding="utf-8-sig") as f:
        return [{"code": r["code"].strip().zfill(6), "name": r.get("name", "").strip(),
                 "market": r["market"].strip().upper()} for r in csv.DictReader(f)]


def load_universe_csv(path) -> tuple[list[dict], str]:
    """universe.csv(코드,종목명,시장) 로드.

    현재 파일 출처: 네이버증권 시가총액 순위 기준 코스피 시총 상위 200 +
    코스닥 시총 상위 100 근사 (2026-12-26 백테스트에서 확보, 우선주 제외).
    실제 코스피200/코스닥150 구성종목과 다를 수 있다.
    """
    items = _from_csv(str(path))
    note = ("코스피 시총 상위 200 + 코스닥 시총 상위 100 근사 "
            "(네이버증권 시총 순위, universe.csv 고정 목록)")
    return items, note
