import { Currency } from './portfolio.models';

const FORMATS = new Map<string, Intl.NumberFormat>();

/**
 * Money in Canadian style: "$1,234.56" for CAD and "US$1,234.56" for USD, so the two can't be
 * confused on one page. signed adds "+" to gains.
 */
export function money(value: number | null | undefined, currency: Currency, signed = false, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '–';
  const key = `${currency}:${digits}`;
  let f = FORMATS.get(key);
  if (!f) {
    f = new Intl.NumberFormat('en-CA', { style: 'currency', currency, minimumFractionDigits: digits, maximumFractionDigits: digits });
    FORMATS.set(key, f);
  }
  const out = f.format(value);
  return signed && value > 0 ? `+${out}` : out;
}

export function pct(value: number | null | undefined, signed = false, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '–';
  const out = `${(value * 100).toFixed(digits)}%`;
  return signed && value > 0 ? `+${out}` : out;
}

export function quantity(value: number): string {
  return value.toLocaleString('en-CA', { maximumFractionDigits: 6 });
}

export const KIND_LABEL: Record<string, string> = {
  buy: 'Buy', sell: 'Sell', deposit: 'Deposit', withdraw: 'Withdrawal', dividend: 'Dividend', exchange: 'Exchange',
  split: 'Split',
};

/** A split ratio in words: 4 -> "4-for-1", 0.1 -> "1-for-10", 1.5 -> "3-for-2". */
export function splitLabel(ratio: number): string {
  for (let d = 1; d <= 1000; d++) {
    const n = Math.round(ratio * d);
    if (n > 0 && Math.abs(n / d - ratio) < 1e-6) return `${n}-for-${d}`;
  }
  return `${ratio}-for-1`;
}
