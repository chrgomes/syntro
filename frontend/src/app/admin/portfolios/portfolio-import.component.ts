import { ChangeDetectionStrategy, Component, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';

import { KIND_LABEL, money, quantity } from './money';
import { PortfolioApiService } from './portfolio-api.service';
import {
  Currency, ImportField, ImportKind, ImportOptions, ImportPreview, ImportResult, ImportRow,
} from './portfolio.models';

type Show = 'all' | 'ok' | 'problems';

const FIELD_LABEL: Record<ImportField, string> = {
  date: 'Date', action: 'Action', symbol: 'Symbol', quantity: 'Quantity', price: 'Price', amount: 'Amount',
  fee: 'Commission', currency: 'Currency', exchange: 'Exchange', description: 'Description',
};
const MAX_SHOWN = 300;

/**
 * Import a broker's activity CSV into a tracked portfolio: preview what each row becomes, fix the
 * columns and action types if the guesses are wrong, leave rows out, then save them all at once.
 */
@Component({
  selector: 'app-portfolio-import',
  imports: [FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h3 id="imp-h">Import from a broker CSV</h3>
    <p class="note">Export your account activity (trades, deposits, dividends) as CSV from your broker's website, then choose it here.
      Nothing is saved until you check the preview and import. Entries already in the ledger are spotted and left out.</p>
    <div class="pick">
      <label class="btn line sm file-btn">
        <input type="file" accept=".csv,text/csv,text/plain" (change)="choose($event)" />
        {{ file() ? 'Choose another file' : 'Choose a CSV file' }}
      </label>
      @if (file(); as f) { <span class="soft">{{ f.name }}</span> }
      @if (loading()) { <span class="soft" role="status">Reading…</span> }
    </div>
    @if (error()) { <p class="err" role="alert">{{ error() }}</p> }

    @if (preview(); as pv) {
      <div class="grid">
        <fieldset>
          <legend>Columns</legend>
          <div class="cols">
            @for (f of fields; track f) {
              <div><label [for]="'imp-' + f">{{ fieldLabel[f] }}@if (f === 'date' || f === 'action') { <span class="req">*</span> }</label>
                <select [id]="'imp-' + f" [ngModel]="pv.mapping[f]" (ngModelChange)="setColumn(f, $event)">
                  <option [ngValue]="null">–</option>
                  @for (c of pv.columns; track c) { <option [ngValue]="c">{{ c }}</option> }
                </select></div>
            }
          </div>
          <div class="cols">
            <div><label for="imp-dates">Dates are</label>
              <select id="imp-dates" [ngModel]="pv.dayFirst" (ngModelChange)="setDayFirst($event)">
                <option [ngValue]="false">Month first (03/02 = Mar 2)</option>
                <option [ngValue]="true">Day first (03/02 = Feb 3)</option>
              </select></div>
            <div><label for="imp-sfx">CAD stocks without a suffix</label>
              <select id="imp-sfx" [ngModel]="opts.cad_suffix" (ngModelChange)="setSuffix($event)">
                <option value=".TO">are on the TSX (.TO)</option>
                <option value=".V">are on the TSX-V (.V)</option>
                <option value=".NE">are on Cboe Canada (.NE)</option>
                <option value=".CN">are on the CSE (.CN)</option>
                <option value="">are left as they are</option>
              </select></div>
          </div>
        </fieldset>
        @if (pv.actions.length) {
          <fieldset>
            <legend>Actions</legend>
            <table class="actions">
              <thead><tr><th>In the file</th><th class="num">Rows</th><th>Import as</th></tr></thead>
              <tbody>
                @for (a of pv.actions; track a.value) {
                  <tr>
                    <td><code>{{ a.value }}</code></td>
                    <td class="num">{{ a.count }}</td>
                    <td><select [ngModel]="a.kind" (ngModelChange)="setAction(a.value, $event)" [attr.aria-label]="'Import ' + a.value + ' as'">
                      @for (k of kinds; track k.key) { <option [value]="k.key">{{ k.label }}</option> }
                    </select></td>
                  </tr>
                }
              </tbody>
            </table>
            <p class="note">Interest, fees and tax withheld are skipped unless you choose otherwise.</p>
          </fieldset>
        }
      </div>

      @if (pv.missing.length) {
        <p class="err">Choose the {{ missingText() }} column to see the entries.</p>
      } @else {
        <div class="summary">
          <span><b>{{ ready() }}</b> to import</span>
          @if (excluded().size) { <span>{{ excluded().size }} left out by you</span> }
          @if (pv.counts.duplicate) { <span>{{ pv.counts.duplicate }} already in the ledger</span> }
          @if (pv.counts.skipped) { <span>{{ pv.counts.skipped }} skipped</span> }
          @if (pv.counts.error) { <span class="bad">{{ pv.counts.error }} with a problem</span> }
          <span class="seg" role="group" aria-label="Show rows">
            @for (s of shows; track s.key) {
              <button type="button" [class.on]="show() === s.key" [attr.aria-pressed]="show() === s.key" (click)="show.set(s.key)">{{ s.label }}</button>
            }
          </span>
        </div>
        <div class="scroll rows">
          <table class="stack">
            <thead><tr><th><span class="sr-only">Include</span></th><th>Date</th><th>Entry</th><th>Status</th><th class="num">Line</th></tr></thead>
            <tbody>
              @for (r of shown(); track r.line) {
                <tr [class.dim]="r.status !== 'ok' || excluded().has(r.line)">
                  <td data-l="Include">@if (r.status === 'ok') {
                    <input type="checkbox" [checked]="!excluded().has(r.line)" (change)="toggle(r.line)" [attr.aria-label]="'Import line ' + r.line" /> }</td>
                  <td data-l="Date" class="nowrap">{{ r.day ?? '–' }}</td>
                  <td data-l="Entry"><span>@if (r.kind) { <b>{{ kindLabel[r.kind] }}</b> {{ describe(r) }} } @else { <span class="soft">{{ r.action || '(no action)' }}</span> }</span></td>
                  <td data-l="Status"><span><span class="pill" [class.ok]="r.status === 'ok'" [class.bad]="r.status === 'error'">{{ statusLabel[r.status] }}</span>
                    @if (r.message) { <span class="sub soft">{{ r.message }}</span> }</span></td>
                  <td data-l="Line" class="num soft">{{ r.lines.join(' + ') }}</td>
                </tr>
              } @empty {
                <tr><td colspan="5" class="soft">No rows to show.</td></tr>
              }
            </tbody>
          </table>
        </div>
        @if (filtered().length > shown().length) { <p class="note">Showing the first {{ shown().length }} of {{ filtered().length }}.</p> }
        <div class="go">
          <button class="btn ink sm" type="button" (click)="commit()" [disabled]="saving() || loading() || !ready()">
            {{ saving() ? 'Importing…' : 'Import ' + ready() + ' entr' + (ready() === 1 ? 'y' : 'ies') }}</button>
          <button class="btn line sm" type="button" (click)="reset()">Cancel</button>
          <span class="note">Oldest first{{ pv.order === 'reversed' ? ' (the file lists newest first)' : '' }}. All are checked together with the ledger: if one can't go in, none do.</span>
        </div>
      }
    }
  `,
  styles: `
    :host { display: block; }
    h3 { font-size: 16px; font-weight: 600; margin: 26px 0 6px; }
    .pick { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin: 8px 0; }
    .file-btn { position: relative; cursor: pointer; }
    .file-btn input { position: absolute; inset: 0; opacity: 0; cursor: pointer; width: 100%; min-height: 0; }
    .file-btn:focus-within { outline: 2px solid var(--link); outline-offset: 2px; }
    .grid { display: grid; grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); gap: 16px; margin-top: 10px; }
    fieldset { border: 1px solid var(--line); border-radius: 12px; padding: 12px 14px; margin: 0; min-width: 0; }
    legend { font-weight: 600; font-size: 14px; padding: 0 4px; }
    .cols { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; margin-bottom: 10px; }
    .cols select { width: 100%; min-width: 0; }
    .cols label { font-size: 13px; }
    .req { color: var(--err); }
    .actions { width: 100%; font-size: 14px; }
    .actions select { min-height: 0; padding: 4px 8px; }
    code { font-size: 13px; }
    .summary { display: flex; flex-wrap: wrap; gap: 6px 16px; align-items: center; margin: 16px 0 8px; font-size: 14px; }
    .summary .bad { color: var(--err); }
    .seg { margin-left: auto; display: inline-flex; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
    .seg button { border: 0; background: transparent; color: var(--soft); font: 500 13px var(--font); padding: 5px 10px; cursor: pointer; min-height: 0; }
    .seg button.on { background: color-mix(in srgb, var(--link) 14%, transparent); color: var(--link); }
    .rows { max-height: 460px; overflow-y: auto; border: 1px solid var(--line); border-radius: 10px; }
    .rows table { font-size: 14px; }
    .rows input[type=checkbox] { width: auto; min-height: 0; margin: 0; accent-color: var(--link); }
    tr.dim td { color: var(--soft); }
    .nowrap { white-space: nowrap; }
    .num { text-align: right; font-variant-numeric: tabular-nums; }
    .sub { display: block; font-size: 12px; margin-top: 2px; }
    .pill.ok { background: light-dark(#e3f6ec, #0f3b2a); border-color: transparent; color: var(--ink); }
    .pill.bad { background: color-mix(in srgb, var(--err) 16%, transparent); border-color: transparent; color: var(--ink); }
    .go { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-top: 12px; }
    .go .note { margin: 0; }
    @media (max-width: 800px) { .grid { grid-template-columns: 1fr; } .seg { margin-left: 0; } }
    @media (max-width: 600px) { .rows td > span { text-align: right; } }
  `,
})
export class PortfolioImportComponent {
  readonly portfolioId = input.required<number>();
  readonly imported = output<ImportResult>();

  private readonly api = inject(PortfolioApiService);

  readonly fields: ImportField[] = ['date', 'action', 'symbol', 'quantity', 'price', 'amount', 'fee', 'currency', 'exchange', 'description'];
  readonly fieldLabel = FIELD_LABEL;
  readonly kindLabel = KIND_LABEL;
  readonly kinds: { key: ImportKind; label: string }[] = [
    { key: 'buy', label: 'Buy' }, { key: 'sell', label: 'Sell' }, { key: 'deposit', label: 'Deposit' },
    { key: 'withdraw', label: 'Withdrawal' }, { key: 'dividend', label: 'Dividend' },
    { key: 'exchange', label: 'Currency exchange' }, { key: 'skip', label: 'Skip' },
  ];
  readonly statusLabel = { ok: 'Ready', duplicate: 'In the ledger', skipped: 'Skipped', error: 'Problem' };
  readonly shows: { key: Show; label: string }[] = [{ key: 'all', label: 'All' }, { key: 'ok', label: 'Ready' }, { key: 'problems', label: 'Problems' }];

  readonly file = signal<File | null>(null);
  readonly preview = signal<ImportPreview | null>(null);
  readonly excluded = signal<Set<number>>(new Set());
  readonly loading = signal(false);
  readonly saving = signal(false);
  readonly error = signal('');
  readonly show = signal<Show>('all');

  opts: ImportOptions = this.blank();

  readonly filtered = computed(() => {
    const rows = this.preview()?.rows ?? [];
    const s = this.show();
    return s === 'all' ? rows : rows.filter((r) => (s === 'ok' ? r.status === 'ok' : r.status === 'error'));
  });
  readonly shown = computed(() => this.filtered().slice(0, MAX_SHOWN));
  readonly ready = computed(() => (this.preview()?.rows ?? []).filter((r) => r.status === 'ok' && !this.excluded().has(r.line)).length);
  readonly missingText = computed(() => (this.preview()?.missing ?? []).map((f) => FIELD_LABEL[f]).join(' and '));

  choose(ev: Event): void {
    const input = ev.target as HTMLInputElement;
    const f = input.files?.[0];
    input.value = '';
    if (!f) return;
    this.file.set(f);
    this.opts = this.blank();
    this.excluded.set(new Set());
    this.load();
  }

  setColumn(f: ImportField, col: string | null): void {
    this.opts.mapping = { ...this.preview()!.mapping, [f]: col };
    this.load();
  }

  setAction(value: string, kind: ImportKind): void {
    this.opts.actions = { ...this.opts.actions, [value]: kind };
    this.load();
  }

  setDayFirst(v: boolean): void {
    this.opts.day_first = v;
    this.load();
  }

  setSuffix(v: ImportOptions['cad_suffix']): void {
    this.opts.cad_suffix = v;
    this.load();
  }

  toggle(line: number): void {
    const next = new Set(this.excluded());
    if (next.has(line)) next.delete(line);
    else next.add(line);
    this.excluded.set(next);
  }

  reset(): void {
    this.file.set(null);
    this.preview.set(null);
    this.error.set('');
    this.excluded.set(new Set());
  }

  commit(): void {
    const f = this.file();
    if (!f) return;
    this.saving.set(true);
    this.error.set('');
    this.api.importCommit(this.portfolioId(), f, { ...this.opts, exclude: [...this.excluded()] }).subscribe({
      next: (r) => {
        this.saving.set(false);
        this.reset();
        this.imported.emit(r);
      },
      error: (e: Error) => {
        this.saving.set(false);
        this.error.set(e.message);
      },
    });
  }

  describe(r: ImportRow): string {
    const c = (r.currency ?? 'CAD') as Currency;
    switch (r.kind) {
      case 'buy':
      case 'sell':
        return `${r.quantity !== null ? quantity(r.quantity) : '?'} ${r.ticker ?? '?'} at ${money(r.price, c)}${r.fee ? ` + ${money(r.fee, c)} fee` : ''}`;
      case 'exchange':
        return r.quantity !== null ? `${money(r.amount, c)} to ${money(r.quantity, c === 'CAD' ? 'USD' : 'CAD')}` : money(r.amount, c);
      case 'dividend':
        return `${money(r.amount, c)}${r.ticker ? ` from ${r.ticker}` : ''}`;
      default:
        return money(r.amount, c);
    }
  }

  private load(): void {
    const f = this.file();
    if (!f) return;
    this.loading.set(true);
    this.error.set('');
    this.api.importPreview(this.portfolioId(), f, this.opts).subscribe({
      next: (p) => {
        this.loading.set(false);
        this.preview.set(p);
        if (this.opts.day_first === null) this.opts.day_first = p.dayFirst;
      },
      error: (e: Error) => {
        this.loading.set(false);
        this.preview.set(null);
        this.error.set(e.message);
      },
    });
  }

  private blank(): ImportOptions {
    return { mapping: {}, actions: {}, day_first: null, cad_suffix: '.TO', exclude: [] };
  }
}
