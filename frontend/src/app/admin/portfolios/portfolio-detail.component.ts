import { ChangeDetectionStrategy, Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';

import { KIND_LABEL, money, pct, quantity } from './money';
import { PortfolioApiService } from './portfolio-api.service';
import { PortfolioChartComponent } from './portfolio-chart.component';
import { PortfolioRiskComponent } from './portfolio-risk.component';
import { Currency, EntryKind, LedgerEntry, NewEntry, PortfolioDetail } from './portfolio.models';

const CAD_SUFFIXES = ['.TO', '.V', '.NE', '.CN'];

/** One portfolio: value, gains, holdings, history and its ledger, with trading (paper) or entry (tracked). */
@Component({
  selector: 'app-portfolio-detail',
  imports: [FormsModule, NgTemplateOutlet, RouterLink, PortfolioChartComponent, PortfolioRiskComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'chart-theme' },
  templateUrl: './portfolio-detail.component.html',
  styleUrl: './portfolio-detail.component.css',
})
export class PortfolioDetailComponent implements OnInit {
  /** Route parameter. */
  readonly id = input.required<string>();

  private readonly api = inject(PortfolioApiService);
  private readonly router = inject(Router);

  readonly p = signal<PortfolioDetail | null>(null);
  readonly loading = signal(true);
  readonly busy = signal(false);
  readonly refreshing = signal(false);
  readonly error = signal('');
  readonly message = signal('');
  readonly formError = signal('');

  readonly money = money;
  readonly pct = pct;
  readonly quantity = quantity;
  readonly kindLabel = KIND_LABEL;

  readonly paper = computed(() => this.p()?.kind === 'paper');
  readonly base = computed<Currency>(() => this.p()?.baseCurrency ?? 'CAD');
  readonly entryKinds = computed<EntryKind[]>(() =>
    this.paper() ? ['deposit', 'withdraw'] : ['buy', 'sell', 'deposit', 'withdraw', 'dividend', 'exchange'],
  );
  readonly heldTickers = computed(() => (this.p()?.holdings ?? []).map((h) => h.ticker));
  readonly negativeCash = computed(() => (this.p()?.cash ?? []).some((c) => c.amount < -0.005));
  readonly realizedAndDividends = computed(() => {
    const s = this.p()?.summary;
    return s ? s.realized + s.dividends : 0;
  });

  // trade form (paper)
  side: 'buy' | 'sell' = 'buy';
  tradeTicker = '';
  tradeQty: number | null = null;

  // entry form
  entry: NewEntry = this.blankEntry('buy');

  /** Puts a sized buy in the trade form and moves there. */
  useSize(s: { ticker: string; quantity: number }): void {
    this.side = 'buy';
    this.tradeTicker = s.ticker;
    this.tradeQty = s.quantity;
    this.message.set(`${s.quantity} ${s.ticker} is in the trade form: check it, then buy.`);
    document.getElementById('t-qty')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.api.get(Number(this.id())).subscribe({
      next: (p) => this.set(p),
      error: (e: Error) => {
        this.error.set(e.message);
        this.loading.set(false);
      },
    });
  }

  private set(p: PortfolioDetail): void {
    this.p.set(p);
    this.loading.set(false);
    if (!this.entryKinds().includes(this.entry.kind)) this.entry = this.blankEntry(this.entryKinds()[0]);
  }

  refresh(): void {
    this.refreshing.set(true);
    this.error.set('');
    this.api.refresh(Number(this.id())).subscribe({
      next: (r) => {
        this.refreshing.set(false);
        this.set(r.portfolio);
        this.message.set(r.failed.length
          ? `Couldn't refresh ${r.failed.map((f) => f.ticker).join(', ')}: ${r.failed[0].error}`
          : `Prices refreshed${r.refreshed.length ? ` for ${r.refreshed.length} symbol${r.refreshed.length === 1 ? '' : 's'}` : ''}.`);
      },
      error: (e: Error) => {
        this.refreshing.set(false);
        this.error.set(e.message);
      },
    });
  }

  trade(): void {
    const ticker = this.tradeTicker.trim().toUpperCase();
    if (!ticker || !this.tradeQty || this.tradeQty <= 0) return;
    this.busy.set(true);
    this.formError.set('');
    this.message.set('');
    this.api.trade(Number(this.id()), this.side, ticker, this.tradeQty).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.set(r);
        const f = r.filled;
        let msg = `${f.kind === 'buy' ? 'Bought' : 'Sold'} ${quantity(f.quantity!)} ${f.ticker} at ${money(f.price, f.currency)}.`;
        if (r.converted) {
          const c = r.converted;
          const other = c.currency === 'CAD' ? 'USD' : 'CAD';
          msg += ` Converted ${money(c.amount, c.currency)} to ${money(c.quantity, other)} first.`;
        }
        this.message.set(msg);
        this.tradeQty = null;
      },
      error: (e: Error) => {
        this.busy.set(false);
        this.formError.set(e.message);
      },
    });
  }

  /** Default currency for a buy or sell follows the listing; cash entries default to the base. */
  listingCurrency(ticker: string | null | undefined): Currency {
    const t = (ticker ?? '').toUpperCase();
    return CAD_SUFFIXES.some((s) => t.endsWith(s)) ? 'CAD' : 'USD';
  }

  other(c: Currency): Currency {
    return c === 'CAD' ? 'USD' : 'CAD';
  }

  setKind(kind: EntryKind): void {
    const keep = { day: this.entry.day, note: this.entry.note };
    this.entry = { ...this.blankEntry(kind), ...keep };
    this.formError.set('');
  }

  addEntry(): void {
    const e = this.entry;
    const body: NewEntry = { kind: e.kind, day: e.day, note: e.note?.trim() ?? '' };
    if (e.kind === 'buy' || e.kind === 'sell') {
      Object.assign(body, { ticker: e.ticker?.trim().toUpperCase(), quantity: e.quantity, price: e.price, fee: e.fee || 0 });
    } else if (e.kind === 'exchange') {
      Object.assign(body, { currency: e.currency, amount: e.amount, quantity: e.quantity });
    } else {
      Object.assign(body, { currency: e.currency, amount: e.amount });
      if (e.kind === 'dividend' && e.ticker?.trim()) body.ticker = e.ticker.trim().toUpperCase();
    }
    this.busy.set(true);
    this.formError.set('');
    this.message.set('');
    this.api.addEntry(Number(this.id()), body).subscribe({
      next: (p) => {
        this.busy.set(false);
        this.set(p);
        this.message.set(`${KIND_LABEL[e.kind]} added.`);
        this.entry = { ...this.blankEntry(e.kind), day: e.day };
      },
      error: (err: Error) => {
        this.busy.set(false);
        this.formError.set(err.message);
      },
    });
  }

  removeEntry(t: LedgerEntry): void {
    if (!confirm(`Remove this ${KIND_LABEL[t.kind].toLowerCase()} from ${t.day}?`)) return;
    this.api.removeEntry(Number(this.id()), t.id).subscribe({
      next: (p) => {
        this.set(p);
        this.message.set('Entry removed.');
      },
      error: (e: Error) => this.error.set(e.message),
    });
  }

  deletePortfolio(): void {
    const p = this.p();
    if (!p || !confirm(`Delete "${p.name}" and its whole ledger? This can't be undone.`)) return;
    this.api.remove(p.id).subscribe({
      next: () => this.router.navigate(['/admin/portfolios']),
      error: (e: Error) => this.error.set(e.message),
    });
  }

  /** One line describing a ledger entry. */
  describe(t: LedgerEntry): string {
    switch (t.kind) {
      case 'buy':
      case 'sell':
        return `${quantity(t.quantity!)} ${t.ticker} at ${money(t.price, t.currency)}${t.fee ? ` + ${money(t.fee, t.currency)} fee` : ''}`;
      case 'exchange':
        return `${money(t.amount, t.currency)} to ${money(t.quantity, this.other(t.currency))}`;
      case 'dividend':
        return `${money(t.amount, t.currency)}${t.ticker ? ` from ${t.ticker}` : ''}`;
      default:
        return money(t.amount, t.currency);
    }
  }

  cashText(t: LedgerEntry): string {
    return (Object.entries(t.cash) as [Currency, number][]).map(([c, v]) => money(v, c, true)).join(' · ');
  }

  private blankEntry(kind: EntryKind): NewEntry {
    return {
      kind, day: new Date().toLocaleDateString('en-CA'), ticker: '', quantity: null, price: null, amount: null, fee: 0,
      currency: this.p()?.baseCurrency ?? 'CAD', note: '',
    };
  }
}
