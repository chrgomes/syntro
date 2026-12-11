import {
  ChangeDetectionStrategy, Component, DestroyRef, ElementRef, afterNextRender, computed, inject, input, signal,
} from '@angular/core';

import { money } from './money';
import { Currency } from './portfolio.models';

type Range = '1M' | '3M' | '6M' | '1Y' | 'All';
const RANGE_DAYS: Record<Range, number> = { '1M': 21, '3M': 63, '6M': 126, '1Y': 252, All: Infinity };
const HEIGHT = 280;
const M = { top: 16, right: 132, bottom: 30, left: 64 };

export interface ValuePoint { date: string; value: number; netDeposits: number }

/**
 * The portfolio's daily value against its net deposits (the money put in), on one money axis.
 * The gap between the lines is the gain. Both lines are named at their ends and in the legend;
 * hover or arrow keys show each day.
 */
@Component({
  selector: 'app-portfolio-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="bar">
      <div class="seg" role="group" aria-label="Time range">
        @for (r of ranges; track r) {
          <button type="button" [class.active]="range() === r" [attr.aria-pressed]="range() === r" (click)="setRange(r)">{{ r }}</button>
        }
      </div>
      <ul class="legend">
        <li><span class="sw value"></span>Value</li>
        <li><span class="sw deposits"></span>Net deposits (money put in)</li>
      </ul>
    </div>
    @if (shown().length > 1) {
      @let g = geo();
      <div class="wrap" (mouseleave)="active.set(null)">
        <svg [attr.width]="width()" [attr.height]="height" role="img" [attr.aria-label]="summary()" tabindex="0"
             (keydown)="key($event)" (blur)="active.set(null)">
          @for (t of g.ticks; track t) {
            <line class="grid" [attr.x1]="m.left" [attr.x2]="width() - m.right" [attr.y1]="g.y(t)" [attr.y2]="g.y(t)" />
            <text class="tick" [attr.x]="m.left - 8" [attr.y]="g.y(t)" text-anchor="end" dominant-baseline="middle">{{ short(t) }}</text>
          }
          <path class="deposits" [attr.d]="g.deposits" />
          <path class="value" [attr.d]="g.value" />
          <text class="end-label" [attr.x]="width() - m.right + 10" [attr.y]="g.valueY" dominant-baseline="middle">
            <tspan font-weight="600">{{ short(g.last.value) }}</tspan><tspan class="soft"> value</tspan></text>
          <text class="end-label soft" [attr.x]="width() - m.right + 10" [attr.y]="g.depositY" dominant-baseline="middle">{{ short(g.last.netDeposits) }} put in</text>
          <circle class="end" [attr.cx]="g.x(shown().length - 1)" [attr.cy]="g.y(g.last.value)" r="4" />
          @for (t of g.xTicks; track t.i) {
            <text class="tick" [attr.x]="g.x(t.i)" [attr.y]="height - 8" [attr.text-anchor]="t.anchor">{{ t.label }}</text>
          }
          @if (active() !== null) {
            @let i = active()!;
            <line class="cross" [attr.x1]="g.x(i)" [attr.x2]="g.x(i)" [attr.y1]="m.top" [attr.y2]="height - m.bottom" />
            <circle class="marker" [attr.cx]="g.x(i)" [attr.cy]="g.y(shown()[i].value)" r="5" />
          }
          <rect class="hit" [attr.x]="m.left" [attr.y]="m.top" [attr.width]="g.plotW" [attr.height]="g.plotH" (mousemove)="move($event)" />
        </svg>
        @if (active() !== null) {
          @let p = shown()[active()!];
          @let gain = p.value - p.netDeposits;
          <div class="tip" [class.narrow]="width() < 560" [class.flip]="width() >= 560 && g.x(active()!) > width() * 0.6"
               [style.left.px]="width() < 560 ? null : g.x(active()!)" role="status">
            <b>{{ day(p.date, true) }}</b>
            <span>Value <b>{{ money(p.value, currency()) }}</b></span>
            <span>Put in {{ money(p.netDeposits, currency()) }}</span>
            <span>Gain <b [class.up]="gain > 0" [class.down]="gain < 0">{{ money(gain, currency(), true) }}</b></span>
          </div>
        }
      </div>
    } @else {
      <p class="note">The chart starts once there are two days of history.</p>
    }
  `,
  styles: `
    :host { display: block; --value: var(--series-1); }
    .bar { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 8px; }
    .seg { display: inline-flex; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
    .seg button { border: 0; background: transparent; color: var(--soft); font: 500 12px var(--font); padding: 5px 10px; cursor: pointer; min-height: 0; }
    .seg button.active { background: color-mix(in srgb, var(--link) 14%, transparent); color: var(--link); }
    .legend { list-style: none; display: flex; gap: 16px; margin: 0; padding: 0; font-size: 12px; color: var(--soft); flex-wrap: wrap; }
    .legend li { display: inline-flex; align-items: center; gap: 6px; }
    .sw { width: 16px; height: 0; border-top: 2px solid var(--value); display: inline-block; }
    .sw.deposits { border-top: 2px dashed var(--soft); }
    .wrap { position: relative; }
    svg { display: block; overflow: visible; font-size: 12px; }
    svg:focus-visible { outline: 2px solid var(--link); outline-offset: 4px; border-radius: 4px; }
    .grid { stroke: var(--line); stroke-width: 1; }
    .tick { fill: var(--soft); font-variant-numeric: tabular-nums; }
    .value { fill: none; stroke: var(--value); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
    .deposits { fill: none; stroke: var(--soft); stroke-width: 1.5; stroke-dasharray: 6 4; }
    .end { fill: var(--value); stroke: var(--bg); stroke-width: 2; }
    .end-label { fill: var(--ink); font-size: 13px; }
    .soft { fill: var(--soft); }
    .cross { stroke: var(--soft); stroke-width: 1; }
    .marker { fill: var(--value); stroke: var(--bg); stroke-width: 2; }
    .hit { fill: transparent; cursor: crosshair; }
    .tip { position: absolute; top: 0; transform: translateX(12px); pointer-events: none; background: var(--bg);
           border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; font-size: 13px; line-height: 1.5;
           box-shadow: 0 4px 14px color-mix(in srgb, #000 12%, transparent); width: max-content; }
    .tip.flip { transform: translateX(calc(-100% - 12px)); }
    .tip.narrow { position: static; transform: none; width: auto; margin-top: 8px; box-shadow: none; }
    .tip span { display: block; color: var(--soft); }
    .tip.narrow span { display: inline; margin-left: 10px; }
    .up { color: var(--positive); }
    .down { color: var(--negative); }
  `,
})
export class PortfolioChartComponent {
  readonly points = input.required<ValuePoint[]>();
  readonly currency = input.required<Currency>();

  protected readonly m = M;
  protected readonly height = HEIGHT;
  protected readonly ranges: Range[] = ['1M', '3M', '6M', '1Y', 'All'];
  protected readonly range = signal<Range>('All');
  protected readonly width = signal(720);
  protected readonly active = signal<number | null>(null);
  protected readonly money = money;

  readonly shown = computed(() => {
    const pts = this.points();
    const n = RANGE_DAYS[this.range()];
    return Number.isFinite(n) ? pts.slice(-n) : pts;
  });

  protected readonly geo = computed(() => {
    const pts = this.shown();
    const n = pts.length;
    const plotW = Math.max(120, this.width() - M.left - M.right);
    const plotH = HEIGHT - M.top - M.bottom;
    const all = pts.flatMap((p) => [p.value, p.netDeposits]);
    let lo = Math.min(...all);
    let hi = Math.max(...all);
    const pad = (hi - lo || Math.abs(hi) || 1) * 0.08;
    lo -= pad;
    hi += pad;
    const ticks = niceTicks(lo, hi, 4);
    lo = Math.min(lo, ticks[0]);
    hi = Math.max(hi, ticks.at(-1)!);
    const x = (i: number) => M.left + (n > 1 ? (i / (n - 1)) * plotW : plotW / 2);
    const y = (v: number) => M.top + (1 - (v - lo) / (hi - lo)) * plotH;
    const path = (key: 'value' | 'netDeposits') => pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p[key]).toFixed(1)}`).join('');
    const last = pts[n - 1];
    // End labels beside their lines, kept 16px apart
    let valueY = y(last.value);
    let depositY = y(last.netDeposits);
    if (Math.abs(valueY - depositY) < 16) {
      const mid = (valueY + depositY) / 2;
      const up = last.value >= last.netDeposits;
      valueY = mid + (up ? -8 : 8);
      depositY = mid + (up ? 8 : -8);
    }
    const count = plotW >= 420 ? 4 : 2;
    const xTicks = Array.from({ length: count }, (_, k) => {
      const i = Math.round((k * (n - 1)) / (count - 1));
      return { i, label: this.day(pts[i].date, n > 260), anchor: k === 0 ? 'start' : k === count - 1 ? 'end' : 'middle' };
    });
    return { x, y, value: path('value'), deposits: path('netDeposits'), ticks, plotW, plotH, last, valueY, depositY, xTicks };
  });

  protected readonly summary = computed(() => {
    const pts = this.shown();
    if (pts.length < 2) return '';
    const a = pts[0];
    const b = pts[pts.length - 1];
    const c = this.currency();
    return `Portfolio value from ${this.day(a.date, true)} to ${this.day(b.date, true)}: ${money(a.value, c)} to ${money(b.value, c)}, ` +
      `with ${money(b.netDeposits, c)} put in.`;
  });

  private readonly host = inject(ElementRef<HTMLElement>);
  private observer?: ResizeObserver;

  constructor() {
    afterNextRender(() => {
      this.observer = new ResizeObserver(([e]) => this.width.set(Math.round(e.contentRect.width)));
      this.observer.observe(this.host.nativeElement as HTMLElement);
    });
    inject(DestroyRef).onDestroy(() => this.observer?.disconnect());
  }

  protected setRange(r: Range): void {
    this.range.set(r);
    this.active.set(null);
  }

  protected move(ev: MouseEvent): void {
    const svg = (ev.target as SVGElement).ownerSVGElement;
    if (!svg) return;
    const px = ev.clientX - svg.getBoundingClientRect().left;
    const n = this.shown().length;
    const { plotW } = this.geo();
    this.active.set(Math.max(0, Math.min(n - 1, Math.round(((px - M.left) / plotW) * (n - 1)))));
  }

  protected key(ev: KeyboardEvent): void {
    const n = this.shown().length;
    const cur = this.active();
    const next = ev.key === 'ArrowRight' ? (cur === null ? 0 : Math.min(n - 1, cur + 1))
      : ev.key === 'ArrowLeft' ? (cur === null ? n - 1 : Math.max(0, cur - 1))
      : ev.key === 'Home' ? 0 : ev.key === 'End' ? n - 1 : ev.key === 'Escape' ? null : undefined;
    if (next === undefined) return;
    ev.preventDefault();
    this.active.set(next);
  }

  protected short(v: number): string {
    const c = this.currency();
    const abs = Math.abs(v);
    if (abs >= 1e6) return money(v / 1e6, c, false, 1) + 'M';
    if (abs >= 1e4) return money(v / 1e3, c, false, 0) + 'k';
    return money(v, c, false, 0);
  }

  protected day(date: string, withYear = false): string {
    return new Date(`${date}T00:00:00Z`).toLocaleDateString('en-CA', {
      month: 'short', day: 'numeric', ...(withYear ? { year: 'numeric' } : {}), timeZone: 'UTC',
    });
  }
}

function niceTicks(min: number, max: number, count: number): number[] {
  const raw = (max - min) / Math.max(count, 1);
  const mag = Math.pow(10, Math.floor(Math.log10(raw || 1)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  const ticks: number[] = [];
  for (let v = Math.floor(min / step) * step; v <= max + step * 0.5; v += step) ticks.push(Number(v.toFixed(10)));
  return ticks;
}
