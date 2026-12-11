/** Shapes returned by /api/admin/predictor (see backend/app/predictor and routers/predictor.py). */

export interface ModelScore {
  model: string;
  mae: number;
  /** Relative error vs the naive baseline. Negative = better than naive. */
  vsNaive: number;
  /** Share of correct up/down calls, 0-1. Null for the naive baseline. */
  direction: number | null;
}

export type FactorVerdict = 'helps' | 'hurts' | 'no effect';

export interface FactorImportance {
  group: string;
  /** Change in error when the group is removed. Positive = the group helps. */
  change: number;
  verdict: FactorVerdict;
  features: string[];
}

export interface HoldoutScore {
  vsNaive: number;
  direction: number;
}

export interface HoldoutResult {
  selectedGroups: string[];
  rows: number;
  startDate: string;
  all: HoldoutScore;
  selected: HoldoutScore;
}

export interface ModelForecast {
  model: string;
  price: number;
  low: number;
  high: number;
  expectedReturn: number;
}

export interface Forecast {
  lastClose: number;
  lastDate: string;
  nextDate: string;
  models: ModelForecast[];
}

export interface Verdict {
  beatsNaive: string[];
  holdoutConfirmed: boolean;
  text: string;
}

export interface PricePoint {
  date: string;
  close: number;
  /** Present when the data source has OHLC (live data, or CSVs with these columns). */
  open?: number;
  high?: number;
  low?: number;
  volume?: number;
}

export type PatternDirection = 'bullish' | 'bearish' | 'neutral';

/** A candlestick pattern detected on a given day (completed at that day's close). */
export interface CandlePattern {
  date: string;
  name: string;
  direction: PatternDirection;
  /** How many candles form the pattern (1-3). */
  candles: number;
  description: string;
}

/** One out-of-sample day: actual price plus one key per model name. */
export interface OutOfSamplePoint {
  date: string;
  actual: number;
  [model: string]: number | string;
}

export interface PredictionResult {
  source: 'demo' | 'upload' | 'live';
  /** Id of the saved run (live and upload runs are saved; the demo is not). */
  runId?: number;
  /** Set for live runs. */
  ticker?: string;
  market?: string | null;
  /** Human-readable list of where the data came from. */
  sources: string[];
  /** The model version that made this forecast (id is null for the unsaved demo). */
  modelVersion?: ModelVersionRef;
  rows: number;
  startDate: string;
  endDate: string;
  groups: string[];
  featureCount: number;
  walkForwardAllFeatures: ModelScore[];
  walkForward: ModelScore[];
  importance: FactorImportance[];
  holdout: HoldoutResult | null;
  forecast: Forecast;
  verdict: Verdict;
  history: PricePoint[];
  /** True when history has Open/High/Low, so candles can be drawn. */
  hasOhlc: boolean;
  patterns: CandlePattern[];
  outOfSample: OutOfSamplePoint[];
}

export interface Quote {
  ticker: string;
  price: number;
  previousClose: number | null;
  change: number | null;
  changePct: number | null;
  currency: string | null;
  /** ISO timestamp of when the backend fetched the quote. */
  asOf: string;
}

export type HistoryPeriod = '3y' | '5y' | '10y';

export type ReviewStatus = 'pending' | 'reviewed' | 'dismissed';

export const REVIEW_STATUSES: { value: ReviewStatus; label: string }[] = [
  { value: 'pending', label: 'Pending review' },
  { value: 'reviewed', label: 'Reviewed' },
  { value: 'dismissed', label: 'Dismissed' },
];

/** How a forecast did once the real close was known. */
export interface RunScore {
  error: number;
  naiveError: number;
  beatNaive: boolean;
  directionHit: boolean;
  inRange: boolean;
}

export interface ModelVersionRef {
  id: number | null;
  name: string;
  version: string;
}

/** A recorded version of a forecasting model, with the track record of its forecasts. */
export interface ModelVersion {
  id: number;
  name: string;
  version: string;
  description: string;
  settings: Record<string, unknown>;
  created_at: string;
  /** The version new forecasts are made with. */
  current: boolean;
  runs: number;
  trackRecord: TrackRecord;
}

export type ArchiveFilter = 'active' | 'archived' | 'all';

export interface RunSummary {
  id: number;
  created_at: string;
  source: 'live' | 'upload';
  ticker: string | null;
  market: string | null;
  label: string;
  last_date: string;
  next_date: string;
  last_close: number;
  model: string;
  model_version: { id: number; name: string; version: string };
  forecast_price: number;
  forecast_low: number;
  forecast_high: number;
  /** Where the forecast calls the price, and the chance (0.5 to 1) that call is right. */
  direction: 'up' | 'down' | 'flat';
  confidence: number;
  verdict: 'good' | 'warn' | 'bad';
  holdout_confirmed: boolean;
  review_status: ReviewStatus;
  notes: string;
  actual_close: number | null;
  /** Archived runs are hidden from the default list but stay in the track record. */
  archived_at: string | null;
  score: RunScore | null;
}

export interface TrackRecord {
  scored: number;
  beatNaive?: number;
  directionHit?: number;
  inRange?: number;
  meanAbsError?: number;
  meanAbsNaiveError?: number;
}

export interface RunList {
  items: RunSummary[];
  total: number;
  page: number;
  page_size: number;
  trackRecord: TrackRecord;
}

export interface RunDetail {
  run: RunSummary;
  result: PredictionResult;
}

export interface CheckResult {
  checked: number;
  updated: number;
  waiting: number;
  failed: { id: number; ticker: string; error: string }[];
}

/** A share with its 95% Wilson interval. Null when nothing is scored. */
export interface Rate {
  rate: number | null;
  low: number | null;
  high: number | null;
}

/** Performance Lab figures over a set of scored forecasts. Fractions: 0.05 = 5%. */
export interface LabSummary {
  scored: number;
  direction?: Rate;
  /** Hit rate of always calling "up" over the same days. */
  alwaysUp?: number;
  beatNaive?: Rate;
  inRange?: Rate;
  meanAbsError?: number;
  meanAbsNaiveError?: number;
  /** 1 - error / no-change error: above 0 beats "no change". */
  skill?: number | null;
  /** Average signed miss: above 0, forecasts ran high. */
  bias?: number;
  meanConfidence?: number;
}

export type LabAssessment =
  | { enough: false; needed: number }
  | { enough: true; direction: 'better' | 'worse' | 'unclear'; error: 'better' | 'worse' | 'unclear';
      ranges: 'too narrow' | 'too wide' | 'about right' };

export interface LabGroup extends LabSummary {
  key: string | number;
  label: string;
}

export interface CalibrationBin {
  from: number;
  to: number;
  scored: number;
  meanConfidence: number | null;
  hitRate: number | null;
  hitLow: number | null;
  hitHigh: number | null;
}

/** One scored forecast in date order, with the running direction hit rate up to it. */
export interface LabTimelinePoint {
  date: string;
  ticker: string;
  hit: boolean;
  n: number;
  rate: number;
  low: number;
  high: number;
}

export interface LabReport {
  counts: { runs: number; repeatsSkipped: number; scored: number; awaitingClose: number; upcoming: number; uploads: number };
  summary: LabSummary;
  assessment: LabAssessment;
  calibration: CalibrationBin[];
  timeline: LabTimelinePoint[];
  byTicker: LabGroup[];
  byModelVersion: LabGroup[];
  byModel: LabGroup[];
  byVerdict: LabGroup[];
  byMonth: LabGroup[];
  minToJudge: number;
  tickers: string[];
}

export interface LabFilters {
  ticker?: string;
  modelVersionId?: number;
  since?: string;
  until?: string;
}

export type BatchStatus = 'queued' | 'running' | 'saved' | 'skipped' | 'failed';

export interface BatchItem {
  ticker: string;
  market: string;
  status: BatchStatus;
  message: string;
  runId: number | null;
  nextDate: string | null;
  forecast: number | null;
  lastClose: number | null;
  direction: 'up' | 'down' | 'flat' | null;
  confidence: number | null;
}

/** A "Forecast the watchlist" batch: one live forecast per watched stock, run in the background. */
export interface Batch {
  id: string;
  startedAt: string;
  finishedAt: string | null;
  running: boolean;
  error: string;
  counts: Record<BatchStatus, number>;
  items: BatchItem[];
  /** Only on start: false when a batch was already running and this is it. */
  started?: boolean;
}
