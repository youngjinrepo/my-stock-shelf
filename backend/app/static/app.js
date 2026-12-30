/**
 * Main controller for my-stock-shelf Phase 1 Stock Analysis view.
 * Satisfies TC-V1, TC-V2, TC-V3, and TC-V4 from docs/specs/spec.md.
 */

import {
  AnalysisChartController,
  ANNUAL_METRICS,
  computeYieldStats,
  PERIOD_LABELS,
  TIMESERIES_METRICS,
} from "./chart.js";
import {
  formatFx,
  formatLargeAmount,
  formatMetricValue,
  formatPerShare,
  formatPrice,
  formatSpread,
  FREQ_LABELS,
  RATE_LABELS,
  yoySymbol,
} from "./format.js";

const DEFAULT_ACTIVE_METRICS = [
  ...TIMESERIES_METRICS.filter((m) => m.defaultOn).map((m) => m.key),
  ...ANNUAL_METRICS.filter((m) => m.defaultOn).map((m) => m.key),
];

const params = new URLSearchParams(window.location.search);

const state = {
  market: (params.get("market") || "KR").toUpperCase() === "US" ? "US" : "KR",
  ticker: (params.get("ticker") || "069960").toUpperCase(),
  period: "5y",
  mode: "overlay",
  rateType: "policy_rate",
  activeMetrics: new Set(DEFAULT_ACTIVE_METRICS),
  showYieldBands: true, // FR-3.6: period avg/max/min yield reference lines
  tableOpen: true, // FR-4 & TC-V1: expanded by default
  data: null,
  hoverIndex: null,
};

// DOM references
const elStockName = document.getElementById("stock-name");
const elStockMeta = document.getElementById("stock-meta");
const elFreqBadge = document.getElementById("dividend-freq-badge");
const elLatestPrice = document.getElementById("latest-price");
const elLatestDate = document.getElementById("latest-price-date");
const elHeaderYieldPill = document.getElementById("header-yield-pill");
const elHeaderYieldRangePill = document.getElementById("header-yield-range-pill");
const elWarningBanner = document.getElementById("warning-banner");
const elErrorBanner = document.getElementById("error-banner");
const elErrorMessage = document.getElementById("error-message");
const elLoadingOverlay = document.getElementById("loading-overlay");
const elReadoutDate = document.getElementById("readout-date");
const elReadoutItems = document.getElementById("readout-items");
const elCacheTimestamp = document.getElementById("cache-timestamp");
const elTimeseriesChips = document.getElementById("timeseries-chips");
const elAnnualChips = document.getElementById("annual-chips");
const elRateSelectorGroup = document.getElementById("rate-selector-group");
const elTableToggleBtn = document.getElementById("table-toggle-btn");
const elTableToggleIndicator = document.getElementById("table-toggle-indicator");
const elTableRangeLabel = document.getElementById("table-range-label");
const elTablePanel = document.getElementById("annual-table-panel");
const elTableBody = document.getElementById("annual-table-body");
const elDirectMarket = document.getElementById("direct-market");
const elDirectTicker = document.getElementById("direct-ticker");

let chartCtrl = null;

function initChips() {
  elTimeseriesChips.innerHTML = "";
  for (const m of TIMESERIES_METRICS) {
    elTimeseriesChips.appendChild(createChipButton(m));
  }

  // FR-3.6: Dividend yield period reference lines (avg / max / min) toggle chip
  const bandBtn = document.createElement("button");
  bandBtn.type = "button";
  bandBtn.id = "yield-band-chip";
  bandBtn.className = "metric-chip band-chip active";
  bandBtn.style.setProperty("--chip-color", "#16a34a");
  bandBtn.setAttribute("aria-pressed", String(state.showYieldBands));
  bandBtn.innerHTML = `<span class="chip-dash"></span><span>배당률 기준선 (평균·최고·최저)</span>`;
  bandBtn.addEventListener("click", () => {
    state.showYieldBands = !state.showYieldBands;
    syncControlsUI();
    renderAllVisuals();
  });
  elTimeseriesChips.appendChild(bandBtn);

  elAnnualChips.innerHTML = "";
  for (const m of ANNUAL_METRICS) {
    elAnnualChips.appendChild(createChipButton(m));
  }
}

function createChipButton(metric) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = `metric-chip${state.activeMetrics.has(metric.key) ? " active" : ""}`;
  btn.dataset.metric = metric.key;
  btn.style.setProperty("--chip-color", metric.color);
  btn.setAttribute("aria-pressed", String(state.activeMetrics.has(metric.key)));
  btn.innerHTML = `<span class="chip-dot"></span><span>${metric.label}</span>`;

  btn.addEventListener("click", () => {
    if (state.activeMetrics.has(metric.key)) {
      state.activeMetrics.delete(metric.key);
    } else {
      state.activeMetrics.add(metric.key);
    }
    syncControlsUI();
    renderAllVisuals();
  });
  return btn;
}

function syncControlsUI() {
  // Preset buttons
  document.querySelectorAll(".preset-btn").forEach((btn) => {
    const isMatch =
      btn.dataset.market === state.market && btn.dataset.ticker === state.ticker;
    btn.classList.toggle("active", isMatch);
  });

  // Mode buttons
  document.querySelectorAll("[data-mode]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.mode === state.mode);
  });

  // Period buttons
  document.querySelectorAll(".period-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.period === state.period);
  });

  // Rate buttons
  const rateOn = state.activeMetrics.has("benchmark_rate");
  elRateSelectorGroup.style.opacity = rateOn ? "1" : "0.45";
  document.querySelectorAll(".rate-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.rate === state.rateType);
    btn.disabled = !rateOn;
  });

  // Metric chips
  document.querySelectorAll(".metric-chip[data-metric]").forEach((btn) => {
    const isOn = state.activeMetrics.has(btn.dataset.metric);
    btn.classList.toggle("active", isOn);
    btn.setAttribute("aria-pressed", String(isOn));
  });

  // Yield reference line toggle chip (depends on dividend_yield being active)
  const bandChip = document.getElementById("yield-band-chip");
  if (bandChip) {
    const yieldOn = state.activeMetrics.has("dividend_yield");
    bandChip.disabled = !yieldOn;
    bandChip.classList.toggle("active", yieldOn && state.showYieldBands);
    bandChip.setAttribute("aria-pressed", String(yieldOn && state.showYieldBands));
  }

  // Collapsible table
  elTableToggleBtn.setAttribute("aria-expanded", String(state.tableOpen));
  elTablePanel.hidden = !state.tableOpen;
  elTableToggleIndicator.textContent = state.tableOpen ? "접기 ▴" : "펼치기 ▾";
}

function renderHeader() {
  if (!state.data) return;
  const { stock, timeseries, meta } = state.data;
  const currency = stock.currency;
  const lastPt = timeseries[timeseries.length - 1];

  elStockName.textContent = stock.name;
  elStockMeta.textContent = `${stock.ticker} · ${stock.market} · ${currency} · ${stock.fiscal_year_end_month}월 결산`;
  elFreqBadge.textContent = FREQ_LABELS[stock.dividend_frequency] || stock.dividend_frequency;

  elLatestPrice.textContent = formatPrice(stock.latest_price, currency);
  elLatestDate.textContent = stock.latest_price_date
    ? `기준일: ${stock.latest_price_date}`
    : "기준일: —";

  if (lastPt) {
    const spread = lastPt.yield_spread ? lastPt.yield_spread[state.rateType] : null;
    const rateLabel =
      (RATE_LABELS[stock.market] && RATE_LABELS[stock.market][state.rateType]) || "시중금리";
    elHeaderYieldPill.hidden = false;
    elHeaderYieldPill.className = `yield-pill ${
      spread !== null && spread > 0 ? "positive" : "negative"
    }`;
    elHeaderYieldPill.textContent = `시가배당률 ${lastPt.dividend_yield.toFixed(2)}% · ${rateLabel} 대비 ${formatSpread(spread)}`;
  } else {
    elHeaderYieldPill.hidden = true;
  }

  const yieldStats = computeYieldStats(timeseries);
  if (yieldStats) {
    const pLabel = PERIOD_LABELS[state.period] || "기간";
    elHeaderYieldRangePill.hidden = false;
    elHeaderYieldRangePill.textContent = `${pLabel} 평균 ${yieldStats.avg.toFixed(2)}% (최저 ${yieldStats.min.toFixed(2)}% ~ 최고 ${yieldStats.max.toFixed(2)}%)`;
  } else {
    elHeaderYieldRangePill.hidden = true;
  }

  if (meta.warnings && meta.warnings.length > 0) {
    elWarningBanner.hidden = false;
    elWarningBanner.textContent = `참고: ${meta.warnings.join(" / ")}`;
  } else {
    elWarningBanner.hidden = true;
  }

  if (meta.cached_at) {
    elCacheTimestamp.textContent = `데이터 기준: ${meta.cached_at.slice(0, 19).replace("T", " ")} UTC`;
  }
}

function renderReadout(targetIndex = null) {
  if (!state.data || state.data.timeseries.length === 0) return;
  const { timeseries, annual_financials: annualRows, stock } = state.data;
  const idx =
    targetIndex !== null && targetIndex >= 0 && targetIndex < timeseries.length
      ? targetIndex
      : timeseries.length - 1;
  const pt = timeseries[idx];
  const currency = stock.currency;
  const rateLabel =
    (RATE_LABELS[stock.market] && RATE_LABELS[stock.market][state.rateType]) || "시중금리";

  elReadoutDate.textContent = pt.date;

  const items = [];
  const pushItem = (color, name, valHtml) => {
    items.push(
      `<span class="readout-item"><span class="readout-dot" style="background:${color}"></span><span class="readout-name">${name}</span><span class="readout-val">${valHtml}</span></span>`
    );
  };

  if (state.activeMetrics.has("price")) {
    pushItem("#2563eb", "주가", formatPrice(pt.price, currency));
  }
  if (state.activeMetrics.has("dividend_yield")) {
    pushItem("#16a34a", "시가배당률(연간)", `${pt.dividend_yield.toFixed(2)}%`);
  }
  if (state.activeMetrics.has("benchmark_rate")) {
    const rv = pt.rates ? pt.rates[state.rateType] : null;
    const sp = pt.yield_spread ? pt.yield_spread[state.rateType] : null;
    const rvTxt = rv !== null && rv !== undefined ? `${rv.toFixed(2)}%` : "미제공 (—)";
    const spCls = sp !== null && sp > 0 ? "spread-pos" : "spread-neg";
    const spHtml =
      sp !== null && sp !== undefined
        ? ` <span class="${spCls}">(${formatSpread(sp)})</span>`
        : "";
    pushItem("#f59e0b", rateLabel, `${rvTxt}${spHtml}`);
  }
  if (state.activeMetrics.has("usd_krw")) {
    pushItem("#8b5cf6", "환율", formatFx(pt.usd_krw));
  }

  // Annual financial row matching hovered calendar year (or latest filed FY <= year)
  const yr = Number(pt.date.slice(0, 4));
  const fyRow =
    annualRows.find((r) => r.fiscal_year === yr) ||
    [...annualRows].reverse().find((r) => r.fiscal_year <= yr);
  if (fyRow) {
    for (const m of ANNUAL_METRICS) {
      if (!state.activeMetrics.has(m.key)) continue;
      let valStr = "미제공 (—)";
      if (m.key === "eps" || m.key === "dps") {
        valStr = formatPerShare(fyRow[m.key], currency);
      } else if (m.key === "revenue" || m.key === "total_liabilities") {
        valStr = formatLargeAmount(fyRow[m.key], currency);
      } else {
        valStr = formatMetricValue(fyRow[m.key], 1);
      }
      pushItem(m.color, `${m.label.replace(" (연간)", "")}(${fyRow.period_label})`, valStr);
    }
  }

  elReadoutItems.innerHTML =
    items.length > 0
      ? items.join("")
      : `<span class="meta-text">상단 지표 칩을 클릭해 표시할 지표를 선택하세요.</span>`;
}

function renderMetricCell(mv, decimals = 1) {
  if (!mv) return `<span class="status-badge status-unavailable">미제공 (—)</span>`;
  if (mv.status !== "ok") {
    return `<span class="status-badge status-${mv.status}">${formatMetricValue(mv, decimals)}</span>`;
  }
  return formatMetricValue(mv, decimals);
}

function renderPerShareWithYoY(value, dir, currency) {
  const txt = formatPerShare(value, currency);
  const sym = yoySymbol(dir);
  if (!sym) return txt;
  return `${txt}<span class="yoy-arrow ${sym.cls}" title="${sym.title}">${sym.text}</span>`;
}

function renderAnnualTable() {
  if (!state.data) return;
  const { annual_financials: rows, stock } = state.data;
  const currency = stock.currency;

  if (!rows || rows.length === 0) {
    elTableRangeLabel.textContent = "연간 재무 데이터 없음";
    elTableBody.innerHTML = `<tr><td colspan="10" style="text-align:center;color:#64748b">표시할 연도별 재무 데이터가 없습니다.</td></tr>`;
    return;
  }

  const firstYr = rows[0].period_label;
  const lastYr = rows[rows.length - 1].period_label;
  elTableRangeLabel.textContent = `${firstYr} ~ ${lastYr} (${rows.length}개년 · ${currency})`;

  // Show newest fiscal year first for quick reading
  const ordered = [...rows].reverse();
  elTableBody.innerHTML = ordered
    .map(
      (row) => `
      <tr>
        <td><strong>${row.period_label}</strong></td>
        <td class="num">${formatPrice(row.year_end_price, currency)}</td>
        <td class="num">${renderMetricCell(row.year_end_dividend_yield, 2)}</td>
        <td class="num">${formatLargeAmount(row.revenue, currency)}</td>
        <td class="num">${renderPerShareWithYoY(row.eps, row.eps_yoy_dir, currency)}</td>
        <td class="num">${renderPerShareWithYoY(row.dps, row.dps_yoy_dir, currency)}</td>
        <td class="num">${renderMetricCell(row.payout_ratio, 1)}</td>
        <td class="num">${renderMetricCell(row.total_payout_ratio, 1)}</td>
        <td class="num">${formatLargeAmount(row.total_liabilities, currency)}</td>
        <td class="num">${renderMetricCell(row.debt_ratio, 1)}</td>
      </tr>`
    )
    .join("");
}

function renderAllVisuals() {
  if (!state.data) return;
  renderHeader();
  renderReadout(state.hoverIndex);
  if (chartCtrl) {
    chartCtrl.render(state.data, state);
  }
  renderAnnualTable();
}

async function fetchAnalysis({ resetRateDefault = false, forceRefresh = false } = {}) {
  elLoadingOverlay.hidden = false;
  elErrorBanner.hidden = true;

  try {
    const endpoint = forceRefresh
      ? `/api/stocks/${state.market}/${encodeURIComponent(state.ticker)}/refresh?period=${state.period}`
      : `/api/stocks/${state.market}/${encodeURIComponent(state.ticker)}/analysis?period=${state.period}`;

    const resp = await fetch(endpoint, { method: forceRefresh ? "POST" : "GET" });
    if (!resp.ok) {
      let detail = `HTTP ${resp.status}`;
      try {
        const err = await resp.json();
        if (err && err.detail) detail = err.detail;
      } catch {
        // ignore
      }
      throw new Error(detail);
    }

    const payload = await resp.json();
    state.data = payload;
    state.hoverIndex = null;

    if (resetRateDefault) {
      state.rateType = payload.stock.default_rate_type;
    }

    // Reflect current stock in URL query without reload
    const nextUrl = new URL(window.location.href);
    nextUrl.searchParams.set("market", payload.stock.market);
    nextUrl.searchParams.set("ticker", payload.stock.ticker);
    window.history.replaceState({}, "", nextUrl);

    syncControlsUI();
    renderAllVisuals();
  } catch (err) {
    elErrorMessage.textContent = `데이터 조회 실패 (${state.market}:${state.ticker}): ${err.message}`;
    elErrorBanner.hidden = false;
  } finally {
    elLoadingOverlay.hidden = true;
  }
}

function bindEvents() {
  // Preset switcher
  document.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.market = btn.dataset.market;
      state.ticker = btn.dataset.ticker;
      elDirectMarket.value = state.market;
      elDirectTicker.value = "";
      fetchAnalysis({ resetRateDefault: true });
    });
  });

  // Direct ticker lookup
  document.getElementById("direct-ticker-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const raw = elDirectTicker.value.trim().toUpperCase();
    if (!raw) return;
    state.market = elDirectMarket.value;
    state.ticker = raw;
    fetchAnalysis({ resetRateDefault: true });
  });

  // Refresh cache
  document.getElementById("refresh-btn").addEventListener("click", () => {
    fetchAnalysis({ resetRateDefault: false, forceRefresh: true });
  });

  // Retry button on error
  document.getElementById("retry-btn").addEventListener("click", () => {
    fetchAnalysis({ resetRateDefault: false });
  });

  // Mode toggle (overlay <-> docking)
  document.querySelectorAll("[data-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.mode = btn.dataset.mode;
      syncControlsUI();
      renderAllVisuals();
    });
  });

  // Benchmark rate 3-way switch (no API round-trip needed; instant update)
  document.querySelectorAll(".rate-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.rateType = btn.dataset.rate;
      syncControlsUI();
      renderAllVisuals();
    });
  });

  // Period selector (3y / 5y / 10y / max)
  document.querySelectorAll(".period-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.period = btn.dataset.period;
      syncControlsUI();
      fetchAnalysis({ resetRateDefault: false });
    });
  });

  // Bottom annual table collapse/expand
  elTableToggleBtn.addEventListener("click", () => {
    state.tableOpen = !state.tableOpen;
    syncControlsUI();
  });
}

function bootstrap() {
  initChips();
  bindEvents();
  syncControlsUI();
  chartCtrl = new AnalysisChartController(
    document.getElementById("analysis-chart"),
    (idx) => {
      state.hoverIndex = idx;
      renderReadout(idx);
    }
  );
  fetchAnalysis({ resetRateDefault: true });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", bootstrap);
} else {
  bootstrap();
}
