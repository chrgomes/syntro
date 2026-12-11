import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, effect, inject, input, signal, untracked } from '@angular/core';

import {
  CandleForecast,
  CandlestickChartComponent,
  ChartBand,
  ChartLine,
  ChartPane,
} from '../../predictor/components/candlestick-chart/candlestick-chart.component';
import { MarketApiService } from '../market-api.service';
import { IndicatorHistory, IndicatorPoint, IndicatorReading } from '../market.models';

export type IndicatorKey = 'ma' | 'bb' | 'rsi' | 'macd';
const INDICATOR_KEY = 'syntro-indicators';
const DEFAULT_INDICATORS: IndicatorKey[] = ['ma', 'rsi'];

/** Daily candles for a stock with optional indicators, and a plain reading of each indicator. */
@Component({
  selector: 'app-stock-chart',
  imports: [DatePipe, CandlestickChartComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="bar">
      <div class="ind-toggles" role="group" aria-label="Indicators">
        <span class="soft">Indicators</span>
        @for (o of indicatorOptions; track o.key) {
          <label [title]="o.help"><input type="checkbox" [checked]="indicatorsOn().has(o.key)" (change)="toggleIndicator(o.key)" /> {{ o.label }}</label>
        }
      </div>
    </div>
    @if (chart(); as c) {
      <app-candlestick-chart [points]="c.points" [forecast]="forecast()" [height]="360"
                             [lines]="chartLines()" [band]="chartBand()" [panes]="chartPanes()" />
      <p class="note">{{ c.source }}</p>
      @if (c.stale) { <p class="err">Live prices are unavailable, so this chart uses saved prices.</p> }
      @if (c.readings.length) {
        <h3 class="sub-h">Technical readings <span class="soft">· {{ c.points.at(-1)?.date | date: 'MMM d, y' }} close</span></h3>
        <ul class="readings">
          @for (r of c.readings; track r.key) {
            <li>
              <span class="r-tone" [class.up]="r.tone === 'up'" [class.down]="r.tone === 'down'" aria-hidden="true">{{ r.tone === 'up' ? '▲' : r.tone === 'down' ? '▼' : '●' }}</span>
              <span class="r-label">{{ r.label }}</span>
              <span class="r-value">{{ readingValue(r) }}</span>
              <span class="r-text">{{ r.text }}</span>
            </li>
          }
        </ul>
        <p class="note">These describe recent price behaviour. They are widely watched, but none predicts the next move on its own.</p>
      }
    } @else if (error()) {
      <p class="err" role="alert">{{ error() }}</p>
    } @else {
      <p class="note loading">Loading chart…</p>
    }
  `,
  styles: `
    :host { display: block; }
    .bar { display: flex; justify-content: flex-end; align-items: center; gap: 10px 20px; flex-wrap: wrap; margin-bottom: 10px; }
    .loading { min-height: 360px; }
    .up { color: var(--positive); }
    .down { color: var(--negative); }
    .sub-h { font-size: 15px; font-weight: 600; margin: 18px 0 6px; }
    .ind-toggles { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 16px; font-size: 13px; }
    .ind-toggles label { display: inline-flex; align-items: center; gap: 6px; margin: 0; font-weight: 400; cursor: pointer; }
    .ind-toggles input { width: auto; min-width: 0; min-height: 0; height: auto; margin: 0; accent-color: var(--link); }
    .readings { list-style: none; padding: 0; margin: 4px 0 8px; display: grid; gap: 8px; }
    .readings li { display: grid; grid-template-columns: 16px minmax(150px, 190px) minmax(110px, 150px) 1fr; gap: 10px; align-items: baseline; font-size: 14px; }
    .r-tone { font-size: 11px; color: var(--soft); }
    .r-label { font-weight: 600; }
    .r-value { font-variant-numeric: tabular-nums; white-space: nowrap; }
    @media (max-width: 700px) {
      .readings li { grid-template-columns: 16px 1fr auto; }
      .r-text { grid-column: 2 / -1; color: var(--soft); }
    }
  `,
})
export class StockChartComponent {
  private readonly api = inject(MarketApiService);

  readonly ticker = input.required<string>();
  readonly forecast = input<CandleForecast | null>(null);

  /** A year of candles: the chart's own buttons zoom within it. */
  readonly period = signal('1y');
  readonly chart = signal<IndicatorHistory | null>(null);
  readonly error = signal('');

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

  constructor() {
    effect(() => {
      const t = this.ticker();
      untracked(() => {
        this.chart.set(null);
        this.load(t, this.period());
      });
    });
  }

  private load(ticker: string, period: string): void {
    this.error.set('');
    this.api.indicators(ticker, period).subscribe({
      next: (h) => {
        if (h.ticker === ticker.toUpperCase() && period === this.period()) this.chart.set(h);
      },
      error: (e: Error) => {
        this.chart.set(null);
        this.error.set(e.message);
      },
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
}
