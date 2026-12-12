import { ChangeDetectionStrategy, Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Observable, concatMap, from, last, switchMap } from 'rxjs';

import { money, pct, quantity } from './money';
import { PortfolioApiService } from './portfolio-api.service';
import { Currency, PortfolioDetail, RebalancePlan, Targets } from './portfolio.models';

interface DraftRow { ticker: string; pct: number | null }

/**
 * Target weights for a portfolio, how far it has drifted from them, and the trades to get back:
 * buys from cash only, or buys and sells. A paper portfolio can place the trades at the live price.
 */
@Component({
  selector: 'app-portfolio-rebalance',
  imports: [FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="block" aria-labelledby="rb-h">
      <div class="head">
        <h2 id="rb-h">Target allocation</h2>
        @if (!editing() && targets()) {
          <button class="btn line sm" type="button" (click)="edit()">{{ hasTargets() ? 'Edit targets' : 'Set targets' }}</button>
        }
      </div>
      @if (error()) { <p class="err" role="alert">{{ error() }}</p> }

      @if (editing()) {
        <form class="editor" (ngSubmit)="save()">
          <p class="note">Weights are shares of the whole portfolio, cash included. Holdings without a target are left alone.</p>
          <div class="rows">
            @for (r of draft(); track $index; let i = $index) {
              <div class="trow">
                <input [attr.aria-label]="'Stock ' + (i + 1)" maxlength="15" placeholder="Ticker" autocomplete="off"
                       [name]="'t' + i" [(ngModel)]="r.ticker" class="tk" />
                <span class="pctin"><input [attr.aria-label]="'Target for ' + (r.ticker || 'stock ' + (i + 1)) + ', percent'" type="number"
                       min="0" max="100" step="any" [name]="'w' + i" [(ngModel)]="r.pct" (ngModelChange)="touch()" />%</span>
                <button class="linkish" type="button" (click)="removeRow(i)" [attr.aria-label]="'Remove ' + (r.ticker || 'row')">Remove</button>
              </div>
            }
          </div>
          <div class="erow">
            <button class="btn line sm" type="button" (click)="addRow()">Add a stock</button>
            <button class="btn line sm" type="button" (click)="fromCurrent()" [disabled]="!plan()?.rows?.length">Start from today's weights</button>
          </div>
          <div class="erow">
            <label>Keep in cash <span class="pctin"><input type="number" min="0" max="100" step="any" name="cash" [(ngModel)]="cashPct" (ngModelChange)="touch()" />%</span></label>
            <label>Flag drift past <span class="pctin"><input type="number" min="0.5" max="50" step="0.5" name="band" [(ngModel)]="bandPts" />points</span></label>
          </div>
          <p class="sum" [class.bad]="draftTotal() > 100.0001">Total: {{ draftTotal().toFixed(1) }}%
            @if (draftTotal() > 100.0001) { (over 100%) } @else if (draftTotal() < 99.9999) { · the other {{ (100 - draftTotal()).toFixed(1) }}% is holdings without a target, or cash }</p>
          <div class="erow">
            <button class="btn ink sm" type="submit" [disabled]="busy() || draftTotal() > 100.0001">{{ busy() ? 'Saving…' : 'Save targets' }}</button>
            <button class="btn line sm" type="button" (click)="editing.set(false)">Cancel</button>
          </div>
        </form>
      } @else if (plan()) {
        @let d = plan()!;
        @let b = base();
        @if (!d.hasTargets) {
          <p class="note">Set a target weight for each stock (and for cash) to see how far the portfolio has drifted and what to trade to get back.</p>
        } @else {
          <div class="controls">
            <fieldset class="seg" aria-label="How to rebalance">
              <label [class.on]="mode() === 'cash'"><input type="radio" name="rb-mode" value="cash" [ngModel]="mode()" (ngModelChange)="setMode($event)" />Buy only, from cash</label>
              <label [class.on]="mode() === 'full'"><input type="radio" name="rb-mode" value="full" [ngModel]="mode()" (ngModelChange)="setMode($event)" />Buy and sell</label>
            </fieldset>
            <label class="inl">Add new money ({{ b }})
              <input type="number" min="0" step="any" name="nc" [ngModel]="newCash()" (ngModelChange)="setNewCash($event)" class="nc" /></label>
            <label class="inl chk"><input type="checkbox" name="whole" [ngModel]="whole()" (ngModelChange)="setWhole($event)" />Whole shares</label>
          </div>
          <p class="note">{{ d.flagged ? d.flagged + (d.flagged === 1 ? ' holding has' : ' holdings have') + ' drifted more than ' + (d.band * 100).toFixed(1) + ' points from target.' : 'Every holding is within ' + (d.band * 100).toFixed(1) + ' points of its target.' }}
            @if (mode() === 'cash') { Buys only: the cash above its target is shared among the stocks below theirs. }
            @else { Sells what's above target to buy what's below. Sales in a taxable account can realize gains. }</p>
          <div class="scroll">
            <table class="stack plan">
              <thead><tr><th>Stock</th><th class="num">Weight</th><th class="num">Target</th><th class="num">Drift</th><th class="num">Trade</th><th class="num">After</th></tr></thead>
              <tbody>
                @for (r of d.rows; track r.ticker) {
                  <tr>
                    <td data-l="Stock"><b>{{ r.ticker }}</b>@if (r.currency && r.currency !== b) { <span class="soft ccy">{{ r.currency }}</span> }</td>
                    <td class="num" data-l="Weight">
                      <span class="gauge" [attr.title]="'Now ' + pct(r.weight) + (r.target !== null ? ', target ' + pct(r.target) : '')">
                        <span class="fill" [style.width.%]="gauge(r.weight)"></span>
                        @if (r.target !== null) { <span class="mark" [style.left.%]="gauge(r.target)"></span> }
                      </span>{{ pct(r.weight) }}</td>
                    <td class="num" data-l="Target">{{ r.target === null ? 'none' : pct(r.target) }}</td>
                    <td class="num" data-l="Drift">
                      @if (r.drift === null) { <span class="soft">–</span> }
                      @else { <span [class.flag]="r.flagged">@if (r.flagged) { <span aria-hidden="true">▲ </span> }{{ points(r.drift) }}@if (r.flagged) { <span class="sr-only"> (past the band)</span> }</span> }
                    </td>
                    <td class="num" data-l="Trade">
                      @if (r.trade > 0) { <span class="buy">Buy {{ quantity(r.trade) }}</span><span class="sub soft">{{ money(r.tradeValue, b) }}</span> }
                      @else if (r.trade < 0) { <span class="sell">Sell {{ quantity(-r.trade) }}</span><span class="sub soft">{{ money(-r.tradeValue, b) }}</span> }
                      @else { <span class="soft">–</span> }
                    </td>
                    <td class="num" data-l="After">{{ pct(r.afterWeight) }}</td>
                  </tr>
                }
                <tr class="cashrow">
                  <td data-l="Stock"><b>Cash</b></td>
                  <td class="num" data-l="Weight">{{ pct(d.cash.weight) }}</td>
                  <td class="num" data-l="Target">{{ d.cash.target === null ? 'none' : pct(d.cash.target) }}</td>
                  <td class="num" data-l="Drift">{{ d.cash.drift === null ? '–' : points(d.cash.drift) }}</td>
                  <td class="num" data-l="Trade">@if (d.newCash > 0) { +{{ money(d.newCash, b) }} added }</td>
                  <td class="num" data-l="After">{{ pct(d.cash.afterWeight) }}<span class="sub soft">{{ money(d.cash.after, b) }}</span></td>
                </tr>
              </tbody>
            </table>
          </div>
          <p class="totals">
            @if (d.bought || d.sold) {
              {{ d.bought ? 'Buy ' + money(d.bought, b) : '' }}{{ d.bought && d.sold ? ' · s' : d.sold ? 'S' : '' }}{{ d.sold ? 'ell ' + money(d.sold, b) : '' }}.
              @for (c of d.convert; track c.currency) { Convert about {{ money(c.amount, c.currency) }} into {{ c.currency }} first. }
            } @else if (d.flagged) {
              No trades.
            } @else {
              No trades needed.
            }
          </p>
          @for (w of d.warnings; track w) { <p class="warn">{{ w }}</p> }
          @if (paper() && (d.bought || d.sold)) {
            <button class="btn ink sm" type="button" (click)="place(d)" [disabled]="busy()">{{ busy() ? 'Placing…' : 'Place these trades at the live price' }}</button>
          }
          <p class="note">Amounts at the latest close and today's exchange rate; live prices will differ a little.</p>
        }
      } @else if (loading()) {
        <p class="note" role="status">Loading targets…</p>
      }
    </section>
  `,
  styles: `
    :host { display: block; }
    .block { margin-top: 28px; }
    h2 { font-size: 22px; font-weight: 600; margin: 0; }
    .head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 8px; }
    .editor { display: grid; gap: 12px; max-width: 640px; }
    .rows { display: grid; gap: 8px; }
    .trow, .erow { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    .erow label { display: flex; align-items: center; gap: 8px; margin: 0; font-weight: 400; font-size: 14px; }
    .tk { width: 140px; min-height: 0; padding: 6px 10px; text-transform: uppercase; }
    .pctin { display: inline-flex; align-items: center; gap: 4px; font-size: 14px; }
    .pctin input { width: 86px; min-height: 0; padding: 6px 10px; }
    .sum { margin: 0; font-size: 14px; font-variant-numeric: tabular-nums; }
    .sum.bad { color: var(--negative); font-weight: 600; }
    .controls { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; margin-bottom: 6px; }
    .seg { display: inline-flex; border: 1px solid var(--line); border-radius: 999px; padding: 2px; margin: 0; }
    .seg label { position: relative; margin: 0; padding: 5px 12px; border-radius: 999px; font-size: 14px; font-weight: 400; cursor: pointer; }
    .seg label.on { background: var(--accent-soft); font-weight: 600; }
    .seg input { position: absolute; inset: 0; width: 100%; height: 100%; min-height: 0; margin: 0; opacity: 0; pointer-events: none; }
    .seg label:has(input:focus-visible) { outline: 2px solid var(--link); outline-offset: 1px; }
    .inl { display: flex; align-items: center; gap: 8px; margin: 0; font-weight: 400; font-size: 14px; }
    .inl input.nc { width: 120px; min-height: 0; padding: 6px 10px; }
    .chk input { width: auto; min-height: 0; accent-color: var(--link); }
    .plan { font-size: 14px; }
    .num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
    .ccy { margin-left: 6px; font-size: 12px; }
    .sub { display: block; font-size: 12px; margin-top: 2px; }
    .gauge { position: relative; display: inline-block; width: 64px; height: 8px; border-radius: 4px; background: var(--grid); margin-right: 8px; vertical-align: middle; }
    .gauge .fill { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 4px; background: var(--series-1); }
    .gauge .mark { position: absolute; top: -3px; bottom: -3px; width: 2px; margin-left: -1px; background: var(--text); border-radius: 1px; box-shadow: 0 0 0 2px var(--surface); }
    .flag { color: var(--warning); font-weight: 600; }
    .buy { color: var(--positive); font-weight: 600; }
    .sell { color: var(--negative); font-weight: 600; }
    tr.cashrow td { border-top: 2px solid var(--line); }
    .totals { margin: 10px 0 4px; font-size: 15px; }
    .warn { margin: 4px 0; font-size: 14px; color: var(--warning); }
    @media (max-width: 600px) { .num { text-align: left; } }
  `,
})
export class PortfolioRebalanceComponent {
  readonly portfolioId = input.required<number>();
  readonly base = input.required<Currency>();
  readonly paper = input(false);
  /** Changes when the ledger does, to plan again. */
  readonly ledger = input.required<string>();
  /** After paper trades are placed: the portfolio as it is now. */
  readonly changed = output<{ portfolio: PortfolioDetail; message: string }>();

  private readonly api = inject(PortfolioApiService);

  readonly money = money;
  readonly pct = pct;
  readonly quantity = quantity;
  readonly targets = signal<Targets | null>(null);
  readonly plan = signal<RebalancePlan | null>(null);
  readonly loading = signal(false);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly editing = signal(false);
  readonly mode = signal<'cash' | 'full'>('cash');
  readonly newCash = signal(0);
  readonly whole = signal(true);

  readonly draft = signal<DraftRow[]>([]);
  private readonly version = signal(0);
  cashPct: number | null = null;
  bandPts = 5;

  readonly hasTargets = computed(() => !!this.targets() && (this.targets()!.targets.length > 0 || !!this.targets()!.cash));
  readonly draftTotal = computed(() => {
    this.version();
    return this.draft().reduce((s, r) => s + (Number(r.pct) || 0), 0) + (Number(this.cashPct) || 0);
  });

  constructor() {
    effect(() => {
      this.ledger();
      untracked(() => this.load());
    });
  }

  load(): void {
    this.loading.set(true);
    this.api.targets(this.portfolioId()).subscribe({
      next: (t) => {
        this.targets.set(t);
        this.replan();
      },
      error: (e: Error) => {
        this.loading.set(false);
        this.error.set(e.message);
      },
    });
  }

  replan(): void {
    this.loading.set(true);
    this.api.rebalance(this.portfolioId(), this.mode(), Number(this.newCash()) || 0, this.whole()).subscribe({
      next: (p) => {
        this.loading.set(false);
        this.error.set('');
        this.plan.set(p);
      },
      error: (e: Error) => {
        this.loading.set(false);
        this.error.set(e.message);
      },
    });
  }

  setMode(m: 'cash' | 'full'): void { this.mode.set(m); this.replan(); }
  setWhole(w: boolean): void { this.whole.set(w); this.replan(); }
  setNewCash(v: number | null): void {
    this.newCash.set(Math.max(0, Number(v) || 0));
    this.replan();
  }

  edit(): void {
    const t = this.targets();
    this.draft.set(t && t.targets.length ? t.targets.map((x) => ({ ticker: x.ticker, pct: round(x.weight * 100) })) : [{ ticker: '', pct: null }]);
    this.cashPct = t?.cash ? round(t.cash * 100) : null;
    this.bandPts = round((t?.band ?? 0.05) * 100);
    this.editing.set(true);
  }

  touch(): void { this.version.update((v) => v + 1); }
  addRow(): void { this.draft.update((d) => [...d, { ticker: '', pct: null }]); }
  removeRow(i: number): void { this.draft.update((d) => d.filter((_, j) => j !== i)); }

  /** Today's weights as a starting point, to one decimal. */
  fromCurrent(): void {
    const p = this.plan();
    if (!p) return;
    this.draft.set(p.rows.filter((r) => r.quantity > 0).map((r) => ({ ticker: r.ticker, pct: round((r.weight ?? 0) * 100) })));
    this.cashPct = p.cash.weight ? round(p.cash.weight * 100) : null;
    this.touch();
  }

  save(): void {
    const rows = this.draft().filter((r) => r.ticker.trim() && (Number(r.pct) || 0) > 0);
    const body: Targets = {
      targets: rows.map((r) => ({ ticker: r.ticker.trim().toUpperCase(), weight: Number(r.pct) / 100 })),
      cash: this.cashPct ? Number(this.cashPct) / 100 : null,
      band: Math.min(50, Math.max(0.5, Number(this.bandPts) || 5)) / 100,
    };
    this.busy.set(true);
    this.error.set('');
    this.api.saveTargets(this.portfolioId(), body).subscribe({
      next: (t) => {
        this.busy.set(false);
        this.targets.set(t);
        this.editing.set(false);
        this.replan();
      },
      error: (e: Error) => {
        this.busy.set(false);
        this.error.set(e.message);
      },
    });
  }

  /** Paper: places the plan's trades at the live price, sells first so they fund the buys. */
  place(d: RebalancePlan): void {
    const trades = d.rows.filter((r) => r.trade !== 0).sort((a, b) => a.trade - b.trade);
    const words = trades.map((r) => `${r.trade > 0 ? 'buy' : 'sell'} ${quantity(Math.abs(r.trade))} ${r.ticker}`).join(', ');
    if (!trades.length || !confirm(`Place these paper trades at the live price: ${words}?`)) return;
    this.busy.set(true);
    this.error.set('');
    let done = 0;
    from(trades).pipe(
      concatMap((r) => {
        const req: Observable<unknown> = this.api.trade(this.portfolioId(), r.trade > 0 ? 'buy' : 'sell', r.ticker, Math.abs(r.trade));
        done++;
        return req;
      }),
      last(),
      switchMap(() => this.api.get(this.portfolioId())),
    ).subscribe({
      next: (p) => {
        this.busy.set(false);
        this.changed.emit({ portfolio: p, message: `Placed ${trades.length} paper ${trades.length === 1 ? 'trade' : 'trades'}.` });
      },
      error: (e: Error) => {
        this.busy.set(false);
        this.error.set(`${done > 1 ? `${done - 1} of ${trades.length} trades were placed, then: ` : ''}${e.message}`);
        this.api.get(this.portfolioId()).subscribe((p) => this.changed.emit({ portfolio: p, message: '' }));
      },
    });
  }

  gauge(w: number | null): number { return Math.max(0, Math.min(100, (w ?? 0) * 100)); }

  /** A drift in percentage points: "+2.3 pts". */
  points(v: number): string {
    return `${v > 0 ? '+' : ''}${(v * 100).toFixed(1)} pts`;
  }
}

function round(v: number): number {
  return Math.round(v * 10) / 10;
}
