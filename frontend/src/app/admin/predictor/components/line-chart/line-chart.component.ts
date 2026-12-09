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

export interface ChartPoint {
  date: string;
  value: number;
}

export interface ChartSeries {
  name: string;
  color: string;
  points: ChartPoint[];
  dashed?: boolean;
  width?: number;
}

/** A single highlighted point, optionally with an error bar (low-high). */
export interface ChartMarker {
  label: string;
  date: string;
  value: number;
  low?: number;
  high?: number;
  color: string;
}

interface HoverRow {
  name: string;
  color: string;
  value: number;
}

const M = { top: 16, right: 20, bottom: 30, left: 60 };

/**
 * Dependency-free SVG line chart with a date x-axis, value y-axis,
 * optional markers with ranges, and a hover crosshair.
 *
 * The viewBox width follows the element's real pixel width (ResizeObserver),
 * so text and strokes stay the same size in narrow and wide cards.
 */
@Component({
  selector: 'app-line-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './line-chart.component.html',
  styleUrl: './line-chart.component.css',
})
export class LineChartComponent {
  readonly series = input.required<ChartSeries[]>();
  readonly markers = input<ChartMarker[]>([]);
  readonly height = input(300);
  readonly ariaLabel = input('Line chart');

  /** Rendered width in CSS pixels; updated by a ResizeObserver. */
  readonly width = signal(800);
  readonly margin = M;
  readonly hoverTime = signal<number | null>(null);

  readonly innerHeight = computed(() => this.height() - M.top - M.bottom);
  readonly innerWidth = computed(() => this.width() - M.left - M.right);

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

  /** Every distinct date across series and markers, sorted, as epoch ms. */
  private readonly times = computed(() => {
    const set = new Set<number>();
    for (const s of this.series()) for (const p of s.points) set.add(toTime(p.date));
    for (const mk of this.markers()) set.add(toTime(mk.date));
    return [...set].sort((a, b) => a - b);
  });

  private readonly domain = computed(() => {
    const t = this.times();
    const values: number[] = [];
    for (const s of this.series()) for (const p of s.points) values.push(p.value);
    for (const mk of this.markers()) values.push(mk.value, mk.low ?? mk.value, mk.high ?? mk.value);
    if (!t.length || !values.length) {
      return { t0: 0, t1: 1, y0: 0, y1: 1 };
    }
    let y0 = Math.min(...values);
    let y1 = Math.max(...values);
    const pad = (y1 - y0 || Math.abs(y1) || 1) * 0.08;
    y0 -= pad;
    y1 += pad;
    return { t0: t[0], t1: t[t.length - 1] === t[0] ? t[0] + 1 : t[t.length - 1], y0, y1 };
  });

  readonly paths = computed(() =>
    this.series().map((s) => ({
      ...s,
      d: s.points
        .map((p, i) => `${i ? 'L' : 'M'}${this.x(toTime(p.date)).toFixed(1)},${this.y(p.value).toFixed(1)}`)
        .join(''),
    })),
  );

  readonly markerShapes = computed(() =>
    this.markers().map((mk) => ({
      ...mk,
      cx: this.x(toTime(mk.date)),
      cy: this.y(mk.value),
      yLow: mk.low !== undefined ? this.y(mk.low) : null,
      yHigh: mk.high !== undefined ? this.y(mk.high) : null,
    })),
  );

  readonly yTicks = computed(() => {
    const { y0, y1 } = this.domain();
    return niceTicks(y0, y1, 5).map((v) => ({ v, y: this.y(v), label: formatValue(v) }));
  });

  readonly xTicks = computed(() => {
    const t = this.times();
    if (!t.length) return [];
    const count = Math.min(Math.max(2, Math.floor(this.innerWidth() / 110)), t.length);
    const ticks: { x: number; label: string }[] = [];
    for (let i = 0; i < count; i++) {
      const time = t[Math.round((i * (t.length - 1)) / Math.max(count - 1, 1))];
      ticks.push({ x: this.x(time), label: formatDate(time, t[t.length - 1] - t[0]) });
    }
    return ticks;
  });

  readonly legend = computed(() => [
    ...this.series().map((s) => ({ name: s.name, color: s.color, dashed: !!s.dashed, marker: false })),
    ...this.markers().map((m) => ({ name: m.label, color: m.color, dashed: false, marker: true })),
  ]);

  readonly hover = computed(() => {
    const time = this.hoverTime();
    if (time === null) return null;
    const rows: HoverRow[] = [];
    for (const s of this.series()) {
      const p = s.points.find((pt) => toTime(pt.date) === time);
      if (p) rows.push({ name: s.name, color: s.color, value: p.value });
    }
    for (const mk of this.markers()) {
      if (toTime(mk.date) === time) rows.push({ name: mk.label, color: mk.color, value: mk.value });
    }
    if (!rows.length) return null;
    const x = this.x(time);
    const longest = Math.max(...rows.map((r) => r.name.length));
    const boxW = Math.max(150, 34 + longest * 6.6 + 78);
    const boxH = 24 + rows.length * 18;
    const boxX = x + boxW + 12 > this.width() - M.right ? Math.max(M.left, x - boxW - 12) : x + 12;
    return { x, rows, boxX, boxY: M.top + 4, boxW, boxH, date: formatDate(time, 0) };
  });

  x(time: number): number {
    const { t0, t1 } = this.domain();
    return M.left + ((time - t0) / (t1 - t0)) * this.innerWidth();
  }

  y(value: number): number {
    const { y0, y1 } = this.domain();
    return M.top + (1 - (value - y0) / (y1 - y0)) * this.innerHeight();
  }

  formatValue = formatValue;

  onMove(event: MouseEvent, svg: Element): void {
    const t = this.times();
    if (!t.length) return;
    const rect = svg.getBoundingClientRect();
    const svgX = ((event.clientX - rect.left) / rect.width) * this.width();
    const { t0, t1 } = this.domain();
    const target = t0 + ((svgX - M.left) / this.innerWidth()) * (t1 - t0);
    let best = t[0];
    for (const time of t) {
      if (Math.abs(time - target) < Math.abs(best - target)) best = time;
    }
    this.hoverTime.set(best);
  }

  onLeave(): void {
    this.hoverTime.set(null);
  }
}

function toTime(date: string): number {
  return new Date(`${date}T00:00:00Z`).getTime();
}

function formatValue(v: number): string {
  return `$${v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function formatDate(time: number, span: number): string {
  const d = new Date(time);
  const opts: Intl.DateTimeFormatOptions =
    span > 400 * 864e5
      ? { month: 'short', year: '2-digit', timeZone: 'UTC' }
      : { month: 'short', day: 'numeric', ...(span === 0 ? { year: 'numeric' } : {}), timeZone: 'UTC' };
  return d.toLocaleDateString('en-US', opts);
}

function niceTicks(min: number, max: number, count: number): number[] {
  const raw = (max - min) / Math.max(count, 1);
  const mag = Math.pow(10, Math.floor(Math.log10(raw || 1)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  const start = Math.ceil(min / step) * step;
  const ticks: number[] = [];
  for (let v = start; v <= max + 1e-9; v += step) ticks.push(Number(v.toFixed(10)));
  return ticks;
}
