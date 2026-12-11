import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { money, pct } from '../../portfolios/money';
import { MarketApiService } from '../market-api.service';
import { MarketNavComponent } from '../market-nav.component';
import { MarketOverview, OverviewRow, Region, ReturnWindow, SparkPoint } from '../market.models';
import { SparklineComponent } from '../sparkline.component';

type RegionFilter = 'all' | Region;
type SortKey = 'ticker' | 'sector' | ReturnWindow | 'fromHigh';

const MOVERS = 6;
const NEAR = 0.01;              // within 1% of the 52-week high or low

export const WINDOWS: { key: ReturnWindow; label: string; long: string }[] = [
  { key: '1d', label: '1D', long: 'on the day' },
  { key: '1w', label: '1W', long: 'over a week' },
  { key: '1m', label: '1M', long: 'over a month' },
  { key: '3m', label: '3M', long: 'over 3 months' },
  { key: 'ytd', label: 'YTD', long: 'this year' },
  { key: '1y', label: '1Y', long: 'over a year' },
];

interface SectorLine {
  key: string;
  label: string;
  us: { ticker: string; value: number | null } | null;
  ca: { ticker: string; value: number | null } | null;
  up: number;
  total: number;
}

/**
 * Market overview: the indexes, how each sector moved in the US and Canada, the biggest movers
 * among large companies, and every stock in the overview, for a chosen period.
 */
@Component({
  selector: 'app-market-overview',
  imports: [DatePipe, FormsModule, RouterLink, MarketNavComponent, SparklineComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './overview.component.html',
  styleUrl: './overview.component.css',
})
export class MarketOverviewComponent implements OnInit {
  private readonly api = inject(MarketApiService);

  readonly windows = WINDOWS;
  readonly money = money;
  readonly pct = pct;

  readonly data = signal<MarketOverview | null>(null);
  readonly loading = signal(true);
  readonly refreshing = signal(false);
  readonly error = signal('');
  readonly windowKey = signal<ReturnWindow>('1d');
  readonly region = signal<RegionFilter>('all');
  readonly sectorFilter = signal('');
  readonly sort = signal<{ key: SortKey; desc: boolean }>({ key: '1d', desc: true });

  readonly windowInfo = computed(() => WINDOWS.find((w) => w.key === this.windowKey())!);
  readonly sectorLabels = computed(() => new Map((this.data()?.sectors ?? []).map((s) => [s.key, s.label])));
  readonly rows = computed(() => this.data()?.rows ?? []);
  readonly byTicker = computed(() => new Map(this.rows().map((r) => [r.ticker, r])));
  readonly sparks = computed(() => {
    const out = new Map<string, SparkPoint[]>();
    for (const r of this.rows()) out.set(r.ticker, r.spark.map((close) => ({ date: '', close })));
    return out;
  });

  readonly indexes = computed(() => this.rows().filter((r) => r.kind === 'index'));
  private readonly inRegion = (r: OverviewRow) => this.region() === 'all' || r.region === this.region();
  readonly stocks = computed(() => this.rows().filter((r) => r.kind === 'stock' && this.inRegion(r)));

  private readonly ret = (r: OverviewRow) => r.returns[this.windowKey()];

  readonly gainers = computed(() =>
    this.stocks().filter((r) => (this.ret(r) ?? 0) > 0).sort((a, b) => this.ret(b)! - this.ret(a)!).slice(0, MOVERS),
  );
  readonly losers = computed(() =>
    this.stocks().filter((r) => (this.ret(r) ?? 0) < 0).sort((a, b) => this.ret(a)! - this.ret(b)!).slice(0, MOVERS),
  );
  readonly breadth = computed(() => {
    const vals = this.stocks().map(this.ret).filter((v): v is number => v !== null);
    return { up: vals.filter((v) => v > 0).length, down: vals.filter((v) => v < 0).length, total: vals.length };
  });
  readonly nearHigh = computed(() => this.stocks().filter((r) => r.fromHigh !== null && r.fromHigh >= -NEAR));
  readonly nearLow = computed(() =>
    this.stocks().filter((r) => r.low52w !== null && r.lastClose <= r.low52w * (1 + NEAR)),
  );

  readonly sectorLines = computed<SectorLine[]>(() => {
    const d = this.data();
    if (!d) return [];
    const map = this.byTicker();
    const region = this.region();
    const fund = (t: string | null) => {
      if (!t) return null;
      const r = map.get(t);
      return { ticker: t, value: r ? this.ret(r) : null };
    };
    const lines = d.sectors.map((s) => {
      const members = this.stocks().filter((r) => r.sector === s.key && this.ret(r) !== null);
      return {
        key: s.key, label: s.label,
        us: region === 'CA' ? null : fund(s.us),
        ca: region === 'US' ? null : fund(s.ca),
        up: members.filter((r) => this.ret(r)! > 0).length,
        total: members.length,
      };
    });
    const lead = (l: SectorLine) => (region === 'CA' ? l.ca?.value : l.us?.value ?? l.ca?.value) ?? -Infinity;
    return lines.filter((l) => l.us || l.ca).sort((a, b) => lead(b) - lead(a));
  });

  /** Half-width of the sector chart's scale: the largest move shown, at least 1%. */
  readonly sectorScale = computed(() => {
    const vals = this.sectorLines().flatMap((l) => [l.us?.value, l.ca?.value]).filter((v): v is number => v != null);
    return Math.max(0.01, ...vals.map(Math.abs));
  });

  readonly tableRows = computed(() => {
    const { key, desc } = this.sort();
    const sector = this.sectorFilter();
    const labels = this.sectorLabels();
    const value = (r: OverviewRow): string | number | null => {
      switch (key) {
        case 'ticker': return r.ticker;
        case 'sector': return labels.get(r.sector ?? '') ?? '';
        case 'fromHigh': return r.fromHigh;
        default: return r.returns[key];
      }
    };
    const rows = this.stocks().filter((r) => !sector || r.sector === sector);
    return [...rows].sort((a, b) => {
      const va = value(a), vb = value(b);
      if (va === null) return 1;
      if (vb === null) return -1;
      const c = typeof va === 'string' ? va.localeCompare(vb as string) : va - (vb as number);
      return desc ? -c : c;
    });
  });

  ngOnInit(): void {
    this.api.overview().subscribe({
      next: (d) => {
        this.data.set(d);
        this.loading.set(false);
        if (d.due) this.refresh();
      },
      error: (e: Error) => {
        this.loading.set(false);
        this.error.set(e.message);
      },
    });
  }

  refresh(): void {
    this.refreshing.set(true);
    this.error.set('');
    this.api.refreshOverview().subscribe({
      next: (d) => {
        this.refreshing.set(false);
        this.data.set(d);
        if (d.failed?.length) {
          this.error.set(`Couldn't fetch ${d.failed.length} of the overview's tickers (${d.failed.slice(0, 5).map((f) => f.ticker).join(', ')}${d.failed.length > 5 ? '…' : ''}). Their saved prices are shown.`);
        }
      },
      error: (e: Error) => {
        this.refreshing.set(false);
        this.error.set(e.message);
      },
    });
  }

  /** Changes the period, and sorts the table by it unless it's sorted by name or sector. */
  setWindow(key: ReturnWindow): void {
    this.windowKey.set(key);
    const s = this.sort();
    if (s.key !== 'ticker' && s.key !== 'sector' && s.key !== 'fromHigh') this.sort.set({ key, desc: s.desc });
  }

  setSort(key: SortKey): void {
    const s = this.sort();
    this.sort.set({ key, desc: s.key === key ? !s.desc : key !== 'ticker' && key !== 'sector' });
  }

  ariaSort(key: SortKey): string | null {
    const s = this.sort();
    return s.key === key ? (s.desc ? 'descending' : 'ascending') : null;
  }

  sectorLabel(key: string | null): string {
    return key ? this.sectorLabels().get(key) ?? '' : '';
  }

  /** Left offset and width (in %) of a bar drawn from the middle of the sector chart. */
  bar(value: number | null): { left: number; width: number } | null {
    if (value === null) return null;
    const w = (Math.abs(value) / this.sectorScale()) * 50;
    return { left: value >= 0 ? 50 : 50 - w, width: Math.max(w, 0.6) };
  }

  sparkOf(ticker: string): SparkPoint[] {
    return this.sparks().get(ticker) ?? [];
  }

  returnOf(r: OverviewRow): number | null {
    return this.ret(r);
  }
}
