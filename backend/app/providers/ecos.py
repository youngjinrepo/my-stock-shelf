"""Bank of Korea ECOS Open API provider (KR benchmark rates & USD/KRW FX).

Verified official ECOS StatisticSearch table/item codes:
- KR_BOND_3Y:     stat=817Y002, cycle=D, item=010200000 (국고채 3년)
- KR_BOND_10Y:    stat=817Y002, cycle=D, item=010210000 (국고채 10년)
- KR_POLICY_RATE: stat=722Y001, cycle=D, item=0101000   (한국은행 기준금리)
- USD_KRW:        stat=731Y001, cycle=D, item=0000001   (원/미국달러 매매기준율)
"""

from __future__ import annotations

from datetime import date, datetime

import httpx

from app.domain.models import MacroPoint

ECOS_BASE_URL = "https://ecos.bok.or.kr/api/StatisticSearch"

ECOS_SERIES_SPECS: dict[str, tuple[str, str, str]] = {
    "KR_BOND_3Y": ("817Y002", "D", "010200000"),
    "KR_BOND_10Y": ("817Y002", "D", "010210000"),
    "KR_POLICY_RATE": ("722Y001", "D", "0101000"),
    "USD_KRW": ("731Y001", "D", "0000001"),
}


def _parse_ecos_date(raw: str) -> date | None:
    text = raw.strip()
    if len(text) == 8:
        return datetime.strptime(text, "%Y%m%d").date()
    if len(text) == 6:
        return datetime.strptime(text + "01", "%Y%m%d").date()
    return None


def fetch_ecos_series(
    api_key: str,
    series_key: str,
    start_date: date,
    end_date: date,
    timeout: float = 20.0,
) -> list[MacroPoint]:
    """Fetch a daily macro series from Bank of Korea ECOS API with pagination."""
    if not api_key:
        raise ValueError("ECOS_API_KEY is not configured in backend/.env")
    if series_key not in ECOS_SERIES_SPECS:
        raise ValueError(f"Unsupported ECOS series_key: {series_key}")

    stat_code, cycle, item_code = ECOS_SERIES_SPECS[series_key]
    start_str = start_date.strftime("%Y%m%d") if cycle == "D" else start_date.strftime("%Y%m")
    end_str = end_date.strftime("%Y%m%d") if cycle == "D" else end_date.strftime("%Y%m")

    page_size = 1000
    start_idx = 1
    points: list[MacroPoint] = []

    with httpx.Client(timeout=timeout) as client:
        while True:
            end_idx = start_idx + page_size - 1
            url = (
                f"{ECOS_BASE_URL}/{api_key}/json/kr/{start_idx}/{end_idx}/"
                f"{stat_code}/{cycle}/{start_str}/{end_str}/{item_code}"
            )
            resp = client.get(url)
            resp.raise_for_status()
            payload = resp.json()

            if "RESULT" in payload:
                code = payload["RESULT"].get("CODE", "")
                # INFO-200 means no data for range
                if code == "INFO-200":
                    break
                raise RuntimeError(
                    f"ECOS API error for {series_key}: {code} - {payload['RESULT'].get('MESSAGE')}"
                )

            block = payload.get("StatisticSearch")
            if not block:
                break

            rows = block.get("row") or []
            total_count = int(block.get("list_total_count", len(rows)))

            for row in rows:
                obs_date = _parse_ecos_date(str(row.get("TIME", "")))
                raw_val = str(row.get("DATA_VALUE", "")).strip()
                if obs_date is None or not raw_val:
                    continue
                try:
                    val = float(raw_val.replace(",", ""))
                except ValueError:
                    continue
                points.append(MacroPoint(date=obs_date, value=val))

            if end_idx >= total_count or len(rows) < page_size:
                break
            start_idx += page_size

    points.sort(key=lambda p: p.date)
    return points
