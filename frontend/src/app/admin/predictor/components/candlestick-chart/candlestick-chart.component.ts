import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  afterNextRender,
  computed,
  inject,
  input,
  signal,
} from '@angular/core';

import { CandlePattern, PricePoint } from '../../models';

export interface CandleForecast {
  label: string;
  date: string;
  value: number;
  low: number;
  high: number;
  color: string;
}

/** A line on the price pane or in an indicator pane; values line up with `points` (null: no value). */
export interface ChartLine {
  key: string;
  label: string;
  color: string;
  values: (number | null)[];
}

/** A shaded band on the price pane, such as Bollinger bands. */
export interface ChartBand {
  label: string;
  color: string;
  upper: (number | null)[];
  lower: (number | null)[];
}

/** An indicator pane under the price chart, with its own scale. */
export interface ChartPane {
  key: string;
  label: string;
  lines: ChartLine[];
  /** Histogram bars around zero, coloured up/down. */
  bars?: { label: string; values: (number | null)[] };
  /** Dashed reference levels, labelled on the axis (e.g. 30 and 70 for RSI). */
  refs?: number[];
  /** Fixed scale; otherwise it fits the visible values. */
  domain?: [number, number];
  decimals?: number;
}

const PANE_H = 84;
const PANE_GAP = 24;

export type CandleRange = '1M' | '3M' | '6M' | '1Y';

const RANGE_BARS: Record<CandleRange, number> = { '1M': 21, '3M': 63, '6M': 126, '1Y': 250 };
const M = { top: 14, right: 64, bottom: 28, left: 12 };
const UP = 'var(--positive)';
const DOWN = 'var(--negative)';

interface Candle extends PricePoint {
  open: number;
  high: number;
  low: number;
  index: number;
  /** Position in `points`, for looking up line values. */
  src: number;
  pattern?: CandlePattern;
}

/**
 * Dependency-free SVG candlestick chart with a volume pane, pattern markers,
 * a next-day forecast bar, range buttons and a hover crosshair.
 * Like the line chart, its viewBox follows the real pixel width.
 */
@Component({
  selector: 'app-candlestick-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './candlestick-chart.component.html',
  styleUrl: './candlestick-chart.component.css',
})
export class CandlestickChartComponent {
  readonly points = input.required<PricePoint[]>();
  readonly patterns = input<CandlePattern[]>([]);
  readonly forecast = input<CandleForecast | null>(null);
  readonly height = input(380);
  readonly lines = input<ChartLine[]>([]);
  readonly band = input<ChartBand | null>(null);
  readonly panes = input<ChartPane[]>([]);
  /** Full SVG height: the price and volume area plus any indicator panes. */
  readonly totalHeight = computed(() => this.height() + this.panes().length * (PANE_H + PANE_GAP));

  readonly ranges: CandleRange[] = ['1M', '3M', '6M', '1Y'];
  readonly range = signal<CandleRange>('3M');
  readonly showPatterns = signal(true);
  readonly width = signal(800);
  readonly hoverIndex = signal<number | null>(null);
  readonly margin = M;
  readonly up = UP;
  readonly down = DOWN;

  constructor() {
    const host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
    const destroyRef = inject(DestroyRef);
    afterNextRender(() => {
      const observer = new ResizeObserver(([entry]) => {
        const w = Math.round(entry.contentRect.width);
        if (w > 0) this.width.set(w);
      });
      observer.observe(host);
      destroyRef.onDestroy(() => observer.disconnect());
    });
  }

  /** Visible candles (only rows with full OHLC), newest last, with their pattern. */
  readonly candles = computed<Candle[]>(() => {
    const byDate = new Map(this.patterns().map((p) => [p.date, p]));
    const all = this.points()
      .map((p, src) => ({ ...p, src }))
      .filter(
        (p): p is PricePoint & { open: number; high: number; low: number; src: number } =>
          p.open !== undefined && p.high !== undefined && p.low !== undefined,
      );
    return all.slice(-RANGE_BARS[this.range()]).map((p, index) => ({ ...p, index, pattern: byDate.get(p.date) }));
  });

  readonly hasVolume = computed(() => this.candles().some((c) => c.volume !== undefined));

  private readonly layout = computed(() => {
    const h = this.height();
    const plotH = h - M.top - M.bottom;
    const volH = this.hasVolume() ? Math.round(plotH * 0.18) : 0;
    const gap = volH ? 10 : 0;
    const priceBottom = M.top + plotH - volH - gap;
    // One extra slot on the right for the forecast candle
    const slots = this.candles().length + (this.forecast() ? 2 : 0);
    const innerW = this.width() - M.left - M.right;
    const step = innerW / Math.max(slots, 1);
    return { priceTop: M.top, priceBottom, volTop: priceBottom + gap, volBottom: M.top + plotH, step, innerW };
  });

  private readonly yDomain = computed(() => {
    const cs = this.candles();
    const f = this.forecast();
    const lows = cs.map((c) => c.low);
    const highs = cs.map((c) => c.high);
    if (f) {
      lows.push(f.low);
      highs.push(f.high);
    }
    const b = this.band();
    const series = [...this.lines().map((l) => l.values), ...(b ? [b.upper, b.lower] : [])];
    for (const values of series) {
      for (const c of cs) {
        const v = values[c.src];
        if (v !== null && v !== undefined) {
          lows.push(v);
          highs.push(v);
        }
      }
    }
    if (!lows.length) return { y0: 0, y1: 1 };
    const lo = Math.min(...lows);
    const hi = Math.max(...highs);
    const pad = (hi - lo || 1) * 0.08;
    return { y0: lo - pad, y1: hi + pad };
  });

  readonly bars = computed(() => {
    const { step, volTop, volBottom } = this.layout();
    const bodyW = Math.max(1.5, Math.min(14, step * 0.66));
    const maxVol = Math.max(1, ...this.candles().map((c) => c.volume ?? 0));
    return this.candles().map((c) => {
      const x = this.x(c.index);
      const upDay = c.close >= c.open;
      const top = this.y(Math.max(c.open, c.close));
      const bottom = this.y(Math.min(c.open, c.close));
      const volHeight = c.volume !== undefined ? ((c.volume / maxVol) * (volBottom - volTop)) : 0;
      return {
        key: c.date,
        x,
        color: upDay ? UP : DOWN,
        wickTop: this.y(c.high),
        wickBottom: this.y(c.low),
        bodyX: x - bodyW / 2,
        bodyY: top,
        bodyW,
        bodyH: Math.max(1, bottom - top),
        volX: x - bodyW / 2,
        volY: volBottom - volHeight,
        volH: volHeight,
      };
    });
  });

  readonly markers = computed(() => {
    if (!this.showPatterns()) return [];
    const { step } = this.layout();
    const size = Math.max(4, Math.min(7, step * 0.45));
    return this.candles()
      .filter((c) => c.pattern)
      .map((c) => {
        const p = c.pattern as CandlePattern;
        const x = this.x(c.index);
        if (p.direction === 'bullish') {
          const y = this.y(c.low) + 6;
          return { key: c.date, color: UP, d: `M${x},${y} l${size},${size * 1.6} h${-2 * size} z`, title: p.name };
        }
        if (p.direction === 'bearish') {
          const y = this.y(c.high) - 6;
          return { key: c.date, color: DOWN, d: `M${x},${y} l${size},${-size * 1.6} h${-2 * size} z`, title: p.name };
        }
        const y = this.y(c.high) - 6 - size;
        return {
          key: c.date,
          color: 'var(--text-muted)',
          d: `M${x},${y - size} l${size},${size} l${-size},${size} l${-size},${-size} z`,
          title: p.name,
        };
      });
  });

  readonly forecastShape = computed(() => {
    const f = this.forecast();
    if (!f) return null;
    const x = this.x(this.candles().length + 0.5);
    return {
      ...f,
      x,
      y: this.y(f.value),
      yLow: this.y(f.low),
      yHigh: this.y(f.high),
      lastX: this.x(this.candles().length - 1),
      lastY: this.y(this.candles().at(-1)?.close ?? f.value),
    };
  });

  readonly linePaths = computed(() =>
    this.lines().map((l) => ({ ...l, d: this.path(l.values, (v) => this.y(v)) })),
  );

  readonly bandPath = computed(() => {
    const b = this.band();
    if (!b) return null;
    const cs = this.candles();
    const runs: string[] = [];
    let run: Candle[] = [];
    const flush = () => {
      if (run.length > 1) {
        const top = run.map((c) => `${this.x(c.index).toFixed(1)},${this.y(b.upper[c.src]!).toFixed(1)}`);
        const bottom = run.map((c) => `${this.x(c.index).toFixed(1)},${this.y(b.lower[c.src]!).toFixed(1)}`).reverse();
        runs.push(`M${top.join('L')}L${bottom.join('L')}Z`);
      }
      run = [];
    };
    for (const c of cs) {
      if (b.upper[c.src] != null && b.lower[c.src] != null) run.push(c);
      else flush();
    }
    flush();
    return {
      ...b,
      area: runs.join(''),
      upperD: this.path(b.upper, (v) => this.y(v)),
      lowerD: this.path(b.lower, (v) => this.y(v)),
    };
  });

  /** Indicator panes, each with its own vertical scale. */
  readonly paneShapes = computed(() => {
    const cs = this.candles();
    const { volBottom, step } = this.layout();
    const barW = Math.max(1, Math.min(10, step * 0.6));
    return this.panes().map((pane, i) => {
      const top = volBottom + PANE_GAP + i * (PANE_H + PANE_GAP);
      const bottom = top + PANE_H;
      const visible: number[] = [];
      for (const values of [...pane.lines.map((l) => l.values), ...(pane.bars ? [pane.bars.values] : [])]) {
        for (const c of cs) {
          const v = values[c.src];
          if (v !== null && v !== undefined) visible.push(v);
        }
      }
      let [y0, y1] = pane.domain ?? [Math.min(0, ...visible), Math.max(0, ...visible)];
      if (!pane.domain) {
        const pad = (y1 - y0 || 1) * 0.08;
        y0 -= pad;
        y1 += pad;
      }
      const y = (v: number) => top + (1 - (v - y0) / (y1 - y0)) * PANE_H;
      const decimals = pane.decimals ?? 2;
      const ticks = (pane.refs ?? niceTicks(y0, y1, 2)).map((v) => ({ v, y: y(v), label: v.toFixed(pane.refs ? 0 : decimals) }));
      const zero = !pane.domain && y0 < 0 && y1 > 0 ? y(0) : null;
      const bars = pane.bars
        ? cs.flatMap((c) => {
            const v = pane.bars!.values[c.src];
            if (v === null || v === undefined) return [];
            const yv = y(v);
            const y0px = y(0);
            return [{ key: c.date, x: this.x(c.index) - barW / 2, y: Math.min(yv, y0px), h: Math.max(0.5, Math.abs(yv - y0px)), color: v >= 0 ? UP : DOWN }];
          })
        : [];
      const lines = pane.lines.map((l) => ({ ...l, d: this.path(l.values, y) }));
      const last = cs.at(-1);
      const readout = last
        ? pane.lines.map((l) => ({ label: l.label, color: l.color, value: l.values[last.src] }))
        : [];
      return { ...pane, top, bottom, ticks, zero, bars, barW, lines, decimals, readout, refs: pane.refs ?? [], y };
    });
  });

  readonly yTicks = computed(() => {
    const { y0, y1 } = this.yDomain();
    return niceTicks(y0, y1, 5).map((v) => ({ v, y: this.y(v), label: formatValue(v) }));
  });

  readonly xTicks = computed(() => {
    const cs = this.candles();
    if (!cs.length) return [];
    const count = Math.min(Math.max(2, Math.floor(this.layout().innerW / 110)), cs.length);
    return Array.from({ length: count }, (_, i) => {
      const c = cs[Math.round((i * (cs.length - 1)) / Math.max(count - 1, 1))];
      return { x: this.x(c.index), label: formatDate(c.date) };
    });
  });

  readonly lastPrice = computed(() => {
    const last = this.candles().at(-1);
    if (!last) return null;
    return { y: this.y(last.close), label: formatValue(last.close), color: last.close >= last.open ? UP : DOWN };
  });

  readonly counts = computed(() => {
    const out = { bullish: 0, bearish: 0, neutral: 0 };
    for (const c of this.candles()) if (c.pattern) out[c.pattern.direction]++;
    return out;
  });

  readonly hover = computed(() => {
    const i = this.hoverIndex();
    const c = i === null ? undefined : this.candles()[i];
    if (!c) return null;
    const prev = i ? this.candles()[i - 1] : undefined;
    const change = prev ? c.close / prev.close - 1 : null;
    const x = this.x(c.index);
    const extra: { label: string; color: string; value: string }[] = [];
    for (const l of this.lines()) extra.push({ label: l.label, color: l.color, value: this.fmt(l.values[c.src], formatValue) });
    const b = this.band();
    if (b) {
      const u = b.upper[c.src];
      const lo = b.lower[c.src];
      extra.push({ label: b.label, color: b.color, value: u != null && lo != null ? `${formatValue(lo)}–${formatValue(u)}` : '–' });
    }
    for (const p of this.panes()) {
      const d = p.decimals ?? 2;
      for (const l of p.lines) extra.push({ label: l.label, color: l.color, value: this.fmt(l.values[c.src], (v) => v.toFixed(d)) });
      if (p.bars) extra.push({ label: p.bars.label, color: '', value: this.fmt(p.bars.values[c.src], (v) => v.toFixed(d)) });
    }
    const base = 5 + (c.volume !== undefined ? 1 : 0) + (c.pattern ? 1 : 0);
    const lastBaseY = 38 + (base - 2) * 17;       // y of the last OHLC / volume / pattern row
    const boxW = extra.some((e) => e.value.length > 12) ? 250 : 196;
    const boxH = extra.length ? lastBaseY + 25 + (extra.length - 1) * 17 + 12 : 26 + base * 17;
    const boxX = x + boxW + 14 > this.width() - M.right ? Math.max(M.left, x - boxW - 14) : x + 14;
    const extraRows = extra.map((e, k) => ({ ...e, y: lastBaseY + 25 + k * 17 }));
    return { c, x, change, boxX, boxY: M.top + 4, boxW, boxH, extraRows, date: formatDate(c.date, true) };
  });

  x(slot: number): number {
    const { step } = this.layout();
    return M.left + step * (slot + 0.5);
  }

  y(value: number): number {
    const { y0, y1 } = this.yDomain();
    const { priceTop, priceBottom } = this.layout();
    return priceTop + (1 - (value - y0) / (y1 - y0)) * (priceBottom - priceTop);
  }

  /** SVG path through the visible candles' values, broken where a value is missing. */
  private path(values: (number | null)[], y: (v: number) => number): string {
    let d = '';
    let pen = false;
    for (const c of this.candles()) {
      const v = values[c.src];
      if (v === null || v === undefined) {
        pen = false;
        continue;
      }
      d += `${pen ? 'L' : 'M'}${this.x(c.index).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    }
    return d;
  }

  private fmt(v: number | null | undefined, f: (v: number) => string): string {
    return v === null || v === undefined ? '–' : f(v);
  }

  setRange(r: CandleRange): void {
    this.range.set(r);
    this.hoverIndex.set(null);
  }

  onMove(event: MouseEvent, svg: Element): void {
    const n = this.candles().length;
    if (!n) return;
    const rect = svg.getBoundingClientRect();
    const svgX = ((event.clientX - rect.left) / rect.width) * this.width();
    const slot = Math.round((svgX - M.left) / this.layout().step - 0.5);
    this.hoverIndex.set(slot >= 0 && slot < n ? slot : null);
  }

  onLeave(): void {
    this.hoverIndex.set(null);
  }

  formatValue = formatValue;

  formatVolume(v: number): string {
    if (v >= 1e9) return (v / 1e9).toFixed(2) + 'B';
    if (v >= 1e6) return (v / 1e6).toFixed(2) + 'M';
    if (v >= 1e3) return (v / 1e3).toFixed(1) + 'K';
    return v.toFixed(0);
  }
}

function formatValue(v: number): string {
  return `$${v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function formatDate(date: string, withYear = false): string {
  return new Date(`${date}T00:00:00Z`).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    ...(withYear ? { year: 'numeric' } : {}),
    timeZone: 'UTC',
  });
}

function niceTicks(min: number, max: number, count: number): number[] {
  const raw = (max - min) / Math.max(count, 1);
  const mag = Math.pow(10, Math.floor(Math.log10(raw || 1)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  const ticks: number[] = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) ticks.push(Number(v.toFixed(10)));
  return ticks;
}
