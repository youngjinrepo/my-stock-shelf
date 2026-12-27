"""Live integration tests for TC-D1 (KR:069960 현대백화점 & US:AAPL).

Run after filling DART_API_KEY, ECOS_API_KEY, FRED_API_KEY in backend/.env:
    pytest -v -m live tests/integration/test_live_fetch.py
"""

from __future__ import annotations

import pytest

from app.config import get_settings
from app.services.analysis_service import AnalysisService


@pytest.mark.live
def test_tc_d1_live_kr_hyundai_dept_store() -> None:
    """TC-D1 (KR): Fetch KR:069960 (현대백화점) 5Y+ prices, dividends, rates, FX, and 5Y financials."""
    settings = get_settings()
    if not settings.dart_api_key or not settings.ecos_api_key:
        pytest.skip("DART_API_KEY and ECOS_API_KEY must be set in backend/.env")

    service = AnalysisService(settings=settings)
    res = service.get_analysis(market="KR", ticker="069960", period="5y", force_refresh=True)

    assert res.stock.market == "KR"
    assert res.stock.ticker == "069960"
    assert res.stock.currency == "KRW"
    assert res.stock.default_rate_type == "policy_rate"
    assert len(res.timeseries) >= 1000  # ~5 years of daily prices
    assert len(res.dividends) >= 3
    assert res.timeseries[-1].rates["bond_3y"] is not None
    assert res.timeseries[-1].rates["bond_10y"] is not None
    assert res.timeseries[-1].rates["policy_rate"] is not None
    assert res.timeseries[-1].usd_krw is not None
    assert len(res.annual_financials) >= 5
    latest_fin = res.annual_financials[-1]
    assert latest_fin.revenue is not None
    assert latest_fin.net_income_controlling is not None
    assert latest_fin.total_liabilities is not None
    assert latest_fin.total_equity is not None


@pytest.mark.live
def test_tc_d1_live_us_apple() -> None:
    """TC-D1 (US): Fetch US:AAPL 5Y+ prices, dividends, rates, FX, and 5Y financials."""
    settings = get_settings()
    if not settings.fred_api_key:
        pytest.skip("FRED_API_KEY must be set in backend/.env")

    service = AnalysisService(settings=settings)
    res = service.get_analysis(market="US", ticker="AAPL", period="5y", force_refresh=True)

    assert res.stock.market == "US"
    assert res.stock.ticker == "AAPL"
    assert res.stock.currency == "USD"
    assert res.stock.default_rate_type == "policy_rate"
    assert res.stock.dividend_frequency == "quarterly"
    assert len(res.timeseries) >= 1000
    assert len(res.dividends) >= 16
    assert res.timeseries[-1].rates["bond_3y"] is not None
    assert res.timeseries[-1].rates["bond_10y"] is not None
    assert res.timeseries[-1].rates["policy_rate"] is not None
    assert res.timeseries[-1].usd_krw is not None
    assert len(res.annual_financials) >= 5
    latest_fin = res.annual_financials[-1]
    assert latest_fin.revenue is not None
    assert latest_fin.eps is not None
    assert latest_fin.total_liabilities is not None
    assert latest_fin.total_equity is not None
