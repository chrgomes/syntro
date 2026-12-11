import { DatePipe, DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { money, pct } from '../portfolios/money';
import { AlertsApiService } from './alerts-api.service';
import { AlertKind, AppNotification, CheckerStatus, NewAlert, PriceAlert } from './alerts.models';

const CAD_SUFFIXES = ['.TO', '.V', '.NE', '.CN'];

/** Price alerts, the notifications they (and paper orders) raise, and the background checker. */
@Component({
  selector: 'app-alerts',
  imports: [DatePipe, DecimalPipe, FormsModule, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './alerts.component.html',
  styleUrl: './alerts.component.css',
})
export class AlertsComponent implements OnInit {
  private readonly api = inject(AlertsApiService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);

  readonly pct = pct;
  readonly kinds: { key: AlertKind; label: string }[] = [
    { key: 'above', label: 'Price rises above' },
    { key: 'below', label: 'Price falls below' },
    { key: 'move', label: 'Moves in a day by (%)' },
  ];

  readonly alerts = signal<PriceAlert[]>([]);
  readonly notes = signal<AppNotification[]>([]);
  readonly status = signal<CheckerStatus | null>(null);
  readonly loading = signal(true);
  readonly checking = signal(false);
  readonly saving = signal(false);
  readonly error = signal('');
  readonly message = signal('');
  readonly formError = signal('');
  readonly unread = this.api.unread;

  readonly activeCount = computed(() => this.alerts().filter((a) => a.active).length);

  draft: Omit<NewAlert, 'threshold'> & { threshold: number | null } = { ticker: '', kind: 'above', threshold: null, repeat: false, note: '' };

  ngOnInit(): void {
    const t = this.route.snapshot.queryParamMap.get('ticker');
    if (t) this.draft.ticker = t.toUpperCase();
    this.load();
  }

  load(): void {
    this.api.alerts().subscribe({
      next: (a) => {
        this.alerts.set(a);
        this.loading.set(false);
      },
      error: (e: Error) => {
        this.loading.set(false);
        this.error.set(e.message);
      },
    });
    this.api.notifications(50).subscribe({ next: (r) => this.notes.set(r.items), error: () => {} });
    this.api.status().subscribe({ next: (s) => this.status.set(s), error: () => {} });
  }

  create(): void {
    const ticker = this.draft.ticker.trim().toUpperCase();
    const threshold = this.draft.threshold;
    if (!ticker || threshold === null || !(threshold > 0)) return;
    this.saving.set(true);
    this.formError.set('');
    this.message.set('');
    this.api.create({ ...this.draft, ticker, threshold, note: this.draft.note.trim() }).subscribe({
      next: (a) => {
        this.saving.set(false);
        this.alerts.update((list) => [a, ...list]);
        let msg = `Alert set: ${this.condition(a)}.`;
        if (!a.armed) msg += ` It's already ${a.kind} that, so it fires the next time the price crosses it.`;
        this.message.set(msg);
        this.draft = { ticker: '', kind: this.draft.kind, threshold: null, repeat: false, note: '' };
      },
      error: (e: Error) => {
        this.saving.set(false);
        this.formError.set(e.message);
      },
    });
  }

  toggle(a: PriceAlert): void {
    this.api.update(a.id, { active: !a.active }).subscribe({
      next: (u) => this.alerts.update((list) => list.map((x) => (x.id === u.id ? u : x))),
      error: (e: Error) => this.error.set(e.message),
    });
  }

  remove(a: PriceAlert): void {
    if (!confirm(`Delete the alert for ${a.ticker} ${this.condition(a)}?`)) return;
    this.api.remove(a.id).subscribe({
      next: () => this.alerts.update((list) => list.filter((x) => x.id !== a.id)),
      error: (e: Error) => this.error.set(e.message),
    });
  }

  checkNow(): void {
    this.checking.set(true);
    this.error.set('');
    this.api.check().subscribe({
      next: (r) => {
        this.checking.set(false);
        const parts = [`Checked ${r.alerts} alert${r.alerts === 1 ? '' : 's'} and ${r.orders} order${r.orders === 1 ? '' : 's'}`];
        if (r.fired) parts.push(`${r.fired} alert${r.fired === 1 ? '' : 's'} fired`);
        if (r.filled) parts.push(`${r.filled} order${r.filled === 1 ? '' : 's'} filled`);
        if (r.rejected) parts.push(`${r.rejected} rejected`);
        if (r.expired) parts.push(`${r.expired} expired`);
        if (!r.fired && !r.filled && !r.rejected && !r.expired) parts.push('nothing triggered');
        this.message.set(parts.join(' · ') + '.');
        if (r.failed.length) this.error.set(`No live price for ${r.failed.map((f) => f.ticker).join(', ')}.`);
        this.load();
      },
      error: (e: Error) => {
        this.checking.set(false);
        this.error.set(e.message);
      },
    });
  }

  open(n: AppNotification): void {
    if (!n.read) this.api.markRead([n.id]).subscribe({ error: () => {} });
    if (n.link) this.router.navigateByUrl(n.link);
  }

  markAllRead(): void {
    this.api.markRead().subscribe({
      next: () => this.notes.update((list) => list.map((n) => ({ ...n, read: true }))),
      error: (e: Error) => this.error.set(e.message),
    });
  }

  currency(ticker: string): 'CAD' | 'USD' {
    return CAD_SUFFIXES.some((s) => ticker.endsWith(s)) ? 'CAD' : 'USD';
  }

  /** "above US$110.00", "below $48.00", "moves 3% or more in a day". */
  condition(a: { kind: AlertKind; threshold: number; ticker: string }): string {
    if (a.kind === 'move') return `moves ${a.threshold}% or more in a day`;
    return `${a.kind} ${money(a.threshold, this.currency(a.ticker))}`;
  }

  /** How far the price has to go to reach the level: "+4.2% to go". */
  distance(a: PriceAlert): string {
    if (a.kind === 'move' || a.lastPrice === null) return '';
    const d = a.threshold / a.lastPrice - 1;
    return `${d >= 0 ? '+' : ''}${(d * 100).toFixed(1)}% away`;
  }

  stateLabel(a: PriceAlert): string {
    if (!a.active) return a.timesTriggered && !a.repeat ? 'Fired, now off' : 'Off';
    if (!a.armed) return 'Waiting to re-arm';
    return 'Watching';
  }

  intervalText(s: CheckerStatus): string {
    const m = Math.round(s.interval / 60);
    return m >= 1 ? `every ${m} minute${m === 1 ? '' : 's'}` : `every ${s.interval} seconds`;
  }
}
