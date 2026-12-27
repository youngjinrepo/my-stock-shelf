"""FastAPI routes for Phase 1 stock analysis and cache refresh."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.domain.models import Market
from app.services.analysis_service import (
    AnalysisService,
    PeriodOption,
    StockAnalysisResponse,
)

router = APIRouter(prefix="/api", tags=["stocks"])


@router.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@router.get(
    "/stocks/{market}/{ticker}/analysis",
    response_model=StockAnalysisResponse,
)
def get_stock_analysis(
    market: Market,
    ticker: str,
    period: PeriodOption = Query(default="5y"),
) -> StockAnalysisResponse:
    service = AnalysisService()
    try:
        return service.get_analysis(market=market, ticker=ticker, period=period)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post(
    "/stocks/{market}/{ticker}/refresh",
    response_model=StockAnalysisResponse,
)
def refresh_stock_analysis(
    market: Market,
    ticker: str,
    period: PeriodOption = Query(default="5y"),
) -> StockAnalysisResponse:
    service = AnalysisService()
    try:
        return service.get_analysis(
            market=market,
            ticker=ticker,
            period=period,
            force_refresh=True,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
