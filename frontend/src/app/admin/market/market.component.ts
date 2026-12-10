import { CurrencyPipe, DatePipe, PercentPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, DestroyRef, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { Subscription, catchError, filter, of, switchMap, timer } from 'rxjs';

import { CandleForecast, CandlestickChartComponent } from '../predictor/components/candlestick-chart/candlestick-chart.component';
import { Quote, RunSummary } from '../predictor/models';
import { PredictorApiService } from '../predictor/predictor-api.service';
import { MarketApiService } from './market-api.service';
import { Benchmark, PriceHistory, SparkPoint, WatchlistItem, WatchlistResponse } from './market.models';
import { SparklineComponent } from './sparkline.component';

/** How often live quotes refresh while the page is open and visible. */
const QUOTE_REFRESH_MS = 60_000;

const BENCHMARK_NAMES: Record<string, string> = {
  SPY: 'S&P 500',
  QQQ: 'Nasdaq 100',
  IWM: 'Russell 2000',
  DIA: 'Dow Jones',
  '^GSPTSE': 'TSX Composite',
};

export const VERDICT_LABEL: Record<'good' | 'warn' | 'bad', string> = {
  good: 'Edge confirmed',
  warn: 'Weak edge',
  bad: 'No edge',
};

/**
 * Admin market dashboard: the stocks being watched and assessed, with saved prices, live
 * quotes, and the latest forecast and track record for each. Separate from the Predictor,
 * which it links to for new forecasts.
 */
@Component({
  selector: 'app-market',
  imports: [FormsModule, RouterLink, CurrencyPipe, DatePipe, PercentPipe, SparklineComponent, CandlestickChartComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './market.component.html',
  styleUrl: './market.component.css',
})
export class MarketComponent implements OnInit {
  private readonly api = inject(MarketApiService);
  private readonly predictor = inject(PredictorApiService);
  private quoteSub?: Subscription;

  readonly verdictLabel = VERDICT_LABEL;

  readonly data = signal<WatchlistResponse | null>(null);
  readonly quotes = signal<Record<string, Quote>>({});
  readonly loading = signal(true);
  readonly refreshing = signal(false);
  readonly refreshedAt = signal<string | null>(null);
  readonly error = signal('');
  readonly message = signal('');

  readonly newTicker = signal('');
  readonly newNote = signal('');
  readonly adding = signal(false);

  readonly selectedId = signal<number | null>(null);
  readonly chart = signal<PriceHistory | null>(null);
  readonly chartError = signal('');
  readonly recentRuns = signal<RunSummary[]>([]);
  editNote = '';

  readonly items = computed(() => this.data()?.items ?? []);
  readonly benchmarks = computed(() => this.data()?.benchmarks ?? []);
  readonly selected = computed(() => this.items().find((i) => i.id === this.selectedId()) ?? null);
  readonly tickers = computed(() => [...this.benchmarks().map((b) => b.ticker), ...this.items().map((i) => i.ticker)]);

  /** Forecast overlay on the chart, while the latest forecast is still waiting for its real close. */
  readonly chartForecast = computed<CandleForecast | null>(() => {
    const run = this.selected()?.latestRun;
    if (!run || run.actual_close !== null) return null;
    return {
      label: `${run.model} forecast (95% range)`,
      date: run.next_date,
      value: run.forecast_price,
      low: run.forecast_low,
      high: run.forecast_high,
      color: 'var(--accent)',
    };
  });

  constructor() {
    inject(DestroyRef).onDestroy(() => this.quoteSub?.unsubscribe());
  }

  ngOnInit(): void {
    this.load(() => this.refresh());
  }

  benchmarkName(b: Benchmark): string {
    return BENCHMARK_NAMES[b.ticker] ?? b.ticker;
  }

  quote(ticker: string): Quote | undefined {
    return this.quotes()[ticker];
  }

  /** Today's change from the live quote, or from the last two saved closes. */
  dayChange(ticker: string, spark: SparkPoint[]): number | null {
    const q = this.quote(ticker);
    if (q?.changePct !== null && q?.changePct !== undefined) return q.changePct;
    return spark.length > 1 ? spark[spark.length - 1].close / spark[spark.length - 2].close - 1 : null;
  }

  lastPrice(ticker: string, spark: SparkPoint[]): number | null {
    return this.quote(ticker)?.price ?? (spark.length ? spark[spark.length - 1].close : null);
  }

  currency(ticker: string): string {
    return this.quote(ticker)?.currency ?? 'USD';
  }

  periodChange(spark: SparkPoint[]): number | null {
    return spark.length > 1 ? spark[spark.length - 1].close / spark[0].close - 1 : null;
  }

  load(then?: () => void): void {
    this.api.watchlist().subscribe({
      next: (d) => {
        this.data.set(d);
        this.loading.set(false);
        this.watchQuotes();
        then?.();
      },
      error: (e: Error) => {
        this.error.set(e.message);
        this.loading.set(false);
      },
    });
  }

  /** Fetches recent prices for every watched ticker, then reloads the saved data. */
  refresh(): void {
    this.refreshing.set(true);
    this.api.refresh().subscribe({
      next: (r) => {
        this.refreshing.set(false);
        this.refreshedAt.set(r.at + 'Z');
        if (r.failed.length) {
          this.error.set(`Couldn't refresh ${r.failed.map((f) => f.ticker).join(', ')}: ${r.failed[0].error}`);
        }
        this.load();
      },
      error: (e: Error) => {
        this.refreshing.set(false);
        this.error.set(e.message);
      },
    });
  }

  add(): void {
    const ticker = this.newTicker().trim().toUpperCase();
    if (!ticker || this.adding()) return;
    this.adding.set(true);
    this.error.set('');
    this.api.add(ticker, this.newNote().trim()).subscribe({
      next: (item) => {
        this.adding.set(false);
        this.newTicker.set('');
        this.newNote.set('');
        this.message.set(`${item.ticker} added, with ${item.saved?.days ?? 0} days of prices saved.`);
        this.data.update((d) => (d ? { ...d, items: [...d.items, item] } : d));
        this.watchQuotes();
      },
      error: (e: Error) => {
        this.adding.set(false);
        this.error.set(e.message);
      },
    });
  }

  remove(item: WatchlistItem): void {
    if (!confirm(`Stop watching ${item.ticker}? Its saved prices and forecasts are kept.`)) return;
    this.api.remove(item.id).subscribe({
      next: () => {
        if (this.selectedId() === item.id) this.selectedId.set(null);
        this.data.update((d) => (d ? { ...d, items: d.items.filter((i) => i.id !== item.id) } : d));
        this.message.set(`${item.ticker} removed from the watchlist.`);
      },
      error: (e: Error) => this.error.set(e.message),
    });
  }

  select(item: WatchlistItem): void {
    if (this.selectedId() === item.id) {
      this.selectedId.set(null);
      return;
    }
    this.selectedId.set(item.id);
    this.editNote = item.note;
    this.chart.set(null);
    this.chartError.set('');
    this.recentRuns.set([]);
    this.api.history(item.ticker, '1y').subscribe({
      next: (h) => this.chart.set(h),
      error: (e: Error) => this.chartError.set(e.message),
    });
    this.predictor.runs({ ticker: item.ticker, archived: 'all', pageSize: 5 }).subscribe({
      next: (r) => this.recentRuns.set(r.items),
      error: () => this.recentRuns.set([]),
    });
  }

  saveNote(item: WatchlistItem): void {
    this.api.updateNote(item.id, this.editNote).subscribe({
      next: (updated) => {
        this.data.update((d) => (d ? { ...d, items: d.items.map((i) => (i.id === updated.id ? updated : i)) } : d));
        this.message.set(`Note for ${updated.ticker} saved.`);
      },
      error: (e: Error) => this.error.set(e.message),
    });
  }

  /** Polls quotes for the benchmarks and watchlist; skips while the tab is hidden. */
  private watchQuotes(): void {
    this.quoteSub?.unsubscribe();
    const tickers = this.tickers();
    if (!tickers.length) return;
    this.quoteSub = timer(0, QUOTE_REFRESH_MS)
      .pipe(
        filter(() => typeof document === 'undefined' || !document.hidden),
        switchMap(() => this.api.quotes(tickers).pipe(catchError(() => of(null)))),
      )
      .subscribe((r) => {
        if (!r) return;
        this.quotes.update((prev) => {
          const next = { ...prev };
          for (const q of r.quotes) next[q.ticker] = q;
          return next;
        });
      });
  }
}
