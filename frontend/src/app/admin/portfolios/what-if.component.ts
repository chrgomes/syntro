import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core';

import { money, pct, quantity } from './money';
import { PortfolioApiService } from './portfolio-api.service';
import { WhatIf } from './portfolio.models';

const LEVEL = { bad: { icon: '✕', label: 'Blocker' }, warn: { icon: '!', label: 'Look first' }, info: { icon: 'i', label: 'Note' }, ok: { icon: '✓', label: 'OK' } };

/** "Check this trade": the portfolio before and after a buy or sell, and anything worth a second look. Saves nothing. */
@Component({
  selector: 'app-what-if',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="wi">
      <button class="btn line sm" type="button" (click)="check()" [disabled]="busy() || !ready()">{{ busy() ? 'Checking…' : 'Check this trade first' }}</button>
      @if (error() && errorKey() === key()) { <p class="err" role="alert">{{ error() }}</p> }
      @if (result(); as r) {
        @if (resultKey() === key()) {
          @let b = r.baseCurrency;
          <section class="out" aria-label="Trade check" aria-live="polite">
            <p class="sum"><b>{{ r.trade.side === 'buy' ? 'Buy' : 'Sell' }} {{ quantityText(r.trade.quantity) }} {{ r.trade.ticker }}</b>
              at {{ money(r.trade.price, r.trade.currency) }} <span class="soft">({{ source(r) }})</span>:
              {{ money(r.trade.valueBase, b) }}@if (r.trade.fee) {&ngsp;plus {{ money(r.trade.fee, r.trade.currency) }} fee }<span class="soft"> · {{ r.trade.sector }}</span></p>
            <ul class="checks">
              @for (c of r.checks; track $index) {
                <li [class]="c.level"><span class="ic" aria-hidden="true">{{ level[c.level].icon }}</span><span class="sr-only">{{ level[c.level].label }}: </span>{{ c.text }}</li>
              }
            </ul>
            <div class="grid">
              <table>
                <caption>Portfolio</caption>
                <thead><tr><th scope="col"></th><th scope="col" class="num">Now</th><th scope="col" class="num">After</th></tr></thead>
                <tbody>
                  <tr><th scope="row">Value</th><td class="num">{{ money(r.before.total, b, false, 0) }}</td><td class="num">{{ money(r.after.total, b, false, 0) }}</td></tr>
                  <tr><th scope="row">Cash</th><td class="num">{{ money(r.before.cash, b, false, 0) }}</td>
                    <td class="num" [class.down]="r.after.cash < 0">{{ money(r.after.cash, b, false, 0) }}</td></tr>
                  <tr><th scope="row">Holdings</th><td class="num">{{ r.before.holdings }}</td><td class="num">{{ r.after.holdings }}</td></tr>
                  <tr><th scope="row">Largest</th><td class="num">{{ largest(r.before) }}</td><td class="num">{{ largest(r.after) }}</td></tr>
                  <tr><th scope="row">Top 5</th><td class="num">{{ pct(r.before.top5, false, 0) }}</td><td class="num">{{ pct(r.after.top5, false, 0) }}</td></tr>
                  <tr><th scope="row">Volatility</th><td class="num">{{ pct(r.before.volatility) }}</td><td class="num">{{ pct(r.after.volatility) }}</td></tr>
                  <tr><th scope="row">Beta</th><td class="num">{{ r.before.beta?.toFixed(2) ?? '–' }}</td><td class="num">{{ r.after.beta?.toFixed(2) ?? '–' }}</td></tr>
                  <tr><th scope="row">1-day loss, 1 in 20</th><td class="num">{{ money(r.before.var95, b, false, 0) }}</td><td class="num">{{ money(r.after.var95, b, false, 0) }}</td></tr>
                </tbody>
              </table>
              <table>
                <caption>Weights</caption>
                <thead><tr><th scope="col">Stock</th><th scope="col" class="num">Now</th><th scope="col" class="num">After</th></tr></thead>
                <tbody>
                  @for (w of r.weights; track w.ticker) {
                    <tr [class.hl]="w.trade"><th scope="row">{{ w.ticker }}</th><td class="num">{{ pct(w.before, false, 1) }}</td><td class="num">{{ pct(w.after, false, 1) }}</td></tr>
                  }
                </tbody>
              </table>
              <table>
                <caption>Sectors</caption>
                <thead><tr><th scope="col">Sector</th><th scope="col" class="num">Now</th><th scope="col" class="num">After</th></tr></thead>
                <tbody>
                  @for (s of r.sectors; track s.sector) {
                    <tr [class.hl]="s.sector === r.trade.sector"><th scope="row">{{ s.sector }}</th><td class="num">{{ pct(s.before, false, 0) }}</td><td class="num">{{ pct(s.after, false, 0) }}</td></tr>
                  }
                </tbody>
              </table>
            </div>
            <p class="note">Nothing is saved. Risk uses a year of daily closes{{ r.pricesAsOf ? ' to ' + r.pricesAsOf : '' }}; a research tool, not advice.</p>
          </section>
        }
      }
    </div>
  `,
  styles: `
    .wi { margin-top: 10px; }
    .out { margin-top: 12px; background: var(--bg); border: 1px solid var(--line); border-radius: 12px; padding: 14px 16px; }
    .sum { margin: 0 0 10px; font-size: 15px; }
    .checks { list-style: none; margin: 0 0 14px; padding: 0; display: grid; gap: 6px; font-size: 14px; }
    .checks li { display: grid; grid-template-columns: 22px 1fr; gap: 8px; align-items: start; }
    .ic { display: inline-grid; place-items: center; width: 20px; height: 20px; border-radius: 50%; font-size: 12px; font-weight: 700;
      background: var(--grid); color: var(--ink); }
    .bad .ic { background: var(--negative); color: #fff; }
    .warn .ic { background: var(--warning, #c98a00); color: #1a1200; }
    .ok .ic { background: var(--positive); color: #fff; }
    .grid { display: grid; align-items: start; grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr)); gap: 12px 20px; }
    table { font-size: 14px; }
    caption { text-align: left; font-weight: 600; padding-bottom: 4px; }
    th, td { padding: 5px 6px; }
    tbody th { font-weight: 400; color: var(--ink); }
    .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
    tr.hl th, tr.hl td { font-weight: 600; background: var(--panel); }
    .down { color: var(--negative); }
    .note { margin: 10px 0 0; }
  `,
})
export class WhatIfComponent {
  private readonly api = inject(PortfolioApiService);

  readonly portfolioId = input.required<number>();
  readonly side = input.required<'buy' | 'sell'>();
  readonly ticker = input<string | null | undefined>('');
  readonly quantity = input<number | null | undefined>(null);
  readonly price = input<number | null | undefined>(null);
  readonly fee = input<number | null | undefined>(null);

  readonly busy = signal(false);
  readonly result = signal<WhatIf | null>(null);
  readonly resultKey = signal('');
  readonly error = signal('');
  readonly errorKey = signal('');
  readonly level = LEVEL;
  readonly money = money;
  readonly pct = pct;
  readonly quantityText = quantity;

  /** The trade as entered: a result shows only while it still matches. */
  readonly key = computed(() => JSON.stringify([this.side(), (this.ticker() ?? '').trim().toUpperCase(), this.quantity(), this.price() || null, this.fee() || 0]));
  readonly ready = computed(() => !!(this.ticker() ?? '').trim() && (this.quantity() ?? 0) > 0);

  check(): void {
    const key = this.key();
    this.busy.set(true);
    this.api.whatIf(this.portfolioId(), {
      side: this.side(), ticker: (this.ticker() ?? '').trim(), quantity: this.quantity()!,
      price: this.price() || null, fee: this.fee() || 0,
    }).subscribe({
      next: (r) => { this.busy.set(false); this.result.set(r); this.resultKey.set(key); this.error.set(''); },
      error: (e: Error) => { this.busy.set(false); this.error.set(e.message); this.errorKey.set(key); },
    });
  }

  source(r: WhatIf): string {
    return r.trade.priceSource === 'live' ? 'live price' : r.trade.priceSource === 'close' ? 'latest close' : 'your price';
  }

  largest(s: WhatIf['before']): string {
    return s.largest ? `${s.largest.ticker} ${pct(s.largest.weight, false, 0)}` : '–';
  }
}
