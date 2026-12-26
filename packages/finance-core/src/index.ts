export interface FinancialYearRange {
  label: string;
  startDate: string; // YYYY-MM-DD
  endDate: string;   // YYYY-MM-DD
}

/**
 * Returns the Indian Financial Year (April 1 - March 31) for a given calendar date.
 */
export function getIndianFinancialYear(date: Date): FinancialYearRange {
  const year = date.getUTCFullYear();
  const month = date.getUTCMonth() + 1; // 1..12
  const startYear = month >= 4 ? year : year - 1;
  const endYearShort = String((startYear + 1) % 100).padStart(2, "0");
  return {
    label: `FY${startYear}-${endYearShort}`,
    startDate: `${startYear}-04-01`,
    endDate: `${startYear + 1}-03-31`,
  };
}

/**
 * Formats a decimal money string without converting to floating-point for storage.
 */
export function formatCurrency(amount: string, currency = "INR"): string {
  const locale = currency === "INR" ? "en-IN" : "en-US";
  const numeric = Number(amount);
  if (!Number.isFinite(numeric)) {
    throw new Error(`Invalid monetary amount: ${amount}`);
  }
  return new Intl.NumberFormat(locale, {
    style: "currency",
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(numeric);
}
