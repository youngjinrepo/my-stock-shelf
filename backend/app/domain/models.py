"""Core domain models and API contract schemas for my-stock-shelf.

Follows docs/specs/domain.md and docs/specs/plan.md as the single source of truth.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

Market = Literal["KR", "US"]
Currency = Literal["KRW", "USD"]
DividendFrequency = Literal["monthly", "quarterly", "semiannual", "annual", "none"]
RateType = Literal["bond_3y", "bond_10y", "policy_rate"]
MetricStatus = Literal["ok", "deficit", "unavailable", "capital_impairment"]
YoYDirection = Literal["up", "flat", "down"]
PeriodType = Literal["FY", "FQ"]

STATUS_DISPLAY_LABELS: dict[MetricStatus, str] = {
    "deficit": "적자 (계산 불가)",
    "unavailable": "미제공 (—)",
    "capital_impairment": "자본잠식",
}


class Stock(BaseModel):
    """Listed equity metadata (KR or US)."""

    market: Market
    ticker: str
    name: str
    currency: Currency
    fiscal_year_end_month: int = Field(default=12, ge=1, le=12)
    dividend_frequency: DividendFrequency = "none"

    @property
    def default_rate_type(self) -> RateType:
        """Default benchmark rate (domain.md Section 4: policy_rate for both KR and US)."""
        return "policy_rate"


class PricePoint(BaseModel):
    """Daily split-adjusted closing price (NEVER dividend-adjusted Adj Close)."""

    date: date
    split_adjusted_close: float = Field(gt=0)


class DividendEvent(BaseModel):
    """Single cash dividend event, split-adjusted to current share basis."""

    ex_date: date
    amount: float = Field(ge=0)
    pay_date: date | None = None
    fiscal_year: int | None = None


class MacroPoint(BaseModel):
    """Single macro time-series observation (benchmark rate in % or FX rate)."""

    date: date
    value: float


class FinancialRecord(BaseModel):
    """Fundamental and shareholder-return source record for a fiscal period."""

    period_type: PeriodType = "FY"
    fiscal_year: int
    period_label: str | None = None
    is_ttm: bool = False
    revenue: float | None = None
    net_income_controlling: float | None = None
    eps: float | None = None
    dps: float | None = None
    total_cash_dividend: float | None = None
    buyback_amount: float | None = None
    total_liabilities: float | None = None
    total_debt: float | None = None
    total_equity: float | None = None


class MetricValue(BaseModel):
    """Derived ratio metric with explicit status to avoid conflating missing/deficit with 0."""

    value: float | None = None
    status: MetricStatus

    def display_text(self, suffix: str = "%", decimals: int = 1) -> str:
        """Format metric value or exact domain exception text."""
        if self.status != "ok":
            return STATUS_DISPLAY_LABELS[self.status]
        if self.value is None:
            return STATUS_DISPLAY_LABELS["unavailable"]
        return f"{self.value:.{decimals}f}{suffix}"


class TimeseriesPoint(BaseModel):
    """Aligned daily analysis point using annual DPS dividend yield."""

    date: date
    price: float
    annual_dps: float
    dividend_yield: float
    rates: dict[RateType, float | None]
    yield_spread: dict[RateType, float | None]
    usd_krw: float | None = None


class AnnualFinancialRow(BaseModel):
    """Derived annual row for overlay/docked charts and the bottom financial table."""

    fiscal_year: int
    period_label: str
    is_ttm: bool = False
    year_end_price: float | None = None
    year_end_dividend_yield: MetricValue
    revenue: float | None = None
    net_income_controlling: float | None = None
    eps: float | None = None
    eps_yoy_dir: YoYDirection | None = None
    dps: float | None = None
    dps_yoy_dir: YoYDirection | None = None
    payout_ratio: MetricValue
    total_payout_ratio: MetricValue
    total_liabilities: float | None = None
    total_debt: float | None = None
    total_equity: float | None = None
    debt_ratio: MetricValue
