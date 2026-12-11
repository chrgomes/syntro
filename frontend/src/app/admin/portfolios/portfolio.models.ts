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
  /** Paper portfolios: open limit and stop orders, and recently closed ones. */
  orders: { open: PaperOrder[]; recent: PaperOrder[] };
}

export type OrderType = 'limit' | 'stop';
export type OrderStatus = 'open' | 'filled' | 'cancelled' | 'expired' | 'rejected';

export interface PaperOrder {
  id: number;
  side: 'buy' | 'sell';
  type: OrderType;
  ticker: string;
  quantity: number;
  price: number;
  currency: Currency;
  status: OrderStatus;
  /** Last day it may fill; null: until cancelled. */
  expiresOn: string | null;
  note: string;
  createdAt: string;
  closedAt: string | null;
  fillPrice: number | null;
  transactionId: number | null;
  /** Why it was rejected, if it was. */
  message: string;
  lastPrice: number | null;
  checkedAt: string | null;
}

export interface NewOrder {
  side: 'buy' | 'sell';
  type: OrderType;
  ticker: string;
  quantity: number;
  price: number;
  expires_on: string | null;
  note?: string;
}

export interface OrderResult extends PortfolioDetail {
  order: PaperOrder & { description: string };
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

// ---------- risk ----------
export interface VarLevel {
  var1d: number;
  var1dPct: number;
  es1d: number;
  es1dPct: number;
  var10d: number;
  var10dPct: number;
  normalVar1d: number;
  normalVar1dPct: number;
  daysWorse: number;
}

export interface RiskContribution {
  ticker: string;
  weight: number;
  /** Annualized, in the base currency. */
  volatility: number | null;
  beta: number | null;
  /** Share of the portfolio's volatility; they add up to 1. */
  riskShare: number | null;
}

export interface StressHolding {
  ticker: string;
  change: number | null;
  pnl: number | null;
  how: 'actual' | 'estimated' | 'unknown';
}

export interface StressResult {
  key: string;
  label: string;
  start: string;
  end: string;
  note: string;
  pnl: number | null;
  change: number | null;
  market: number | null;
  marketTicker: string;
  estimated: number;
  unknown: number;
  worst: StressHolding | null;
  holdings: StressHolding[];
}

export interface ShockResult {
  key: string;
  label: string;
  help: string;
  pnl: number;
  holdings: { ticker: string; pnl: number; beta?: number | null }[];
}

export interface PortfolioRisk {
  totalValue: number;
  baseCurrency: Currency;
  days: number;
  from: string | null;
  to: string | null;
  var: Record<'95' | '99', VarLevel> | null;
  volatility: number | null;
  beta: number | null;
  benchmark: string;
  contributions: RiskContribution[];
  stress: StressResult[];
  shocks: ShockResult[];
  pricesAsOf: string | null;
}

export interface PositionSize {
  ticker: string;
  currency: Currency;
  baseCurrency: Currency;
  totalValue: number;
  cashValue: number;
  lastClose: number;
  lastDay: string;
  atr: number | null;
  atrMult: number;
  entry: number;
  stop: number;
  fx: number;
  riskPct: number;
  maxPct: number;
  shares: number;
  limitedBy: 'risk' | 'cap' | 'cash';
  riskBudget: number;
  riskPerShare: number;
  byRisk: number;
  byCap: number;
  cost: number;
  costPct: number | null;
  lossAtStop: number;
  lossAtStopPct: number | null;
  stopPct: number;
}
