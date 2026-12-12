import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { ContributionRoomComponent } from '../contribution-room.component';
import { IncomeViewComponent } from '../income-view.component';
import { money, pct, quantity } from '../money';
import { PortfolioApiService } from '../portfolio-api.service';
import { PortfolioChartComponent } from '../portfolio-chart.component';
import { ContributionRoom, Currency, Overview } from '../portfolio.models';

/** Every tracked portfolio added up in one currency: net worth, accounts, holdings, income and contribution room. */
@Component({
  selector: 'app-portfolios-overview',
  imports: [FormsModule, RouterLink, ContributionRoomComponent, IncomeViewComponent, PortfolioChartComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'chart-theme' },
  templateUrl: './overview.component.html',
  styleUrl: './overview.component.css',
})
export class PortfoliosOverviewComponent implements OnInit {
  private readonly api = inject(PortfolioApiService);

  readonly data = signal<Overview | null>(null);
  readonly loading = signal(true);
  readonly error = signal('');
  readonly currency = signal<Currency>('CAD');
  readonly includePaper = signal(false);
  readonly money = money;
  readonly pct = pct;
  readonly quantity = quantity;

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.error.set('');
    this.api.overview(this.currency(), this.includePaper()).subscribe({
      next: (d) => {
        this.loading.set(false);
        this.data.set(d);
      },
      error: (e: Error) => {
        this.loading.set(false);
        this.error.set(e.message);
      },
    });
  }

  setCurrency(c: Currency): void { this.currency.set(c); this.load(); }
  setPaper(v: boolean): void { this.includePaper.set(v); this.load(); }

  onRoom(r: ContributionRoom[]): void {
    const d = this.data();
    if (d) this.data.set({ ...d, room: r });
  }
}
