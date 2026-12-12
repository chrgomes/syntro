import { ChangeDetectionStrategy, Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { MarketApiService } from '../market/market-api.service';
import { MarketNavComponent } from '../market/market-nav.component';
import { money, pct } from '../portfolios/money';
import { ToolsApiService } from './tools-api.service';
import { Preset, SavedScreen, ScreenFilters, ScreenRow, Screener, SortKey } from './tools.models';

/** Numeric filters: shown in percent where the value is a fraction. */
interface Field { key: keyof ScreenFilters; label: string; pct: boolean; min: boolean; }
const FIELDS: Field[] = [
  { key: 'scoreMin', label: 'Score at least', pct: false, min: true },
  { key: 'rsiMin', label: 'RSI at least', pct: false, min: true },
  { key: 'rsiMax', label: 'RSI at most', pct: false, min: false },
  { key: 'r1mMax', label: '1-month return at most (%)', pct: true, min: false },
  { key: 'r1yMin', label: '1-year return at least (%)', pct: true, min: true },
  { key: 'fromHighMin', label: 'Within % of the 52-week high', pct: true, min: true },
  { key: 'volMax', label: 'Volatility at most (% a year)', pct: true, min: false },
  { key: 'drawdownMin', label: 'Worst 1-year fall at most (%)', pct: true, min: true },
];
const FACT: Record<string, (r: ScreenRow) => number | null> = {
  scoreMin: (r) => r.score, rsiMin: (r) => r.rsi, rsiMax: (r) => r.rsi, r1mMax: (r) => r.r1m, r1yMin: (r) => r.r1y,
  fromHighMin: (r) => r.fromHigh, volMax: (r) => r.vol, drawdownMin: (r) => r.drawdown,
};
/** Sorted low to high unless reversed: lower is the interesting end. */
const ASCENDING: SortKey[] = ['rsi', 'vol', 'r1m', 'ticker'];

/** Every stock and fund the app tracks, filtered by returns, risk, technicals and the opportunity score. */
@Component({
  selector: 'app-screener',
  imports: [FormsModule, RouterLink, MarketNavComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'chart-theme' },
  templateUrl: './screener.component.html',
  styleUrl: './screener.component.css',
})
export class ScreenerComponent implements OnInit {
  private readonly api = inject(ToolsApiService);
  private readonly market = inject(MarketApiService);

  readonly data = signal<Screener | null>(null);
  readonly loading = signal(true);
  readonly refreshing = signal(false);
  readonly error = signal('');
  readonly message = signal('');
  readonly filters = signal<ScreenFilters>({});
  readonly sort = signal<SortKey>('score');
  readonly desc = signal(true);
  readonly active = signal<string | null>(null);        // preset key or saved id
  readonly saveName = signal('');
  readonly adding = signal<string | null>(null);
  readonly fields = FIELDS;
  readonly money = money;
  readonly pct = pct;

  readonly rows = computed(() => {
    const d = this.data();
    if (!d) return [];
    const f = this.filters();
    const out = d.rows.filter((r) => this.passes(r, f));
    const key = this.sort();
    const sign = this.desc() ? -1 : 1;
    return out.sort((a, b) => {
      if (key === 'ticker') return sign * a.ticker.localeCompare(b.ticker);
      const x = a[key], y = b[key];
      if (x === null && y === null) return a.ticker.localeCompare(b.ticker);
      if (x === null) return 1;
      if (y === null) return -1;
      return sign * ((x as number) - (y as number)) || a.ticker.localeCompare(b.ticker);
    });
  });

  readonly activeCount = computed(() => Object.values(this.filters()).filter((v) => v !== undefined && v !== null && v !== '' && v !== false).length);

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.api.screener().subscribe({
      next: (d) => { this.loading.set(false); this.error.set(''); this.data.set(d); },
      error: (e: Error) => { this.loading.set(false); this.error.set(e.message); },
    });
  }

  passes(r: ScreenRow, f: ScreenFilters): boolean {
    for (const [k, v] of Object.entries(f)) {
      if (v === undefined || v === null || v === '') continue;
      if (k === 'above200') { if (v && !(r.vs200 !== null && r.vs200 > 0)) return false; continue; }
      if (k === 'sector') { if (r.sector !== v) return false; continue; }
      if (k === 'region') { if (r.region !== v) return false; continue; }
      if (k === 'scope') {
        if (v === 'held' && !r.held.length) return false;
        if (v === 'watched' && !r.watched) return false;
        if (v === 'new' && (r.held.length || r.watched)) return false;
        continue;
      }
      const fact = FACT[k]?.(r);
      if (fact === undefined) continue;
      if (fact === null) return false;
      const isMin = k.endsWith('Min');
      if (isMin ? fact < (v as number) : fact > (v as number)) return false;
    }
    return true;
  }

  /** The value shown in a field: percent for fractions. */
  shown(f: Field): number | null {
    const v = this.filters()[f.key];
    if (typeof v !== 'number') return null;
    return f.pct ? Math.round(v * 1000) / 10 : v;
  }

  setField(f: Field, raw: number | string | null): void {
    const n = raw === null || raw === '' ? null : Number(raw);
    this.patch({ [f.key]: n === null || Number.isNaN(n) ? undefined : f.pct ? n / 100 : n });
  }

  patch(p: ScreenFilters): void {
    const next = { ...this.filters(), ...p };
    for (const k of Object.keys(next) as (keyof ScreenFilters)[]) {
      if (next[k] === undefined || next[k] === null || next[k] === '' || next[k] === false) delete next[k];
    }
    this.filters.set(next);
    this.active.set(null);
  }

  usePreset(p: Preset): void {
    this.filters.set({ ...p.filters });
    this.sort.set(p.sort);
    this.desc.set(!ASCENDING.includes(p.sort));
    this.active.set(p.key);
  }

  useSaved(s: SavedScreen): void {
    this.filters.set({ ...s.filters });
    this.sort.set(s.sort ?? 'score');
    this.desc.set(s.desc);
    this.active.set(`saved-${s.id}`);
    this.saveName.set(s.name);
  }

  clear(): void {
    this.filters.set({});
    this.active.set(null);
  }

  sortBy(k: SortKey): void {
    if (this.sort() === k) this.desc.set(!this.desc());
    else { this.sort.set(k); this.desc.set(!ASCENDING.includes(k)); }
  }

  ariaSort(k: SortKey): 'ascending' | 'descending' | null {
    return this.sort() === k ? (this.desc() ? 'descending' : 'ascending') : null;
  }

  save(): void {
    const name = this.saveName().trim();
    if (!name) return;
    this.api.saveScreen(name, this.filters(), this.sort(), this.desc()).subscribe({
      next: (s) => {
        const d = this.data();
        if (d) this.data.set({ ...d, saved: [...d.saved.filter((x) => x.id !== s.id), s].sort((a, b) => a.name.localeCompare(b.name)) });
        this.active.set(`saved-${s.id}`);
        this.message.set(`Saved “${s.name}”.`);
      },
      error: (e: Error) => this.error.set(e.message),
    });
  }

  remove(s: SavedScreen): void {
    if (!confirm(`Delete the saved screen “${s.name}”?`)) return;
    this.api.deleteScreen(s.id).subscribe({
      next: () => {
        const d = this.data();
        if (d) this.data.set({ ...d, saved: d.saved.filter((x) => x.id !== s.id) });
        if (this.active() === `saved-${s.id}`) this.active.set(null);
      },
      error: (e: Error) => this.error.set(e.message),
    });
  }

  watch(r: ScreenRow): void {
    this.adding.set(r.ticker);
    this.market.add(r.ticker, '').subscribe({
      next: () => {
        this.adding.set(null);
        const d = this.data();
        if (d) this.data.set({ ...d, rows: d.rows.map((x) => (x.ticker === r.ticker ? { ...x, watched: true } : x)) });
        this.message.set(`Added ${r.ticker} to the watchlist.`);
      },
      error: (e: Error) => { this.adding.set(null); this.error.set(e.message); },
    });
  }

  refresh(): void {
    this.refreshing.set(true);
    this.market.refreshOverview().subscribe({
      next: () => { this.refreshing.set(false); this.load(); },
      error: (e: Error) => { this.refreshing.set(false); this.error.set(e.message); },
    });
  }

  sectorLabel(key: string | null): string {
    if (!key) return '';
    return this.data()?.sectors.find((s) => s.key === key)?.label ?? key;
  }
}
