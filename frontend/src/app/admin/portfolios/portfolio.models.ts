export type Currency = 'CAD' | 'USD';
export type PortfolioKind = 'tracked' | 'paper';
export type AccountType = 'taxable' | 'tfsa' | 'rrsp' | 'fhsa' | 'rrif' | 'lira' | 'resp' | 'registered';
/** Account types in the order they're offered, with their names. */
export const ACCOUNT_TYPES: { key: AccountType; label: string; hint: string }[] = [
  { key: 'taxable', label: 'Non-registered', hint: 'sales count in the capital gains report' },
  { key: 'tfsa', label: 'TFSA', hint: 'tax-free; contribution room tracked' },
  { key: 'rrsp', label: 'RRSP', hint: 'contribution room tracked; no US withholding on dividends' },
  { key: 'fhsa', label: 'FHSA', hint: 'contribution room tracked' },
  { key: 'rrif', label: 'RRIF', hint: '' },
  { key: 'lira', label: 'LIRA', hint: '' },
  { key: 'resp', label: 'RESP', hint: '' },
  { key: 'registered', label: 'Other registered', hint: '' },
];
export type EntryKind = 'buy' | 'sell' | 'deposit' | 'withdraw' | 'dividend' | 'exchange' | 'split';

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
  /** Tracked: counts in the capital gains report (false for registered accounts such as a TFSA). */
  taxable: boolean;
  accountType: AccountType;
  accountLabel: string;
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
  /** Trade journal note (buys and sells). */
  journal: TradeNote | null;
}

export interface PortfolioDetail {
  id: number;
  name: string;
  baseCurrency: Currency;
  kind: PortfolioKind;
  note: string;
  taxable: boolean;
  accountType: AccountType;
  accountLabel: string;
  /** Benchmark ticker: the one chosen, or the default for the base currency. */
  benchmark: string;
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
  /** Saved on the trade when the order fills. */
  journal?: NoteDraft | null;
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
  taxable?: boolean;
  account_type?: AccountType;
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
  journal?: NoteDraft | null;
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

// ---------- broker CSV import ----------
export type ImportField = 'date' | 'action' | 'symbol' | 'quantity' | 'price' | 'amount' | 'fee' | 'currency' | 'exchange' | 'description';
export type ImportKind = EntryKind | 'skip';

export interface ImportOptions {
  mapping: Partial<Record<ImportField, string | null>>;
  actions: Record<string, ImportKind>;
  day_first: boolean | null;
  cad_suffix: '.TO' | '.V' | '.NE' | '.CN' | '';
  exclude: number[];
}

export interface ImportRow {
  line: number;
  /** Both lines of a currency exchange made of two rows. */
  lines: number[];
  action: string;
  kind: EntryKind | null;
  day: string | null;
  ticker: string | null;
  quantity: number | null;
  price: number | null;
  amount: number | null;
  fee: number;
  currency: Currency | null;
  note: string;
  status: 'ok' | 'skipped' | 'duplicate' | 'error';
  message: string;
}

export interface ImportPreview {
  fileName: string;
  columns: string[];
  mapping: Record<ImportField, string | null>;
  missing: ImportField[];
  actions: { value: string; count: number; kind: ImportKind; guessed: boolean }[];
  dayFirst: boolean;
  order: 'file' | 'reversed';
  rows: ImportRow[];
  counts: { ok: number; duplicate: number; skipped: number; error: number };
}

export interface ImportResult extends PortfolioDetail {
  imported: number;
  left: { duplicate: number; skipped: number; error: number; excluded: number };
}

// ---------- capital gains report ----------
export interface TaxSale {
  day: string;
  ticker: string;
  quantity: number;
  currency: Currency;
  price: number;
  rate: number;
  proceeds: number;
  outlays: number;
  acb: number;
  gain: number;
  /** Superficial loss denied. */
  denied: number;
  deniedAddedToCost: number;
  /** Gain or loss after any denied loss: what goes on the return. */
  reported: number;
  portfolio: string;
  portfolioId: number;
}

export interface TaxReport {
  year: number;
  years: number[];
  inclusionRate: number;
  sales: TaxSale[];
  byTicker: { ticker: string; sales: number; proceeds: number; acb: number; outlays: number; reported: number }[];
  totals: { proceeds: number; acb: number; outlays: number; gains: number; losses: number; net: number; denied: number; taxable: number; netLoss: number };
  dividends: { ticker: string | null; currency: Currency; canadian: boolean; amount: number; amountCad: number; payments: number }[];
  dividendTotals: { canadianCad: number; foreignCad: number };
  holdings: { ticker: string; quantity: number; acb: number; acbPerShare: number }[];
  portfolios: { id: number; name: string; taxable: boolean; entries: number }[];
}

/** A dividend or split found in the market data that the ledger doesn't have yet. */
export interface CorporateAction {
  /** "split:AAPL:2020-08-31" */
  id: string;
  kind: 'dividend' | 'split';
  ticker: string;
  /** Ex-date. */
  day: string;
  currency: Currency;
  /** Shares held the day before. */
  held: number;
  /** Split: new shares per old share, "4-for-1", and shares after it. */
  ratio?: number;
  label?: string;
  after?: number;
  /** Dividend: cash per share as paid then, held times it, and the suggested % withheld. */
  perShare?: number;
  gross?: number;
  withholding?: number;
}

export interface CorporateActions {
  items: CorporateAction[];
  /** Dividends per stock held back until a split awaiting a decision is added or dismissed. */
  waiting: Record<string, number>;
  failed: { ticker: string; error: string }[];
  /** Suggestions dismissed for good (they can be brought back). */
  dismissed: number;
  source: string;
}

export interface ActionPick {
  id: string;
  /** Date recorded; the ex-date when left out. */
  day?: string;
  withholding?: number;
}

// ---------- trade journal ----------
/** What the tools said about the stock on a buy's day. */
export interface TradeSnapshot {
  day: string;
  close: number | null;
  rsi: number | null;
  /** Against the 50- and 200-day averages: above both, below both, or mixed. */
  trend: 'up' | 'down' | 'mixed' | null;
  score: number | null;
  scoreDay?: string;
  forecast: { direction: 'up' | 'down' | 'flat'; confidence: number; price: number; lastClose: number; day: string; verdict: string } | null;
}

/** Journal fields as entered. Stop and target: per share in the listing's currency (buys only). */
export interface NoteDraft {
  setup: string;
  reason: string;
  stop: number | null;
  target: number | null;
  confidence: number | null;
  lesson: string;
}

export interface TradeNote extends NoteDraft {
  snapshot: TradeSnapshot | null;
  updatedAt: string;
}

export type PlanOutcome = 'kept_stop' | 'broke_stop' | 'hit_target' | 'closed_early' | 'open' | 'no_plan';

/** A trade: from a buy into a stock not held until all of it is sold again. Money in the base currency. */
export interface JournalTrade {
  ticker: string;
  currency: Currency;
  portfolioId: number;
  portfolio: string;
  baseCurrency: Currency;
  opened: string;
  closed: string | null;
  open: boolean;
  days: number;
  entryPrice: number;
  shares: number;
  sharesHeld: number;
  buys: number;
  sells: number;
  cost: number;
  realized: number;
  unrealized: number | null;
  gain: number | null;
  gainCad: number;
  returnPct: number | null;
  risk: number | null;
  r: number | null;
  setup: string;
  confidence: number | null;
  snapshot: TradeSnapshot | null;
  /** The score and/or forecast favoured the buy (true), went against it (false), or weren't there. */
  agreed: boolean | null;
  plan: PlanOutcome;
  planLabel: string;
  stop: number | null;
  target: number | null;
  stopDay: string | null;
  targetDay: string | null;
  extraLoss: number | null;
  lesson: string;
  entries: { id: number; kind: 'buy' | 'sell' | 'split'; day: string; quantity: number; price: number | null; note: TradeNote | null }[];
}

export interface JournalGroup {
  trades: number;
  wins: number;
  winRate: number | null;
  avgWinPct: number | null;
  avgLossPct: number | null;
  avgReturnPct: number | null;
  avgR: number | null;
  withR: number;
  gainCad: number;
  avgDays: number | null;
}

export interface Journal {
  trades: JournalTrade[];
  stats: {
    overall: JournalGroup;
    open: number;
    bySetup: (JournalGroup & { setup: string })[];
    byConfidence: (JournalGroup & { confidence: number | null })[];
    plan: (JournalGroup & { plan: PlanOutcome; label: string; extraLossCad: number })[];
    agreement: (JournalGroup & { key: 'agreed' | 'against' | 'none' })[];
  };
  setups: string[];
  portfolios: { id: number; name: string; kind: PortfolioKind }[];
  errors: { portfolio: string; error: string }[];
}

// ---------- benchmark ----------
export interface BenchmarkPeriod {
  key: string;
  label: string;
  portfolio: number;
  benchmark: number;
  difference: number;
  portfolioYearly?: number | null;
  benchmarkYearly?: number | null;
}

export interface BenchmarkComparison {
  ticker: string;
  name: string;
  periods: BenchmarkPeriod[];
  stats: { volatility: number; benchmarkVolatility: number; drawdown: number; benchmarkDrawdown: number;
           beta: number | null; correlation: number | null; days: number } | null;
  /** Growth of 1 (time-weighted): strategy = the portfolio, hold = the benchmark. */
  curve: { date: string; strategy: number; hold: number }[];
  /** Every deposit and withdrawal in the benchmark instead, in the base currency. */
  sameMoney: { portfolio: number; benchmark: number; moneyIn: number; difference: number } | null;
  start: string | null;
  end: string | null;
  choices: { ticker: string; name: string }[];
  saved?: string | null;
  baseCurrency?: Currency;
  error?: string;
}


// ---------- contribution room ----------
export type RoomType = 'tfsa' | 'rrsp' | 'fhsa';

export interface ContributionRoom {
  type: RoomType;
  label: string;
  /** Whether a starting figure from the CRA is saved; without one, room is null. */
  set: boolean;
  asOf: string | null;
  start: number | null;
  room: number | null;
  contributedThisYear: number;
  withdrawnThisYear: number;
  over: number;
  /** Monthly tax on the excess, when over. */
  penalty: number | null;
  nextYear: { year: number; room: number; limit: number; known: boolean } | null;
  estimatedYears: number[];
  transfersIgnored: number;
  lifetime: number | null;
  savedLifetime: number | null;
  buffer?: number;
  accounts: { id: number; name: string }[];
}

// ---------- targets and rebalancing ----------
export interface Targets {
  targets: { ticker: string; weight: number }[];
  /** Share of the whole to keep in cash. */
  cash: number | null;
  /** Drift past this (in weight, 0.05 = 5 points) is flagged. */
  band: number;
}

export interface RebalanceRow {
  ticker: string;
  currency: Currency | null;
  price: number | null;
  quantity: number;
  value: number;
  weight: number | null;
  target: number | null;
  drift: number | null;
  flagged: boolean;
  /** Shares: above zero to buy, below to sell. */
  trade: number;
  tradeValue: number;
  afterWeight: number | null;
}

export interface RebalancePlan {
  mode: 'cash' | 'full';
  whole: boolean;
  band: number;
  newCash: number;
  total: number;
  totalAfter: number;
  rows: RebalanceRow[];
  cash: { value: number; weight: number | null; target: number | null; drift: number | null; flagged: boolean; after: number; afterWeight: number | null };
  bought: number;
  sold: number;
  /** Cash to convert into a currency for its buys. */
  convert: { currency: Currency; amount: number }[];
  allocated: number;
  flagged: number;
  warnings: string[];
  baseCurrency: Currency;
  hasTargets: boolean;
}

// ---------- dividend income ----------
export interface IncomeRow {
  ticker: string;
  currency: Currency;
  quantity: number;
  pays: boolean;
  frequency: number | null;
  label: string | null;
  perShare: number | null;
  annualPerShare: number | null;
  annual: number;
  annualNet: number;
  withholding: number;
  nextExDate: string | null;
  lastExDate: string | null;
  specials?: number;
  yieldOnCost: number | null;
  currentYield: number | null;
  portfolio: { id: number; name: string } | null;
}

export interface Income {
  currency: Currency;
  rows: IncomeRow[];
  /** Expected over the next twelve months, by month of ex-date (this month first). */
  months: { month: string; gross: number; net: number }[];
  payments: { day: string; ticker: string; amount: number; net: number; perShare: number; currency: Currency; portfolio: { id: number; name: string } | null }[];
  annual: number;
  annualNet: number;
  monthly: number;
  yieldOnCost: number | null;
  currentYield: number | null;
  /** Recorded in the ledger, by month, the last 24 months. */
  received: { month: string; amount: number }[];
  receivedLastYear: number;
  failed: { ticker: string; error: string }[];
  accountType?: AccountType | null;
}

// ---------- every portfolio together ----------
export interface Overview {
  currency: Currency;
  includePaper: boolean;
  fxRate: { usdcad: number; asOf: string } | null;
  summary: PortfolioSummary;
  portfolios: { id: number; name: string; kind: PortfolioKind; baseCurrency: Currency; accountType: AccountType | 'paper'; accountLabel: string;
    value: number; gain: number; dayChange: number; netDeposits: number; cash: number; holdings: number }[];
  errors: { id: number; name: string; error: string }[];
  byAccountType: { type: AccountType | 'paper'; label: string; value: number; portfolios: number; weight: number | null }[];
  byCurrency: { currency: Currency; value: number; weight: number | null }[];
  holdings: { ticker: string; currency: Currency; quantity: number; price: number | null; value: number; cost: number; gain: number;
    gainPct: number | null; weight: number | null; accounts: { id: number; name: string; quantity: number }[] }[];
  history: { date: string; value: number; netDeposits: number }[];
  income: Income;
  room: ContributionRoom[];
}

/** The pre-trade check: the portfolio now and after a trade being considered. */
export interface WhatIfState {
  total: number;
  cash: number;
  cashByCurrency: { currency: Currency; amount: number }[];
  holdings: number;
  largest: { ticker: string; weight: number | null } | null;
  top5: number;
  currencies: Record<string, number | null>;
  volatility: number | null;
  beta: number | null;
  var95: number | null;
  var95Pct: number | null;
}

export interface WhatIfCheck { level: 'bad' | 'warn' | 'info' | 'ok'; text: string; }

export interface WhatIf {
  trade: { side: 'buy' | 'sell'; ticker: string; quantity: number; price: number; priceSource: 'given' | 'close' | 'live';
    currency: Currency; fee: number; valueBase: number; realized: number | null; sector: string };
  baseCurrency: Currency;
  accountLabel: string;
  pricesAsOf: string | null;
  before: WhatIfState;
  after: WhatIfState;
  weights: { ticker: string; before: number | null; after: number | null; trade: boolean }[];
  sectors: { sector: string; before: number | null; after: number | null }[];
  checks: WhatIfCheck[];
}
