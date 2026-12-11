import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { money, pct } from './money';
import { PortfolioApiService } from './portfolio-api.service';
import { Currency, PortfolioRisk, PositionSize } from './portfolio.models';

/**
 * A portfolio's risk: value at risk, where the risk comes from, stress tests and shocks, and a
 * position-size calculator for the next buy.
 */
@Component({
  selector: 'app-portfolio-risk',
  imports: [DatePipe, FormsModule, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './portfolio-risk.component.html',
  styleUrl: './portfolio-risk.component.css',
})
export class PortfolioRiskComponent {
  private readonly api = inject(PortfolioApiService);

  readonly portfolioId = input.required<number>();
  readonly base = input.required<Currency>();
  readonly paper = input(false);
  /** Changes when the ledger does, to reload. */
  readonly stamp = input(0);
  /** A sized buy to put in the trade form (paper portfolios). */
  readonly useSize = output<{ ticker: string; quantity: number }>();

  readonly money = money;
  readonly Math = Math;
  readonly pct = pct;

  readonly risk = signal<PortfolioRisk | null>(null);
  readonly loading = signal(false);
  readonly error = signal('');
  readonly level = signal<'95' | '99'>('95');
  readonly open = signal<string | null>(null);

  readonly v = computed(() => this.risk()?.var?.[this.level()] ?? null);
  readonly maxShare = computed(() => Math.max(0.0001, ...(this.risk()?.contributions ?? []).map((c) => c.riskShare ?? 0)));
  readonly worstStress = computed(() =>
    (this.risk()?.stress ?? []).filter((s) => s.change !== null).sort((a, b) => a.change! - b.change!)[0] ?? null,
  );
  readonly maxStress = computed(() => Math.max(0.01, ...(this.risk()?.stress ?? []).map((s) => Math.abs(s.change ?? 0))));

  // sizing
  sizeTicker = '';
  riskPct = 1;
  maxPct = 20;
  atrMult = 2;
  entry: number | null = null;
  stop: number | null = null;
  readonly sizing = signal(false);
  readonly sized = signal<PositionSize | null>(null);
  readonly sizeError = signal('');

  constructor() {
    effect(() => {
      const id = this.portfolioId();
      this.stamp();
      untracked(() => this.load(id));
    });
  }

  load(id = this.portfolioId()): void {
    this.loading.set(true);
    this.error.set('');
    this.api.risk(id).subscribe({
      next: (r) => {
        this.loading.set(false);
        this.risk.set(r);
      },
      error: (e: Error) => {
        this.loading.set(false);
        this.error.set(e.message);
      },
    });
  }

  toggle(key: string): void {
    this.open.set(this.open() === key ? null : key);
  }

  size(): void {
    const ticker = this.sizeTicker.trim().toUpperCase();
    if (!ticker) return;
    this.sizing.set(true);
    this.sizeError.set('');
    this.api.size(this.portfolioId(), { ticker, riskPct: this.riskPct, maxPct: this.maxPct, atrMult: this.atrMult, entry: this.entry, stop: this.stop }).subscribe({
      next: (s) => {
        this.sizing.set(false);
        this.sized.set(s);
      },
      error: (e: Error) => {
        this.sizing.set(false);
        this.sized.set(null);
        this.sizeError.set(e.message);
      },
    });
  }

  limitText(s: PositionSize): string {
    switch (s.limitedBy) {
      case 'cap': return `capped at ${s.maxPct}% of the portfolio (the risk budget alone allows ${s.byRisk.toLocaleString('en-CA')})`;
      case 'cash': return `limited by the cash on hand (the risk budget allows ${s.byRisk.toLocaleString('en-CA')})`;
      default: return `set by the risk budget`;
    }
  }

  /** Left offset and width (%) of a bar drawn from the middle, for a stress change. */
  bar(change: number | null): { left: number; width: number } | null {
    if (change === null) return null;
    const w = (Math.abs(change) / this.maxStress()) * 50;
    return { left: change >= 0 ? 50 : 50 - w, width: Math.max(w, 0.6) };
  }
}
