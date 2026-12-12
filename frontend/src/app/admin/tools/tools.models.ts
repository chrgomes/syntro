import { Currency } from '../portfolios/portfolio.models';

export interface HeldIn { id: number; name: string; kind?: 'tracked' | 'paper'; quantity?: number; }

export interface CalendarEvent {
  ticker: string;
  currency: Currency;
  held: HeldIn[];
  quantity: number;
  watched: boolean;
  kind: 'earnings' | 'exDividend';
  day: string;
  expected: boolean;              // ex-dividend projected from the past pattern, not announced
  epsAverage?: number | null;
  epsLow?: number | null;
  epsHigh?: number | null;
  revenueAverage?: number | null;
  payDay?: string | null;
  perShare?: number | null;
  frequency?: string | null;
  amount?: number | null;
}

export interface CalendarTicker {
  ticker: string;
  held: HeldIn[];
  watched: boolean;
  nextEarnings: string | null;
  nextExDividend: string | null;
}

export interface CalendarSettings { remindDays: number; remindWatchlist: boolean; }

export interface Calendar {
  from: string;
  to: string;
  days: number;
  events: CalendarEvent[];
  tickers: CalendarTicker[];
  failed: { ticker: string; error: string }[];
  settings: CalendarSettings;
  source: string;
}

export type ScreenFilters = Partial<Record<FilterKey, number | boolean>> & { sector?: string; region?: string; scope?: string };
export type FilterKey = 'scoreMin' | 'above200' | 'r1mMax' | 'rsiMax' | 'rsiMin' | 'r1yMin' | 'fromHighMin' | 'volMax' | 'drawdownMin';
export type SortKey = 'score' | 'r1w' | 'r1m' | 'r3m' | 'ytd' | 'r1y' | 'rsi' | 'vol' | 'fromHigh' | 'ticker';

export interface Preset { key: string; name: string; help: string; filters: ScreenFilters; sort: SortKey; }
export interface SavedScreen { id: number; name: string; filters: ScreenFilters; sort: SortKey | null; desc: boolean; }

export interface ScreenRow {
  ticker: string;
  name: string | null;
  kind: string;
  sector: string | null;
  region: string;
  currency: Currency;
  watched: boolean;
  held: { id: number; name: string }[];
  lastDay: string;
  lastClose: number;
  r1w: number | null;
  r1m: number | null;
  r3m: number | null;
  ytd: number | null;
  r1y: number | null;
  fromHigh: number | null;
  vol: number | null;
  drawdown: number | null;
  rsi: number | null;
  vs50: number | null;
  vs200: number | null;
  score: number | null;
  band: 'strong' | 'mixed' | 'weak' | null;
  forecast: { direction: 'up' | 'down'; confidence: number } | null;
}

export interface Screener {
  asOf: string | null;
  rows: ScreenRow[];
  missing: string[];
  sectors: { key: string; label: string }[];
  presets: Preset[];
  saved: SavedScreen[];
  forecastCounts: boolean;
}

export interface DigestSettings {
  enabled: boolean;
  weekday: number;
  hour: number;
  to: string;
  lastSent: string | null;
  recipients: string[];
  mailConfigured: boolean;
  weekdays: string[];
}

export interface DigestSent { sent: boolean; to: string[]; subject?: string; error: string | null; }
