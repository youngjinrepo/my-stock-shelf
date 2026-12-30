/**
 * Unified Apache ECharts controller supporting:
 * - Overlay mode (single grid, multi-axis with scale protection)
 * - Docking mode (multi-grid by unit group, synchronized X-axis crosshair via axisPointer.link)
 * - Positive yield-rate spread highlight zones (markArea)
 * - Live synchronized hover callback for top readout bar
 */

import {
  formatLargeAxisTick,
  formatPerShare,
  formatPrice,
  RATE_LABELS,
} from "./format.js";

export const TIMESERIES_METRICS = [
  { key: "price", label: "주가", color: "#2563eb", defaultOn: true },
  { key: "dividend_yield", label: "시가배당률 (연간)", color: "#16a34a", defaultOn: true },
  { key: "benchmark_rate", label: "시중금리", color: "#f59e0b", defaultOn: true },
  { key: "usd_krw", label: "원/달러 환율", color: "#8b5cf6", defaultOn: false },
];

export const ANNUAL_METRICS = [
  { key: "eps", label: "EPS (연간)", color: "#64748b", group: "per_share", defaultOn: true },
  { key: "dps", label: "DPS (연간)", color: "#0ea5e9", group: "per_share", defaultOn: true },
  { key: "revenue", label: "매출액", color: "#6366f1", group: "scale_amount", defaultOn: false },
  { key: "payout_ratio", label: "배당성향", color: "#ec4899", group: "ratio_pct", defaultOn: false },
  { key: "total_payout_ratio", label: "총주주환원율", color: "#14b8a6", group: "ratio_pct", defaultOn: false },
  { key: "total_liabilities", label: "부채총계", color: "#f97316", group: "scale_amount", defaultOn: false },
  { key: "debt_ratio", label: "부채비율", color: "#ef4444", group: "ratio_pct", defaultOn: false },
];

const DOCK_GROUPS = [
  { key: "scale_amount", title: "규모 지표 (매출액 · 부채총계)" },
  { key: "per_share", title: "주당 지표 (EPS · DPS)" },
  { key: "ratio_pct", title: "주주환원 · 재무비율 (%)" },
];

export const PERIOD_LABELS = {
  "3y": "3년",
  "5y": "5년",
  "10y": "10년",
  max: "역대",
};

export function computeYieldStats(timeseries) {
  if (!Array.isArray(timeseries) || timeseries.length === 0) return null;
  let sum = 0;
  let count = 0;
  let min = Infinity;
  let max = -Infinity;

  for (const pt of timeseries) {
    const v = pt && pt.dividend_yield;
    if (typeof v !== "number" || !Number.isFinite(v)) continue;
    sum += v;
    count += 1;
    if (v < min) min = v;
    if (v > max) max = v;
  }

  if (count === 0 || max <= 0) return null;
  return {
    avg: sum / count,
    min,
    max,
    count,
  };
}

function buildYieldMarkLines(yieldStats, period) {
  if (!yieldStats) return undefined;
  const pLabel = PERIOD_LABELS[period] || "기간";
  const isFlat = Math.abs(yieldStats.max - yieldStats.min) < 0.005;

  const lines = [
    {
      name: "평균",
      yAxis: Number(yieldStats.avg.toFixed(4)),
      lineStyle: { color: "#16a34a", type: "dashed", width: 1.6, opacity: 0.9 },
      label: {
        show: true,
        position: "insideEndTop",
        formatter: `${pLabel} 평균 ${yieldStats.avg.toFixed(2)}%`,
        color: "#166534",
        backgroundColor: "rgba(236, 253, 245, 0.92)",
        borderColor: "#bbf7d0",
        borderWidth: 1,
        borderRadius: 4,
        padding: [2, 6],
        fontSize: 11,
        fontWeight: 700,
      },
    },
  ];

  if (!isFlat) {
    lines.push(
      {
        name: "최고",
        yAxis: Number(yieldStats.max.toFixed(4)),
        lineStyle: { color: "#15803d", type: "dotted", width: 1.2, opacity: 0.65 },
        label: {
          show: true,
          position: "insideStartBottom",
          formatter: `${pLabel} 최고 ${yieldStats.max.toFixed(2)}%`,
          color: "#15803d",
          backgroundColor: "rgba(255, 255, 255, 0.85)",
          borderRadius: 3,
          padding: [1, 5],
          fontSize: 11,
          fontWeight: 600,
        },
      },
      {
        name: "최저",
        yAxis: Number(yieldStats.min.toFixed(4)),
        lineStyle: { color: "#64748b", type: "dotted", width: 1.2, opacity: 0.65 },
        label: {
          show: true,
          position: "insideStartTop",
          formatter: `${pLabel} 최저 ${yieldStats.min.toFixed(2)}%`,
          color: "#475569",
          backgroundColor: "rgba(255, 255, 255, 0.85)",
          borderRadius: 3,
          padding: [1, 5],
          fontSize: 11,
          fontWeight: 600,
        },
      }
    );
  }

  return {
    silent: true,
    symbol: ["none", "none"],
    animation: false,
    z: 10,
    data: lines,
  };
}

export function extractAnnualMetricValue(row, key) {
  if (!row) return null;
  if (key === "payout_ratio" || key === "total_payout_ratio" || key === "debt_ratio") {
    const mv = row[key];
    return mv && mv.status === "ok" ? mv.value : null;
  }
  const val = row[key];
  return val === null || val === undefined ? null : Number(val);
}

function buildPositiveSpreadAreas(timeseries, rateType) {
  const areas = [];
  let start = null;
  let lastGood = null;

  for (const pt of timeseries) {
    const yld = pt.dividend_yield;
    const rate = pt.rates ? pt.rates[rateType] : null;
    const isPositive = yld !== null && rate !== null && yld > rate;

    if (isPositive) {
      if (start === null) start = pt.date;
      lastGood = pt.date;
    } else if (start !== null) {
      areas.push([{ xAxis: start }, { xAxis: lastGood }]);
      start = null;
      lastGood = null;
    }
  }
  if (start !== null && lastGood !== null) {
    areas.push([{ xAxis: start }, { xAxis: lastGood }]);
  }
  return areas;
}

/**
 * Map each annual FY row onto a representative trading date inside the visible `dates` array
 * so bars sit cleanly within each calendar year on the daily X-axis.
 */
function mapAnnualRowsToDateIndices(dates, annualRows) {
  const byYearIndices = new Map();
  dates.forEach((d, idx) => {
    const yr = Number(d.slice(0, 4));
    if (!byYearIndices.has(yr)) byYearIndices.set(yr, []);
    byYearIndices.get(yr).push(idx);
  });

  const placements = [];
  for (const row of annualRows) {
    const indices = byYearIndices.get(row.fiscal_year);
    if (!indices || indices.length === 0) continue;
    // Place bar in the middle of that year's visible trading dates
    const midIdx = indices[Math.floor(indices.length / 2)];
    placements.push({ idx: midIdx, row });
  }
  return placements;
}

function buildSparseAnnualData(totalLen, placements, metricKey) {
  const arr = new Array(totalLen).fill(null);
  for (const { idx, row } of placements) {
    arr[idx] = extractAnnualMetricValue(row, metricKey);
  }
  return arr;
}

function computeOverlayAxisBounds(placements, metricKeys) {
  let maxPos = 0;
  let minNeg = 0;
  for (const { row } of placements) {
    for (const k of metricKeys) {
      const v = extractAnnualMetricValue(row, k);
      if (v === null) continue;
      if (v > maxPos) maxPos = v;
      if (v < minNeg) minNeg = v;
    }
  }
  if (maxPos === 0 && minNeg === 0) {
    return { min: 0, max: 100 };
  }
  // Keep overlay bars gently in the lower ~36% of the main chart so lines stay crystal clear
  const top = maxPos > 0 ? maxPos * 2.8 : Math.abs(minNeg) * 2.0;
  const bottom = minNeg < 0 ? minNeg * 1.45 : 0;
  return { min: bottom, max: top };
}

export class AnalysisChartController {
  constructor(containerEl, onHoverIndex) {
    this.containerEl = containerEl;
    this.onHoverIndex = onHoverIndex;
    this.chart = window.echarts.init(containerEl, null, { renderer: "canvas" });
    this._lastDatesLen = 0;

    this.chart.on("updateAxisPointer", (event) => {
      const info = event.axesInfo && event.axesInfo[0];
      if (info && typeof info.value === "number") {
        const idx = Math.max(0, Math.min(info.value, this._lastDatesLen - 1));
        this.onHoverIndex(idx);
      }
    });

    this.chart.on("globalout", () => {
      this.onHoverIndex(null);
    });

    this._onResize = () => this.chart.resize();
    window.addEventListener("resize", this._onResize);
    if (typeof ResizeObserver !== "undefined") {
      this._ro = new ResizeObserver(() => this.chart.resize());
      this._ro.observe(containerEl);
    }
  }

  render(data, state) {
    const { timeseries, annual_financials: annualRows, stock } = data;
    const { mode, rateType, activeMetrics, period, showYieldBands = true } = state;
    const currency = stock.currency;
    const market = stock.market;
    const rateLabel = (RATE_LABELS[market] && RATE_LABELS[market][rateType]) || "시중금리";
    const yieldStats = computeYieldStats(timeseries);

    const dates = timeseries.map((p) => p.date);
    this._lastDatesLen = dates.length;
    const placements = mapAnnualRowsToDateIndices(dates, annualRows);

    const activeAnnualMetrics = ANNUAL_METRICS.filter((m) => activeMetrics.has(m.key));
    const activeDockGroups = DOCK_GROUPS.filter((g) =>
      activeAnnualMetrics.some((m) => m.group === g.key)
    );

    const isDocking = mode === "docking" && activeDockGroups.length > 0;

    // Layout dimensions
    const mainHeight = isDocking ? 320 : 410;
    const dockHeight = 148;
    const dockGap = 42;
    const topPad = 28;
    const bottomPad = 36;
    const totalHeight = isDocking
      ? topPad + mainHeight + activeDockGroups.length * (dockGap + dockHeight) + bottomPad
      : topPad + mainHeight + bottomPad;

    this.containerEl.style.height = `${totalHeight}px`;

    const grids = [];
    const xAxes = [];
    const yAxes = [];
    const series = [];
    const titles = [];

    // --- Grid 0: Main Time-Series Panel ---
    grids.push({
      left: 72,
      right: 64,
      top: topPad,
      height: mainHeight,
    });

    xAxes.push({
      type: "category",
      gridIndex: 0,
      data: dates,
      boundaryGap: false,
      axisLine: { lineStyle: { color: "#cbd5e1" } },
      axisLabel: {
        show: !isDocking,
        color: "#64748b",
        fontSize: 11,
        formatter: (v) => v.slice(0, 7),
      },
      axisTick: { show: !isDocking },
    });

    // yAxis 0: Price (Left)
    const showPrice = activeMetrics.has("price");
    yAxes.push({
      type: "value",
      gridIndex: 0,
      position: "left",
      scale: true,
      show: showPrice,
      name: showPrice ? `주가 (${currency})` : "",
      nameTextStyle: { color: "#64748b", fontSize: 11, padding: [0, 0, 4, 0] },
      axisLabel: {
        color: "#64748b",
        fontSize: 11,
        formatter: (v) =>
          currency === "KRW"
            ? `${Math.round(v).toLocaleString("ko-KR")}`
            : `$${Number(v).toFixed(0)}`,
      },
      splitLine: { lineStyle: { color: "#f1f5f9" } },
    });

    // yAxis 1: Yield & Rate (%) (Right)
    const showYield = activeMetrics.has("dividend_yield");
    const showRate = activeMetrics.has("benchmark_rate");
    yAxes.push({
      type: "value",
      gridIndex: 0,
      position: "right",
      scale: false,
      show: showYield || showRate,
      name: showYield || showRate ? "비율 (%)" : "",
      nameTextStyle: { color: "#64748b", fontSize: 11, padding: [0, 0, 4, 0] },
      axisLabel: {
        color: "#64748b",
        fontSize: 11,
        formatter: (v) => `${Number(v).toFixed(1)}%`,
      },
      splitLine: { show: !showPrice, lineStyle: { color: "#f1f5f9" } },
    });

    // yAxis 2: USD/KRW FX (Hidden scale axis on main grid)
    yAxes.push({
      type: "value",
      gridIndex: 0,
      scale: true,
      show: false,
    });

    // Main time-series lines
    if (showPrice) {
      series.push({
        id: "price",
        name: "주가",
        type: "line",
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: timeseries.map((p) => p.price),
        showSymbol: false,
        smooth: false,
        lineStyle: { color: "#2563eb", width: 2.2 },
        itemStyle: { color: "#2563eb" },
        z: 5,
      });
    }

    if (showYield) {
      const markAreaData = showRate ? buildPositiveSpreadAreas(timeseries, rateType) : [];
      const markLineConfig = showYieldBands ? buildYieldMarkLines(yieldStats, period) : undefined;
      series.push({
        id: "dividend_yield",
        name: "시가배당률 (연간)",
        type: "line",
        xAxisIndex: 0,
        yAxisIndex: 1,
        data: timeseries.map((p) => p.dividend_yield),
        showSymbol: false,
        lineStyle: { color: "#16a34a", width: 2.0 },
        itemStyle: { color: "#16a34a" },
        z: 6,
        markLine: markLineConfig,
        markArea:
          markAreaData.length > 0
            ? {
                silent: true,
                itemStyle: { color: "rgba(22, 163, 74, 0.10)" },
                data: markAreaData,
              }
            : undefined,
      });
    }

    if (showRate) {
      series.push({
        id: "benchmark_rate",
        name: rateLabel,
        type: "line",
        xAxisIndex: 0,
        yAxisIndex: 1,
        data: timeseries.map((p) => (p.rates ? p.rates[rateType] : null)),
        showSymbol: false,
        lineStyle: { color: "#f59e0b", width: 1.9, type: "dashed" },
        itemStyle: { color: "#f59e0b" },
        z: 6,
      });
    }

    if (activeMetrics.has("usd_krw")) {
      series.push({
        id: "usd_krw",
        name: "원/달러 환율",
        type: "line",
        xAxisIndex: 0,
        yAxisIndex: 2,
        data: timeseries.map((p) => p.usd_krw),
        showSymbol: false,
        lineStyle: { color: "#8b5cf6", width: 1.6, type: "dotted" },
        itemStyle: { color: "#8b5cf6" },
        z: 4,
      });
    }

    // --- Annual Financial Series: Overlay vs Docking ---
    if (!isDocking) {
      // Overlay mode: dedicate a hidden Y-axis per active unit group so scales NEVER squash each other
      for (const group of activeDockGroups) {
        const groupMetrics = activeAnnualMetrics.filter((m) => m.group === group.key);
        const bounds = computeOverlayAxisBounds(
          placements,
          groupMetrics.map((m) => m.key)
        );
        const yIdx = yAxes.length;
        yAxes.push({
          type: "value",
          gridIndex: 0,
          show: false,
          min: bounds.min,
          max: bounds.max,
        });

        for (const m of groupMetrics) {
          series.push({
            id: m.key,
            name: m.label,
            type: "bar",
            xAxisIndex: 0,
            yAxisIndex: yIdx,
            data: buildSparseAnnualData(dates.length, placements, m.key),
            barWidth: 16,
            barGap: "18%",
            itemStyle: {
              color: m.color,
              opacity: 0.34,
              borderRadius: [3, 3, 0, 0],
            },
            emphasis: {
              itemStyle: { opacity: 0.72 },
            },
            z: 2,
          });
        }
      }
    } else {
      // Docking mode: separate Grid + X-axis + Y-axis per active unit group
      activeDockGroups.forEach((group, groupPos) => {
        const gridIdx = groupPos + 1;
        const gridTop = topPad + mainHeight + dockGap + groupPos * (dockHeight + dockGap);
        const isLastGrid = groupPos === activeDockGroups.length - 1;
        const groupMetrics = activeAnnualMetrics.filter((m) => m.group === group.key);

        grids.push({
          left: 72,
          right: 64,
          top: gridTop,
          height: dockHeight,
        });

        titles.push({
          text: group.title,
          left: 72,
          top: gridTop - 22,
          textStyle: {
            fontSize: 11.5,
            fontWeight: 700,
            color: "#475569",
          },
        });

        xAxes.push({
          type: "category",
          gridIndex: gridIdx,
          data: dates,
          boundaryGap: false,
          axisLine: { lineStyle: { color: "#cbd5e1" } },
          axisLabel: {
            show: isLastGrid,
            color: "#64748b",
            fontSize: 11,
            formatter: (v) => v.slice(0, 7),
          },
          axisTick: { show: isLastGrid },
        });

        const yIdx = yAxes.length;
        yAxes.push({
          type: "value",
          gridIndex: gridIdx,
          position: "left",
          axisLabel: {
            color: "#64748b",
            fontSize: 11,
            formatter: (v) => {
              if (group.key === "scale_amount") return formatLargeAxisTick(v, currency);
              if (group.key === "ratio_pct") return `${Number(v).toFixed(0)}%`;
              return currency === "KRW"
                ? `${Math.round(v).toLocaleString("ko-KR")}`
                : `$${Number(v).toFixed(1)}`;
            },
          },
          splitLine: { lineStyle: { color: "#f1f5f9" } },
        });

        for (const m of groupMetrics) {
          series.push({
            id: m.key,
            name: m.label,
            type: "bar",
            xAxisIndex: gridIdx,
            yAxisIndex: yIdx,
            data: buildSparseAnnualData(dates.length, placements, m.key),
            barWidth: 18,
            barGap: "20%",
            itemStyle: {
              color: m.color,
              opacity: 0.85,
              borderRadius: [3, 3, 0, 0],
            },
            z: 3,
          });
        }
      });
    }

    const option = {
      animationDuration: 260,
      title: titles,
      grid: grids,
      xAxis: xAxes,
      yAxis: yAxes,
      axisPointer: {
        link: [{ xAxisIndex: "all" }],
        lineStyle: {
          color: "#0f172a",
          width: 1,
          type: "dashed",
          opacity: 0.6,
        },
      },
      tooltip: {
        trigger: "axis",
        axisPointer: {
          type: "line",
          snap: true,
        },
        // Keep floating tooltip compact; complete synchronized values live in the readout strip above
        backgroundColor: "rgba(15, 23, 42, 0.92)",
        borderWidth: 0,
        textStyle: { color: "#f8fafc", fontSize: 12 },
        formatter: (params) => {
          if (!Array.isArray(params) || params.length === 0) return "";
          const idx = params[0].dataIndex;
          const pt = timeseries[idx];
          if (!pt) return "";
          const yr = Number(pt.date.slice(0, 4));
          const fyRow = annualRows.find((r) => r.fiscal_year === yr);

          const lines = [`<div style="font-weight:700;margin-bottom:4px">${pt.date}</div>`];
          if (activeMetrics.has("price")) {
            lines.push(`<div>주가: <b>${formatPrice(pt.price, currency)}</b></div>`);
          }
          if (activeMetrics.has("dividend_yield")) {
            lines.push(`<div>시가배당률(연간): <b>${pt.dividend_yield.toFixed(2)}%</b></div>`);
          }
          if (activeMetrics.has("benchmark_rate")) {
            const rv = pt.rates ? pt.rates[rateType] : null;
            const sp = pt.yield_spread ? pt.yield_spread[rateType] : null;
            const rvText = rv !== null && rv !== undefined ? `${rv.toFixed(2)}%` : "미제공 (—)";
            const spText =
              sp !== null && sp !== undefined
                ? ` (${sp > 0 ? "+" : ""}${sp.toFixed(2)}%p)`
                : "";
            lines.push(`<div>${rateLabel}: <b>${rvText}</b>${spText}</div>`);
          }
          if (activeMetrics.has("usd_krw") && pt.usd_krw !== null) {
            lines.push(`<div>원/달러 환율: <b>${Math.round(pt.usd_krw).toLocaleString("ko-KR")}원</b></div>`);
          }
          if (fyRow && activeAnnualMetrics.length > 0) {
            lines.push(
              `<div style="margin-top:4px;padding-top:4px;border-top:1px solid rgba(255,255,255,0.18);color:#cbd5e1">FY ${fyRow.period_label}</div>`
            );
            for (const m of activeAnnualMetrics) {
              if (m.key === "eps" || m.key === "dps") {
                lines.push(`<div>${m.label}: <b>${formatPerShare(fyRow[m.key], currency)}</b></div>`);
              } else if (m.key === "revenue" || m.key === "total_liabilities") {
                const v = fyRow[m.key];
                const txt = v !== null && v !== undefined ? formatLargeAxisTick(v, currency) : "미제공 (—)";
                lines.push(`<div>${m.label}: <b>${txt}</b></div>`);
              } else {
                const mv = fyRow[m.key];
                const txt =
                  mv && mv.status === "ok" && mv.value !== null
                    ? `${mv.value.toFixed(1)}%`
                    : mv && mv.status === "deficit"
                    ? "적자 (계산 불가)"
                    : mv && mv.status === "capital_impairment"
                    ? "자본잠식"
                    : "미제공 (—)";
                lines.push(`<div>${m.label}: <b>${txt}</b></div>`);
              }
            }
          }
          return lines.join("");
        },
      },
      series,
    };

    // Expose layout metadata for automated verification (TC-V1~V3)
    this.containerEl.dataset.mode = isDocking ? "docking" : "overlay";
    this.containerEl.dataset.gridCount = String(grids.length);
    this.containerEl.dataset.activeSeries = series.map((s) => s.id).join(",");
    this.containerEl.dataset.dockGroups = activeDockGroups.map((g) => g.key).join(",");
    this.containerEl.dataset.yieldBands = String(Boolean(showYield && showYieldBands && yieldStats));

    this.chart.setOption(option, true);
    this.chart.resize({ height: totalHeight });
  }
}
