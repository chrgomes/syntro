import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';

import { money, pct } from './money';
import { PortfolioApiService } from './portfolio-api.service';
import { ACCOUNT_TYPES, AccountType, Currency, PortfolioKind, PortfolioListItem } from './portfolio.models';

/** All portfolios, with their value and gain, and a form to start a new one. */
@Component({
  selector: 'app-portfolios',
  imports: [FormsModule, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'chart-theme' },
  template: `
    <div class="head">
      <div>
        <h1>Portfolios</h1>
        <p class="soft">Real holdings you enter by hand, or paper portfolios that trade at live prices. Valued in Canadian or US dollars.
          Research tool only, not investment advice.</p>
      </div>
      <div class="links">
        <a routerLink="overview" class="btn ink sm">Overview</a>
        <a routerLink="calendar" class="btn line sm">Earnings and dividends</a>
        <a routerLink="journal" class="btn line sm">Trade journal</a>
        <a routerLink="tax" class="btn line sm">Capital gains report</a>
      </div>
    </div>

    @if (error()) { <p class="err" role="alert">{{ error() }}</p> }

    @if (items().length) {
      <div class="scroll">
        <table class="stack list">
          <thead>
            <tr><th>Portfolio</th><th>Type</th><th class="num">Value</th><th class="num">Gain</th><th class="num">Today</th><th class="num">Holdings</th></tr>
          </thead>
          <tbody>
            @for (p of items(); track p.id) {
              <tr>
                <td data-l="Portfolio"><span><a [routerLink]="[p.id]"><b>{{ p.name }}</b></a><span class="soft ccy">{{ p.baseCurrency }}</span>
                  @if (p.note) { <span class="sub soft">{{ p.note }}</span> }</span></td>
                <td data-l="Type"><span class="pill" [class.paper]="p.kind === 'paper'">{{ p.kind === 'paper' ? 'Paper' : p.accountLabel }}</span></td>
                @if (p.summary; as s) {
                  <td class="num" data-l="Value"><b>{{ money(s.totalValue, p.baseCurrency) }}</b></td>
                  <td class="num" data-l="Gain">
                    <span [class.up]="s.gain > 0" [class.down]="s.gain < 0">{{ money(s.gain, p.baseCurrency, true) }}</span>
                    @if (s.gainPct !== null) { <span class="sub soft">{{ pct(s.gainPct, true) }} on deposits</span> }
                  </td>
                  <td class="num" data-l="Today"><span [class.up]="s.dayChange > 0" [class.down]="s.dayChange < 0">{{ money(s.dayChange, p.baseCurrency, true) }}</span></td>
                  <td class="num" data-l="Holdings">{{ p.holdings }}</td>
                } @else {
                  <td colspan="4" class="err">{{ p.error ?? 'Nothing entered yet.' }}</td>
                }
              </tr>
            }
          </tbody>
        </table>
      </div>
    } @else if (!loading()) {
      <p class="note">No portfolios yet. Start one below.</p>
    }

    <section class="panel create" aria-labelledby="new-h">
      <h2 id="new-h">New portfolio</h2>
      <form (ngSubmit)="create()">
        <div class="row">
          <div class="grow"><label for="p-name">Name</label>
            <input id="p-name" name="name" maxlength="80" required [(ngModel)]="name" placeholder="e.g. Questrade TFSA or Paper: momentum" /></div>
          <div><label for="p-ccy">Report in</label>
            <select id="p-ccy" name="ccy" [(ngModel)]="currency">
              <option value="CAD">Canadian dollars</option><option value="USD">US dollars</option>
            </select></div>
        </div>
        <fieldset class="kind">
          <legend>Type</legend>
          <label><input type="radio" name="kind" value="tracked" [(ngModel)]="kind" />
            <span><b>Tracked</b>&ngsp;<span class="soft">Real holdings. Enter each buy, sell, deposit and dividend yourself.</span></span></label>
          <label><input type="radio" name="kind" value="paper" [(ngModel)]="kind" />
            <span><b>Paper</b>&ngsp;<span class="soft">Practice with pretend cash. Trades fill at the live price and can't be edited afterwards.</span></span></label>
        </fieldset>
        @if (kind === 'tracked') {
          <div><label for="p-acct">Account type</label>
            <select id="p-acct" name="acct" [(ngModel)]="accountType" class="acct">
              @for (a of accountTypes; track a.key) { <option [value]="a.key">{{ a.label }}</option> }
            </select>
            <span class="soft hint">@if (accountType === 'taxable') { Its sales count in the capital gains report. } @else { Registered: left out of the capital gains report. }
              @if (accountType === 'tfsa' || accountType === 'rrsp' || accountType === 'fhsa') { Its deposits count against your contribution room. }</span></div>
        }
        @if (kind === 'paper') {
          <div><label for="p-cash">Starting cash ({{ currency }})</label>
            <input id="p-cash" name="cash" type="number" min="1" step="any" required [(ngModel)]="startingCash" class="cash" /></div>
        }
        <button class="btn ink sm" type="submit" [disabled]="creating() || !name.trim() || (kind === 'paper' && !(startingCash > 0))">
          {{ creating() ? 'Creating…' : 'Create portfolio' }}</button>
      </form>
    </section>
  `,
  styles: `
    .head { display: flex; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
    .head p { margin: 0 0 18px; max-width: 70ch; }
    .num { text-align: right; white-space: nowrap; }
    .sub { display: block; font-size: 13px; margin-top: 2px; }
    .ccy { margin-left: 6px; font-size: 13px; }
    .up { color: var(--positive); }
    .down { color: var(--negative); }
    .pill.paper { background: color-mix(in srgb, var(--link) 14%, transparent); border-color: transparent; }
    .create { max-width: 760px; margin-top: 28px; }
    .create h2 { font-size: 20px; font-weight: 600; margin: 0 0 14px; }
    .create form { display: grid; gap: 16px; }
    .row { display: flex; gap: 12px; flex-wrap: wrap; }
    .row .grow { flex: 1 1 260px; }
    .kind { border: 0; padding: 0; margin: 0; display: grid; gap: 8px; }
    .kind legend { font-weight: 600; font-size: 15px; margin-bottom: 6px; padding: 0; }
    .kind label { display: flex; gap: 10px; align-items: baseline; font-weight: 400; margin: 0; cursor: pointer; }
    .kind input { width: auto; min-height: 0; accent-color: var(--link); }
    .acct { max-width: 240px; }
    .hint { display: block; font-size: 13px; margin-top: 4px; }
    .links { display: flex; gap: 8px; flex-wrap: wrap; align-items: flex-start; margin-bottom: 18px; }
    .cash { max-width: 220px; }
    .create .btn { justify-self: start; }
    @media (max-width: 600px) { .num { text-align: left; } }
  `,
})
export class PortfoliosComponent implements OnInit {
  private readonly api = inject(PortfolioApiService);
  private readonly router = inject(Router);

  readonly items = signal<PortfolioListItem[]>([]);
  readonly loading = signal(true);
  readonly creating = signal(false);
  readonly error = signal('');
  readonly money = money;
  readonly pct = pct;

  name = '';
  currency: Currency = 'CAD';
  kind: PortfolioKind = 'tracked';
  startingCash = 10000;
  accountType: AccountType = 'taxable';
  readonly accountTypes = ACCOUNT_TYPES;

  ngOnInit(): void {
    this.api.list().subscribe({
      next: (l) => {
        this.items.set(l);
        this.loading.set(false);
      },
      error: (e: Error) => {
        this.error.set(e.message);
        this.loading.set(false);
      },
    });
  }

  create(): void {
    this.creating.set(true);
    this.error.set('');
    this.api.create({
      name: this.name.trim(), base_currency: this.currency, kind: this.kind,
      starting_cash: this.kind === 'paper' ? this.startingCash : null,
      account_type: this.kind === 'tracked' ? this.accountType : 'taxable',
    }).subscribe({
      next: (p) => this.router.navigate(['/admin/portfolios', p.id]),
      error: (e: Error) => {
        this.creating.set(false);
        this.error.set(e.message);
      },
    });
  }
}
