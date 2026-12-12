import { ChangeDetectionStrategy, Component, effect, inject, input, signal, untracked } from '@angular/core';

import { IncomeViewComponent } from './income-view.component';
import { PortfolioApiService } from './portfolio-api.service';
import { Income } from './portfolio.models';

/** One portfolio's dividend income, loaded again when its ledger changes. */
@Component({
  selector: 'app-portfolio-income',
  imports: [IncomeViewComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="block" aria-labelledby="inc-h">
      <h2 id="inc-h">Dividend income</h2>
      @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
      @if (data(); as d) { <app-income-view [data]="d" /> }
      @else if (loading()) { <p class="note" role="status">Loading dividends…</p> }
    </section>
  `,
  styles: `
    :host { display: block; }
    .block { margin-top: 28px; }
    h2 { font-size: 22px; font-weight: 600; margin: 0 0 10px; }
  `,
})
export class PortfolioIncomeComponent {
  readonly portfolioId = input.required<number>();
  readonly ledger = input.required<string>();

  private readonly api = inject(PortfolioApiService);
  readonly data = signal<Income | null>(null);
  readonly loading = signal(false);
  readonly error = signal('');

  constructor() {
    effect(() => {
      this.ledger();
      untracked(() => this.load());
    });
  }

  load(): void {
    this.loading.set(true);
    this.api.income(this.portfolioId()).subscribe({
      next: (d) => {
        this.loading.set(false);
        this.error.set('');
        this.data.set(d);
      },
      error: (e: Error) => {
        this.loading.set(false);
        this.error.set(e.message);
      },
    });
  }
}
