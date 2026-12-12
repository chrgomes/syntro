import { DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, DestroyRef, OnInit, computed, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { Subscription, switchMap, takeWhile, timer } from 'rxjs';

import { BacktestJob, BacktestRequest, BacktestResult } from '../models';
import { PredictorApiService } from '../predictor-api.service';
import { BacktestChartComponent } from './backtest-chart.component';

/**
 * The Predictor's next-day forecasts used as a trading rule over past prices, against holding the
 * stock, with costs and a test against random timing. Runs in the background; the page polls.
 */
@Component({
  selector: 'app-predictor-backtest',
  imports: [FormsModule, RouterLink, DecimalPipe, BacktestChartComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './backtest.component.html',
  styleUrl: './backtest.component.css',
  host: { class: 'chart-theme' },
})
export class PredictorBacktestComponent implements OnInit {
  private readonly api = inject(PredictorApiService);
  private poll?: Subscription;

  /** Optional ?ticker= from a link. */
  readonly tickerParam = input<string | undefined>(undefined, { alias: 'ticker' });

  readonly job = signal<BacktestJob | null>(null);
  readonly starting = signal(false);
  readonly error = signal('');
  readonly result = computed(() => this.job()?.result ?? null);
  readonly running = computed(() => !!this.job()?.running);
  readonly progress = computed(() => {
    const j = this.job();
    return j && j.total ? j.done / j.total : 0;
  });

  form: BacktestRequest = {
    ticker: '', market: 'auto', model: 'Ridge regression', years: 3, threshold_pct: 0, short: false,
    cost_bps: 5, cash_rate_pct: 0, refit: 21,
  };

  readonly refits: { value: 5 | 21 | 63; label: string }[] = [
    { value: 5, label: 'Weekly' }, { value: 21, label: 'Monthly' }, { value: 63, label: 'Quarterly' },
  ];

  constructor() {
    inject(DestroyRef).onDestroy(() => this.poll?.unsubscribe());
  }

  ngOnInit(): void {
    const t = this.tickerParam();
    if (t) this.form.ticker = t.toUpperCase();
    this.api.backtest().subscribe({
      next: (j) => {
        this.job.set(j);
        if (j?.running) this.watch();
        else if (j?.result && !t) this.fillFrom(j);
      },
      error: () => {},
    });
  }

  /** Roughly how long it will take: gradient boosting refits are slow. */
  estimate(): string {
    const fits = Math.ceil((this.form.years * 252) / this.form.refit);
    const secs = this.form.model === 'Gradient boosting' ? fits * 2.5 : fits * 0.02 + 3;
    return secs < 15 ? 'a few seconds' : secs < 90 ? `about ${Math.round(secs / 10) * 10} seconds` : `about ${Math.round(secs / 60)} minutes`;
  }

  start(): void {
    const ticker = this.form.ticker.trim().toUpperCase();
    if (!ticker) return;
    this.starting.set(true);
    this.error.set('');
    this.api.startBacktest({ ...this.form, ticker }).subscribe({
      next: (j) => {
        this.starting.set(false);
        this.job.set(j);
        this.watch();
      },
      error: (e: Error) => {
        this.starting.set(false);
        this.error.set(e.message);
      },
    });
  }

  private watch(): void {
    this.poll?.unsubscribe();
    this.poll = timer(700, 1000)
      .pipe(switchMap(() => this.api.backtest()), takeWhile((j) => !!j?.running, true))
      .subscribe({
        next: (j) => this.job.set(j),
        error: (e: Error) => this.error.set(e.message),
      });
  }

  private fillFrom(j: BacktestJob): void {
    const r = j.result!;
    this.form = {
      ticker: r.ticker, market: this.form.market, model: r.rules.model, years: r.rules.years,
      threshold_pct: +(r.rules.threshold * 100).toFixed(3), short: r.rules.short, cost_bps: r.rules.costBps,
      cash_rate_pct: +(r.rules.cashRate * 100).toFixed(2), refit: r.rules.refit as 5 | 21 | 63,
    };
  }

  /** One line on what was tested and how. */
  setup(r: BacktestResult): string {
    const u = r.rules;
    const parts = [
      `from ${r.start} to ${r.end}: ${r.days} trading days, after learning from ${r.trainRows} earlier days.`,
      `${u.model}, ${r.features} features${r.market ? ` with ${r.market}` : ''}, retrained every ${u.refit} days;`,
      `trades when the forecast is above ${this.pct(u.threshold, false, 2)}${u.short ? ' (short below minus that)' : ''};`,
      `${u.costBps} bps a trade${u.cashRate ? `; cash at ${this.pct(u.cashRate, false, 2)} a year` : ''}.`,
    ];
    return parts.join(' ') + ' ';
  }

  pct(v: number | null | undefined, signed = false, digits = 1): string {
    if (v === null || v === undefined) return '–';
    const s = (v * 100).toFixed(digits);
    return `${signed && v > 0 ? '+' : ''}${s}%`;
  }

  num(v: number | null | undefined, digits = 2): string {
    return v === null || v === undefined ? '–' : v.toFixed(digits);
  }

  better(a: number | null, b: number | null): boolean {
    return a !== null && b !== null && a > b;
  }
}
