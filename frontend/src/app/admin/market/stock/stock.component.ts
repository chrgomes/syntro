import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { Subscription, catchError, filter, of, switchMap, timer } from 'rxjs';

import { money, pct } from '../../portfolios/money';
import { CandleForecast } from '../../predictor/components/candlestick-chart/candlestick-chart.component';
import { Quote, RunSummary } from '../../predictor/models';
import { PredictorApiService } from '../../predictor/predictor-api.service';
import { MarketApiService } from '../market-api.service';
import { MarketNavComponent } from '../market-nav.component';
import { BAND_LABEL, ReturnWindow, ScoreFactor, ScoreFactorInfo, SparkPoint, StockDetail, StockProfile, VERDICT_LABEL } from '../market.models';
import { SparklineComponent } from '../sparkline.component';
import { StockChartComponent } from './stock-chart.component';

const QUOTE_REFRESH_MS = 60_000;

/**
 * One stock in full: live quote, chart with indicators, returns and risk, the opportunity score
 * and its history, forecasts and their record, what the company is, and its sector peers.
 */
@Component({
  selector: 'app-stock',
  imports: [DatePipe, FormsModule, RouterLink, MarketNavComponent, SparklineComponent, StockChartComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './stock.component.html',
  styleUrl: './stock.component.css',
})
export class StockComponent {
  private readonly api = inject(MarketApiService);
  private readonly predictor = inject(PredictorApiService);
  private quoteSub?: Subscription;

  readonly money = money;
  readonly pct = pct;
  readonly bandLabel = BAND_LABEL;
  readonly verdictLabel = VERDICT_LABEL;
  readonly returnCols: { key: ReturnWindow; label: string }[] = [
    { key: '1d', label: '1 day' },
    { key: '1w', label: '1 week' },
    { key: '1m', label: '1 month' },
    { key: '3m', label: '3 months' },
    { key: 'ytd', label: 'Year to date' },
    { key: '1y', label: '1 year' },
  ];

  readonly peerCols = this.returnCols.filter((c) => ['1d', '1m', 'ytd', '1y'].includes(c.key));

  readonly ticker = signal('');
  readonly data = signal<StockDetail | null>(null);
  readonly error = signal('');
  readonly message = signal('');
  readonly profile = signal<StockProfile | null>(null);
  readonly profileError = signal('');
  readonly quote = signal<Quote | null>(null);
  readonly runs = signal<RunSummary[]>([]);
  readonly busy = signal(false);
  readonly reporting = signal(false);
  editNote = '';

  readonly price = computed(() => this.quote()?.price ?? this.data()?.stats?.lastClose ?? null);
  readonly dayChange = computed(() => this.quote()?.changePct ?? this.data()?.stats?.returns['1d'] ?? null);
  readonly title = computed(() => this.profile()?.name ?? this.data()?.name ?? null);

  /** Where the last close sits in the 52-week range, 0 to 100. */
  readonly rangePos = computed(() => {
    const s = this.data()?.stats;
    if (!s?.high52w || !s.low52w || s.high52w === s.low52w) return null;
    return ((s.lastClose - s.low52w) / (s.high52w - s.low52w)) * 100;
  });

  readonly scoreSpark = computed<SparkPoint[]>(() =>
    (this.data()?.scoreHistory ?? []).map((h) => ({ date: h.day, close: h.score })),
  );

  /** The latest forecast on the chart, while it's still waiting for its real close. */
  readonly forecast = computed<CandleForecast | null>(() => {
    const run = this.data()?.latestRun;
    if (!run || run.actual_close !== null) return null;
    return {
      label: `${run.model} forecast (95% range)`, date: run.next_date, value: run.forecast_price,
      low: run.forecast_low, high: run.forecast_high, color: 'var(--accent)',
    };
  });

  constructor() {
    inject(DestroyRef).onDestroy(() => this.quoteSub?.unsubscribe());
    inject(ActivatedRoute).paramMap.pipe(takeUntilDestroyed()).subscribe((p) => this.open((p.get('ticker') ?? '').toUpperCase()));
  }

  private open(ticker: string): void {
    this.ticker.set(ticker);
    this.data.set(null);
    this.error.set('');
    this.message.set('');
    this.profile.set(null);
    this.profileError.set('');
    this.quote.set(null);
    this.runs.set([]);
    this.load();
    this.api.profile(ticker).subscribe({
      next: (p) => this.ticker() === ticker && this.profile.set(p),
      error: (e: Error) => this.ticker() === ticker && this.profileError.set(e.message),
    });
    this.predictor.runs({ ticker, archived: 'all', pageSize: 5 }).subscribe({
      next: (r) => this.ticker() === ticker && this.runs.set(r.items),
      error: () => {},
    });
    this.quoteSub?.unsubscribe();
    this.quoteSub = timer(0, QUOTE_REFRESH_MS)
      .pipe(
        filter(() => typeof document === 'undefined' || !document.hidden),
        switchMap(() => this.api.quotes([ticker]).pipe(catchError(() => of(null)))),
      )
      .subscribe((r) => {
        const q = r?.quotes.find((x) => x.ticker === ticker);
        if (q) this.quote.set(q);
      });
  }

  private load(): void {
    const ticker = this.ticker();
    this.api.stock(ticker).subscribe({
      next: (d) => {
        if (d.ticker !== ticker) return;
        this.data.set(d);
        this.editNote = d.watch?.note ?? '';
      },
      error: (e: Error) => this.error.set(e.message),
    });
  }

  watch(): void {
    const d = this.data();
    if (!d || this.busy()) return;
    this.busy.set(true);
    this.api.add(d.ticker, '').subscribe({
      next: (item) => {
        this.busy.set(false);
        this.data.set({ ...d, watch: { id: item.id, note: item.note, added_at: item.added_at } });
        this.editNote = '';
        this.message.set(`${d.ticker} is on the watchlist.`);
      },
      error: (e: Error) => {
        this.busy.set(false);
        this.error.set(e.message);
      },
    });
  }

  unwatch(): void {
    const d = this.data();
    if (!d?.watch || this.busy()) return;
    if (!confirm(`Stop watching ${d.ticker}? Its saved prices and forecasts are kept.`)) return;
    this.busy.set(true);
    this.api.remove(d.watch.id).subscribe({
      next: () => {
        this.busy.set(false);
        this.data.set({ ...d, watch: null });
        this.message.set(`${d.ticker} removed from the watchlist.`);
      },
      error: (e: Error) => {
        this.busy.set(false);
        this.error.set(e.message);
      },
    });
  }

  saveNote(): void {
    const d = this.data();
    if (!d?.watch) return;
    this.api.updateNote(d.watch.id, this.editNote).subscribe({
      next: (item) => {
        this.data.set({ ...d, watch: { ...d.watch!, note: item.note } });
        this.message.set('Note saved.');
      },
      error: (e: Error) => this.error.set(e.message),
    });
  }

  factorInfo(key: string): ScoreFactorInfo | undefined {
    return this.data()?.score.factors.find((f) => f.key === key);
  }

  /** The factor's own number, in its unit: "+8.2%", "1.35", "Up 62%". */
  factorValue(f: ScoreFactor): string {
    const info = this.factorInfo(f.key);
    const row = this.data()?.score.row;
    if (!info || f.value === null) return '–';
    if (info.key === 'forecast' && row?.forecast) {
      const dir = { up: 'Up', down: 'Down', flat: 'Flat' }[row.forecast.direction];
      return `${dir} ${Math.round(row.forecast.confidence * 100)}%`;
    }
    if (info.unit === 'ratio') return f.value.toFixed(2);
    const p = (f.value * 100).toFixed(Math.abs(f.value) < 0.1 ? 1 : 0);
    return info.key === 'calm' ? `${p}%` : `${f.value > 0 ? '+' : ''}${p}%`;
  }

  /** "$271.3B", "4.5M": big numbers, short. */
  compact(value: number | null | undefined, currency?: string | null): string {
    if (value === null || value === undefined) return '–';
    const f = new Intl.NumberFormat('en-CA', {
      notation: 'compact', maximumFractionDigits: 1,
      ...(currency ? { style: 'currency', currency } : {}),
    });
    return f.format(value);
  }

  host(url: string): string {
    try {
      return new URL(url).host.replace(/^www\./, '');
    } catch {
      return url;
    }
  }

  /**
   * Opens the full QuantStats report in a new tab. The tab is opened right away (later, a popup
   * blocker would stop it), then shown the report once it's built, which takes a few seconds.
   */
  openReport(): void {
    const ticker = this.ticker();
    const tab = window.open('', '_blank');
    if (tab) {
      tab.document.title = `${ticker} report`;
      tab.document.body.style.font = '15px system-ui, sans-serif';
      tab.document.body.textContent = `Building the ${ticker} report…`;
    }
    this.reporting.set(true);
    this.api.report(ticker).subscribe({
      next: (html) => {
        this.reporting.set(false);
        const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
        if (tab && !tab.closed) tab.location.href = url;
        else window.open(url, '_blank');
        setTimeout(() => URL.revokeObjectURL(url), 60_000);
      },
      error: (e: Error) => {
        this.reporting.set(false);
        tab?.close();
        this.error.set(`Report: ${e.message}`);
      },
    });
  }
}
