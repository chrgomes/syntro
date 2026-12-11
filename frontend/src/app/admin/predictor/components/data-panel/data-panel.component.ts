import { ChangeDetectionStrategy, Component, computed, effect, input, output, signal, untracked } from '@angular/core';

import { HistoryPeriod } from '../../models';

export interface UploadRequest {
  stock: File;
  market: File | null;
}

export interface LiveRequest {
  ticker: string;
  market: string | null;
  period: HistoryPeriod;
}

/** Values to show in the live form, e.g. from a market dashboard link or an opened saved run. */
export interface LivePrefill {
  ticker: string;
  /** Market index ticker, or 'none'; leave out to keep the current choice. */
  market?: string;
}

export interface MarketOption {
  value: string;
  label: string;
}

/** Data source picker: live ticker from the backend's market APIs, or CSV upload. */
@Component({
  selector: 'app-data-panel',
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './data-panel.component.html',
  styleUrl: './data-panel.component.css',
})
export class DataPanelComponent {
  readonly loading = input(false);
  /** Pre-fills the live form (market dashboard links, opened saved runs). */
  readonly prefill = input<LivePrefill | null>(null);
  readonly runDemo = output<void>();
  readonly runUpload = output<UploadRequest>();
  readonly runLive = output<LiveRequest>();

  readonly mode = signal<'live' | 'upload'>('live');

  // Live mode
  readonly ticker = signal('AAPL');
  readonly market = signal('SPY');
  readonly period = signal<HistoryPeriod>('5y');
  readonly suggestions = ['AAPL', 'MSFT', 'NVDA', 'SHOP.TO', 'RY.TO'];
  private readonly presetMarkets: MarketOption[] = [
    { value: 'SPY', label: 'S&P 500 (SPY)' },
    { value: 'QQQ', label: 'Nasdaq 100 (QQQ)' },
    { value: '^GSPTSE', label: 'TSX Composite (^GSPTSE)' },
    { value: 'none', label: 'No market index' },
  ];
  /** The presets, plus the current market when it came from a saved run and isn't one of them. */
  readonly marketOptions = computed<MarketOption[]>(() => {
    const m = this.market();
    return this.presetMarkets.some((o) => o.value === m)
      ? this.presetMarkets
      : [{ value: m, label: m }, ...this.presetMarkets];
  });
  readonly periods: HistoryPeriod[] = ['3y', '5y', '10y'];

  constructor() {
    effect(() => {
      const p = this.prefill();
      const t = p?.ticker.trim().toUpperCase();
      if (!t) return;
      untracked(() => {
        this.mode.set('live');
        this.ticker.set(t);
        if (p?.market) this.market.set(p.market.trim().toUpperCase() === 'NONE' ? 'none' : p.market.trim().toUpperCase());
      });
    });
  }

  // Upload mode
  readonly stockFile = signal<File | null>(null);
  readonly marketFile = signal<File | null>(null);

  onTicker(event: Event): void {
    this.ticker.set((event.target as HTMLInputElement).value.toUpperCase().trim());
  }

  onSelect(event: Event, kind: 'market' | 'period'): void {
    const value = (event.target as HTMLSelectElement).value;
    if (kind === 'market') this.market.set(value);
    else this.period.set(value as HistoryPeriod);
  }

  pick(symbol: string): void {
    this.ticker.set(symbol);
    // Canadian stocks compare better against the TSX
    if (symbol.endsWith('.TO') && this.market() === 'SPY') this.market.set('^GSPTSE');
  }

  submitLive(): void {
    const ticker = this.ticker();
    if (!ticker || this.loading()) return;
    this.runLive.emit({
      ticker,
      market: this.market() === 'none' ? null : this.market(),
      period: this.period(),
    });
  }

  onFile(event: Event, kind: 'stock' | 'market'): void {
    const file = (event.target as HTMLInputElement).files?.[0] ?? null;
    (kind === 'stock' ? this.stockFile : this.marketFile).set(file);
  }

  clear(kind: 'stock' | 'market', inputEl: HTMLInputElement): void {
    inputEl.value = '';
    (kind === 'stock' ? this.stockFile : this.marketFile).set(null);
  }

  submitUpload(): void {
    const stock = this.stockFile();
    if (stock) {
      this.runUpload.emit({ stock, market: this.marketFile() });
    }
  }
}
