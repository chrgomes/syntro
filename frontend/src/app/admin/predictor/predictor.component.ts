import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ViewEncapsulation,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import { CurrencyPipe, DatePipe, DecimalPipe, PercentPipe } from '@angular/common';
import { Observable, Subscription, catchError, map, of, switchMap, timer } from 'rxjs';

import {
  CandleForecast,
  CandlestickChartComponent,
} from './components/candlestick-chart/candlestick-chart.component';
import { FactorChartComponent } from './components/factor-chart/factor-chart.component';
import { ForecastCardComponent } from './components/forecast-card/forecast-card.component';
import {
  ChartMarker,
  ChartSeries,
  LineChartComponent,
} from './components/line-chart/line-chart.component';
import { MetricsTableComponent } from './components/metrics-table/metrics-table.component';
import { DataPanelComponent, LivePrefill, LiveRequest, UploadRequest } from './components/data-panel/data-panel.component';
import { PredictionResult, Quote, RunDetail } from './models';
import { PredictorApiService } from './predictor-api.service';

/** Colours per model, used consistently across charts. */
const MODEL_COLORS: Record<string, string> = {
  'Ridge regression': '#4f8cff',
  'Gradient boosting': '#c084fc',
};
const FALLBACK_COLORS = ['#f59e0b', '#22d3ee', '#f472b6'];
/** Follows SYNTRO's light/dark text colour. */
const ACTUAL_COLOR = 'var(--ink)';
/** How often the live quote refreshes while a live result is shown. */
const QUOTE_REFRESH_MS = 60_000;

/**
 * Admin Predictor page: next-day forecasts tested against a no-change baseline.
 * Styles use ViewEncapsulation.None, scoped under .predictor, so the child components
 * share the theme variables mapped onto SYNTRO's palette.
 */
@Component({
  selector: 'app-predictor',
  encapsulation: ViewEncapsulation.None,
  imports: [
    RouterLink,
    CurrencyPipe,
    DatePipe,
    DecimalPipe,
    PercentPipe,
    DataPanelComponent,
    LineChartComponent,
    CandlestickChartComponent,
    MetricsTableComponent,
    FactorChartComponent,
    ForecastCardComponent,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './predictor.component.html',
  styleUrl: './predictor.component.css',
})
export class PredictorComponent {
  private readonly api = inject(PredictorApiService);
  /** `?run=12` opens a saved run (bound by withComponentInputBinding). */
  readonly run = input<string>();
  /** `?ticker=MSFT` pre-fills the live ticker (links from the market dashboard). */
  readonly ticker = input<string>();
  private quoteSub?: Subscription;

  readonly result = signal<PredictionResult | null>(null);
  readonly loading = signal(false);
  readonly error = signal<string | null>(null);
  readonly showAllFeatures = signal(false);
  readonly quote = signal<Quote | null>(null);
  readonly chartMode = signal<'candles' | 'line'>('candles');
  /** What the data panel shows: the ?ticker= link, then the ticker of whichever live result is open. */
  readonly prefill = signal<LivePrefill | null>(null);

  constructor() {
    inject(DestroyRef).onDestroy(() => this.quoteSub?.unsubscribe());
    effect(() => {
      const t = this.ticker();
      if (t) untracked(() => this.prefill.set({ ticker: t }));
    });
    effect(() => {
      const id = Number(this.run());
      if (id > 0) untracked(() => this.openRun(id));
    });
  }

  readonly sourceLabel = computed(() => {
    const r = this.result();
    if (!r) return '';
    const saved = r.runId ? ` · saved as run #${r.runId}` : '';
    const model = r.modelVersion ? ` · model ${r.modelVersion.name} v${r.modelVersion.version}` : '';
    if (r.source === 'live') return `${r.ticker}${r.market ? ' vs ' + r.market : ''} · live data${saved}${model}`;
    return r.source === 'demo'
      ? `Demo data (synthetic, with a planted signal) · not saved${model}`
      : `Uploaded data${saved}${model}`;
  });

  /** Best non-baseline model by walk-forward error. */
  readonly bestModel = computed(() => {
    const r = this.result();
    if (!r) return null;
    const models = r.walkForward.filter((s) => s.direction !== null);
    return models.reduce((a, b) => (b.mae < a.mae ? b : a), models[0]);
  });

  readonly bestForecast = computed(() => {
    const r = this.result();
    const best = this.bestModel();
    return r?.forecast.models.find((m) => m.model === best?.model) ?? r?.forecast.models[0] ?? null;
  });

  readonly verdictTone = computed(() => {
    const v = this.result()?.verdict;
    if (!v) return 'neutral';
    if (v.holdoutConfirmed) return 'good';
    return v.beatsNaive.length ? 'warn' : 'bad';
  });

  readonly priceSeries = computed<ChartSeries[]>(() => {
    const r = this.result();
    if (!r) return [];
    return [
      {
        name: 'Close',
        color: ACTUAL_COLOR,
        width: 1.75,
        points: r.history.map((p) => ({ date: p.date, value: p.close })),
      },
    ];
  });

  readonly forecastMarkers = computed<ChartMarker[]>(() => {
    const r = this.result();
    const f = this.bestForecast();
    if (!r || !f) return [];
    return [
      {
        label: `${f.model} forecast (95% range)`,
        date: r.forecast.nextDate,
        value: f.price,
        low: f.low,
        high: f.high,
        color: this.colorFor(f.model, 0),
      },
    ];
  });

  readonly showCandles = computed(() => !!this.result()?.hasOhlc && this.chartMode() === 'candles');

  readonly candleForecast = computed<CandleForecast | null>(() => {
    const m = this.forecastMarkers()[0];
    return m && m.low !== undefined && m.high !== undefined
      ? { label: m.label, date: m.date, value: m.value, low: m.low, high: m.high, color: m.color }
      : null;
  });

  /** Most recent detected patterns, newest first. */
  readonly recentPatterns = computed(() => [...(this.result()?.patterns ?? [])].reverse().slice(0, 8));

  readonly candlesFactor = computed(() => this.result()?.importance.find((f) => f.group === 'Candles') ?? null);

  readonly outOfSampleSeries = computed<ChartSeries[]>(() => {
    const r = this.result();
    if (!r || !r.outOfSample.length) return [];
    const modelNames = r.forecast.models.map((m) => m.model);
    return [
      {
        name: 'Actual',
        color: ACTUAL_COLOR,
        width: 2,
        points: r.outOfSample.map((p) => ({ date: p.date, value: p.actual })),
      },
      ...modelNames.map((name, i) => ({
        name: `${name} prediction`,
        color: this.colorFor(name, i),
        dashed: true,
        width: 1.5,
        points: r.outOfSample.map((p) => ({ date: p.date, value: Number(p[name]) })),
      })),
    ];
  });

  runDemo(): void {
    this.execute(this.api.runDemo());
  }

  runUpload(req: UploadRequest): void {
    this.execute(this.api.runUpload(req.stock, req.market));
  }

  runLive(req: LiveRequest): void {
    this.execute(this.api.runLive(req.ticker, req.market, req.period));
  }

  /** Shows a saved run from history. Its live quote still refreshes. */
  openRun(id: number): void {
    this.execute(this.api.run(id).pipe(map((d: RunDetail) => d.result)));
  }

  private execute(request: Observable<PredictionResult>): void {
    this.loading.set(true);
    this.error.set(null);
    request.subscribe({
      next: (res) => {
        this.result.set(res);
        this.loading.set(false);
        if (res.source === 'live' && res.ticker) this.prefill.set({ ticker: res.ticker, market: res.market ?? 'none' });
        this.watchQuote(res.source === 'live' ? res.ticker ?? null : null);
      },
      error: (err: Error) => {
        this.error.set(err.message);
        this.loading.set(false);
      },
    });
  }

  /** Polls the latest quote for live results; stops for demo or uploads. */
  private watchQuote(ticker: string | null): void {
    this.quoteSub?.unsubscribe();
    this.quote.set(null);
    if (!ticker) return;
    this.quoteSub = timer(0, QUOTE_REFRESH_MS)
      .pipe(switchMap(() => this.api.getQuote(ticker).pipe(catchError(() => of(null)))))
      .subscribe((q) => {
        if (q) this.quote.set(q);
      });
  }

  private colorFor(model: string, index: number): string {
    return MODEL_COLORS[model] ?? FALLBACK_COLORS[index % FALLBACK_COLORS.length];
  }
}
