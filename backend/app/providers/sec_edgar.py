"""SEC EDGAR Company Facts API provider for US annual financials (10+ years, free, no API key).

Requires only a descriptive User-Agent header per SEC policy.
Endpoints:
- https://www.sec.gov/files/company_tickers.json
- https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import httpx

from app.domain.models import FinancialRecord

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"


@dataclass
class SecCompanyInfo:
    cik: str
    ticker: str
    name: str
    fiscal_year_end_month: int = 12


def _sec_headers(user_agent: str) -> dict[str, str]:
    # SEC WAF rejects slash-versioned/parenthesized UA strings like "app/0.1 (a@b.com)".
    # Normalize to SEC's recommended "AppName contact@domain.com" format.
    cleaned = user_agent.replace("(", " ").replace(")", " ")
    tokens = [t for t in cleaned.split() if t]
    email = next((t for t in tokens if "@" in t), "contact@mystockshelf.app")
    app_tokens = [t.split("/")[0] for t in tokens if "@" not in t]
    app_name = " ".join(app_tokens).strip() or "MyStockShelf"
    return {
        "User-Agent": f"{app_name} {email}",
        "Accept-Encoding": "gzip, deflate",
    }


def load_or_fetch_sec_tickers(
    user_agent: str,
    cache_dir: Path,
    force_refresh: bool = False,
) -> dict[str, dict[str, str]]:
    """Return mapping of TICKER -> {'cik': 10-digit str, 'title': company name}."""
    cache_file = cache_dir / "sec_tickers.json"
    if cache_file.exists() and not force_refresh:
        return json.loads(cache_file.read_text(encoding="utf-8"))

    with httpx.Client(timeout=20.0, headers=_sec_headers(user_agent)) as client:
        resp = client.get(SEC_TICKERS_URL)
        resp.raise_for_status()
        raw = resp.json()

    mapping: dict[str, dict[str, str]] = {}
    for entry in raw.values():
        t = str(entry.get("ticker", "")).strip().upper()
        cik = str(entry.get("cik_str", "")).zfill(10)
        title = str(entry.get("title", "")).strip()
        if t and cik:
            mapping[t] = {"cik": cik, "title": title}

    cache_file.write_text(
        json.dumps(mapping, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return mapping


def _is_full_fiscal_year_entry(entry: dict) -> bool:
    """True if entry represents an annual 10-K duration (~350-380 days) or instant balance sheet."""
    form = entry.get("form")
    if form not in ("10-K", "10-K/A", "20-F"):
        return False

    end_str = entry.get("end")
    if not end_str:
        return False

    start_str = entry.get("start")
    if start_str:
        try:
            d_start = datetime.strptime(start_str, "%Y-%m-%d").date()
            d_end = datetime.strptime(end_str, "%Y-%m-%d").date()
            span_days = (d_end - d_start).days
            return 330 <= span_days <= 390
        except ValueError:
            return False
    # Instantaneous balance-sheet fact (no start date): accept 10-K FY entries
    return entry.get("fp") == "FY"


def _extract_annual_tag_map(
    us_gaap: dict,
    tags: tuple[str, ...],
    unit_candidates: tuple[str, ...] = ("USD",),
) -> tuple[dict[int, float], int | None]:
    """Extract {fiscal_year: value} preferring the latest 10-K filing for each fiscal year.

    Also returns the inferred fiscal year end month from the latest entry's `end` date.
    """
    # Map fiscal_year -> (filed_date, val, end_month, tag_priority)
    chosen: dict[int, tuple[str, float, int, int]] = {}

    for prio, tag in enumerate(tags):
        fact = us_gaap.get(tag)
        if not fact:
            continue
        units = fact.get("units") or {}
        entries: list[dict] = []
        for uk in unit_candidates:
            if uk in units:
                entries = units[uk]
                break
        if not entries:
            continue

        for entry in entries:
            if not _is_full_fiscal_year_entry(entry):
                continue
            val = entry.get("val")
            end_str = entry.get("end")
            filed = str(entry.get("filed") or "")
            if val is None or not end_str:
                continue
            try:
                end_dt = datetime.strptime(end_str, "%Y-%m-%d").date()
                num_val = float(val)
            except ValueError:
                continue

            # Fiscal year corresponds to the calendar year of the period end date
            # (or frame year if available; for Apple Sep-end FY2024 ends 2024-09-28 -> 2024)
            fy = end_dt.year
            existing = chosen.get(fy)
            if existing is None:
                chosen[fy] = (filed, num_val, end_dt.month, prio)
            else:
                prev_filed, _prev_val, _prev_month, prev_prio = existing
                # Prefer higher-priority tag; within same tag prefer latest filed restatement
                if prio < prev_prio or (prio == prev_prio and filed >= prev_filed):
                    chosen[fy] = (filed, num_val, end_dt.month, prio)

    values = {fy: item[1] for fy, item in chosen.items()}
    latest_month = chosen[max(chosen)][2] if chosen else None
    return values, latest_month


def fetch_us_annual_financials(
    ticker: str,
    user_agent: str,
    cache_dir: Path,
    num_years: int = 10,
) -> tuple[SecCompanyInfo, list[FinancialRecord]]:
    """Fetch 10+ years of annual financials for a US ticker via SEC EDGAR Company Facts."""
    clean = ticker.strip().upper()
    mapping = load_or_fetch_sec_tickers(user_agent=user_agent, cache_dir=cache_dir)
    entry = mapping.get(clean)
    if entry is None:
        mapping = load_or_fetch_sec_tickers(
            user_agent=user_agent, cache_dir=cache_dir, force_refresh=True
        )
        entry = mapping.get(clean)
    if entry is None:
        raise RuntimeError(f"Could not resolve SEC CIK for US ticker {clean}")

    cik = entry["cik"]
    with httpx.Client(timeout=30.0, headers=_sec_headers(user_agent)) as client:
        resp = client.get(SEC_FACTS_URL.format(cik=cik))
        resp.raise_for_status()
        data = resp.json()

    us_gaap = data.get("facts", {}).get("us-gaap", {})

    revenues, fy_month = _extract_annual_tag_map(
        us_gaap,
        (
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "Revenues",
            "SalesRevenueNet",
            "SalesRevenueGoodsNet",
        ),
    )
    net_incomes, _ = _extract_annual_tag_map(
        us_gaap,
        (
            "NetIncomeLoss",
            "ProfitLoss",
        ),
    )
    eps_map, _ = _extract_annual_tag_map(
        us_gaap,
        (
            "EarningsPerShareDiluted",
            "EarningsPerShareBasic",
        ),
        unit_candidates=("USD/shares",),
    )
    dps_map, _ = _extract_annual_tag_map(
        us_gaap,
        (
            "CommonStockDividendsPerShareDeclared",
            "CommonStockDividendsPerShareCashPaid",
        ),
        unit_candidates=("USD/shares",),
    )
    cash_div_map, _ = _extract_annual_tag_map(
        us_gaap,
        (
            "PaymentsOfDividendsCommonStock",
            "PaymentsOfDividends",
        ),
    )
    buyback_map, _ = _extract_annual_tag_map(
        us_gaap,
        (
            "PaymentsForRepurchaseOfCommonStock",
            "StockRepurchasedDuringPeriodValue",
        ),
    )
    liabilities_map, _ = _extract_annual_tag_map(
        us_gaap,
        ("Liabilities",),
    )
    equity_map, _ = _extract_annual_tag_map(
        us_gaap,
        (
            "StockholdersEquity",
            "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        ),
    )
    long_debt_map, _ = _extract_annual_tag_map(
        us_gaap,
        ("LongTermDebtNoncurrent", "LongTermDebt"),
    )
    short_debt_map, _ = _extract_annual_tag_map(
        us_gaap,
        ("LongTermDebtCurrent", "ShortTermBorrowings", "CommercialPaper"),
    )

    all_years = sorted(
        set(revenues) | set(net_incomes) | set(eps_map) | set(liabilities_map)
    )
    cutoff_year = date.today().year - num_years
    target_years = [y for y in all_years if y >= cutoff_year]

    records: list[FinancialRecord] = []
    for fy in target_years:
        ld = long_debt_map.get(fy)
        sd = short_debt_map.get(fy)
        total_debt = (
            (ld or 0.0) + (sd or 0.0) if (ld is not None or sd is not None) else None
        )
        raw_div = cash_div_map.get(fy)
        raw_buyback = buyback_map.get(fy)

        records.append(
            FinancialRecord(
                period_type="FY",
                fiscal_year=fy,
                revenue=revenues.get(fy),
                net_income_controlling=net_incomes.get(fy),
                eps=eps_map.get(fy),
                dps=dps_map.get(fy),
                total_cash_dividend=abs(raw_div) if raw_div is not None else None,
                buyback_amount=abs(raw_buyback) if raw_buyback is not None else None,
                total_liabilities=liabilities_map.get(fy),
                total_debt=total_debt,
                total_equity=equity_map.get(fy),
            )
        )

    company = SecCompanyInfo(
        cik=cik,
        ticker=clean,
        name=data.get("entityName") or entry["title"],
        fiscal_year_end_month=fy_month or 12,
    )
    return company, records
