import { ChangeDetectionStrategy, Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { money, quantity } from '../portfolios/money';
import { ToolsApiService } from './tools-api.service';
import { Calendar, CalendarEvent, CalendarSettings } from './tools.models';

type Show = 'all' | 'earnings' | 'exDividend';

/** Earnings and ex-dividend dates ahead for held and watched stocks, and reminder settings. */
@Component({
  selector: 'app-calendar',
  imports: [FormsModule, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'chart-theme' },
  templateUrl: './calendar.component.html',
  styleUrl: './calendar.component.css',
})
export class CalendarComponent implements OnInit {
  private readonly api = inject(ToolsApiService);

  readonly data = signal<Calendar | null>(null);
  readonly loading = signal(true);
  readonly error = signal('');
  readonly days = signal(60);
  readonly show = signal<Show>('all');
  readonly heldOnly = signal(false);
  readonly settings = signal<CalendarSettings>({ remindDays: 0, remindWatchlist: false });
  readonly saving = signal(false);
  readonly saved = signal('');
  readonly money = money;
  readonly quantity = quantity;
  readonly today = new Date().toISOString().slice(0, 10);

  /** Events by day, filtered. */
  readonly groups = computed(() => {
    const d = this.data();
    if (!d) return [];
    const out: { day: string; events: CalendarEvent[] }[] = [];
    for (const e of d.events) {
      if (this.show() !== 'all' && e.kind !== this.show()) continue;
      if (this.heldOnly() && !e.held.length) continue;
      const last = out.at(-1);
      if (last && last.day === e.day) last.events.push(e);
      else out.push({ day: e.day, events: [e] });
    }
    return out;
  });

  readonly counts = computed(() => {
    const ev = this.data()?.events ?? [];
    const held = ev.filter((e) => e.held.length);
    return {
      earnings: held.filter((e) => e.kind === 'earnings').length,
      dividends: held.filter((e) => e.kind === 'exDividend').length,
      income: (['CAD', 'USD'] as const)
        .map((c) => ({ currency: c, amount: held.filter((e) => e.kind === 'exDividend' && e.currency === c).reduce((s, e) => s + (e.amount ?? 0), 0) }))
        .filter((x) => x.amount > 0),
    };
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.api.calendar(this.days()).subscribe({
      next: (d) => {
        this.loading.set(false);
        this.error.set('');
        this.data.set(d);
        this.settings.set({ ...d.settings });
      },
      error: (e: Error) => { this.loading.set(false); this.error.set(e.message); },
    });
  }

  setDays(n: number): void { this.days.set(Number(n)); this.load(); }

  patchSettings(p: Partial<CalendarSettings>): void {
    this.settings.set({ ...this.settings(), ...p });
    this.saved.set('');
  }

  saveSettings(): void {
    this.saving.set(true);
    this.api.saveCalendarSettings(this.settings()).subscribe({
      next: (s) => {
        this.saving.set(false);
        this.settings.set(s);
        this.saved.set(s.remindDays ? 'Saved. Reminders arrive with the alert notifications.' : 'Saved. Reminders are off.');
      },
      error: (e: Error) => { this.saving.set(false); this.error.set(e.message); },
    });
  }

  /** "Tue Dec 15" and how far off. */
  dayLabel(iso: string): string {
    const d = new Date(`${iso}T12:00:00`);
    return d.toLocaleDateString('en-CA', { weekday: 'short', month: 'short', day: 'numeric' });
  }

  until(iso: string): string {
    const n = Math.round((new Date(`${iso}T12:00:00`).getTime() - new Date(`${this.today}T12:00:00`).getTime()) / 86_400_000);
    return n === 0 ? 'today' : n === 1 ? 'tomorrow' : `in ${n} days`;
  }

  heldNames(e: CalendarEvent): string {
    return e.held.map((h) => h.name).join(', ');
  }
}
