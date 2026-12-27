"""Yahoo Finance provider (split-adjusted daily prices, US dividends, FX fallback).

CRITICAL DOMAIN RULE (docs/specs/domain.md Section 2):
Always fetch with `auto_adjust=False` and read the `Close` column (split-adjusted ONLY),
NEVER `Adj Close` (which subtracts dividends and distorts historical dividend yields).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd
import yfinance as yf

from app.domain.models import DividendEvent, MacroPoint, Market, PricePoint


@dataclass
class YahooStockBundle:
    symbol: str
    name: str | None
    prices: list[PricePoint]
    dividends: list[DividendEvent]


def _candidate_symbols(market: Market, ticker: str) -> list[str]:
    clean = ticker.strip().upper()
    if market == "KR":
        if clean.endswith((".KS", ".KQ")):
            return [clean]
        return [f"{clean}.KS", f"{clean}.KQ"]
    return [clean]


def fetch_stock_prices_and_dividends(
    market: Market,
    ticker: str,
    start_date: date | None = None,
) -> YahooStockBundle:
    """Fetch split-adjusted daily close prices and dividend events from yfinance."""
    last_error: Exception | None = None

    for symbol in _candidate_symbols(market, ticker):
        try:
            yf_ticker = yf.Ticker(symbol)
            if start_date is not None:
                hist = yf_ticker.history(
                    start=start_date.isoformat(),
                    auto_adjust=False,
                    actions=True,
                )
            else:
                hist = yf_ticker.history(
                    period="max",
                    auto_adjust=False,
                    actions=True,
                )

            if hist is None or hist.empty:
                continue

            prices: list[PricePoint] = []
            dividends: list[DividendEvent] = []

            for ts, row in hist.iterrows():
                obs_date = ts.date() if hasattr(ts, "date") else pd.Timestamp(ts).date()
                close_val = row.get("Close")
                if pd.notna(close_val) and float(close_val) > 0:
                    prices.append(
                        PricePoint(
                            date=obs_date,
                            split_adjusted_close=round(float(close_val), 6),
                        )
                    )

                div_val = row.get("Dividends", 0.0)
                if pd.notna(div_val) and float(div_val) > 0:
                    dividends.append(
                        DividendEvent(
                            ex_date=obs_date,
                            amount=round(float(div_val), 6),
                            fiscal_year=obs_date.year,
                        )
                    )

            if not prices:
                continue

            name: str | None = None
            try:
                full_info = yf_ticker.info or {}
                name = full_info.get("shortName") or full_info.get("longName")
            except Exception:
                name = None

            return YahooStockBundle(
                symbol=symbol,
                name=name,
                prices=prices,
                dividends=dividends,
            )
        except Exception as exc:
            last_error = exc

    raise RuntimeError(
        f"Failed to fetch price history from yfinance for {market}:{ticker}"
        + (f" ({last_error})" if last_error else "")
    )


def fetch_usd_krw_fallback(start_date: date) -> list[MacroPoint]:
    """Fallback USD/KRW daily exchange rate via yfinance (`KRW=X`)."""
    hist = yf.Ticker("KRW=X").history(
        start=start_date.isoformat(),
        auto_adjust=False,
        actions=False,
    )
    if hist is None or hist.empty:
        return []

    points: list[MacroPoint] = []
    for ts, row in hist.iterrows():
        close_val = row.get("Close")
        if pd.notna(close_val) and float(close_val) > 0:
            obs_date = ts.date() if hasattr(ts, "date") else pd.Timestamp(ts).date()
            points.append(MacroPoint(date=obs_date, value=round(float(close_val), 4)))
    return points
