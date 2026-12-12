import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { IncomeChartComponent, IncomeMonth } from './income-chart.component';
import { money, pct, quantity } from './money';
import { Income } from './portfolio.models';

const UPCOMING = 8;

/** Dividend income: received and expected by month, the next payments, and what each holding pays. */
@Component({
  selector: 'app-income-view',
  imports: [IncomeChartComponent, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let d = data();
    @let c = d.currency;
    <div class="tiles">
      <div class="tile"><span class="t-label">Expected next 12 months</span><span class="t-value">{{ money(d.annual, c) }}</span>
        <span class="t-sub">@if (d.annualNet < d.annual - 0.005) { {{ money(d.annualNet, c) }} after US withholding } @else { none withheld }</span></div>
      <div class="tile"><span class="t-label">A month, on average</span><span class="t-value">{{ money(d.monthly, c) }}</span>
        <span class="t-sub">{{ payers() }} of {{ d.rows.length }} holdings pay</span></div>
      <div class="tile" title="Expected yearly dividends against what the holdings cost"><span class="t-label">Yield on cost</span>
        <span class="t-value">{{ pct(d.yieldOnCost, false, 2) }}</span><span class="t-sub">current yield {{ pct(d.currentYield, false, 2) }}</span></div>
      <div class="tile"><span class="t-label">Received last 12 months</span><span class="t-value">{{ money(d.receivedLastYear, c) }}</span>
        <span class="t-sub">as recorded in the ledger</span></div>
    </div>
    <app-income-chart [months]="months()" [currency]="c" />

    @if (upcoming().length) {
      <h3>Next ex-dates</h3>
      <ul class="next">
        @for (p of upcoming(); track p.day + p.ticker + (p.portfolio?.id ?? '')) {
          <li><span class="d">{{ day(p.day) }}</span> <b>{{ p.ticker }}</b>
            <span class="soft">{{ money(p.perShare, p.currency, false, p.perShare < 0.1 ? 4 : 2) }} a share</span>
            <span class="amt">{{ money(p.amount, c) }}</span>
            @if (showPortfolio() && p.portfolio) { <span class="soft acct">{{ p.portfolio.name }}</span> }</li>
        }
      </ul>
    }

    @if (d.rows.length) {
      <h3>By holding</h3>
      <div class="scroll">
        <table class="stack inc">
          <thead><tr><th>Stock</th>@if (showPortfolio()) { <th>Account</th> }<th class="num">Shares</th><th>Pays</th><th class="num">A share</th>
            <th>Next ex-date</th><th class="num">A year ({{ c }})</th><th class="num">Yield on cost</th><th class="num">Current yield</th></tr></thead>
          <tbody>
            @for (r of d.rows; track r.ticker + (r.portfolio?.id ?? '')) {
              <tr [class.none]="!r.pays">
                <td data-l="Stock"><b>{{ r.ticker }}</b></td>
                @if (showPortfolio()) { <td data-l="Account">@if (r.portfolio) { <a [routerLink]="['/admin/portfolios', r.portfolio.id]">{{ r.portfolio.name }}</a> }</td> }
                <td class="num" data-l="Shares">{{ quantity(r.quantity) }}</td>
                <td data-l="Pays">{{ r.label ?? 'No regular dividend' }}@if (r.specials) { <span class="sub soft">plus {{ r.specials }} special, left out</span> }</td>
                <td class="num" data-l="A share">{{ r.perShare === null ? '–' : money(r.perShare, r.currency, false, r.perShare < 0.1 ? 4 : 2) }}</td>
                <td data-l="Next ex-date">{{ r.nextExDate ? day(r.nextExDate) : '–' }}</td>
                <td class="num" data-l="A year"><b>{{ r.pays ? money(r.annual, c) : '–' }}</b>
                  @if (r.pays && r.withholding > 0) { <span class="sub soft">{{ money(r.annualNet, c) }} after {{ pct(r.withholding, false, 0) }} withheld</span> }</td>
                <td class="num" data-l="Yield on cost">{{ pct(r.yieldOnCost, false, 2) }}</td>
                <td class="num" data-l="Current yield">{{ pct(r.currentYield, false, 2) }}</td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    }
    @for (f of d.failed; track f.ticker) { <p class="err">{{ f.ticker }}: dividends couldn't be loaded ({{ f.error }}).</p> }
    <p class="note">Expected payments assume each stock keeps paying its latest regular dividend on the same schedule (specials left out), on the shares
      held now, at today's exchange rate. Dates are ex-dates: payment usually follows two to four weeks later.
      US-listed stocks lose an estimated 15% to US withholding tax, except in an RRSP, RRIF or LIRA; in a non-registered account it can be claimed back
      as a foreign tax credit. Research only, not advice.</p>
  `,
  styles: `
    :host { display: block; }
    .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 10px; margin-bottom: 14px; }
    .tile { background: var(--panel); border-radius: 12px; padding: 12px 16px; display: grid; gap: 2px; align-content: start; }
    .t-label { font-size: 13px; color: var(--soft); }
    .t-value { font-size: 20px; font-weight: 600; font-variant-numeric: tabular-nums; }
    .t-sub { font-size: 12px; color: var(--soft); }
    h3 { font-size: 16px; font-weight: 600; margin: 18px 0 8px; }
    .next { list-style: none; margin: 0; padding: 0; display: grid; gap: 4px; font-size: 14px; max-width: 560px; }
    .next li { display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap; }
    .next .d { width: 64px; color: var(--soft); font-variant-numeric: tabular-nums; }
    .next .amt { margin-left: auto; font-variant-numeric: tabular-nums; font-weight: 600; }
    .next .acct { font-size: 12px; }
    .inc { font-size: 14px; }
    .num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
    .sub { display: block; font-size: 12px; margin-top: 2px; font-weight: 400; }
    tr.none td { color: var(--soft); }
    @media (max-width: 600px) { .num { text-align: left; } }
  `,
})
export class IncomeViewComponent {
  readonly data = input.required<Income>();
  /** Add an account column (for every portfolio together). */
  readonly showPortfolio = input(false);

  readonly money = money;
  readonly pct = pct;
  readonly quantity = quantity;

  readonly payers = computed(() => new Set(this.data().rows.filter((r) => r.pays).map((r) => r.ticker)).size);
  readonly upcoming = computed(() => this.data().payments.slice(0, UPCOMING));

  /** The last twelve months received (this month last), then the next twelve expected. */
  readonly months = computed<IncomeMonth[]>(() => {
    const d = this.data();
    const got = new Map(d.received.map((r) => [r.month, r.amount]));
    const exp = new Map(d.months.map((r) => [r.month, r.gross]));
    const recent = d.received.slice(-12).map((r) => r.month);
    const ahead = d.months.slice(1, 13).map((r) => r.month);
    return [...recent, ...ahead].map((m) => ({ month: m, received: got.get(m) ?? 0, expected: exp.get(m) ?? 0 }));
  });

  day(iso: string): string {
    return new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-CA', { month: 'short', day: 'numeric', timeZone: 'UTC' });
  }
}
