import { PricePoint, Quote, RunScore, TrackRecord } from '../predictor/models';

export interface SparkPoint {
  date: string;
  close: number;
}

/** Days of prices saved in the database for a ticker. */
export interface SavedCoverage {
  days: number;
  first: string;
  last: string;
}

/** The newest forecast for a watched stock (archived ones included). */
export interface LatestRun {
  id: number;
  created_at: string;
  last_date: string;
  next_date: string;
  last_close: number;
  model: string;
  forecast_price: number;
  forecast_low: number;
  forecast_high: number;
  verdict: 'good' | 'warn' | 'bad';
  actual_close: number | null;
  archived: boolean;
  model_version: { id: number; name: string; version: string };
  score: RunScore | null;
}

export interface WatchlistItem {
  id: number;
  ticker: string;
  note: string;
  added_at: string;
  saved: SavedCoverage | null;
  /** About three months of saved closes. */
  spark: SparkPoint[];
  latestRun: LatestRun | null;
  trackRecord: TrackRecord;
}

export interface Benchmark {
  ticker: string;
  spark: SparkPoint[];
  saved: SavedCoverage | null;
}

export interface WatchlistResponse {
  provider: { name: string; label: string };
  benchmarks: Benchmark[];
  items: WatchlistItem[];
}

export interface RefreshResult {
  refreshed: string[];
  newDays: number;
  failed: { ticker: string; error: string }[];
  at: string;
}

export interface QuotesResponse {
  quotes: Quote[];
  failed: { ticker: string; error: string }[];
}

export interface PriceHistory {
  ticker: string;
  period: string;
  source: string;
  /** True when the provider failed and saved prices were used instead. */
  stale: boolean;
  points: PricePoint[];
}

/** Stats from saved prices, computed by DuckDB on the backend. Fractions: 0.05 = 5%. */
export interface TickerStats {
  ticker: string;
  benchmark: boolean;
  lastDay: string;
  lastClose: number;
  savedDays: number;
  returns: { '1d': number | null; '1w': number | null; '1m': number | null; '3m': number | null; ytd: number | null; '1y': number | null };
  /** Annualized, from daily returns over the last 3 months. */
  volatility3m: number | null;
  high52w: number | null;
  low52w: number | null;
  /** Last close vs the 52-week high (0 or negative). */
  fromHigh: number | null;
  /** Worst fall from a running peak within the last 52 weeks. */
  maxDrawdown1y: number | null;
  /** Risk numbers from QuantStats; null when nothing is saved for the ticker. */
  risk: RiskStats | null;
}

/** QuantStats numbers from saved daily prices, no risk-free rate. Null: too little history. */
export interface RiskStats {
  /** Return per unit of daily swing over the last year, annualized. */
  sharpe1y: number | null;
  /** Like Sharpe, but counts only the down days as risk. */
  sortino1y: number | null;
  /** Typical move for a 1% move in the benchmark, over the last year. */
  beta1y: number | null;
  /** Share of up days among days that moved, over the last year. */
  winRate1y: number | null;
  riskDays: number;
  /** Compound yearly growth over saved history (up to 5 years), from cagrSince. */
  cagr: number | null;
  cagrSince: string | null;
}

export interface Correlation {
  tickers: string[];
  /** matrix[i][j]: correlation of daily returns, null when fewer than 30 shared days. */
  matrix: (number | null)[][];
  days: (number | null)[][];
}

export interface MarketAnalytics {
  stats: TickerStats[];
  correlation: Correlation;
  /** What beta is measured against (the first benchmark), or null if none is set. */
  betaBenchmark: string | null;
}

export type ScoreBand = 'strong' | 'mixed' | 'weak';

export interface ScoreFactorInfo {
  key: string;
  label: string;
  help: string;
  /** Value scoring 0 and value scoring 100 (lo > hi when lower is better). */
  lo: number;
  hi: number;
  unit: 'pct' | 'ratio' | 'signed';
  defaultWeight: number;
}

export interface ScoreFactor {
  key: string;
  value: number | null;
  /** 0-100, null without data. */
  score: number | null;
  /** The weight used: 0 for the forecast until the Lab shows an edge. */
  weight: number;
  /** This factor's share of the final score. */
  points: number | null;
}

export interface ScoreRow {
  ticker: string;
  score: number | null;
  band: ScoreBand | null;
  factorsCounted: number;
  lastDay: string | null;
  lastClose: number | null;
  benchmark: boolean;
  factors: ScoreFactor[];
  forecast: { runId: number; direction: 'up' | 'down' | 'flat'; confidence: number; value: number } | null;
}

export interface ScoresResponse {
  factors: ScoreFactorInfo[];
  weights: Record<string, number>;
  forecastFactor: { on: boolean; reason: string };
  bands: { strong: number; weak: number };
  minFactors: number;
  scores: ScoreRow[];
  snapshotsAdded: number;
}

/** A daily bar with technical indicators (null while an indicator is still warming up). */
export interface IndicatorPoint {
  date: string;
  open?: number;
  high?: number;
  low?: number;
  close: number;
  volume?: number;
  sma20: number | null;
  sma50: number | null;
  sma200: number | null;
  bbUpper: number | null;
  bbLower: number | null;
  rsi: number | null;
  macd: number | null;
  macdSignal: number | null;
  macdHist: number | null;
  atr: number | null;
}

/** A plain-language reading of one indicator on the latest day. */
export interface IndicatorReading {
  key: 'trend' | 'rsi' | 'macd' | 'bollinger' | 'atr';
  label: string;
  value: number;
  unit: 'pct' | 'index' | 'price' | 'ratio';
  valueLabel?: string;
  text: string;
  tone: 'up' | 'down' | 'neutral';
}

export interface IndicatorHistory {
  ticker: string;
  period: string;
  source: string;
  stale: boolean;
  points: IndicatorPoint[];
  readings: IndicatorReading[];
}

// ---------- market overview ----------
export type ReturnWindow = '1d' | '1w' | '1m' | '3m' | 'ytd' | '1y';
export type Returns = Record<ReturnWindow, number | null>;
export type Region = 'US' | 'CA';

export interface OverviewSector {
  key: string;
  label: string;
  /** US sector fund, and the Canadian one where it exists. */
  us: string;
  ca: string | null;
}

export interface OverviewRow {
  ticker: string;
  name: string | null;
  kind: 'index' | 'sector' | 'stock';
  sector: string | null;
  region: Region;
  currency: 'USD' | 'CAD';
  watched: boolean;
  inUniverse: boolean;
  lastDay: string;
  lastClose: number;
  returns: Returns;
  high52w: number | null;
  low52w: number | null;
  fromHigh: number | null;
  /** About a month of closes. */
  spark: number[];
}

export interface MarketOverview {
  /** The newest saved close across the overview. */
  asOf: string | null;
  refreshedAt: string | null;
  /** True when the last refresh was long enough ago that another is worth doing. */
  due: boolean;
  sectors: OverviewSector[];
  rows: OverviewRow[];
  /** Tickers with no saved prices yet. */
  missing: string[];
  failed?: { ticker: string; error: string }[];
  newDays?: number;
}

// ---------- one stock ----------
export interface StockProfile {
  ticker: string;
  name: string;
  type: string | null;
  sector: string | null;
  industry: string | null;
  exchange: string | null;
  country: string | null;
  currency: string | null;
  website: string | null;
  summary: string | null;
  employees: number | null;
  marketCap: number | null;
  trailingPE: number | null;
  forwardPE: number | null;
  /** Trailing 12-month dividends over the price, as a fraction. */
  dividendYield: number | null;
  beta: number | null;
  averageVolume: number | null;
}

export interface StockPeer {
  ticker: string;
  name: string;
  fund: boolean;
  returns: Returns | null;
}

export interface StockDetail {
  ticker: string;
  name: string | null;
  kind: 'index' | 'sector' | 'stock' | null;
  region: Region;
  currency: 'USD' | 'CAD';
  sector: { key: string; label: string } | null;
  saved: SavedCoverage | null;
  /** Set when fresh prices couldn't be fetched, so saved ones are shown. */
  fetchError: string | null;
  watch: { id: number; note: string; added_at: string } | null;
  stats: (Omit<TickerStats, 'benchmark' | 'risk' | 'returns'> & { returns: Returns }) | null;
  risk: RiskStats | null;
  betaBenchmark: string | null;
  score: Omit<ScoresResponse, 'scores' | 'snapshotsAdded'> & { row: ScoreRow };
  scoreHistory: { day: string; score: number; close: number }[];
  latestRun: LatestRun | null;
  trackRecord: TrackRecord;
  portfolios: { id: number; name: string; kind: 'tracked' | 'paper' }[];
  peers: StockPeer[];
}

export const BAND_LABEL: Record<ScoreBand, string> = { strong: 'Strong', mixed: 'Mixed', weak: 'Weak' };

export const VERDICT_LABEL: Record<'good' | 'warn' | 'bad', string> = {
  good: 'Edge confirmed',
  warn: 'Weak edge',
  bad: 'No edge',
};
