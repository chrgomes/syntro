import { ChangeDetectionStrategy, Component, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { money } from './money';
import { PortfolioApiService } from './portfolio-api.service';
import { ContributionRoom, RoomType } from './portfolio.models';

const WHERE: Record<RoomType, string> = {
  tfsa: 'CRA My Account: "TFSA contribution room on January 1"',
  rrsp: 'Your latest notice of assessment: "RRSP deduction limit"',
  fhsa: 'CRA My Account: "FHSA participation room"',
};

/**
 * Contribution room for TFSA, RRSP and FHSA accounts: the CRA's figure, less what the ledgers
 * have put in since, with a form to enter or update the figure.
 */
@Component({
  selector: 'app-contribution-room',
  imports: [FormsModule, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
    @if (!rooms().length) {
      <p class="note">Mark a tracked portfolio as a TFSA, RRSP or FHSA to follow its contribution room here.</p>
    }
    <div class="cards">
      @for (r of rooms(); track r.type) {
        <article class="card" [class.over]="r.over > 0.005" [attr.aria-labelledby]="'room-' + r.type">
          <h3 [id]="'room-' + r.type">{{ r.label }}</h3>
          @if (editing() === r.type) {
            <form class="edit" (ngSubmit)="save(r.type)">
              <p class="soft small">From {{ where[r.type] }}.</p>
              <label>Room available (CAD)<input type="number" step="any" name="amt" required [(ngModel)]="amount" /></label>
              <label>On<input type="date" name="asof" required [(ngModel)]="asOf" [max]="today" /></label>
              @if (r.type === 'fhsa') {
                <label>Contributed before that, over your lifetime (CAD)<input type="number" min="0" max="40000" step="any" name="life" [(ngModel)]="lifetime" /></label>
              }
              <p class="soft small">Deposits and withdrawals in these accounts from that day on are counted against it.</p>
              <div class="row">
                <button class="btn ink sm" type="submit" [disabled]="busy() || amount === null || !asOf">{{ busy() ? 'Saving…' : 'Save' }}</button>
                <button class="btn line sm" type="button" (click)="editing.set(null)">Cancel</button>
                @if (r.set) { <button class="linkish" type="button" (click)="clear(r.type)">Forget this figure</button> }
              </div>
            </form>
          } @else {
            @if (r.set && r.room !== null) {
              <p class="amount" [class.down]="r.over > 0.005">{{ r.over > 0.005 ? money(-r.over, 'CAD') : money(r.room, 'CAD') }}</p>
              <p class="caption">{{ r.over > 0.005 ? 'over the limit' : 'room left today' }}</p>
              @if (r.penalty) {
                <p class="warn" role="alert"><span aria-hidden="true">▲ </span>About {{ money(r.penalty, 'CAD') }} a month in tax on the excess
                  @if (r.type === 'rrsp') { (past the {{ money(r.buffer ?? 2000, 'CAD', false, 0) }} allowed) }
                  until it's withdrawn@if (r.type === 'tfsa') { or new room arrives on January 1 }.</p>
              } @else if (r.type === 'rrsp' && r.over > 0.005) {
                <p class="note">Within the {{ money(r.buffer ?? 2000, 'CAD', false, 0) }} over-contribution that isn't taxed.</p>
              }
            } @else {
              <p class="note">Enter the room the CRA shows to see what's left.</p>
            }
            <dl>
              <div><dt>Put in this year</dt><dd>{{ money(r.contributedThisYear, 'CAD') }}</dd></div>
              <div><dt>Taken out this year</dt><dd>{{ money(r.withdrawnThisYear, 'CAD') }}</dd>
                @if (r.type === 'tfsa' && r.withdrawnThisYear > 0) { <span class="sub soft">comes back January 1</span> }</div>
              @if (r.nextYear; as n) {
                <div><dt>On January 1, {{ n.year }}</dt><dd>{{ money(n.room, 'CAD') }}</dd>
                  <span class="sub soft">with {{ money(n.limit, 'CAD', false, 0) }} new room{{ n.known ? '' : ' (an estimate: the limit isn’t announced yet)' }}</span></div>
              }
              @if (r.type === 'fhsa' && r.lifetime !== null) {
                <div><dt>Contributed in all</dt><dd>{{ money(r.lifetime, 'CAD', false, 0) }} of $40,000</dd></div>
              }
            </dl>
            <p class="soft small">
              @if (r.set) { From {{ money(r.start, 'CAD') }} on {{ r.asOf }}. }
              @if (r.estimatedYears.length) { Assumes the latest known TFSA limit for {{ r.estimatedYears.join(', ') }}. }
              @if (r.transfersIgnored) { {{ r.transfersIgnored }} transfer{{ r.transfersIgnored === 1 ? '' : 's' }} between accounts not counted. }
              @if (r.type === 'rrsp') { Update it from each new notice of assessment: RRSP room depends on income. }
              Accounts: @for (a of r.accounts; track a.id; let l = $last) { <a [routerLink]="['/admin/portfolios', a.id]">{{ a.name }}</a>@if (!l) {, } }
              @if (!r.accounts.length) { none yet }.
            </p>
            <button class="btn line sm" type="button" (click)="edit(r)">{{ r.set ? 'Update figure' : 'Enter room' }}</button>
          }
        </article>
      }
    </div>
    <p class="note">Deposits count as contributions and withdrawals as withdrawals, in CAD at the day's rate. A withdrawal from one account and the
      same deposit into another of the same type within a week count as a transfer. Shares moved in without a deposit aren't counted.
      Check the CRA's figures before contributing: this is an estimate.</p>
  `,
  styles: `
    :host { display: block; }
    .cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }
    .card { background: var(--panel); border-radius: 12px; padding: 14px 16px; display: grid; gap: 6px; align-content: start; }
    .card.over { box-shadow: inset 0 0 0 2px var(--warning); }
    h3 { margin: 0; font-size: 16px; font-weight: 600; }
    .amount { margin: 0; border: 0; padding: 0; font-size: 26px; font-weight: 600; font-variant-numeric: tabular-nums; line-height: 1.2; }
    .caption { margin: 0; font-size: 13px; color: var(--soft); }
    .down { color: var(--negative); }
    .warn { margin: 0; font-size: 14px; color: var(--warning); font-weight: 500; }
    dl { margin: 4px 0 0; display: grid; gap: 4px; font-size: 14px; }
    dl div { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 0 10px; }
    dt { color: var(--soft); }
    dd { margin: 0; text-align: right; font-variant-numeric: tabular-nums; }
    .sub { grid-column: 1 / -1; font-size: 12px; margin-top: -4px; }
    .small { font-size: 13px; margin: 0; }
    .card > .btn { justify-self: start; margin-top: 4px; }
    .edit { display: grid; gap: 10px; }
    .edit label { display: grid; gap: 4px; margin: 0; font-size: 14px; }
    .edit input { min-height: 0; padding: 6px 10px; }
    .row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  `,
})
export class ContributionRoomComponent {
  readonly rooms = input.required<ContributionRoom[]>();
  readonly changed = output<ContributionRoom[]>();

  private readonly api = inject(PortfolioApiService);
  readonly money = money;
  readonly where = WHERE;
  readonly today = new Date().toLocaleDateString('en-CA');
  readonly editing = signal<RoomType | null>(null);
  readonly busy = signal(false);
  readonly error = signal('');
  amount: number | null = null;
  asOf = '';
  lifetime: number | null = null;

  edit(r: ContributionRoom): void {
    this.amount = r.start;
    this.asOf = r.asOf ?? `${new Date().getFullYear()}-01-01`;
    this.lifetime = r.savedLifetime;
    this.editing.set(r.type);
  }

  save(type: RoomType): void {
    this.busy.set(true);
    this.error.set('');
    this.api.saveRoom(type, Number(this.amount), this.asOf, type === 'fhsa' && this.lifetime !== null ? Number(this.lifetime) : null).subscribe({
      next: (r) => this.done(r),
      error: (e: Error) => this.fail(e),
    });
  }

  clear(type: RoomType): void {
    if (!confirm('Forget the saved room figure for this account type?')) return;
    this.busy.set(true);
    this.api.deleteRoom(type).subscribe({ next: (r) => this.done(r), error: (e: Error) => this.fail(e) });
  }

  private done(r: ContributionRoom[]): void {
    this.busy.set(false);
    this.editing.set(null);
    this.changed.emit(r);
  }

  private fail(e: Error): void {
    this.busy.set(false);
    this.error.set(e.message);
  }
}
