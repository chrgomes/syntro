import { ChangeDetectionStrategy, Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';

import { KIND_LABEL, money, pct, quantity, splitLabel } from './money';
import { PortfolioActionsComponent, ledgerKey } from './portfolio-actions.component';
import { PortfolioBenchmarkComponent } from './portfolio-benchmark.component';
import { JournalFieldsComponent, blankNote, cleanNote, hasNote } from './journal-fields.component';
import { PortfolioApiService } from './portfolio-api.service';
import { PortfolioChartComponent } from './portfolio-chart.component';
import { PortfolioImportComponent } from './portfolio-import.component';
import { PortfolioIncomeComponent } from './portfolio-income.component';
import { PortfolioRebalanceComponent } from './portfolio-rebalance.component';
import { WhatIfComponent } from './what-if.component';
import { PortfolioRiskComponent } from './portfolio-risk.component';
import { ACCOUNT_TYPES, AccountType, Currency, EntryKind, ImportResult, LedgerEntry, NewEntry, NoteDraft, OrderStatus, PaperOrder, PortfolioDetail, TradeSnapshot } from './portfolio.models';

const CAD_SUFFIXES = ['.TO', '.V', '.NE', '.CN'];

/** One portfolio: value, gains, holdings, history and its ledger, with trading (paper) or entry (tracked). */
@Component({
  selector: 'app-portfolio-detail',
  imports: [FormsModule, NgTemplateOutlet, RouterLink, JournalFieldsComponent, PortfolioActionsComponent, PortfolioBenchmarkComponent, PortfolioChartComponent, PortfolioImportComponent, PortfolioIncomeComponent, PortfolioRebalanceComponent, PortfolioRiskComponent, WhatIfComponent],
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
  readonly accountTypes = ACCOUNT_TYPES;

  readonly paper = computed(() => this.p()?.kind === 'paper');
  readonly base = computed<Currency>(() => this.p()?.baseCurrency ?? 'CAD');
  readonly entryKinds = computed<EntryKind[]>(() =>
    this.paper() ? ['deposit', 'withdraw'] : ['buy', 'sell', 'deposit', 'withdraw', 'dividend', 'exchange', 'split'],
  );
  readonly heldTickers = computed(() => (this.p()?.holdings ?? []).map((h) => h.ticker));
  readonly negativeCash = computed(() => (this.p()?.cash ?? []).some((c) => c.amount < -0.005));
  readonly ledgerKey = computed(() => { const p = this.p(); return p ? ledgerKey(p) : ''; });
  readonly splitLabel = splitLabel;
  readonly realizedAndDividends = computed(() => {
    const s = this.p()?.summary;
    return s ? s.realized + s.dividends : 0;
  });

  // trade form (paper)
  side: 'buy' | 'sell' = 'buy';
  tradeTicker = '';
  tradeQty: number | null = null;
  /** 'market' trades now at the live price; limit and stop orders wait for their price. */
  orderType: 'market' | 'limit' | 'stop' = 'market';
  orderPrice: number | null = null;
  expiry: 'gtc' | 'today' | 'date' = 'gtc';
  expiryDate = '';
  readonly today = new Date().toLocaleDateString('en-CA');
  readonly statusLabel: Record<OrderStatus, string> = {
    open: 'Open', filled: 'Filled', cancelled: 'Cancelled', expired: 'Expired', rejected: 'Rejected',
  };

  // entry form
  entry: NewEntry = this.blankEntry('buy');

  // trade journal
  tradeNote: NoteDraft = blankNote();
  entryNote: NoteDraft = blankNote();
  noteDraft: NoteDraft = blankNote();
  tradeNoteOpen = false;
  entryNoteOpen = false;
  readonly editing = signal<number | null>(null);
  readonly noteError = signal('');
  /** Setup tags used in this portfolio, offered as suggestions. */
  readonly setups = computed(() => [...new Set((this.p()?.transactions ?? []).map((t) => t.journal?.setup).filter((s): s is string => !!s))].sort());

  /** The price a paper trade's plan is measured from: the order price, or the latest close of a stock held. */
  tradePrice(): number | null {
    if (this.orderType !== 'market') return this.orderPrice || null;
    const t = this.tradeTicker.trim().toUpperCase();
    return this.p()?.holdings.find((h) => h.ticker === t)?.price ?? null;
  }

  editNote(t: LedgerEntry): void {
    if (this.editing() === t.id) {
      this.editing.set(null);
      return;
    }
    const j = t.journal;
    this.noteDraft = j ? { setup: j.setup, reason: j.reason, stop: j.stop, target: j.target, confidence: j.confidence, lesson: j.lesson } : blankNote();
    this.noteError.set('');
    this.editing.set(t.id);
  }

  saveNote(t: LedgerEntry): void {
    this.busy.set(true);
    this.noteError.set('');
    this.api.saveNote(Number(this.id()), t.id, cleanNote(this.noteDraft)).subscribe({
      next: (p) => {
        this.busy.set(false);
        this.set(p);
        this.editing.set(null);
        this.message.set('Journal note saved.');
      },
      error: (e: Error) => {
        this.busy.set(false);
        this.noteError.set(e.message);
      },
    });
  }

  deleteNote(t: LedgerEntry): void {
    if (!confirm('Remove this journal note?')) return;
    this.api.deleteNote(Number(this.id()), t.id).subscribe({
      next: (p) => {
        this.set(p);
        this.editing.set(null);
        this.message.set('Journal note removed.');
      },
      error: (e: Error) => this.noteError.set(e.message),
    });
  }

  /** "close US$182.40 · RSI 61 · above its 50- and 200-day averages · score 74 · forecast up (58%)" */
  snapshotText(s: TradeSnapshot, c: Currency): string {
    const parts: string[] = [];
    if (s.close !== null) parts.push(`close ${money(s.close, c)}`);
    if (s.rsi !== null) parts.push(`RSI ${Math.round(s.rsi)}`);
    if (s.trend) parts.push(s.trend === 'up' ? 'above its 50- and 200-day averages' : s.trend === 'down' ? 'below its 50- and 200-day averages' : 'between its 50- and 200-day averages');
    if (s.score !== null) parts.push(`opportunity score ${Math.round(s.score)}`);
    if (s.forecast) parts.push(`forecast ${s.forecast.direction} (${Math.round(s.forecast.confidence * 100)}% confidence)`);
    return parts.join(' · ') || 'no saved prices then';
  }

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

  /** What the order does, in words: "Buy if the price falls to US$180.00". */
  orderHint(): string {
    if (this.orderType === 'market') return '';
    const at = this.orderPrice ? money(this.orderPrice, this.listingCurrency(this.tradeTicker)) : 'your price';
    if (this.orderType === 'limit') {
      return this.side === 'buy' ? `Buys once the price is at or below ${at}.` : `Sells once the price is at or above ${at}.`;
    }
    return this.side === 'buy'
      ? `Buys once the price rises to ${at} or higher (a breakout entry).`
      : `Sells once the price falls to ${at} or lower (a stop-loss).`;
  }

  submitTrade(): void {
    if (this.orderType === 'market') this.trade();
    else this.placeOrder();
  }

  placeOrder(): void {
    const ticker = this.tradeTicker.trim().toUpperCase();
    if (!ticker || !this.tradeQty || this.tradeQty <= 0 || !this.orderPrice || this.orderPrice <= 0) return;
    const expires = this.expiry === 'gtc' ? null : this.expiry === 'today' ? this.today : this.expiryDate || null;
    if (this.expiry === 'date' && !expires) {
      this.formError.set('Pick the last day the order may fill.');
      return;
    }
    this.busy.set(true);
    this.formError.set('');
    this.message.set('');
    this.api.placeOrder(Number(this.id()), {
      side: this.side, type: this.orderType as 'limit' | 'stop', ticker, quantity: this.tradeQty, price: this.orderPrice, expires_on: expires,
      journal: hasNote(this.tradeNote) ? cleanNote(this.tradeNote) : null,
    }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.set(r);
        const o = r.order;
        const what = `${o.side === 'buy' ? 'Buy' : 'Sell'} ${quantity(o.quantity)} ${o.ticker}`;
        if (o.status === 'filled') {
          this.message.set(`${what}: the price was already met, so it filled at once at ${money(o.fillPrice, o.currency)}.`);
        } else if (o.status === 'rejected') {
          this.formError.set(`${what}: the price was met but the trade was refused: ${o.message}`);
        } else {
          this.message.set(`Order placed: ${what}, ${this.orderPhrase(o)}. It's checked against live prices in the background.`);
        }
        this.tradeQty = null;
        this.orderPrice = null;
        this.tradeNote = blankNote();
        this.tradeNoteOpen = false;
      },
      error: (e: Error) => {
        this.busy.set(false);
        this.formError.set(e.message);
      },
    });
  }

  cancelOrder(o: PaperOrder): void {
    if (!confirm(`Cancel the order to ${o.side} ${quantity(o.quantity)} ${o.ticker}?`)) return;
    this.api.cancelOrder(Number(this.id()), o.id).subscribe({
      next: (p) => {
        this.set(p);
        this.message.set('Order cancelled.');
      },
      error: (e: Error) => {
        this.error.set(e.message);
        this.load();
      },
    });
  }

  /** "if at or below US$180.00" etc. */
  orderPhrase(o: PaperOrder): string {
    const at = money(o.price, o.currency);
    const below = (o.type === 'limit') === (o.side === 'buy');
    return `${o.type} ${below ? 'at or below' : 'at or above'} ${at}`;
  }

  /** How far the live price is from the order price, as a signed percentage. */
  orderDistance(o: PaperOrder): number | null {
    return o.lastPrice ? o.price / o.lastPrice - 1 : null;
  }

  trade(): void {
    const ticker = this.tradeTicker.trim().toUpperCase();
    if (!ticker || !this.tradeQty || this.tradeQty <= 0) return;
    this.busy.set(true);
    this.formError.set('');
    this.message.set('');
    this.api.trade(Number(this.id()), this.side, ticker, this.tradeQty, hasNote(this.tradeNote) ? cleanNote(this.tradeNote) : null).subscribe({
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
        this.tradeNote = blankNote();
        this.tradeNoteOpen = false;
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
      if (hasNote(this.entryNote)) body.journal = cleanNote(this.entryNote);
    } else if (e.kind === 'exchange') {
      Object.assign(body, { currency: e.currency, amount: e.amount, quantity: e.quantity });
    } else if (e.kind === 'split') {
      Object.assign(body, { ticker: e.ticker?.trim().toUpperCase(), quantity: e.quantity });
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
        this.entryNote = blankNote();
        this.entryNoteOpen = false;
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

  onImported(r: ImportResult): void {
    this.set(r);
    const left = [
      r.left.duplicate ? `${r.left.duplicate} already in the ledger` : '',
      r.left.skipped ? `${r.left.skipped} skipped` : '',
      r.left.error ? `${r.left.error} with a problem` : '',
      r.left.excluded ? `${r.left.excluded} left out` : '',
    ].filter(Boolean);
    this.message.set(`Imported ${r.imported} entr${r.imported === 1 ? 'y' : 'ies'}.${left.length ? ` Not imported: ${left.join(', ')}.` : ''}`);
    document.getElementById('ledger-h')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  onActions(r: { portfolio: PortfolioDetail; message: string }): void {
    this.set(r.portfolio);
    this.message.set(r.message);
  }

  onRebalanced(r: { portfolio: PortfolioDetail; message: string }): void {
    this.set(r.portfolio);
    this.message.set(r.message);
  }

  setAccountType(kind: AccountType): void {
    this.api.update(Number(this.id()), { account_type: kind }).subscribe({
      next: (p) => {
        this.set(p);
        this.message.set(`Account type: ${p.accountLabel}.`);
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
      case 'split':
        return `${t.ticker} ${splitLabel(t.quantity!)}`;
      default:
        return money(t.amount, t.currency);
    }
  }

  cashText(t: LedgerEntry): string {
    if (t.kind === 'split') return '–';
    return (Object.entries(t.cash) as [Currency, number][]).map(([c, v]) => money(v, c, true)).join(' · ');
  }

  private blankEntry(kind: EntryKind): NewEntry {
    return {
      kind, day: new Date().toLocaleDateString('en-CA'), ticker: '', quantity: null, price: null, amount: null, fee: 0,
      currency: this.p()?.baseCurrency ?? 'CAD', note: '',
    };
  }
}
