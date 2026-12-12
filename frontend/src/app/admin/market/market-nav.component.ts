import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink, RouterLinkActive } from '@angular/router';

const TICKER_RE = /^[A-Za-z0-9.\-^=]{1,15}$/;

/** Tabs across the market pages, and a box to open any stock's page by its ticker. */
@Component({
  selector: 'app-market-nav',
  imports: [FormsModule, RouterLink, RouterLinkActive],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <nav class="mnav" aria-label="Market pages">
      <div class="tabs">
        <a routerLink="/admin/market" routerLinkActive="on" [routerLinkActiveOptions]="{ exact: true }" ariaCurrentWhenActive="page">Watchlist</a>
        <a routerLink="/admin/market/overview" routerLinkActive="on" ariaCurrentWhenActive="page">Overview</a>
        <a routerLink="/admin/market/screener" routerLinkActive="on" ariaCurrentWhenActive="page">Screener</a>
      </div>
      <form class="lookup" role="search" (ngSubmit)="go()">
        <label for="mnav-ticker" class="sr-only">Open a stock by ticker</label>
        <input id="mnav-ticker" name="ticker" placeholder="Open a stock, e.g. RY.TO" maxlength="15" autocomplete="off"
               [ngModel]="ticker()" (ngModelChange)="ticker.set($event.toUpperCase())" />
        <button class="btn line sm" type="submit" [disabled]="!valid()">Open</button>
      </form>
    </nav>
  `,
  styles: `
    .mnav { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 18px; }
    .tabs { display: flex; gap: 4px; border-bottom: 1px solid var(--line); }
    .tabs a { padding: 8px 14px; color: var(--soft); text-decoration: none; font-weight: 600; border-bottom: 2px solid transparent; margin-bottom: -1px; }
    .tabs a:hover { color: var(--ink); }
    .tabs a.on { color: var(--ink); border-bottom-color: var(--link); }
    .lookup { display: flex; gap: 8px; align-items: center; }
    .lookup input { width: 220px; min-width: 0; }
    .lookup input:not(:placeholder-shown) { text-transform: uppercase; }
  `,
})
export class MarketNavComponent {
  private readonly router = inject(Router);
  readonly ticker = signal('');

  valid(): boolean {
    return TICKER_RE.test(this.ticker().trim());
  }

  go(): void {
    const t = this.ticker().trim().toUpperCase();
    if (!TICKER_RE.test(t)) return;
    this.ticker.set('');
    this.router.navigate(['/admin/market/stock', t]);
  }
}
