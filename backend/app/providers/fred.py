"""Federal Reserve Economic Data (FRED) API provider for US benchmark rates.

Series mapping (docs/specs/domain.md Section 4):
- US_BOND_3Y:     DGS3  (Market Yield on U.S. Treasury Securities at 3-Year Constant Maturity)
- US_BOND_10Y:    DGS10 (Market Yield on U.S. Treasury Securities at 10-Year Constant Maturity)
- US_POLICY_RATE: DFF   (Federal Funds Effective Rate)
"""

from __future__ import annotations

from datetime import date, datetime

import httpx

from app.domain.models import MacroPoint

FRED_OBSERVATIONS_URL = "https://api.stlouisfed.org/fred/series/observations"

FRED_SERIES_MAP: dict[str, str] = {
    "US_BOND_3Y": "DGS3",
    "US_BOND_10Y": "DGS10",
    "US_POLICY_RATE": "DFF",
}


def fetch_fred_series(
    api_key: str,
    series_key: str,
    start_date: date,
    end_date: date,
    timeout: float = 20.0,
) -> list[MacroPoint]:
    """Fetch a daily US interest rate series from FRED API."""
    if not api_key:
        raise ValueError("FRED_API_KEY is not configured in backend/.env")
    if series_key not in FRED_SERIES_MAP:
        raise ValueError(f"Unsupported FRED series_key: {series_key}")

    params = {
        "series_id": FRED_SERIES_MAP[series_key],
        "api_key": api_key,
        "file_type": "json",
        "observation_start": start_date.isoformat(),
        "observation_end": end_date.isoformat(),
        "sort_order": "asc",
    }

    with httpx.Client(timeout=timeout) as client:
        resp = client.get(FRED_OBSERVATIONS_URL, params=params)
        resp.raise_for_status()
        payload = resp.json()

    points: list[MacroPoint] = []
    for obs in payload.get("observations") or []:
        raw_val = str(obs.get("value", "")).strip()
        if not raw_val or raw_val == ".":
            continue
        try:
            obs_date = datetime.strptime(obs["date"], "%Y-%m-%d").date()
            val = float(raw_val)
        except (KeyError, ValueError):
            continue
        points.append(MacroPoint(date=obs_date, value=val))

    points.sort(key=lambda p: p.date)
    return points
