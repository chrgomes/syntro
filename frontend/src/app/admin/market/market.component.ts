import { CurrencyPipe, DatePipe, DecimalPipe, PercentPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, DestroyRef, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { Subscription, catchError, filter, of, switchMap, timer } from 'rxjs';

import {
  CandleForecast,
  CandlestickChartComponent,
  ChartBand,
  ChartLine,
  ChartPane,
} from '../predictor/components/candlestick-chart/candlestick-chart.component';
import { Batch, Quote, RunSummary } from '../predictor/models';
import { PredictorApiService } from '../predictor/predictor-api.service';
import { MarketApiService } from './market-api.service';
import {
  Benchmark,
  MarketAnalytics,
  IndicatorHistory,
  IndicatorPoint,
  IndicatorReading,
  ScoreBand,
  ScoreFactor,
  ScoreFactorInfo,
  ScoreRow,
  ScoresResponse,
  SparkPoint,
  TickerStats,
  WatchlistItem,
  WatchlistResponse,
} from './market.models';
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

export type IndicatorKey = 'ma' | 'bb' | 'rsi' | 'macd';
const INDICATOR_KEY = 'syntro-indicators';
const DEFAULT_INDICATORS: IndicatorKey[] = ['ma', 'rsi'];

export const BAND_LABEL: Record<ScoreBand, string> = { strong: 'Strong', mixed: 'Mixed', weak: 'Weak' };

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
  imports: [FormsModule, RouterLink, CurrencyPipe, DatePipe, DecimalPipe, PercentPipe, SparklineComponent, CandlestickChartComponent],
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
  readonly batch = signal<Batch | null>(null);
  readonly batchRunning = computed(() => !!this.batch()?.running);
  /** "SHOP.TO (2 of 5)" while a batch runs. */
  readonly batchProgress = computed(() => {
    const b = this.batch();
    if (!b?.running) return '';
    const i = b.items.findIndex((x) => x.status === 'running' || x.status === 'queued');
    return i < 0 ? '' : `${b.items[i].ticker} (${i + 1} of ${b.items.length})`;
  });
  private batchSub?: Subscription;
  readonly error = signal('');
  readonly message = signal('');

  readonly newTicker = signal('');
  readonly newNote = signal('');
  readonly adding = signal(false);

  readonly selectedId = signal<number | null>(null);
  readonly chart = signal<IndicatorHistory | null>(null);
  readonly indicatorOptions: { key: IndicatorKey; label: string; help: string }[] = [
    { key: 'ma', label: 'Moving averages', help: '20-, 50- and 200-day simple moving averages of the close' },
    { key: 'bb', label: 'Bollinger bands', help: '20-day average ± 2 standard deviations: where most closes fall' },
    { key: 'rsi', label: 'RSI', help: '14-day Relative Strength Index: above 70 overbought, below 30 oversold' },
    { key: 'macd', label: 'MACD', help: '12-day EMA minus 26-day EMA, with its 9-day signal line and the gap as bars' },
  ];
  readonly indicatorsOn = signal<Set<IndicatorKey>>(this.readIndicators());

  private readonly pointSeries = (key: keyof IndicatorPoint) =>
    (this.chart()?.points ?? []).map((p) => (p[key] as number | null | undefined) ?? null);

  readonly chartLines = computed<ChartLine[]>(() => {
    if (!this.indicatorsOn().has('ma')) return [];
    return [
      { key: 'sma20', label: '20-day average', color: 'var(--series-1)', values: this.pointSeries('sma20') },
      { key: 'sma50', label: '50-day average', color: 'var(--series-2)', values: this.pointSeries('sma50') },
      { key: 'sma200', label: '200-day average', color: 'var(--series-3)', values: this.pointSeries('sma200') },
    ];
  });

  readonly chartBand = computed<ChartBand | null>(() =>
    this.indicatorsOn().has('bb')
      ? { label: 'Bollinger bands', color: 'var(--text-muted)', upper: this.pointSeries('bbUpper'), lower: this.pointSeries('bbLower') }
      : null,
  );

  readonly chartPanes = computed<ChartPane[]>(() => {
    const on = this.indicatorsOn();
    const panes: ChartPane[] = [];
    if (on.has('rsi')) {
      panes.push({
        key: 'rsi', label: 'RSI (14)', domain: [0, 100], refs: [30, 70], decimals: 1,
        lines: [{ key: 'rsi', label: 'RSI', color: 'var(--series-1)', values: this.pointSeries('rsi') }],
      });
    }
    if (on.has('macd')) {
      panes.push({
        key: 'macd', label: 'MACD (12, 26, 9)', decimals: 2,
        lines: [
          { key: 'macd', label: 'MACD', color: 'var(--series-1)', values: this.pointSeries('macd') },
          { key: 'signal', label: 'Signal', color: 'var(--series-2)', values: this.pointSeries('macdSignal') },
        ],
        bars: { label: 'MACD − signal', values: this.pointSeries('macdHist') },
      });
    }
    return panes;
  });
  readonly chartError = signal('');
  readonly recentRuns = signal<RunSummary[]>([]);
  editNote = '';

  readonly analytics = signal<MarketAnalytics | null>(null);
  readonly analyticsError = signal('');
  readonly exporting = signal(false);
  readonly reporting = signal<string | null>(null);
  readonly reportError = signal<{ ticker: string; message: string } | null>(null);
  readonly returnColumns: { key: keyof TickerStats['returns']; label: string }[] = [
    { key: '1w', label: '1W' },
    { key: '1m', label: '1M' },
    { key: '3m', label: '3M' },
    { key: 'ytd', label: 'YTD' },
    { key: '1y', label: '1Y' },
  ];

  readonly scores = signal<ScoresResponse | null>(null);
  readonly scoresError = signal('');
  readonly bandLabel = BAND_LABEL;
  /** The weights being edited, by factor key. */
  weightDraft: Record<string, number> = {};
  readonly savingWeights = signal(false);
  readonly weightsError = signal('');
  /** Watched stocks by score (no score last), then the benchmarks. */
  readonly scoreRows = computed(() => {
    const rows = this.scores()?.scores ?? [];
    const by = (a: ScoreRow, b: ScoreRow) => (b.score ?? -1) - (a.score ?? -1);
    return [...rows.filter((r) => !r.benchmark).sort(by), ...rows.filter((r) => r.benchmark).sort(by)];
  });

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
    inject(DestroyRef).onDestroy(() => {
      this.quoteSub?.unsubscribe();
      this.batchSub?.unsubscribe();
    });
  }

  ngOnInit(): void {
    this.load(() => this.refresh());
    // Pick up a batch still running from an earlier visit
    this.predictor.batch().subscribe({ next: ({ batch }) => batch?.running && this.followBatch(batch), error: () => {} });
  }

  /** Forecasts every watched stock in the background, then shows how it went. */
  forecastAll(): void {
    this.error.set('');
    this.message.set('');
    this.predictor.startBatch().subscribe({
      next: (b) => this.followBatch(b),
      error: (e: Error) => this.error.set(e.message),
    });
  }

  private followBatch(start: Batch): void {
    this.batch.set(start);
    this.batchSub?.unsubscribe();
    this.batchSub = timer(1500, 1500)
      .pipe(switchMap(() => this.predictor.batch().pipe(catchError(() => of(null)))))
      .subscribe((r) => {
        const b = r?.batch;
        if (!b || b.id !== start.id) return;
        this.batch.set(b);
        if (b.running) return;
        this.batchSub?.unsubscribe();
        this.reportBatch(b);
        this.load();
      });
  }

  private reportBatch(b: Batch): void {
    if (b.error) {
      this.error.set(b.error);
      return;
    }
    const c = b.counts;
    const parts = [`${c.saved} new forecast${c.saved === 1 ? '' : 's'} saved`];
    if (c.skipped) parts.push(`${c.skipped} already forecast from the latest close`);
    this.message.set(parts.join(' · ') + '. They can be scored after the next close, in the Performance Lab.');
    const failed = b.items.filter((i) => i.status === 'failed');
    if (failed.length) this.error.set(`Couldn't forecast ${failed.map((f) => `${f.ticker} (${f.message})`).join(', ')}.`);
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
        this.loadAnalytics();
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
        this.loadAnalytics();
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
        this.loadAnalytics();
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
    this.api.indicators(item.ticker, '1y').subscribe({
      next: (h) => this.chart.set(h),
      error: (e: Error) => this.chartError.set(e.message),
    });
    this.predictor.runs({ ticker: item.ticker, archived: 'all', pageSize: 5 }).subscribe({
      next: (r) => this.recentRuns.set(r.items),
      error: () => this.recentRuns.set([]),
    });
  }

  toggleIndicator(key: IndicatorKey): void {
    const next = new Set(this.indicatorsOn());
    if (next.has(key)) next.delete(key);
    else next.add(key);
    this.indicatorsOn.set(next);
    try {
      localStorage.setItem(INDICATOR_KEY, JSON.stringify([...next]));
    } catch {
      /* not saved: the choice lasts for this visit */
    }
  }

  private readIndicators(): Set<IndicatorKey> {
    try {
      const saved = JSON.parse(localStorage.getItem(INDICATOR_KEY) ?? 'null');
      if (Array.isArray(saved)) return new Set(saved.filter((k) => ['ma', 'bb', 'rsi', 'macd'].includes(k)));
    } catch {
      /* fall through to the defaults */
    }
    return new Set(DEFAULT_INDICATORS);
  }

  /** The reading's number: "+8.2% vs 200-day", "RSI 62", "%B 0.74". */
  readingValue(r: IndicatorReading): string {
    switch (r.unit) {
      case 'pct':
        return `${r.key === 'atr' ? '' : r.value >= 0 ? '+' : ''}${(r.value * 100).toFixed(1)}%${r.valueLabel ? ' ' + r.valueLabel : ''}`;
      case 'index':
        return r.value.toFixed(0);
      case 'ratio':
        return `${r.valueLabel ?? ''} ${r.value.toFixed(2)}`.trim();
      default:
        return `${r.value >= 0 ? '+' : ''}${r.value.toFixed(2)}${r.valueLabel ? ' ' + r.valueLabel : ''}`;
    }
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

  loadAnalytics(): void {
    this.api.analytics().subscribe({
      next: (a) => {
        this.analytics.set(a);
        this.analyticsError.set('');
      },
      error: (e: Error) => this.analyticsError.set(e.message),
    });
    this.loadScores();
  }

  loadScores(): void {
    this.api.scores().subscribe({
      next: (s) => this.setScores(s),
      error: (e: Error) => this.scoresError.set(e.message),
    });
  }

  private setScores(s: ScoresResponse): void {
    this.scores.set(s);
    this.scoresError.set('');
    this.weightDraft = { ...s.weights };
  }

  /** Each factor's share of the total weight, as the editor's live preview ("25%"). */
  weightShare(key: string): string {
    const s = this.scores();
    if (!s) return '';
    const counts = (k: string) => k !== 'forecast' || s.forecastFactor.on;
    const total = s.factors.reduce((t, f) => t + (counts(f.key) ? Number(this.weightDraft[f.key]) || 0 : 0), 0);
    if (!counts(key)) return 'off';
    return total ? `${Math.round(((Number(this.weightDraft[key]) || 0) / total) * 100)}%` : '–';
  }

  saveWeights(defaults = false): void {
    const s = this.scores();
    if (!s) return;
    const weights = defaults
      ? Object.fromEntries(s.factors.map((f) => [f.key, f.defaultWeight]))
      : Object.fromEntries(s.factors.map((f) => [f.key, Math.round(Number(this.weightDraft[f.key]) || 0)]));
    this.savingWeights.set(true);
    this.weightsError.set('');
    this.api.saveScoreWeights(weights).subscribe({
      next: (r) => {
        this.savingWeights.set(false);
        this.setScores(r);
        this.message.set(defaults ? 'Score weights reset to the defaults.' : 'Score weights saved.');
      },
      error: (e: Error) => {
        this.savingWeights.set(false);
        this.weightsError.set(e.message);
      },
    });
  }

  factor(row: ScoreRow, key: string): ScoreFactor | undefined {
    return row.factors.find((f) => f.key === key);
  }

  /** The factor's own number, in its unit: "+8.2%", "1.35", "Up 62%". */
  factorValue(info: ScoreFactorInfo, f: ScoreFactor | undefined, row: ScoreRow): string {
    if (!f || f.value === null) return '';
    if (info.key === 'forecast' && row.forecast) {
      const dir = { up: 'Up', down: 'Down', flat: 'Flat' }[row.forecast.direction];
      return `${dir} ${Math.round(row.forecast.confidence * 100)}%`;
    }
    if (info.unit === 'ratio') return f.value.toFixed(2);
    const pct = (f.value * 100).toFixed(Math.abs(f.value) < 0.1 ? 1 : 0);
    return info.key === 'calm' ? `${pct}%` : `${f.value > 0 ? '+' : ''}${pct}%`;
  }

  factorTitle(info: ScoreFactorInfo, f: ScoreFactor | undefined, row: ScoreRow): string {
    if (!f || f.score === null) {
      return info.key === 'forecast'
        ? `No forecast from the ${row.lastDay ?? 'latest'} close by the current model yet`
        : 'Not enough saved history yet';
    }
    const points = f.points !== null ? `, ${f.points.toFixed(1)} points of the score` : ', not counted';
    return `${info.label}: ${this.factorValue(info, f, row)} scores ${Math.round(f.score)} of 100${points}`;
  }

  /** Background for a correlation cell: stronger colour for stronger links, red when negative. */
  corrStyle(value: number | null): string {
    if (value === null) return '';
    const pct = Math.round(Math.min(1, Math.abs(value)) * 60);
    const colour = value >= 0 ? 'var(--accent)' : 'var(--negative)';
    return `background: color-mix(in srgb, ${colour} ${pct}%, transparent)`;
  }

  corrTitle(a: string, b: string, value: number | null, days: number | null): string {
    if (a === b) return a;
    if (value === null) return `${a} and ${b}: fewer than 30 shared trading days`;
    return `${a} and ${b}: ${value.toFixed(2)} over ${days} shared trading days`;
  }

  /**
   * Opens the full QuantStats report in a new tab. The tab is opened right away (later, a popup
   * blocker would stop it), then shown the report once it's built, which takes a few seconds.
   */
  openReport(ticker: string): void {
    const tab = window.open('', '_blank');
    if (tab) {
      tab.document.title = `${ticker} report`;
      tab.document.body.style.font = '15px system-ui, sans-serif';
      tab.document.body.textContent = `Building the ${ticker} report…`;
    }
    this.reporting.set(ticker);
    this.reportError.set(null);
    this.api.report(ticker).subscribe({
      next: (html) => {
        this.reporting.set(null);
        const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
        if (tab && !tab.closed) tab.location.href = url;
        else window.open(url, '_blank');
        setTimeout(() => URL.revokeObjectURL(url), 60_000);
      },
      error: (e: Error) => {
        this.reporting.set(null);
        tab?.close();
        this.reportError.set({ ticker, message: e.message });
      },
    });
  }

  /** Downloads the zip of Parquet files (the auth header rules out a plain link). */
  exportResearch(): void {
    this.exporting.set(true);
    this.api.exportResearch().subscribe({
      next: (res) => {
        this.exporting.set(false);
        const match = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') ?? '');
        const url = URL.createObjectURL(res.body as Blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = match?.[1] ?? 'syntro-research.zip';
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        this.message.set('Research data exported.');
      },
      error: (e: Error) => {
        this.exporting.set(false);
        this.error.set(e.message);
      },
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
