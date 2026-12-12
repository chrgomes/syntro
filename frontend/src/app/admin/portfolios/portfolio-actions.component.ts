import { ChangeDetectionStrategy, Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';

import { money, quantity } from './money';
import { PortfolioApiService } from './portfolio-api.service';
import { CorporateAction, CorporateActions, PortfolioDetail } from './portfolio.models';

interface Row {
  item: CorporateAction;
  on: boolean;
  /** Date to record: the ex-date unless changed (the payment date is usually a few weeks later). */
  day: string;
  withholding: number;
}

/** The ledger's identity for reloading: changes when an entry is added or removed. */
export function ledgerKey(p: PortfolioDetail): string {
  return `${p.transactions.length}:${p.transactions.map((t) => t.id).reduce((a, b) => a + b, 0)}`;
}

/**
 * Dividends and stock splits found in the market data for stocks this portfolio held, waiting for
 * a decision: add them to the ledger (all or nothing) or dismiss them for good.
 */
@Component({
  selector: 'app-portfolio-actions',
  imports: [FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (data(); as d) {
      @if (rows().length || waitingText() || d.failed.length) {
        <section class="block review" aria-labelledby="rev-h">
          <h2 id="rev-h">To review: dividends and splits</h2>
          <p class="note">Found in {{ d.source }}'s records for stocks this portfolio held on each ex-date. Nothing is added until you confirm.
            A dividend's date is its ex-date; change it to the payment date on your statement if you like.</p>
          @if (rows().length) {
            <div class="rows">
              <table class="stack">
                <thead>
                  <tr>
                    <th><input type="checkbox" aria-label="Select all" [checked]="allOn()" (change)="setAll($any($event.target).checked)" /></th>
                    <th>Ex-date</th><th>Stock</th><th>Event</th><th>Date to record</th><th class="num">Withheld</th><th class="num">Adds</th>
                  </tr>
                </thead>
                <tbody>
                  @for (r of rows(); track r.item.id) {
                    @let it = r.item;
                    <tr [class.dim]="!r.on">
                      <td data-l="Add"><span><input type="checkbox" [attr.aria-label]="'Add ' + describe(it)" [ngModel]="r.on" (ngModelChange)="r.on = $event; touch()" /></span></td>
                      <td data-l="Ex-date" class="nowrap">{{ it.day }}</td>
                      <td data-l="Stock"><strong>{{ it.ticker }}</strong></td>
                      <td data-l="Event"><span>{{ describe(it) }}
                        <span class="sub soft">{{ detail(it) }}</span></span></td>
                      <td data-l="Date to record"><span><input type="date" class="day" [attr.aria-label]="'Date to record for ' + describe(it)"
                        [max]="today" [(ngModel)]="r.day" /></span></td>
                      <td class="num" data-l="Withheld">
                        @if (it.kind === 'dividend') {
                          <span class="pctin"><input type="number" min="0" max="50" step="any" [attr.aria-label]="'% withheld from ' + describe(it)"
                            [ngModel]="r.withholding" (ngModelChange)="r.withholding = $event; touch()" />%</span>
                        } @else { <span class="soft">–</span> }
                      </td>
                      <td class="num" data-l="Adds"><span>{{ adds(r) }}</span></td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
            <div class="go">
              <button class="btn ink sm" type="button" [disabled]="busy() || !chosen().length" (click)="apply()">
                {{ busy() ? 'Saving…' : 'Add ' + chosen().length + ' to the ledger' }}</button>
              <button class="btn line sm" type="button" [disabled]="busy() || !chosen().length" (click)="dismiss()">Dismiss {{ chosen().length }}</button>
              @if (hasUsd()) {
                <span class="note">15% is the usual US withholding for a Canadian resident (0% in an RRSP).</span>
              }
            </div>
          }
          @if (waitingText(); as w) { <p class="note">{{ w }}</p> }
          @for (f of d.failed; track f.ticker) { <p class="err">Couldn't check {{ f.ticker }}: {{ f.error }}</p> }
          @if (error() && rows().length) { <p class="err" role="alert">{{ error() }}</p> }
          @if (d.dismissed) { <p class="note">{{ d.dismissed }} dismissed. <button class="linkish" type="button" (click)="restore()">Bring them back</button></p> }
        </section>
      } @else if (d.dismissed) {
        <p class="note caught-up">No dividends or splits to review; {{ d.dismissed }} dismissed.
          <button class="linkish" type="button" (click)="restore()">Bring them back</button></p>
      }
    }
    @if (error() && !rows().length) { <p class="err" role="alert">{{ error() }}</p> }
  `,
  styles: `
    :host { display: block; }
    .review { margin-top: 28px; }
    h2 { font-size: 22px; font-weight: 600; margin: 0 0 6px; }
    .rows { max-height: 520px; overflow: auto; border: 1px solid var(--line); border-radius: 10px; }
    .review table { font-size: 14px; }
    thead th { position: sticky; top: 0; background: var(--bg); z-index: 1; }
    .review input[type=checkbox] { width: auto; min-height: 0; margin: 0; accent-color: var(--link); }
    input.day { min-height: 0; padding: 4px 8px; width: auto; font-size: 14px; }
    .pctin { display: inline-flex; align-items: center; gap: 4px; justify-content: flex-end; }
    .pctin input { width: 64px; min-height: 0; padding: 4px 6px; text-align: right; font-size: 14px; }
    tr.dim td { color: var(--soft); }
    .nowrap { white-space: nowrap; }
    .num { text-align: right; font-variant-numeric: tabular-nums; }
    .sub { display: block; font-size: 12px; margin-top: 2px; }
    .go { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-top: 12px; }
    .go .note { margin: 0; }
    .caught-up { margin: 4px 0 12px; }
    @media (max-width: 600px) { td > span { text-align: right; } .pctin { justify-content: flex-end; } }
  `,
})
export class PortfolioActionsComponent {
  readonly portfolioId = input.required<number>();
  /** Changes whenever the ledger does (see ledgerKey), to look again. */
  readonly ledger = input.required<string>();
  readonly changed = output<{ portfolio: PortfolioDetail; message: string }>();

  private readonly api = inject(PortfolioApiService);

  readonly data = signal<CorporateActions | null>(null);
  readonly rows = signal<Row[]>([]);
  readonly busy = signal(false);
  readonly error = signal('');
  /** Bumped when a checkbox or rate changes, so computed values follow the rows' mutable fields. */
  private readonly edits = signal(0);
  private skip = '';

  readonly today = new Date().toLocaleDateString('en-CA');
  readonly chosen = computed(() => (this.edits(), this.rows().filter((r) => r.on)));
  readonly allOn = computed(() => this.chosen().length === this.rows().length);
  readonly hasUsd = computed(() => this.rows().some((r) => r.item.kind === 'dividend' && r.item.currency === 'USD'));
  readonly waitingText = computed(() => {
    const w = Object.entries(this.data()?.waiting ?? {});
    if (!w.length) return '';
    const parts = w.map(([t, n]) => `${n} ${t} dividend${n === 1 ? '' : 's'}`);
    return `${parts.join(' and ')} will show once the split above is added or dismissed: the shares held depend on it.`;
  });

  constructor() {
    effect(() => {
      const key = this.ledger();
      if (key === this.skip) return;
      untracked(() => this.load());
    });
  }

  load(): void {
    this.api.actions(this.portfolioId()).subscribe({
      next: (d) => this.show(d),
      error: (e: Error) => this.error.set(e.message),
    });
  }

  private show(d: CorporateActions): void {
    this.data.set(d);
    this.rows.set(d.items.map((item) => ({ item, on: true, day: item.day, withholding: item.withholding ?? 0 })));
    this.error.set('');
  }

  touch(): void {
    this.edits.update((n) => n + 1);
  }

  setAll(on: boolean): void {
    for (const r of this.rows()) r.on = on;
    this.touch();
  }

  describe(it: CorporateAction): string {
    return it.kind === 'split' ? `${it.label} split` : `Dividend of ${money(it.perShare!, it.currency, false, perShareDigits(it.perShare!))} a share`;
  }

  detail(it: CorporateAction): string {
    return it.kind === 'split'
      ? `${quantity(it.held)} shares become ${quantity(it.after!)}`
      : `on ${quantity(it.held)} shares: ${money(it.gross!, it.currency)} before withholding`;
  }

  adds(r: Row): string {
    const it = r.item;
    if (it.kind === 'split') return `+${quantity(it.after! - it.held)} shares`;
    const gross = Math.round(it.gross! * 100) / 100;
    const withheld = Math.round(gross * (r.withholding || 0)) / 100;
    return money(gross - withheld, it.currency);
  }

  apply(): void {
    const picks = this.chosen().map((r) => ({
      id: r.item.id,
      ...(r.day && r.day !== r.item.day ? { day: r.day } : {}),
      ...(r.item.kind === 'dividend' ? { withholding: Number(r.withholding) || 0 } : {}),
    }));
    if (!picks.length) return;
    this.busy.set(true);
    this.error.set('');
    this.api.applyActions(this.portfolioId(), picks).subscribe({
      next: (res) => {
        this.busy.set(false);
        this.skip = ledgerKey(res.portfolio);
        this.show(res.actions);
        this.changed.emit({ portfolio: res.portfolio, message: `Added ${res.added} entr${res.added === 1 ? 'y' : 'ies'} to the ledger.` });
      },
      error: (e: Error) => {
        this.busy.set(false);
        this.error.set(e.message);
      },
    });
  }

  dismiss(): void {
    const ids = this.chosen().map((r) => r.item.id);
    if (!ids.length || !confirm(`Dismiss ${ids.length} suggestion${ids.length === 1 ? '' : 's'}? They won't be suggested again unless you bring them back.`)) return;
    this.busy.set(true);
    this.api.dismissActions(this.portfolioId(), ids).subscribe({
      next: (res) => {
        this.busy.set(false);
        this.show(res.actions);
      },
      error: (e: Error) => {
        this.busy.set(false);
        this.error.set(e.message);
      },
    });
  }

  restore(): void {
    this.api.restoreActions(this.portfolioId()).subscribe({
      next: (res) => this.show(res.actions),
      error: (e: Error) => this.error.set(e.message),
    });
  }
}

/** Enough decimals to show a dividend exactly, up to six: $0.25, $0.2425, $0.004. */
function perShareDigits(v: number): number {
  let d = 2;
  while (d < 6 && Math.abs(Math.round(v * 10 ** d) - v * 10 ** d) > 1e-6) d++;
  return d;
}
