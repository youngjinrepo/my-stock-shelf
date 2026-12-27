"""Offline unit tests for SQLite cache round-trip and FastAPI app wiring."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from app.domain.models import (
    DividendEvent,
    FinancialRecord,
    MacroPoint,
    PricePoint,
    Stock,
)
from app.main import app
from app.storage.sqlite_repo import SqliteRepository


def test_sqlite_repository_round_trip(tmp_path: Path) -> None:
    repo = SqliteRepository(tmp_path / "test_shelf.db")
    stock = Stock(
        market="KR",
        ticker="069960",
        name="현대백화점",
        currency="KRW",
        dividend_frequency="semiannual",
    )
    repo.upsert_stock(stock, dart_corp_code="00426085")
    loaded = repo.get_stock("KR", "069960")
    assert loaded is not None
    assert loaded[0].name == "현대백화점"
    assert loaded[0].dividend_frequency == "semiannual"

    prices = [
        PricePoint(date=date(2025, 12, 29), split_adjusted_close=49_500.0),
        PricePoint(date=date(2025, 12, 30), split_adjusted_close=50_000.0),
    ]
    repo.replace_prices("KR", "069960", prices)
    assert repo.get_prices("KR", "069960") == prices

    divs = [DividendEvent(ex_date=date(2025, 12, 29), amount=1500.0, fiscal_year=2025)]
    repo.replace_dividends("KR", "069960", divs)
    assert repo.get_dividends("KR", "069960") == divs

    recs = [
        FinancialRecord(
            fiscal_year=2025,
            revenue=4_000_000_000_000.0,
            net_income_controlling=100_000_000_000.0,
            eps=4500.0,
            dps=1500.0,
            total_cash_dividend=30_000_000_000.0,
            buyback_amount=None,
            total_liabilities=200_000_000_000.0,
            total_equity=400_000_000_000.0,
        )
    ]
    repo.replace_financials("KR", "069960", recs, source="open_dart")
    loaded_recs = repo.get_financials("KR", "069960")
    assert len(loaded_recs) == 1
    assert loaded_recs[0].buyback_amount is None
    assert loaded_recs[0].revenue == 4_000_000_000_000.0

    macro = [MacroPoint(date=date(2025, 12, 30), value=2.85)]
    repo.replace_macro_series("KR_BOND_3Y", macro)
    loaded_macro, updated_at = repo.get_macro_series("KR_BOND_3Y")
    assert loaded_macro == macro
    assert updated_at is not None


def test_health_endpoint() -> None:
    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
