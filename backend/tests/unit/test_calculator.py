"""Offline unit tests for my-stock-shelf domain calculator (TC-D2, TC-D3).

Directly verifies every formula, golden numeric case, and edge-case rule
defined in docs/specs/domain.md and docs/specs/spec.md Section 5.1.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.domain.calculator import (
    build_annual_financials,
    build_timeseries,
    calculate_debt_ratio,
    calculate_dividend_yield,
    calculate_payout_ratio,
    calculate_total_payout_ratio,
    calculate_ttm_dps,
    calculate_yoy_direction,
    infer_dividend_frequency,
)
from app.domain.models import (
    DividendEvent,
    FinancialRecord,
    MacroPoint,
    PricePoint,
    Stock,
)


# ---------------------------------------------------------------------------
# TC-D2: Golden numeric formula & split-adjustment accuracy tests
# ---------------------------------------------------------------------------


def test_tc_d2_case1_annual_dps_dividend_yield_and_spread() -> None:
    """TC-D2 Case 1: Annual DPS $1.00, close $50.00, rate 4.20% -> yield 2.00%, spread -2.20%p.

    Also verifies ex-date shifts (e.g. KR record date moving from Dec to Apr) never cause
    1-day double-counting spikes or 0% drops.
    """
    records = [
        FinancialRecord(fiscal_year=2024, dps=1.00),
        FinancialRecord(fiscal_year=2025, dps=1.00),
    ]
    prices = [
        PricePoint(date=date(2024, 12, 30), split_adjusted_close=50.00),
        PricePoint(date=date(2025, 2, 10), split_adjusted_close=50.00),
        PricePoint(date=date(2025, 12, 31), split_adjusted_close=50.00),
        # Ongoing unfiled year (2026) carries forward latest confirmed FY2025 DPS ($1.00)
        PricePoint(date=date(2026, 2, 10), split_adjusted_close=50.00),
    ]
    rates = {
        "policy_rate": [MacroPoint(date=date(2024, 1, 1), value=4.20)],
    }

    series = build_timeseries(
        prices=prices,
        dividends=[],
        macro_rates=rates,
        annual_financials=records,
    )
    assert len(series) == 4
    for pt in series:
        assert pt.annual_dps == pytest.approx(1.00, abs=1e-6)
        assert pt.dividend_yield == pytest.approx(2.00, abs=0.01)
        assert pt.yield_spread["policy_rate"] == pytest.approx(-2.20, abs=0.01)


def test_tc_d2_case2_year_end_yield_payout_and_debt_ratio() -> None:
    """TC-D2 Case 2: KR golden example for year-end yield, payout ratio, and debt ratio."""
    prices = [
        PricePoint(date=date(2025, 12, 29), split_adjusted_close=49_500.0),
        PricePoint(date=date(2025, 12, 30), split_adjusted_close=50_000.0),
    ]
    records = [
        FinancialRecord(
            fiscal_year=2025,
            revenue=4_000_000_000_000.0,
            net_income_controlling=100_000_000_000.0,  # 1,000억 원
            eps=4_500.0,
            dps=1_500.0,
            total_cash_dividend=30_000_000_000.0,  # 300억 원
            buyback_amount=20_000_000_000.0,  # 200억 원
            total_liabilities=200_000_000_000.0,  # 2,000억 원
            total_equity=400_000_000_000.0,  # 4,000억 원
        )
    ]

    rows = build_annual_financials(records=records, prices=prices)
    assert len(rows) == 1
    row = rows[0]

    assert row.year_end_price == 50_000.0
    assert row.year_end_dividend_yield.status == "ok"
    assert row.year_end_dividend_yield.value == pytest.approx(3.00, abs=0.01)
    assert row.year_end_dividend_yield.display_text(decimals=2) == "3.00%"

    assert row.payout_ratio.status == "ok"
    assert row.payout_ratio.value == pytest.approx(30.0, abs=0.01)
    assert row.payout_ratio.display_text() == "30.0%"

    assert row.total_payout_ratio.status == "ok"
    assert row.total_payout_ratio.value == pytest.approx(50.0, abs=0.01)

    assert row.debt_ratio.status == "ok"
    assert row.debt_ratio.value == pytest.approx(50.0, abs=0.01)


def test_payout_ratio_fallback_to_dps_over_eps() -> None:
    """When total_cash_dividend is missing, payout ratio falls back to DPS / EPS * 100."""
    metric = calculate_payout_ratio(
        net_income_controlling=100_000_000_000.0,
        total_cash_dividend=None,
        eps=4_000.0,
        dps=1_000.0,
    )
    assert metric.status == "ok"
    assert metric.value == pytest.approx(25.0, abs=0.01)


# ---------------------------------------------------------------------------
# TC-D3: Edge cases & data honesty tests (domain.md Section 5)
# ---------------------------------------------------------------------------


def test_tc_d3_deficit_year_never_returns_negative_percent() -> None:
    """TC-D3 Row 1: Deficit year -> null + '적자 (계산 불가)' for payout & total payout."""
    payout = calculate_payout_ratio(
        net_income_controlling=-10_000_000_000.0,  # -100억
        total_cash_dividend=2_000_000_000.0,
        eps=-500.0,
        dps=100.0,
    )
    total_payout = calculate_total_payout_ratio(
        net_income_controlling=-10_000_000_000.0,
        total_cash_dividend=2_000_000_000.0,
        buyback_amount=1_000_000_000.0,
        eps=-500.0,
    )

    assert payout.value is None
    assert payout.status == "deficit"
    assert payout.display_text() == "적자 (계산 불가)"

    assert total_payout.value is None
    assert total_payout.status == "deficit"
    assert total_payout.display_text() == "적자 (계산 불가)"


def test_tc_d3_buyback_unavailable_not_treated_as_zero() -> None:
    """TC-D3 Row 2: Missing buyback -> payout_ratio=30.0%, total_payout_ratio='미제공 (—)'."""
    payout = calculate_payout_ratio(
        net_income_controlling=100_000_000_000.0,
        total_cash_dividend=30_000_000_000.0,
    )
    total_payout = calculate_total_payout_ratio(
        net_income_controlling=100_000_000_000.0,
        total_cash_dividend=30_000_000_000.0,
        buyback_amount=None,
    )

    assert payout.status == "ok"
    assert payout.value == pytest.approx(30.0, abs=0.01)
    assert payout.display_text() == "30.0%"

    assert total_payout.value is None
    assert total_payout.status == "unavailable"
    assert total_payout.display_text() == "미제공 (—)"


def test_tc_d3_non_dividend_stock_shows_zero_percent() -> None:
    """TC-D3 Row 3: DPS = 0 with positive earnings -> yield 0.00%, payout 0.0%."""
    div_yield = calculate_dividend_yield(dps=0.0, price=50_000.0)
    payout = calculate_payout_ratio(
        net_income_controlling=100_000_000_000.0,
        total_cash_dividend=None,
        dps=0.0,
    )

    assert div_yield.status == "ok"
    assert div_yield.value == 0.0
    assert div_yield.display_text(decimals=2) == "0.00%"

    assert payout.status == "ok"
    assert payout.value == 0.0
    assert payout.display_text() == "0.0%"


def test_tc_d3_capital_impairment_shows_label_and_null() -> None:
    """TC-D3 Row 4: Total equity <= 0 -> null + '자본잠식'."""
    debt = calculate_debt_ratio(
        total_liabilities=50_000_000_000.0,
        total_equity=-10_000_000_000.0,
    )
    assert debt.value is None
    assert debt.status == "capital_impairment"
    assert debt.display_text() == "자본잠식"


def test_tc_d3_partial_missing_macro_and_short_history() -> None:
    """TC-D3 Row 5: Partial missing rates & short listing history succeed without error."""
    prices = [
        PricePoint(date=date(2024, 1, 2), split_adjusted_close=10_000.0),
        PricePoint(date=date(2025, 1, 2), split_adjusted_close=12_000.0),
    ]
    # Rate only available starting 2025 -> 2024 must be None (no look-ahead), not crash
    macro_rates = {
        "bond_3y": [MacroPoint(date=date(2025, 1, 2), value=2.80)],
    }

    series = build_timeseries(prices=prices, dividends=[], macro_rates=macro_rates)
    assert len(series) == 2
    assert series[0].rates["bond_3y"] is None
    assert series[0].yield_spread["bond_3y"] is None
    assert series[1].rates["bond_3y"] == 2.80
    assert series[1].yield_spread["bond_3y"] == pytest.approx(-2.80, abs=0.01)
    assert series[1].rates["bond_10y"] is None
    assert series[1].usd_krw is None


# ---------------------------------------------------------------------------
# Additional domain rules: frequency, market defaults, YoY, leap year, TTM
# ---------------------------------------------------------------------------


def test_infer_dividend_frequency_all_types() -> None:
    """Monthly, quarterly, semiannual, annual, and none frequencies are inferred accurately."""
    monthly = [DividendEvent(ex_date=date(2025, m, 15), amount=0.1) for m in range(1, 13)]
    quarterly = [
        DividendEvent(ex_date=date(2025, m, 15), amount=0.25) for m in (2, 5, 8, 11)
    ]
    semiannual = [
        DividendEvent(ex_date=date(2025, 6, 30), amount=500),
        DividendEvent(ex_date=date(2025, 12, 30), amount=1000),
    ]
    annual = [DividendEvent(ex_date=date(2025, 12, 30), amount=1500)]

    assert infer_dividend_frequency(monthly, as_of=date(2025, 12, 31)) == "monthly"
    assert infer_dividend_frequency(quarterly, as_of=date(2025, 12, 31)) == "quarterly"
    assert infer_dividend_frequency(semiannual, as_of=date(2025, 12, 31)) == "semiannual"
    assert infer_dividend_frequency(annual, as_of=date(2025, 12, 31)) == "annual"
    assert infer_dividend_frequency([], as_of=date(2025, 12, 31)) == "none"
    # Stale dividend >15 months old -> none
    assert infer_dividend_frequency(annual, as_of=date(2027, 6, 1)) == "none"


def test_stock_default_rate_type_by_market() -> None:
    """Both KR and US default to policy_rate (기준금리) per domain.md Section 4."""
    kr = Stock(market="KR", ticker="069960", name="현대백화점", currency="KRW")
    us = Stock(market="US", ticker="AAPL", name="Apple Inc.", currency="USD")
    assert kr.default_rate_type == "policy_rate"
    assert us.default_rate_type == "policy_rate"


def test_yoy_direction_and_ttm_ongoing_year_row() -> None:
    """YoY arrows (up/flat/down) and ongoing TTM row labeling work properly."""
    assert calculate_yoy_direction(1100.0, 1000.0) == "up"
    assert calculate_yoy_direction(1000.0, 1000.0) == "flat"
    assert calculate_yoy_direction(900.0, 1000.0) == "down"
    assert calculate_yoy_direction(1000.0, None) is None

    prices = [
        PricePoint(date=date(2024, 12, 30), split_adjusted_close=48_000.0),
        PricePoint(date=date(2025, 12, 30), split_adjusted_close=50_000.0),
        PricePoint(date=date(2026, 6, 15), split_adjusted_close=52_000.0),
    ]
    records = [
        FinancialRecord(fiscal_year=2024, eps=4000.0, dps=1300.0),
        FinancialRecord(fiscal_year=2025, eps=4500.0, dps=1300.0),
        FinancialRecord(fiscal_year=2026, is_ttm=True, eps=4200.0, dps=1400.0),
    ]

    rows = build_annual_financials(records=records, prices=prices)
    assert [r.period_label for r in rows] == ["2024", "2025", "2026 (TTM)"]
    assert [r.eps_yoy_dir for r in rows] == [None, "up", "down"]
    assert [r.dps_yoy_dir for r in rows] == [None, "flat", "up"]
    assert rows[2].year_end_price == 52_000.0


def test_ttm_dps_leap_year_boundary() -> None:
    """Leap day target date (Feb 29) does not crash and excludes exact 1-year-ago date."""
    events = [
        DividendEvent(ex_date=date(2023, 2, 28), amount=1.0),  # exactly 1y ago -> excluded
        DividendEvent(ex_date=date(2024, 2, 29), amount=1.5),  # on target date -> included
    ]
    assert calculate_ttm_dps(date(2024, 2, 29), events) == pytest.approx(1.5, abs=1e-6)
