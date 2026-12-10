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
