import { ChangeDetectionStrategy, Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { money, pct, quantity } from './money';
import { PortfolioApiService } from './portfolio-api.service';
import { TaxReport } from './portfolio.models';

/**
 * Capital gains for one calendar year across the tracked portfolios marked taxable, with the
 * adjusted cost base pooled across them in Canadian dollars, superficial losses, dividends, and a
 * CSV for the accountant.
 */
@Component({
  selector: 'app-tax-report',
  imports: [FormsModule, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './tax-report.component.html',
  styleUrl: './tax-report.component.css',
})
export class TaxReportComponent implements OnInit {
  private readonly api = inject(PortfolioApiService);

  /** Optional ?year= from a link. */
  readonly yearParam = input<string | undefined>(undefined, { alias: 'year' });

  readonly report = signal<TaxReport | null>(null);
  readonly loading = signal(true);
  readonly downloading = signal(false);
  readonly error = signal('');
  readonly year = signal(new Date().getFullYear());

  readonly money = money;
  readonly pct = pct;
  readonly quantity = quantity;

  readonly included = computed(() => (this.report()?.portfolios ?? []).filter((p) => p.taxable));
  readonly leftOut = computed(() => (this.report()?.portfolios ?? []).filter((p) => !p.taxable));
  readonly years = computed(() => {
    const ys = new Set(this.report()?.years ?? []);
    ys.add(this.year());
    ys.add(new Date().getFullYear());
    ys.add(new Date().getFullYear() - 1);
    return [...ys].sort((a, b) => b - a);
  });

  ngOnInit(): void {
    const y = Number(this.yearParam());
    if (y >= 1990 && y <= 2100) this.year.set(y);
    this.load();
  }

  setYear(y: number): void {
    this.year.set(Number(y));
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.error.set('');
    this.api.taxReport(this.year()).subscribe({
      next: (r) => {
        this.report.set(r);
        this.loading.set(false);
      },
      error: (e: Error) => {
        this.loading.set(false);
        this.error.set(e.message);
      },
    });
  }

  download(): void {
    this.downloading.set(true);
    this.api.taxCsv(this.year()).subscribe({
      next: (blob) => {
        this.downloading.set(false);
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `capital-gains-${this.year()}.csv`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      },
      error: (e: Error) => {
        this.downloading.set(false);
        this.error.set(e.message);
      },
    });
  }

  cad(v: number | null | undefined, signed = false): string {
    return money(v, 'CAD', signed);
  }
}
