"""Pure domain calculation engine for my-stock-shelf.

Implements every financial formula and edge-case rule defined in docs/specs/domain.md
with zero external I/O so all calculations can be deterministically verified offline.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date

from app.domain.models import (
    AnnualFinancialRow,
    DividendEvent,
    DividendFrequency,
    FinancialRecord,
    MacroPoint,
    MetricValue,
    PricePoint,
    RateType,
    TimeseriesPoint,
    YoYDirection,
)

ALL_RATE_TYPES: tuple[RateType, ...] = ("bond_3y", "bond_10y", "policy_rate")


def _one_year_ago(d: date) -> date:
    """Return the exact calendar date one year earlier (handles Feb 29 -> Feb 28)."""
    try:
        return d.replace(year=d.year - 1)
    except ValueError:
        return d.replace(year=d.year - 1, day=28)


def infer_dividend_frequency(
    events: Sequence[DividendEvent],
    as_of: date | None = None,
) -> DividendFrequency:
    """Infer dividend frequency (monthly/quarterly/semiannual/annual/none) from events.

    Counts positive dividend events in the latest 1-year window anchored at the most
    recent ex-date. If `as_of` is given and no dividend occurred within ~15 months
    before `as_of`, returns "none".
    """
    positive_events = [e for e in events if e.amount > 0]
    if not positive_events:
        return "none"

    latest_ex_date = max(e.ex_date for e in positive_events)
    if as_of is not None and (as_of - latest_ex_date).days > 455:
        return "none"

    window_start = _one_year_ago(latest_ex_date)
    count = sum(1 for e in positive_events if window_start < e.ex_date <= latest_ex_date)

    if count >= 10:
        return "monthly"
    if count >= 3:
        return "quarterly"
    if count == 2:
        return "semiannual"
    if count == 1:
        return "annual"
    return "none"


def calculate_ttm_dps(target_date: date, events: Sequence[DividendEvent]) -> float:
    """Sum split-adjusted dividend amounts within the trailing 12 months up to target_date."""
    window_start = _one_year_ago(target_date)
    total = sum(
        e.amount
        for e in events
        if e.amount > 0 and window_start < e.ex_date <= target_date
    )
    return round(total, 6)


def calculate_dividend_yield(dps: float | None, price: float | None) -> MetricValue:
    """Calculate dividend yield (%) = (DPS / split-adjusted price) * 100."""
    if dps is None or price is None or price <= 0:
        return MetricValue(value=None, status="unavailable")
    if dps <= 0:
        return MetricValue(value=0.0, status="ok")
    return MetricValue(value=round((dps / price) * 100.0, 4), status="ok")


def calculate_yield_spread(
    dividend_yield: float | None,
    benchmark_rate: float | None,
) -> float | None:
    """Calculate yield spread (%p) = TTM dividend yield - benchmark rate."""
    if dividend_yield is None or benchmark_rate is None:
        return None
    return round(dividend_yield - benchmark_rate, 4)


def calculate_payout_ratio(
    net_income_controlling: float | None,
    total_cash_dividend: float | None,
    eps: float | None = None,
    dps: float | None = None,
) -> MetricValue:
    """Calculate dividend payout ratio (%) following domain.md Sections 3.B & 5.

    Rules:
    - Deficit (net_income_controlling <= 0 or eps <= 0) -> status="deficit", value=None.
    - Primary: (total_cash_dividend / net_income_controlling) * 100.
    - Fallback when total amounts unavailable: (dps / eps) * 100.
    - Non-dividend (DPS == 0) with positive earnings -> 0.0% (status="ok").
    """
    if (net_income_controlling is not None and net_income_controlling <= 0) or (
        eps is not None and eps <= 0
    ):
        return MetricValue(value=None, status="deficit")

    if total_cash_dividend is not None and net_income_controlling is not None:
        if total_cash_dividend <= 0:
            return MetricValue(value=0.0, status="ok")
        return MetricValue(
            value=round((total_cash_dividend / net_income_controlling) * 100.0, 2),
            status="ok",
        )

    if dps is not None and eps is not None:
        if dps <= 0:
            return MetricValue(value=0.0, status="ok")
        return MetricValue(value=round((dps / eps) * 100.0, 2), status="ok")

    if dps is not None and dps <= 0 and (
        (net_income_controlling is not None and net_income_controlling > 0)
        or (eps is not None and eps > 0)
    ):
        return MetricValue(value=0.0, status="ok")

    return MetricValue(value=None, status="unavailable")


def calculate_total_payout_ratio(
    net_income_controlling: float | None,
    total_cash_dividend: float | None,
    buyback_amount: float | None,
    eps: float | None = None,
) -> MetricValue:
    """Calculate total shareholder payout ratio (%) = (cash_div + buyback) / net_income * 100.

    Rules (domain.md Section 5):
    - Deficit (net_income_controlling <= 0 or eps <= 0) -> status="deficit", value=None.
    - If buyback_amount is None (not provided by source), NEVER assume 0; return status="unavailable".
    """
    if (net_income_controlling is not None and net_income_controlling <= 0) or (
        eps is not None and eps <= 0
    ):
        return MetricValue(value=None, status="deficit")

    if (
        buyback_amount is None
        or total_cash_dividend is None
        or net_income_controlling is None
    ):
        return MetricValue(value=None, status="unavailable")

    return MetricValue(
        value=round(
            ((total_cash_dividend + buyback_amount) / net_income_controlling) * 100.0,
            2,
        ),
        status="ok",
    )


def calculate_debt_ratio(
    total_liabilities: float | None,
    total_equity: float | None,
    total_debt: float | None = None,
    use_total_debt: bool = False,
) -> MetricValue:
    """Calculate debt ratio (%) following domain.md Sections 3.B & 5.4.

    Rules:
    - Capital impairment (total_equity <= 0) -> status="capital_impairment", value=None.
    - Default (Phase 1): total_liabilities / total_equity * 100.
    - Optional US-style mode (`use_total_debt=True`): total_debt / total_equity * 100.
    """
    if total_equity is not None and total_equity <= 0:
        return MetricValue(value=None, status="capital_impairment")

    numerator = total_debt if use_total_debt else total_liabilities
    if numerator is None or total_equity is None:
        return MetricValue(value=None, status="unavailable")

    return MetricValue(
        value=round((numerator / total_equity) * 100.0, 2),
        status="ok",
    )


def calculate_yoy_direction(
    current: float | None,
    previous: float | None,
    flat_tolerance: float = 1e-9,
) -> YoYDirection | None:
    """Determine YoY direction ('up' / 'flat' / 'down') for EPS and DPS."""
    if current is None or previous is None:
        return None
    diff = current - previous
    if abs(diff) <= flat_tolerance:
        return "flat"
    return "up" if diff > 0 else "down"


def _forward_fill_series(
    target_dates: Sequence[date],
    points: Sequence[MacroPoint],
) -> list[float | None]:
    """Align a macro series to sorted target_dates using last-observation-carried-forward.

    Never looks ahead into the future; returns None before the first available observation.
    """
    if not points:
        return [None] * len(target_dates)

    sorted_points = sorted(points, key=lambda p: p.date)
    result: list[float | None] = []
    idx = 0
    last_val: float | None = None
    n = len(sorted_points)

    for d in target_dates:
        while idx < n and sorted_points[idx].date <= d:
            last_val = sorted_points[idx].value
            idx += 1
        result.append(last_val)

    return result


def _build_annual_dps_lookup(
    annual_financials: Sequence[FinancialRecord],
    dividends: Sequence[DividendEvent],
) -> tuple[dict[int, float], int | None]:
    """Build {fiscal_year: annual_dps} map from confirmed annual financials & dividend events.

    Prefers explicit FinancialRecord.dps (official annual filing). For years without
    a FinancialRecord (e.g. older history or dividend-only input), sums positive
    DividendEvents for that year. Ongoing unfiled years beyond max_confirmed_fy carry
    forward the latest confirmed annual DPS to avoid ex-date shift drops.
    """
    confirmed: dict[int, float] = {}
    for rec in annual_financials:
        if rec.dps is not None:
            confirmed[rec.fiscal_year] = round(rec.dps, 6)

    max_confirmed_fy = max(confirmed) if confirmed else None

    div_by_year: dict[int, float] = {}
    for e in dividends:
        if e.amount <= 0:
            continue
        yr = e.fiscal_year if e.fiscal_year is not None else e.ex_date.year
        div_by_year[yr] = round(div_by_year.get(yr, 0.0) + e.amount, 6)

    merged: dict[int, float] = dict(confirmed)
    for yr, amt in div_by_year.items():
        if yr in merged:
            continue
        # Do not let partial YTD dividend events overwrite an ongoing unfiled year;
        # ongoing years (> max_confirmed_fy) carry forward latest confirmed annual DPS.
        if max_confirmed_fy is not None and yr > max_confirmed_fy:
            continue
        merged[yr] = amt

    if max_confirmed_fy is None and merged:
        max_confirmed_fy = max(merged)

    return merged, max_confirmed_fy


def _resolve_daily_annual_dps(
    target_date: date,
    annual_dps_by_year: Mapping[int, float],
    max_confirmed_fy: int | None,
) -> float:
    """Resolve the annual DPS applied on `target_date` without ex-date window spikes."""
    yr = target_date.year
    if yr in annual_dps_by_year:
        return annual_dps_by_year[yr]
    if max_confirmed_fy is not None and yr > max_confirmed_fy:
        return annual_dps_by_year[max_confirmed_fy]
    return 0.0


def build_timeseries(
    prices: Sequence[PricePoint],
    dividends: Sequence[DividendEvent] = (),
    macro_rates: Mapping[RateType, Sequence[MacroPoint]] | None = None,
    usd_krw: Sequence[MacroPoint] | None = None,
    annual_financials: Sequence[FinancialRecord] = (),
) -> list[TimeseriesPoint]:
    """Build daily aligned time-series points with annual-DPS dividend yield and spreads."""
    if not prices:
        return []

    sorted_prices = sorted(prices, key=lambda p: p.date)
    sorted_dates = [p.date for p in sorted_prices]
    rates_map = macro_rates or {}

    annual_dps_by_year, max_confirmed_fy = _build_annual_dps_lookup(
        annual_financials=annual_financials,
        dividends=dividends,
    )

    aligned_rates: dict[RateType, list[float | None]] = {
        rt: _forward_fill_series(sorted_dates, rates_map.get(rt, ()))
        for rt in ALL_RATE_TYPES
    }
    aligned_fx = _forward_fill_series(sorted_dates, usd_krw or ())

    output: list[TimeseriesPoint] = []
    for i, point in enumerate(sorted_prices):
        annual_dps = _resolve_daily_annual_dps(
            point.date, annual_dps_by_year, max_confirmed_fy
        )
        yield_metric = calculate_dividend_yield(annual_dps, point.split_adjusted_close)
        div_yield = yield_metric.value if yield_metric.value is not None else 0.0

        day_rates: dict[RateType, float | None] = {
            rt: aligned_rates[rt][i] for rt in ALL_RATE_TYPES
        }
        day_spreads: dict[RateType, float | None] = {
            rt: calculate_yield_spread(div_yield, day_rates[rt])
            for rt in ALL_RATE_TYPES
        }

        output.append(
            TimeseriesPoint(
                date=point.date,
                price=point.split_adjusted_close,
                annual_dps=annual_dps,
                dividend_yield=div_yield,
                rates=day_rates,
                yield_spread=day_spreads,
                usd_krw=aligned_fx[i],
            )
        )

    return output


def _resolve_year_end_price(
    fiscal_year: int,
    is_ttm: bool,
    sorted_prices: Sequence[PricePoint],
) -> float | None:
    """Return the last trading-day split-adjusted close for the given fiscal year."""
    if not sorted_prices:
        return None
    if is_ttm:
        return sorted_prices[-1].split_adjusted_close

    year_prices = [p for p in sorted_prices if p.date.year == fiscal_year]
    if not year_prices:
        return None
    return year_prices[-1].split_adjusted_close


def _resolve_annual_dps(
    record: FinancialRecord,
    dividends: Sequence[DividendEvent],
) -> float | None:
    """Use explicit record.dps if provided; otherwise sum DividendEvents for that fiscal year."""
    if record.dps is not None:
        return record.dps

    matching = [
        e.amount
        for e in dividends
        if (e.fiscal_year if e.fiscal_year is not None else e.ex_date.year)
        == record.fiscal_year
    ]
    if not matching:
        return None
    return round(sum(matching), 6)


def build_annual_financials(
    records: Sequence[FinancialRecord],
    prices: Sequence[PricePoint],
    dividends: Sequence[DividendEvent] = (),
    use_total_debt: bool = False,
) -> list[AnnualFinancialRow]:
    """Build annual financial rows with derived ratios, YoY directions, and domain edge cases."""
    sorted_records = sorted(records, key=lambda r: (r.fiscal_year, r.is_ttm))
    sorted_prices = sorted(prices, key=lambda p: p.date)

    rows: list[AnnualFinancialRow] = []
    prev_eps: float | None = None
    prev_dps: float | None = None

    for rec in sorted_records:
        year_end_price = _resolve_year_end_price(
            rec.fiscal_year, rec.is_ttm, sorted_prices
        )
        annual_dps = _resolve_annual_dps(rec, dividends)

        year_end_yield = calculate_dividend_yield(annual_dps, year_end_price)
        payout = calculate_payout_ratio(
            net_income_controlling=rec.net_income_controlling,
            total_cash_dividend=rec.total_cash_dividend,
            eps=rec.eps,
            dps=annual_dps,
        )
        total_payout = calculate_total_payout_ratio(
            net_income_controlling=rec.net_income_controlling,
            total_cash_dividend=rec.total_cash_dividend,
            buyback_amount=rec.buyback_amount,
            eps=rec.eps,
        )
        debt_ratio = calculate_debt_ratio(
            total_liabilities=rec.total_liabilities,
            total_equity=rec.total_equity,
            total_debt=rec.total_debt,
            use_total_debt=use_total_debt,
        )

        eps_dir = calculate_yoy_direction(rec.eps, prev_eps)
        dps_dir = calculate_yoy_direction(annual_dps, prev_dps)

        label = rec.period_label or (
            f"{rec.fiscal_year} (TTM)" if rec.is_ttm else str(rec.fiscal_year)
        )

        rows.append(
            AnnualFinancialRow(
                fiscal_year=rec.fiscal_year,
                period_label=label,
                is_ttm=rec.is_ttm,
                year_end_price=year_end_price,
                year_end_dividend_yield=year_end_yield,
                revenue=rec.revenue,
                net_income_controlling=rec.net_income_controlling,
                eps=rec.eps,
                eps_yoy_dir=eps_dir,
                dps=annual_dps,
                dps_yoy_dir=dps_dir,
                payout_ratio=payout,
                total_payout_ratio=total_payout,
                total_liabilities=rec.total_liabilities,
                total_debt=rec.total_debt,
                total_equity=rec.total_equity,
                debt_ratio=debt_ratio,
            )
        )

        prev_eps = rec.eps
        prev_dps = annual_dps

    return rows
