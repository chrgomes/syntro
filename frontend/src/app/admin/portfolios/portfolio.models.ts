export type Currency = 'CAD' | 'USD';
export type PortfolioKind = 'tracked' | 'paper';
export type EntryKind = 'buy' | 'sell' | 'deposit' | 'withdraw' | 'dividend' | 'exchange';

/** Headline numbers, in the portfolio's base currency. */
export interface PortfolioSummary {
  totalValue: number;
  investedValue: number;
  cashValue: number;
  /** Deposits less withdrawals, each at its day's exchange rate. */
  netDeposits: number;
  /** Total value less net deposits. */
  gain: number;
  gainPct: number | null;
  unrealized: number;
  realized: number;
  dividends: number;
  fees: number;
  /** Change from the previous saved close to the latest, on the shares held now. */
  dayChange: number;
}

export interface PortfolioListItem {
  id: number;
  name: string;
  baseCurrency: Currency;
  kind: PortfolioKind;
  note: string;
  createdAt: string;
  transactions: number;
  holdings: number;
  summary: PortfolioSummary | null;
  error: string | null;
}

export interface Holding {
  ticker: string;
  currency: Currency;
  quantity: number;
  /** Per share, in the listing's currency, fees included. */
  averageCost: number;
  price: number | null;
  marketValue: number | null;
  marketValueBase: number | null;
  costBase: number;
  unrealizedBase: number | null;
  unrealizedPct: number | null;
  weight: number | null;
}

export interface LedgerEntry {
  id: number;
  kind: EntryKind;
  day: string;
  ticker: string | null;
  quantity: number | null;
  price: number | null;
  amount: number | null;
  fee: number;
  currency: Currency;
  note: string;
  /** Effect on cash, by currency. */
  cash: Partial<Record<Currency, number>>;
}

export interface PortfolioDetail {
  id: number;
  name: string;
  baseCurrency: Currency;
  kind: PortfolioKind;
  note: string;
  createdAt: string;
  error: string | null;
  pricesAsOf: string | null;
  fxRate: { usdcad: number; asOf: string } | null;
  holdings: Holding[];
  cash: { currency: Currency; amount: number; amountBase: number }[];
  summary: PortfolioSummary | null;
  byCurrency: { currency: Currency; valueBase: number; weight: number | null }[];
  history: { date: string; value: number; netDeposits: number }[];
  transactions: LedgerEntry[];
}

export interface TradeResult extends PortfolioDetail {
  filled: LedgerEntry;
  converted: LedgerEntry | null;
}

export interface NewPortfolio {
  name: string;
  base_currency: Currency;
  kind: PortfolioKind;
  note?: string;
  starting_cash?: number | null;
}

export interface NewEntry {
  kind: EntryKind;
  day: string;
  ticker?: string | null;
  quantity?: number | null;
  price?: number | null;
  amount?: number | null;
  fee?: number;
  currency?: Currency | null;
  note?: string;
}
