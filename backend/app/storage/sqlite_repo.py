"""SQLite local cache repository matching docs/specs/plan.md Section 5."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import date, datetime, timezone
from pathlib import Path

from app.domain.models import (
    DividendEvent,
    FinancialRecord,
    MacroPoint,
    Market,
    PricePoint,
    Stock,
)


class SqliteRepository:
    """Lightweight SQLite cache for stocks, prices, dividends, macro series, and financials."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS stocks (
                    market TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    name TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    fiscal_year_end_month INTEGER NOT NULL DEFAULT 12,
                    dividend_frequency TEXT NOT NULL DEFAULT 'none',
                    dart_corp_code TEXT,
                    sec_cik TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (market, ticker)
                );

                CREATE TABLE IF NOT EXISTS price_series (
                    market TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    obs_date TEXT NOT NULL,
                    split_adjusted_close REAL NOT NULL,
                    PRIMARY KEY (market, ticker, obs_date)
                );

                CREATE TABLE IF NOT EXISTS dividend_events (
                    market TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    ex_date TEXT NOT NULL,
                    pay_date TEXT,
                    amount REAL NOT NULL,
                    fiscal_year INTEGER,
                    PRIMARY KEY (market, ticker, ex_date)
                );

                CREATE TABLE IF NOT EXISTS macro_series (
                    series_key TEXT NOT NULL,
                    obs_date TEXT NOT NULL,
                    value REAL NOT NULL,
                    PRIMARY KEY (series_key, obs_date)
                );

                CREATE TABLE IF NOT EXISTS macro_meta (
                    series_key TEXT PRIMARY KEY,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS financial_records (
                    market TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    period_type TEXT NOT NULL,
                    fiscal_year INTEGER NOT NULL,
                    is_ttm INTEGER NOT NULL DEFAULT 0,
                    revenue REAL,
                    net_income_controlling REAL,
                    eps REAL,
                    dps REAL,
                    total_cash_dividend REAL,
                    buyback_amount REAL,
                    total_liabilities REAL,
                    total_debt REAL,
                    total_equity REAL,
                    source TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (market, ticker, period_type, fiscal_year)
                );
                """
            )

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    def get_stock(self, market: Market, ticker: str) -> tuple[Stock, str] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM stocks WHERE market = ? AND ticker = ?",
                (market, ticker),
            ).fetchone()
        if row is None:
            return None
        stock = Stock(
            market=row["market"],
            ticker=row["ticker"],
            name=row["name"],
            currency=row["currency"],
            fiscal_year_end_month=row["fiscal_year_end_month"],
            dividend_frequency=row["dividend_frequency"],
        )
        return stock, row["updated_at"]

    def upsert_stock(
        self,
        stock: Stock,
        dart_corp_code: str | None = None,
        sec_cik: str | None = None,
    ) -> str:
        now = self._now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO stocks (
                    market, ticker, name, currency, fiscal_year_end_month,
                    dividend_frequency, dart_corp_code, sec_cik, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(market, ticker) DO UPDATE SET
                    name = excluded.name,
                    currency = excluded.currency,
                    fiscal_year_end_month = excluded.fiscal_year_end_month,
                    dividend_frequency = excluded.dividend_frequency,
                    dart_corp_code = COALESCE(excluded.dart_corp_code, stocks.dart_corp_code),
                    sec_cik = COALESCE(excluded.sec_cik, stocks.sec_cik),
                    updated_at = excluded.updated_at
                """,
                (
                    stock.market,
                    stock.ticker,
                    stock.name,
                    stock.currency,
                    stock.fiscal_year_end_month,
                    stock.dividend_frequency,
                    dart_corp_code,
                    sec_cik,
                    now,
                ),
            )
        return now

    def replace_prices(
        self, market: Market, ticker: str, prices: Sequence[PricePoint]
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM price_series WHERE market = ? AND ticker = ?",
                (market, ticker),
            )
            conn.executemany(
                """
                INSERT INTO price_series (market, ticker, obs_date, split_adjusted_close)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (market, ticker, p.date.isoformat(), p.split_adjusted_close)
                    for p in prices
                ],
            )

    def get_prices(self, market: Market, ticker: str) -> list[PricePoint]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT obs_date, split_adjusted_close
                FROM price_series
                WHERE market = ? AND ticker = ?
                ORDER BY obs_date ASC
                """,
                (market, ticker),
            ).fetchall()
        return [
            PricePoint(
                date=date.fromisoformat(r["obs_date"]),
                split_adjusted_close=r["split_adjusted_close"],
            )
            for r in rows
        ]

    def replace_dividends(
        self, market: Market, ticker: str, events: Sequence[DividendEvent]
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM dividend_events WHERE market = ? AND ticker = ?",
                (market, ticker),
            )
            conn.executemany(
                """
                INSERT OR REPLACE INTO dividend_events (
                    market, ticker, ex_date, pay_date, amount, fiscal_year
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        market,
                        ticker,
                        e.ex_date.isoformat(),
                        e.pay_date.isoformat() if e.pay_date else None,
                        e.amount,
                        e.fiscal_year,
                    )
                    for e in events
                ],
            )

    def get_dividends(self, market: Market, ticker: str) -> list[DividendEvent]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT ex_date, pay_date, amount, fiscal_year
                FROM dividend_events
                WHERE market = ? AND ticker = ?
                ORDER BY ex_date ASC
                """,
                (market, ticker),
            ).fetchall()
        return [
            DividendEvent(
                ex_date=date.fromisoformat(r["ex_date"]),
                pay_date=date.fromisoformat(r["pay_date"]) if r["pay_date"] else None,
                amount=r["amount"],
                fiscal_year=r["fiscal_year"],
            )
            for r in rows
        ]

    def replace_financials(
        self,
        market: Market,
        ticker: str,
        records: Sequence[FinancialRecord],
        source: str,
    ) -> None:
        now = self._now_iso()
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM financial_records WHERE market = ? AND ticker = ?",
                (market, ticker),
            )
            conn.executemany(
                """
                INSERT OR REPLACE INTO financial_records (
                    market, ticker, period_type, fiscal_year, is_ttm,
                    revenue, net_income_controlling, eps, dps,
                    total_cash_dividend, buyback_amount,
                    total_liabilities, total_debt, total_equity,
                    source, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        market,
                        ticker,
                        r.period_type,
                        r.fiscal_year,
                        1 if r.is_ttm else 0,
                        r.revenue,
                        r.net_income_controlling,
                        r.eps,
                        r.dps,
                        r.total_cash_dividend,
                        r.buyback_amount,
                        r.total_liabilities,
                        r.total_debt,
                        r.total_equity,
                        source,
                        now,
                    )
                    for r in records
                ],
            )

    def get_financials(self, market: Market, ticker: str) -> list[FinancialRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM financial_records
                WHERE market = ? AND ticker = ?
                ORDER BY fiscal_year ASC
                """,
                (market, ticker),
            ).fetchall()
        return [
            FinancialRecord(
                period_type=r["period_type"],
                fiscal_year=r["fiscal_year"],
                is_ttm=bool(r["is_ttm"]),
                revenue=r["revenue"],
                net_income_controlling=r["net_income_controlling"],
                eps=r["eps"],
                dps=r["dps"],
                total_cash_dividend=r["total_cash_dividend"],
                buyback_amount=r["buyback_amount"],
                total_liabilities=r["total_liabilities"],
                total_debt=r["total_debt"],
                total_equity=r["total_equity"],
            )
            for r in rows
        ]

    def replace_macro_series(
        self, series_key: str, points: Sequence[MacroPoint]
    ) -> None:
        now = self._now_iso()
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM macro_series WHERE series_key = ?",
                (series_key,),
            )
            conn.executemany(
                """
                INSERT OR REPLACE INTO macro_series (series_key, obs_date, value)
                VALUES (?, ?, ?)
                """,
                [(series_key, p.date.isoformat(), p.value) for p in points],
            )
            conn.execute(
                """
                INSERT INTO macro_meta (series_key, updated_at) VALUES (?, ?)
                ON CONFLICT(series_key) DO UPDATE SET updated_at = excluded.updated_at
                """,
                (series_key, now),
            )

    def get_macro_series(self, series_key: str) -> tuple[list[MacroPoint], str | None]:
        with self._connect() as conn:
            meta = conn.execute(
                "SELECT updated_at FROM macro_meta WHERE series_key = ?",
                (series_key,),
            ).fetchone()
            rows = conn.execute(
                """
                SELECT obs_date, value FROM macro_series
                WHERE series_key = ?
                ORDER BY obs_date ASC
                """,
                (series_key,),
            ).fetchall()
        points = [
            MacroPoint(date=date.fromisoformat(r["obs_date"]), value=r["value"])
            for r in rows
        ]
        return points, (meta["updated_at"] if meta else None)
