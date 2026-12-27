"""Open DART API provider for Korean corporate financials and dividend history.

Uses official FSS Open DART endpoints:
- corpCode.xml (cached ZIP -> JSON mapping 6-digit stock_code -> 8-digit corp_code & corp_name)
- fnlttSinglAcntAll.json (CFS preferred, OFS fallback) for annual revenue, net income,
  EPS, liabilities, equity, debt, and treasury stock acquisition (if cleanly reported).
- alotMatter.json for common-stock DPS and total cash dividends.
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

import httpx

from app.domain.models import FinancialRecord

DART_BASE = "https://opendart.fss.or.kr/api"


@dataclass
class DartCorpInfo:
    corp_code: str
    corp_name: str
    stock_code: str


def _parse_number(raw: str | None) -> float | None:
    if raw is None:
        return None
    text = str(raw).strip().replace(",", "")
    if not text or text in ("-", "—", "N/A"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def load_or_fetch_corp_map(
    api_key: str,
    cache_dir: Path,
    force_refresh: bool = False,
) -> dict[str, dict[str, str]]:
    """Return mapping of 6-digit stock_code -> {'corp_code', 'corp_name'}."""
    cache_file = cache_dir / "dart_corp_codes.json"
    if cache_file.exists() and not force_refresh:
        return json.loads(cache_file.read_text(encoding="utf-8"))

    if not api_key:
        raise ValueError("DART_API_KEY is not configured in backend/.env")

    with httpx.Client(timeout=30.0) as client:
        resp = client.get(f"{DART_BASE}/corpCode.xml", params={"crtfc_key": api_key})
        resp.raise_for_status()

    if not zipfile.is_zipfile(io.BytesIO(resp.content)):
        try:
            err_root = ET.fromstring(resp.content)
            status = err_root.findtext("status") or "unknown"
            msg = err_root.findtext("message") or resp.text[:200]
            raise RuntimeError(f"Open DART API 오류({status}): {msg}")
        except ET.ParseError as exc:
            raise RuntimeError(
                f"Open DART corpCode.xml 응답이 ZIP 형식이 아닙니다: {resp.text[:200]}"
            ) from exc

    mapping: dict[str, dict[str, str]] = {}
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        xml_name = next(n for n in zf.namelist() if n.lower().endswith(".xml"))
        root = ET.fromstring(zf.read(xml_name))
        for item in root.findall("list"):
            stock_code = (item.findtext("stock_code") or "").strip()
            corp_code = (item.findtext("corp_code") or "").strip()
            corp_name = (item.findtext("corp_name") or "").strip()
            if stock_code and corp_code:
                mapping[stock_code] = {
                    "corp_code": corp_code,
                    "corp_name": corp_name,
                }

    cache_file.write_text(
        json.dumps(mapping, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return mapping


def lookup_corp_info(api_key: str, ticker: str, cache_dir: Path) -> DartCorpInfo:
    """Resolve 6-digit KRX ticker to DART corp_code and official Korean name."""
    clean = ticker.strip().replace(".KS", "").replace(".KQ", "").zfill(6)
    mapping = load_or_fetch_corp_map(api_key=api_key, cache_dir=cache_dir)
    entry = mapping.get(clean)
    if entry is None:
        mapping = load_or_fetch_corp_map(
            api_key=api_key, cache_dir=cache_dir, force_refresh=True
        )
        entry = mapping.get(clean)
    if entry is None:
        raise RuntimeError(f"Could not resolve DART corp_code for ticker {clean}")
    return DartCorpInfo(
        corp_code=entry["corp_code"],
        corp_name=entry["corp_name"],
        stock_code=clean,
    )


def _extract_account_value(
    rows: list[dict],
    sj_divs: tuple[str, ...],
    account_ids: tuple[str, ...],
    name_keywords: tuple[str, ...],
    exclude_keywords: tuple[str, ...] = (),
) -> float | None:
    """Match an accounting line item by XBRL account_id first, then Korean account_nm."""
    scoped = [r for r in rows if not sj_divs or r.get("sj_div") in sj_divs]

    for aid in account_ids:
        for r in scoped:
            if (r.get("account_id") or "").strip() == aid:
                val = _parse_number(r.get("thstrm_amount"))
                if val is not None:
                    return val

    for kw in name_keywords:
        for r in scoped:
            name = (r.get("account_nm") or "").strip()
            normalized = name.replace(" ", "")
            if kw in normalized and not any(ex in normalized for ex in exclude_keywords):
                val = _parse_number(r.get("thstrm_amount"))
                if val is not None:
                    return val
    return None


def _fetch_statement_rows(
    client: httpx.Client,
    api_key: str,
    corp_code: str,
    year: int,
) -> tuple[list[dict], str]:
    """Fetch annual statement rows from DART, preferring CFS (consolidated) over OFS."""
    for fs_div in ("CFS", "OFS"):
        resp = client.get(
            f"{DART_BASE}/fnlttSinglAcntAll.json",
            params={
                "crtfc_key": api_key,
                "corp_code": corp_code,
                "bsns_year": str(year),
                "reprt_code": "11011",
                "fs_div": fs_div,
            },
        )
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("status") == "000" and payload.get("list"):
            return payload["list"], fs_div
    return [], ""


def _fetch_dividend_matter(
    client: httpx.Client,
    api_key: str,
    corp_code: str,
    year: int,
) -> dict[str, float | None]:
    """Fetch dividend summary (`alotMatter.json`) for common stock DPS & total cash dividend."""
    resp = client.get(
        f"{DART_BASE}/alotMatter.json",
        params={
            "crtfc_key": api_key,
            "corp_code": corp_code,
            "bsns_year": str(year),
            "reprt_code": "11011",
        },
    )
    resp.raise_for_status()
    payload = resp.json()
    result: dict[str, float | None] = {
        "dps": None,
        "total_cash_dividend": None,
        "eps_from_div": None,
        "net_income_from_div": None,
    }
    if payload.get("status") != "000":
        return result

    for row in payload.get("list") or []:
        se = (row.get("se") or "").strip().replace(" ", "")
        stock_knd = (row.get("stock_knd") or "").strip()
        thstrm = _parse_number(row.get("thstrm"))

        if thstrm is None:
            continue

        if "주당현금배당금" in se and ("보통주" in stock_knd or not stock_knd):
            result["dps"] = thstrm
        elif "현금배당금총액" in se:
            # Reported in 백만원 (KRW millions) -> convert to KRW
            if "백만원" in se:
                result["total_cash_dividend"] = thstrm * 1_000_000.0
            elif "천원" in se:
                result["total_cash_dividend"] = thstrm * 1_000.0
            else:
                result["total_cash_dividend"] = thstrm
        elif "주당순이익" in se and result["eps_from_div"] is None:
            result["eps_from_div"] = thstrm
        elif "당기순이익" in se and result["net_income_from_div"] is None:
            if "백만원" in se:
                result["net_income_from_div"] = thstrm * 1_000_000.0
            elif "천원" in se:
                result["net_income_from_div"] = thstrm * 1_000.0
            else:
                result["net_income_from_div"] = thstrm

    return result


def fetch_kr_annual_financials(
    api_key: str,
    ticker: str,
    cache_dir: Path,
    num_years: int = 10,
) -> tuple[DartCorpInfo, list[FinancialRecord]]:
    """Fetch annual financial records for a KR stock from Open DART."""
    if not api_key:
        raise ValueError("DART_API_KEY is not configured in backend/.env")

    corp = lookup_corp_info(api_key=api_key, ticker=ticker, cache_dir=cache_dir)
    current_year = date.today().year
    # Latest filed annual report is typically current_year - 1 (or current_year - 2 early in year)
    years = list(range(current_year - num_years, current_year))

    records: list[FinancialRecord] = []
    with httpx.Client(timeout=20.0) as client:
        for year in years:
            rows, _fs_div = _fetch_statement_rows(client, api_key, corp.corp_code, year)
            div_info = _fetch_dividend_matter(client, api_key, corp.corp_code, year)

            if not rows and div_info["dps"] is None:
                continue

            revenue = _extract_account_value(
                rows,
                sj_divs=("IS", "CIS"),
                account_ids=("ifrs-full_Revenue", "ifrs_Revenue"),
                name_keywords=("매출액", "영업수익", "수익(매출액)"),
                exclude_keywords=("원가", "총이익", "채권"),
            )
            net_income_controlling = _extract_account_value(
                rows,
                sj_divs=("IS", "CIS"),
                account_ids=(
                    "ifrs-full_ProfitLossAttributableToOwnersOfParent",
                    "ifrs_ProfitLossAttributableToOwnersOfParent",
                ),
                name_keywords=("지배기업의소유주에게귀속", "지배기업소유주지분"),
            )
            if net_income_controlling is None:
                net_income_controlling = _extract_account_value(
                    rows,
                    sj_divs=("IS", "CIS"),
                    account_ids=("ifrs-full_ProfitLoss", "ifrs_ProfitLoss"),
                    name_keywords=("당기순이익", "당기순손익"),
                    exclude_keywords=("비지배", "총포괄", "법인세"),
                )
            if net_income_controlling is None:
                net_income_controlling = div_info["net_income_from_div"]

            eps = _extract_account_value(
                rows,
                sj_divs=("IS", "CIS"),
                account_ids=(
                    "ifrs-full_DilutedEarningsLossPerShare",
                    "ifrs-full_BasicEarningsLossPerShare",
                    "ifrs_DilutedEarningsLossPerShare",
                    "ifrs_BasicEarningsLossPerShare",
                ),
                name_keywords=("희석주당이익", "희석주당순이익", "기본주당이익", "기본주당순이익", "주당이익"),
                exclude_keywords=("계속영업", "중단영업"),
            )
            if eps is None:
                eps = div_info["eps_from_div"]

            total_liabilities = _extract_account_value(
                rows,
                sj_divs=("BS",),
                account_ids=("ifrs-full_Liabilities", "ifrs_Liabilities"),
                name_keywords=("부채총계",),
                exclude_keywords=("자본", "유동", "비유동"),
            )
            total_equity = _extract_account_value(
                rows,
                sj_divs=("BS",),
                account_ids=("ifrs-full_Equity", "ifrs_Equity"),
                name_keywords=("자본총계",),
                exclude_keywords=("부채", "지배", "비지배"),
            )

            # Treasury stock repurchase from cash flow statement (only if clearly present; else None)
            raw_buyback = _extract_account_value(
                rows,
                sj_divs=("CF",),
                account_ids=(
                    "ifrs-full_PaymentsToAcquireOrRedeemEntitysShares",
                    "ifrs_PaymentsToAcquireOrRedeemEntitysShares",
                ),
                name_keywords=("자기주식의취득", "자기주식취득"),
                exclude_keywords=("처분",),
            )
            buyback_amount = abs(raw_buyback) if raw_buyback is not None else None

            records.append(
                FinancialRecord(
                    period_type="FY",
                    fiscal_year=year,
                    revenue=revenue,
                    net_income_controlling=net_income_controlling,
                    eps=eps,
                    dps=div_info["dps"],
                    total_cash_dividend=div_info["total_cash_dividend"],
                    buyback_amount=buyback_amount,
                    total_liabilities=total_liabilities,
                    total_debt=None,
                    total_equity=total_equity,
                )
            )

    records.sort(key=lambda r: r.fiscal_year)
    return corp, records
