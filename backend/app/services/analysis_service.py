"""Orchestration service for stock data collection, caching, and analysis assembly."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel

from app.config import Settings, get_settings
from app.domain.calculator import (
    build_annual_financials,
    build_timeseries,
    infer_dividend_frequency,
)
from app.domain.models import (
    AnnualFinancialRow,
    DividendEvent,
    FinancialRecord,
    MacroPoint,
    Market,
    PricePoint,
    RateType,
    Stock,
    TimeseriesPoint,
)
from app.providers.dart import fetch_kr_annual_financials
from app.providers.ecos import fetch_ecos_series
from app.providers.fred import fetch_fred_series
from app.providers.sec_edgar import fetch_us_annual_financials
from app.providers.yahoo import fetch_stock_prices_and_dividends, fetch_usd_krw_fallback
from app.storage.sqlite_repo import SqliteRepository

PeriodOption = Literal["3y", "5y", "10y", "max"]

STOCK_CACHE_TTL_HOURS = 6
MACRO_CACHE_TTL_HOURS = 12


class StockHeaderResponse(BaseModel):
    market: Market
    ticker: str
    name: str
    currency: str
    fiscal_year_end_month: int
    dividend_frequency: str
    latest_price: float | None
    latest_price_date: date | None
    default_rate_type: RateType


class AnalysisMeta(BaseModel):
    cached_at: str
    period: PeriodOption
    warnings: list[str]


class StockAnalysisResponse(BaseModel):
    stock: StockHeaderResponse
    timeseries: list[TimeseriesPoint]
    annual_financials: list[AnnualFinancialRow]
    dividends: list[DividendEvent]
    meta: AnalysisMeta


def _is_fresh(updated_at_iso: str | None, ttl_hours: int) -> bool:
    if not updated_at_iso:
        return False
    try:
        dt = datetime.fromisoformat(updated_at_iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt) < timedelta(hours=ttl_hours)
    except ValueError:
        return False


def _period_cutoff(latest_date: date, period: PeriodOption) -> date | None:
    years_map = {"3y": 3, "5y": 5, "10y": 10}
    years = years_map.get(period)
    if years is None:
        return None
    try:
        return latest_date.replace(year=latest_date.year - years)
    except ValueError:
        return latest_date.replace(year=latest_date.year - years, day=28)


def _merge_kr_dividends_with_dart(
    yahoo_dividends: list[DividendEvent],
    financials: list[FinancialRecord],
    prices: list[PricePoint],
    warnings: list[str],
) -> list[DividendEvent]:
    """Supplement missing KR dividend years using DART annual DPS if yfinance dropped them."""
    existing_years = {
        (e.fiscal_year if e.fiscal_year is not None else e.ex_date.year)
        for e in yahoo_dividends
        if e.amount > 0
    }
    year_last_trade: dict[int, date] = {}
    for p in prices:
        prev = year_last_trade.get(p.date.year)
        if prev is None or p.date > prev:
            year_last_trade[p.date.year] = p.date

    merged = list(yahoo_dividends)
    supplemented_years: list[int] = []
    for rec in financials:
        if rec.dps is not None and rec.dps > 0 and rec.fiscal_year not in existing_years:
            ex_dt = year_last_trade.get(rec.fiscal_year, date(rec.fiscal_year, 12, 28))
            merged.append(
                DividendEvent(
                    ex_date=ex_dt,
                    amount=rec.dps,
                    fiscal_year=rec.fiscal_year,
                )
            )
            supplemented_years.append(rec.fiscal_year)

    if supplemented_years:
        warnings.append(
            f"KR 배당 이력 일부 연도({supplemented_years})를 DART 연간 DPS로 보완했습니다."
        )

    merged.sort(key=lambda e: e.ex_date)
    return merged


class AnalysisService:
    """Fetches, caches, and computes stock analysis bundles."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.repo = SqliteRepository(self.settings.db_path)

    def _normalize_ticker(self, market: Market, ticker: str) -> str:
        clean = ticker.strip().upper()
        if market == "KR":
            clean = clean.replace(".KS", "").replace(".KQ", "").zfill(6)
        return clean

    def _ensure_macro_series(
        self,
        series_key: str,
        start_date: date,
        end_date: date,
        force_refresh: bool,
        warnings: list[str],
    ) -> list[MacroPoint]:
        cached_points, updated_at = self.repo.get_macro_series(series_key)
        if not force_refresh and cached_points and _is_fresh(updated_at, MACRO_CACHE_TTL_HOURS):
            return cached_points

        try:
            if series_key.startswith("KR_") or series_key == "USD_KRW":
                if self.settings.ecos_api_key:
                    points = fetch_ecos_series(
                        api_key=self.settings.ecos_api_key,
                        series_key=series_key,
                        start_date=start_date,
                        end_date=end_date,
                    )
                elif series_key == "USD_KRW":
                    points = fetch_usd_krw_fallback(start_date=start_date)
                    warnings.append("ECOS_API_KEY 미설정으로 원/달러 환율을 yfinance(KRW=X)로 조회했습니다.")
                else:
                    raise ValueError("ECOS_API_KEY is not configured")
            elif series_key.startswith("US_"):
                points = fetch_fred_series(
                    api_key=self.settings.fred_api_key,
                    series_key=series_key,
                    start_date=start_date,
                    end_date=end_date,
                )
            else:
                points = []

            if points:
                self.repo.replace_macro_series(series_key, points)
                return points
        except Exception as exc:
            # Fallback for USD_KRW if ECOS fails
            if series_key == "USD_KRW":
                try:
                    fallback_pts = fetch_usd_krw_fallback(start_date=start_date)
                    if fallback_pts:
                        self.repo.replace_macro_series(series_key, fallback_pts)
                        warnings.append(
                            f"ECOS 환율 조회 실패({exc})로 yfinance(KRW=X) 폴백을 사용했습니다."
                        )
                        return fallback_pts
                except Exception:
                    pass
            warnings.append(f"거시 지표({series_key}) 수집 실패: {exc}")

        return cached_points

    def _refresh_stock_data(
        self,
        market: Market,
        ticker: str,
        warnings: list[str],
    ) -> tuple[Stock, list[PricePoint], list[DividendEvent], list[FinancialRecord], str]:
        yahoo_bundle = fetch_stock_prices_and_dividends(market=market, ticker=ticker)
        prices = yahoo_bundle.prices
        dividends = yahoo_bundle.dividends

        name = yahoo_bundle.name or ticker
        currency = "KRW" if market == "KR" else "USD"
        fy_end_month = 12
        dart_corp_code: str | None = None
        sec_cik: str | None = None
        financials: list[FinancialRecord] = []
        source_label = "none"

        if market == "KR":
            try:
                corp, financials = fetch_kr_annual_financials(
                    api_key=self.settings.dart_api_key,
                    ticker=ticker,
                    cache_dir=self.settings.data_dir,
                    num_years=10,
                )
                name = corp.corp_name or name
                dart_corp_code = corp.corp_code
                source_label = "open_dart"
                dividends = _merge_kr_dividends_with_dart(
                    dividends, financials, prices, warnings
                )
            except Exception as exc:
                warnings.append(f"Open DART 재무 수집 실패: {exc}")
        else:
            try:
                company, financials = fetch_us_annual_financials(
                    ticker=ticker,
                    user_agent=self.settings.sec_user_agent,
                    cache_dir=self.settings.data_dir,
                    num_years=10,
                )
                name = company.name or name
                fy_end_month = company.fiscal_year_end_month
                sec_cik = company.cik
                source_label = "sec_edgar"
            except Exception as exc:
                warnings.append(f"SEC EDGAR 재무 수집 실패: {exc}")

        latest_date = prices[-1].date if prices else date.today()
        freq = infer_dividend_frequency(dividends, as_of=latest_date)

        stock = Stock(
            market=market,
            ticker=ticker,
            name=name,
            currency=currency,
            fiscal_year_end_month=fy_end_month,
            dividend_frequency=freq,
        )

        cached_at = self.repo.upsert_stock(
            stock=stock,
            dart_corp_code=dart_corp_code,
            sec_cik=sec_cik,
        )
        self.repo.replace_prices(market, ticker, prices)
        self.repo.replace_dividends(market, ticker, dividends)
        if financials:
            self.repo.replace_financials(market, ticker, financials, source=source_label)

        return stock, prices, dividends, financials, cached_at

    def get_analysis(
        self,
        market: Market,
        ticker: str,
        period: PeriodOption = "5y",
        force_refresh: bool = False,
    ) -> StockAnalysisResponse:
        """Return complete chart timeseries and annual financial rows for a stock."""
        clean_ticker = self._normalize_ticker(market, ticker)
        warnings: list[str] = []

        cached_stock = self.repo.get_stock(market, clean_ticker)
        if not force_refresh and cached_stock is not None and _is_fresh(cached_stock[1], STOCK_CACHE_TTL_HOURS):
            stock, cached_at = cached_stock
            prices = self.repo.get_prices(market, clean_ticker)
            dividends = self.repo.get_dividends(market, clean_ticker)
            financials = self.repo.get_financials(market, clean_ticker)
        else:
            stock, prices, dividends, financials, cached_at = self._refresh_stock_data(
                market=market,
                ticker=clean_ticker,
                warnings=warnings,
            )

        today = date.today()
        macro_start = date(today.year - 15, 1, 1)

        prefix = "KR" if market == "KR" else "US"
        macro_rates: dict[RateType, list[MacroPoint]] = {
            "bond_3y": self._ensure_macro_series(
                f"{prefix}_BOND_3Y", macro_start, today, force_refresh, warnings
            ),
            "bond_10y": self._ensure_macro_series(
                f"{prefix}_BOND_10Y", macro_start, today, force_refresh, warnings
            ),
            "policy_rate": self._ensure_macro_series(
                f"{prefix}_POLICY_RATE", macro_start, today, force_refresh, warnings
            ),
        }
        usd_krw = self._ensure_macro_series(
            "USD_KRW", macro_start, today, force_refresh, warnings
        )

        # Build full timeseries using annual DPS from financials (eliminates ex-date spikes/drops)
        full_timeseries = build_timeseries(
            prices=prices,
            dividends=dividends,
            macro_rates=macro_rates,
            usd_krw=usd_krw,
            annual_financials=financials,
        )

        latest_price = prices[-1].split_adjusted_close if prices else None
        latest_price_date = prices[-1].date if prices else None

        if latest_price_date is not None:
            cutoff = _period_cutoff(latest_price_date, period)
            if cutoff is not None:
                filtered_timeseries = [p for p in full_timeseries if p.date >= cutoff]
            else:
                filtered_timeseries = full_timeseries
        else:
            filtered_timeseries = full_timeseries

        annual_rows = build_annual_financials(
            records=financials,
            prices=prices,
            dividends=dividends,
        )

        header = StockHeaderResponse(
            market=stock.market,
            ticker=stock.ticker,
            name=stock.name,
            currency=stock.currency,
            fiscal_year_end_month=stock.fiscal_year_end_month,
            dividend_frequency=stock.dividend_frequency,
            latest_price=latest_price,
            latest_price_date=latest_price_date,
            default_rate_type=stock.default_rate_type,
        )

        return StockAnalysisResponse(
            stock=header,
            timeseries=filtered_timeseries,
            annual_financials=annual_rows,
            dividends=dividends,
            meta=AnalysisMeta(
                cached_at=cached_at,
                period=period,
                warnings=warnings,
            ),
        )
