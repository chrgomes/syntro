import { ChangeDetectionStrategy, Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';

import { BacktestChartComponent, CurveNames } from '../predictor/backtest/backtest-chart.component';
import { money, pct } from './money';
import { PortfolioApiService } from './portfolio-api.service';
import { BenchmarkComparison, Currency } from './portfolio.models';

const OTHER = '__other';

/** A portfolio's time-weighted return against a benchmark, and its money against the same money in the benchmark. */
@Component({
  selector: 'app-portfolio-benchmark',
  imports: [FormsModule, BacktestChartComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="block" aria-labelledby="bm-h">
      <div class="head">
        <h2 id="bm-h">Against a benchmark</h2>
        <div class="pick">
          <label for="bm-sel">Compare with</label>
          <select id="bm-sel" [ngModel]="choice()" (ngModelChange)="choose($event)">
            @for (c of choices(); track c.ticker) { <option [value]="c.ticker">{{ c.name }}</option> }
            <option [value]="other">Another stock or fund…</option>
          </select>
          @if (choice() === other) {
            <form class="other" (ngSubmit)="useOther()">
              <input aria-label="Benchmark ticker" maxlength="15" placeholder="e.g. VFV.TO" autocomplete="off" name="t" [(ngModel)]="otherTicker" />
              <button class="btn line sm" type="submit" [disabled]="!otherTicker.trim()">Compare</button>
            </form>
          }
        </div>
      </div>
      @if (loading()) { <p class="note" role="status">Comparing…</p> }
      @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
      @if (data(); as d) {
        @if (d.error) { <p class="err">{{ d.error }}</p> }
        @if (d.curve.length > 1) {
          @let c = base();
          <p class="note">Time-weighted returns in {{ c }}: each day's gain on what was held, chained, so deposits and withdrawals
            don't count as performance. {{ d.name }}'s dividends are reinvested; this portfolio's count when the ledger records them.</p>
          <div class="scroll">
            <table class="stack periods">
              <thead><tr><th>Period</th><th class="num">This portfolio</th><th class="num">{{ d.ticker }}</th><th class="num">Difference</th></tr></thead>
              <tbody>
                @for (r of d.periods; track r.key) {
                  <tr [class.total]="r.key === 'all'">
                    <td data-l="Period">{{ r.label }}@if (r.key === 'all') { <span class="soft"> (from {{ d.start }})</span> }</td>
                    <td class="num" data-l="This portfolio"><span>{{ pct(r.portfolio, true) }}
                      @if (r.portfolioYearly != null) { <span class="sub soft">{{ pct(r.portfolioYearly, true) }} a year</span> }</span></td>
                    <td class="num" [attr.data-l]="d.ticker"><span>{{ pct(r.benchmark, true) }}
                      @if (r.benchmarkYearly != null) { <span class="sub soft">{{ pct(r.benchmarkYearly, true) }} a year</span> }</span></td>
                    <td class="num" data-l="Difference"><span [class.up]="r.difference > 0.0005" [class.down]="r.difference < -0.0005">
                      {{ points(r.difference) }}</span></td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
          <h3>What $10,000 grew to, time-weighted</h3>
          <app-backtest-chart [points]="d.curve" [names]="names()" />
          @if (d.sameMoney; as m) {
            <p class="same">With the same deposits and withdrawals in {{ d.ticker }} instead, the
              {{ money(m.moneyIn, c) }} put in would be worth <b>{{ money(m.benchmark, c) }}</b>, against
              <b>{{ money(m.portfolio, c) }}</b> here:
              <span [class.up]="m.difference > 0.5" [class.down]="m.difference < -0.5">{{ money(m.difference, c, true) }}</span>
              {{ m.difference >= 0 ? 'ahead' : 'behind' }}.</p>
          }
          @if (d.stats; as s) {
            <dl class="stats">
              <div><dt>Volatility (yearly)</dt><dd>{{ pct(s.volatility) }} <span class="soft">vs {{ pct(s.benchmarkVolatility) }}</span></dd></div>
              <div><dt>Worst fall</dt><dd>{{ pct(s.drawdown) }} <span class="soft">vs {{ pct(s.benchmarkDrawdown) }}</span></dd></div>
              <div><dt>Beta</dt><dd>{{ s.beta === null ? '–' : s.beta.toFixed(2) }}</dd></div>
              <div><dt>Correlation</dt><dd>{{ s.correlation === null ? '–' : s.correlation.toFixed(2) }}</dd></div>
            </dl>
            <p class="note">Beta: how much the portfolio moved for each 1% move in {{ d.ticker }} (1 moves with it, below 1 moves less).
              Worst fall: the deepest drop from a high, time-weighted. Cash below zero counts as money put in when spent.</p>
          }
        } @else if (!loading()) {
          <p class="note">Not enough history to compare yet: this needs a few days of holdings.</p>
        }
      }
    </section>
  `,
  styles: `
    :host { display: block; }
    .block { margin-top: 28px; }
    h2 { font-size: 22px; font-weight: 600; margin: 0; }
    h3 { font-size: 16px; font-weight: 600; margin: 20px 0 8px; }
    .head { display: flex; justify-content: space-between; align-items: end; gap: 12px; flex-wrap: wrap; margin-bottom: 8px; }
    .pick { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 14px; }
    .pick label { margin: 0; }
    .pick select { width: auto; min-height: 0; padding: 6px 10px; }
    .other { display: flex; gap: 8px; }
    .other input { width: 130px; min-height: 0; padding: 6px 10px; }
    .periods { font-size: 14px; }
    .num { text-align: right; font-variant-numeric: tabular-nums; }
    .sub { display: block; font-size: 12px; margin-top: 2px; }
    tr.total td { font-weight: 600; border-top: 2px solid var(--line); }
    .up { color: var(--okfg); }
    .down { color: var(--err); }
    .same { font-size: 15px; margin: 14px 0 0; }
    .stats { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 10px; margin: 16px 0 0; }
    .stats div { border: 1px solid var(--line); border-radius: 10px; padding: 8px 12px; }
    dt { font-size: 13px; color: var(--soft); }
    dd { margin: 2px 0 0; font-size: 17px; font-weight: 600; font-variant-numeric: tabular-nums; }
    dd .soft { font-size: 13px; font-weight: 400; }
    @media (max-width: 600px) { td > span { text-align: right; } }
  `,
})
export class PortfolioBenchmarkComponent {
  readonly portfolioId = input.required<number>();
  /** The saved or default benchmark. */
  readonly benchmark = input.required<string>();
  readonly base = input.required<Currency>();
  /** Changes when the ledger does, to compare again. */
  readonly ledger = input.required<string>();

  private readonly api = inject(PortfolioApiService);

  readonly other = OTHER;
  readonly money = money;
  readonly pct = pct;
  readonly data = signal<BenchmarkComparison | null>(null);
  readonly loading = signal(false);
  readonly error = signal('');
  readonly choice = signal('');
  otherTicker = '';

  readonly choices = computed(() => {
    const d = this.data();
    const list = d?.choices ?? [];
    return d && !list.some((c) => c.ticker === d.ticker) ? [...list, { ticker: d.ticker, name: d.name }] : list;
  });
  readonly names = computed<CurveNames>(() => {
    const t = this.data()?.ticker ?? '';
    return { strategy: 'This portfolio', hold: this.data()?.name ?? t, strategyShort: 'portfolio', holdShort: t };
  });

  constructor() {
    effect(() => {
      this.ledger();
      const ticker = this.benchmark();
      untracked(() => this.load(ticker));
    });
  }

  /** Compares with `ticker`; with `keep`, saves it as this portfolio's benchmark once it works. */
  load(ticker: string, keep = false): void {
    this.loading.set(true);
    this.error.set('');
    this.api.benchmark(this.portfolioId(), ticker).subscribe({
      next: (d) => {
        this.loading.set(false);
        this.data.set(d);
        this.choice.set(d.ticker);
        this.otherTicker = '';
        if (keep) this.api.update(this.portfolioId(), { benchmark: d.ticker }).subscribe({ error: (e: Error) => this.error.set(e.message) });
      },
      error: (e: Error) => {
        this.loading.set(false);
        this.error.set(e.message);
        if (this.data()) this.choice.set(keep ? OTHER : this.data()!.ticker);
      },
    });
  }

  choose(ticker: string): void {
    this.choice.set(ticker);
    if (ticker !== OTHER) this.load(ticker, true);
  }

  useOther(): void {
    const t = this.otherTicker.trim().toUpperCase();
    if (t) this.load(t, true);
  }

  /** A difference in percentage points: "+2.3 pts". */
  points(v: number): string {
    const n = (v * 100).toFixed(1);
    return `${v > 0 ? '+' : ''}${n} pts`;
  }
}
