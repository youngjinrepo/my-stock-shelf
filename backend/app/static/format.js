/**
 * Currency, large-number, YoY, and domain exception formatters (TC-D3, TC-V4).
 */

export const FREQ_LABELS = {
  monthly: "월배당",
  quarterly: "분기배당",
  semiannual: "반기배당",
  annual: "연배당",
  none: "무배당",
};

export const RATE_LABELS = {
  KR: {
    bond_3y: "국고채 3년",
    bond_10y: "국고채 10년",
    policy_rate: "한은 기준금리",
  },
  US: {
    bond_3y: "미 국채 3년",
    bond_10y: "미 국채 10년",
    policy_rate: "Fed 기준금리",
  },
};

export const STATUS_LABELS = {
  deficit: "적자 (계산 불가)",
  unavailable: "미제공 (—)",
  capital_impairment: "자본잠식",
};

export function formatPrice(value, currency) {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "미제공 (—)";
  }
  if (currency === "KRW") {
    return `${Math.round(value).toLocaleString("ko-KR")}원`;
  }
  return `$${Number(value).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function formatPerShare(value, currency) {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "미제공 (—)";
  }
  if (currency === "KRW") {
    return `${Math.round(value).toLocaleString("ko-KR")}원`;
  }
  return `$${Number(value).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function formatLargeAmount(value, currency) {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "미제공 (—)";
  }
  const sign = value < 0 ? "-" : "";
  const abs = Math.abs(value);

  if (currency === "KRW") {
    const jo = Math.floor(abs / 1e12);
    const eok = Math.round((abs % 1e12) / 1e8);
    if (jo > 0) {
      return eok > 0
        ? `${sign}${jo.toLocaleString("ko-KR")}조 ${eok.toLocaleString("ko-KR")}억`
        : `${sign}${jo.toLocaleString("ko-KR")}조`;
    }
    if (abs >= 1e8) {
      return `${sign}${Math.round(abs / 1e8).toLocaleString("ko-KR")}억`;
    }
    return `${sign}${Math.round(abs).toLocaleString("ko-KR")}원`;
  }

  if (abs >= 1e9) {
    return `${sign}$${(abs / 1e9).toFixed(1)}B`;
  }
  if (abs >= 1e6) {
    return `${sign}$${(abs / 1e6).toFixed(1)}M`;
  }
  return `${sign}$${Math.round(abs).toLocaleString("en-US")}`;
}

export function formatLargeAxisTick(value, currency) {
  if (value === null || value === undefined) return "";
  if (value === 0) return "0";
  const sign = value < 0 ? "-" : "";
  const abs = Math.abs(value);
  if (currency === "KRW") {
    if (abs >= 1e12) return `${sign}${(abs / 1e12).toFixed(1)}조`;
    if (abs >= 1e8) return `${sign}${Math.round(abs / 1e8).toLocaleString("ko-KR")}억`;
    return `${sign}${Math.round(abs).toLocaleString("ko-KR")}`;
  }
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(0)}B`;
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(0)}M`;
  return `${sign}$${Math.round(abs)}`;
}

export function formatMetricValue(mv, decimals = 1) {
  if (!mv) return "미제공 (—)";
  if (mv.status !== "ok") {
    return STATUS_LABELS[mv.status] || "미제공 (—)";
  }
  if (mv.value === null || mv.value === undefined) {
    return "미제공 (—)";
  }
  return `${Number(mv.value).toFixed(decimals)}%`;
}

export function formatSpread(val) {
  if (val === null || val === undefined || Number.isNaN(val)) {
    return "—";
  }
  const sign = val > 0 ? "+" : "";
  return `${sign}${Number(val).toFixed(2)}%p`;
}

export function formatFx(val) {
  if (val === null || val === undefined || Number.isNaN(val)) {
    return "미제공 (—)";
  }
  return `${Math.round(val).toLocaleString("ko-KR")}원`;
}

export function yoySymbol(dir) {
  if (dir === "up") return { text: "↑", cls: "yoy-up", title: "전년 대비 증가" };
  if (dir === "flat") return { text: "→", cls: "yoy-flat", title: "전년 대비 동결" };
  if (dir === "down") return { text: "↓", cls: "yoy-down", title: "전년 대비 감소" };
  return null;
}
