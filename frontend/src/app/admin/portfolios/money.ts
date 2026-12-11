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
};
