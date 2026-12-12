import { ChangeDetectionStrategy, Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { money, pct, quantity } from '../money';
import { PortfolioApiService } from '../portfolio-api.service';
import { Currency, Journal, JournalGroup, JournalTrade, TradeSnapshot } from '../portfolio.models';

type Status = 'all' | 'open' | 'closed';

const CONF_LABEL: Record<number, string> = { 1: '1 · a hunch', 2: '2 · low', 3: '3 · medium', 4: '4 · high', 5: '5 · very high' };
const AGREE_LABEL = { agreed: 'Score or forecast in favour', against: 'Score or forecast against', none: 'Neither on record' };

/**
 * The trade journal: every trade (a buy into a stock until it's all sold) with its notes, result in
 * R and against its plan, and what works across them: by setup, confidence, plan and the tools.
 */
@Component({
  selector: 'app-journal',
  imports: [FormsModule, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './journal.component.html',
  styleUrl: './journal.component.css',
})
export class JournalComponent implements OnInit {
  private readonly api = inject(PortfolioApiService);

  readonly data = signal<Journal | null>(null);
  readonly loading = signal(true);
  readonly downloading = signal(false);
  readonly error = signal('');
  readonly portfolioId = signal<number | null>(null);
  readonly status = signal<Status>('all');
  readonly setup = signal<string | null>(null);
  readonly search = signal('');
  readonly expanded = signal<Set<string>>(new Set());

  readonly money = money;
  readonly pct = pct;
  readonly quantity = quantity;
  readonly confLabel = CONF_LABEL;
  readonly agreeLabel = AGREE_LABEL;
  readonly statuses: { key: Status; label: string }[] = [{ key: 'all', label: 'All' }, { key: 'open', label: 'Open' }, { key: 'closed', label: 'Closed' }];

  readonly trades = computed(() => {
    const d = this.data();
    if (!d) return [];
    const q = this.search().trim().toUpperCase();
    const st = this.status();
    const setup = this.setup();
    return d.trades.filter((t) => (st === 'all' || (st === 'open') === t.open)
      && (setup === null || t.setup === setup) && (!q || t.ticker.includes(q)));
  });
  readonly o = computed(() => this.data()?.stats.overall ?? null);

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.error.set('');
    this.api.journal(this.portfolioId()).subscribe({
      next: (d) => {
        this.data.set(d);
        this.loading.set(false);
      },
      error: (e: Error) => {
        this.error.set(e.message);
        this.loading.set(false);
      },
    });
  }

  setPortfolio(id: number | null): void {
    this.portfolioId.set(id);
    this.setup.set(null);
    this.load();
  }

  key(t: JournalTrade): string {
    return `${t.portfolioId}:${t.ticker}:${t.opened}`;
  }

  toggle(t: JournalTrade): void {
    const k = this.key(t);
    const s = new Set(this.expanded());
    if (s.has(k)) s.delete(k);
    else s.add(k);
    this.expanded.set(s);
  }

  download(): void {
    this.downloading.set(true);
    this.api.journalCsv(this.portfolioId()).subscribe({
      next: (blob) => {
        this.downloading.set(false);
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'trade-journal.csv';
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      },
      error: (e: Error) => {
        this.downloading.set(false);
        this.error.set(e.message);
      },
    });
  }

  r(v: number | null | undefined): string {
    return v === null || v === undefined ? '–' : `${v > 0 ? '+' : ''}${v.toFixed(1)}R`;
  }

  rate(g: JournalGroup): string {
    return g.winRate === null ? '–' : `${pct(g.winRate, false, 0)} (${g.wins}/${g.trades})`;
  }

  round(v: number): number {
    return Math.round(v);
  }

  cad(v: number): string {
    return money(v, 'CAD', true);
  }

  snapshotText(s: TradeSnapshot, c: Currency): string {
    const parts: string[] = [];
    if (s.close !== null) parts.push(`close ${money(s.close, c)}`);
    if (s.rsi !== null) parts.push(`RSI ${Math.round(s.rsi)}`);
    if (s.trend) parts.push(s.trend === 'up' ? 'above its 50- and 200-day averages' : s.trend === 'down' ? 'below both averages' : 'between its averages');
    if (s.score !== null) parts.push(`opportunity score ${Math.round(s.score)}`);
    if (s.forecast) parts.push(`forecast ${s.forecast.direction} (${Math.round(s.forecast.confidence * 100)}%)`);
    return parts.join(' · ') || 'no saved prices then';
  }

  planDetail(t: JournalTrade): string {
    const c = t.currency;
    const bits: string[] = [];
    if (t.stop !== null) bits.push(`stop ${money(t.stop, c)}${t.stopDay ? `, closed below it ${t.stopDay}` : ''}`);
    if (t.target !== null) bits.push(`target ${money(t.target, c)}${t.targetDay ? `, reached ${t.targetDay}` : ''}`);
    return bits.join(' · ');
  }
}
