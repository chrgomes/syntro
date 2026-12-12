import {
  ChangeDetectionStrategy, Component, DestroyRef, ElementRef, afterNextRender, computed, inject, input, signal,
} from '@angular/core';

const HEIGHT = 300;
const M = { top: 16, right: 150, bottom: 30, left: 60 };
const NARROW_RIGHT = 64;     // phones: values only at the line ends; the legend names them
const START = 10_000;

export interface CurvePoint { date: string; strategy: number; hold: number }

/** Names for the two lines: in the legend and tooltip, and short ones at the line ends. */
export interface CurveNames { strategy: string; hold: string; strategyShort: string; holdShort: string }

const BACKTEST_NAMES: CurveNames = {
  strategy: 'Following the forecasts', hold: 'Holding the stock', strategyShort: 'forecasts', holdShort: 'holding',
};

/**
 * What $10,000 grew to following the forecasts, against holding the stock, on one axis. Both lines are
 * named in the legend and at their ends; hover or arrow keys show each point.
 */
@Component({
  selector: 'app-backtest-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <ul class="legend">
      <li><span class="sw strat"></span>{{ names().strategy }}</li>
      <li><span class="sw hold"></span>{{ names().hold }}</li>
    </ul>
    @if (points().length > 1) {
      @let g = geo();
      <div class="wrap" (mouseleave)="active.set(null)">
        <svg [attr.width]="width()" [attr.height]="height" role="img" [attr.aria-label]="summary()" tabindex="0"
             (keydown)="key($event)" (blur)="active.set(null)">
          @for (t of g.ticks; track t) {
            <line class="grid" [attr.x1]="m.left" [attr.x2]="width() - g.right" [attr.y1]="g.y(t)" [attr.y2]="g.y(t)" />
            <text class="tick" [attr.x]="m.left - 8" [attr.y]="g.y(t)" text-anchor="end" dominant-baseline="middle">{{ short(t) }}</text>
          }
          <line class="base" [attr.x1]="m.left" [attr.x2]="width() - g.right" [attr.y1]="g.y(start)" [attr.y2]="g.y(start)" />
          <path class="line hold" [attr.d]="g.hold" />
          <path class="line strat" [attr.d]="g.strat" />
          <circle class="end hold" [attr.cx]="g.x(points().length - 1)" [attr.cy]="g.y(g.last.hold * start)" r="4" />
          <circle class="end strat" [attr.cx]="g.x(points().length - 1)" [attr.cy]="g.y(g.last.strategy * start)" r="4" />
          <text class="end-label" [attr.x]="width() - g.right + 10" [attr.y]="g.ruleY" dominant-baseline="middle">
            <tspan font-weight="600">{{ short(g.last.strategy * start) }}</tspan>@if (!g.narrow) { <tspan class="soft"> {{ names().strategyShort }}</tspan> }</text>
          <text class="end-label" [attr.x]="width() - g.right + 10" [attr.y]="g.holdY" dominant-baseline="middle">
            <tspan font-weight="600">{{ short(g.last.hold * start) }}</tspan>@if (!g.narrow) { <tspan class="soft"> {{ names().holdShort }}</tspan> }</text>
          @for (t of g.xTicks; track t.i) {
            <text class="tick" [attr.x]="g.x(t.i)" [attr.y]="height - 8" [attr.text-anchor]="t.anchor">{{ t.label }}</text>
          }
          @if (active() !== null) {
            @let i = active()!;
            <line class="cross" [attr.x1]="g.x(i)" [attr.x2]="g.x(i)" [attr.y1]="m.top" [attr.y2]="height - m.bottom" />
            <circle class="marker hold" [attr.cx]="g.x(i)" [attr.cy]="g.y(points()[i].hold * start)" r="5" />
            <circle class="marker strat" [attr.cx]="g.x(i)" [attr.cy]="g.y(points()[i].strategy * start)" r="5" />
          }
          <rect class="hit" [attr.x]="m.left" [attr.y]="m.top" [attr.width]="g.plotW" [attr.height]="g.plotH" (mousemove)="move($event)" />
        </svg>
        @if (active() !== null) {
          @let p = points()[active()!];
          <div class="tip" [class.narrow]="width() < 560" [class.flip]="width() >= 560 && g.x(active()!) > width() * 0.6"
               [style.left.px]="width() < 560 ? null : g.x(active()!)" role="status">
            <b>{{ day(p.date) }}</b>
            <span><i class="dot strat"></i>{{ names().strategy }} <b>{{ dollars(p.strategy * start) }}</b></span>
            <span><i class="dot hold"></i>{{ names().hold }} <b>{{ dollars(p.hold * start) }}</b></span>
          </div>
        }
      </div>
    }
  `,
  styles: `
    :host { display: block; --strat: var(--series-1); --hold: var(--series-2); }
    .legend { list-style: none; display: flex; gap: 16px; margin: 0 0 8px; padding: 0; font-size: 13px; color: var(--soft); flex-wrap: wrap; }
    .legend li { display: inline-flex; align-items: center; gap: 6px; }
    .sw { width: 16px; height: 2px; border-radius: 1px; display: inline-block; flex: none; }
    .sw.strat { background: var(--strat); }
    .sw.hold { background: var(--hold); }
    .wrap { position: relative; }
    svg { display: block; overflow: visible; font-size: 12px; }
    svg:focus-visible { outline: 2px solid var(--link); outline-offset: 4px; border-radius: 4px; }
    .grid { stroke: var(--grid, var(--line)); stroke-width: 1; }
    .base { stroke: var(--soft); stroke-width: 1; stroke-dasharray: 3 3; }
    .tick { fill: var(--soft); font-variant-numeric: tabular-nums; }
    .line { fill: none; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
    .line.strat { stroke: var(--strat); }
    .line.hold { stroke: var(--hold); }
    .end, .marker { stroke: var(--bg); stroke-width: 2; }
    .end.strat, .marker.strat { fill: var(--strat); }
    .end.hold, .marker.hold { fill: var(--hold); }
    .end-label { fill: var(--ink); font-size: 13px; }
    .soft { fill: var(--soft); }
    .cross { stroke: var(--soft); stroke-width: 1; }
    .hit { fill: transparent; cursor: crosshair; }
    .tip { position: absolute; top: 0; transform: translateX(12px); pointer-events: none; background: var(--bg);
           border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; font-size: 13px; line-height: 1.5;
           box-shadow: 0 4px 14px color-mix(in srgb, #000 12%, transparent); width: max-content; }
    .tip.flip { transform: translateX(calc(-100% - 12px)); }
    .tip.narrow { position: static; transform: none; width: auto; margin-top: 8px; box-shadow: none; }
    .tip span { display: block; color: var(--soft); }
    .tip.narrow span { display: inline; margin-left: 10px; }
    .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; }
    .dot.strat { background: var(--strat); }
    .dot.hold { background: var(--hold); }
  `,
})
export class BacktestChartComponent {
  readonly points = input.required<CurvePoint[]>();
  readonly names = input<CurveNames>(BACKTEST_NAMES);

  protected readonly m = M;
  protected readonly height = HEIGHT;
  protected readonly start = START;
  protected readonly width = signal(720);
  protected readonly active = signal<number | null>(null);

  protected readonly geo = computed(() => {
    const pts = this.points();
    const n = pts.length;
    const narrow = this.width() < 520;
    const right = narrow ? NARROW_RIGHT : M.right;
    const plotW = Math.max(120, this.width() - M.left - right);
    const plotH = HEIGHT - M.top - M.bottom;
    const all = pts.flatMap((p) => [p.strategy * START, p.hold * START]).concat(START);
    let lo = Math.min(...all);
    let hi = Math.max(...all);
    const pad = (hi - lo || hi || 1) * 0.06;
    lo -= pad;
    hi += pad;
    const ticks = niceTicks(lo, hi, 4).filter((t) => t >= 0);
    lo = Math.min(lo, ticks[0]);
    hi = Math.max(hi, ticks.at(-1)!);
    const x = (i: number) => M.left + (n > 1 ? (i / (n - 1)) * plotW : plotW / 2);
    const y = (v: number) => M.top + (1 - (v - lo) / (hi - lo)) * plotH;
    const path = (k: 'strategy' | 'hold') => pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p[k] * START).toFixed(1)}`).join('');
    const last = pts[n - 1];
    let ruleY = y(last.strategy * START);
    let holdY = y(last.hold * START);
    if (Math.abs(ruleY - holdY) < 18) {
      const mid = (ruleY + holdY) / 2;
      const up = last.strategy >= last.hold;
      ruleY = mid + (up ? -9 : 9);
      holdY = mid + (up ? 9 : -9);
    }
    const count = plotW >= 420 ? 4 : 2;
    const xTicks = Array.from({ length: count }, (_, k) => {
      const i = Math.round((k * (n - 1)) / (count - 1));
      return { i, label: this.day(pts[i].date), anchor: k === 0 ? 'start' : k === count - 1 ? 'end' : 'middle' };
    });
    return { x, y, strat: path('strategy'), hold: path('hold'), ticks, plotW, plotH, last, ruleY, holdY, xTicks, narrow, right };
  });

  protected readonly summary = computed(() => {
    const pts = this.points();
    if (pts.length < 2) return '';
    const b = pts[pts.length - 1];
    const n = this.names();
    return `$10,000 from ${this.day(pts[0].date)} to ${this.day(b.date)}: ${this.dollars(b.strategy * START)} ${n.strategy.toLowerCase()}, ` +
      `${this.dollars(b.hold * START)} ${n.hold.toLowerCase()}.`;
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

  protected move(ev: MouseEvent): void {
    const svg = (ev.target as SVGElement).ownerSVGElement;
    if (!svg) return;
    const px = ev.clientX - svg.getBoundingClientRect().left;
    const n = this.points().length;
    this.active.set(Math.max(0, Math.min(n - 1, Math.round(((px - M.left) / this.geo().plotW) * (n - 1)))));
  }

  protected key(ev: KeyboardEvent): void {
    const n = this.points().length;
    const cur = this.active();
    const next = ev.key === 'ArrowRight' ? (cur === null ? 0 : Math.min(n - 1, cur + 1))
      : ev.key === 'ArrowLeft' ? (cur === null ? n - 1 : Math.max(0, cur - 1))
      : ev.key === 'Home' ? 0 : ev.key === 'End' ? n - 1 : ev.key === 'Escape' ? null : undefined;
    if (next === undefined) return;
    ev.preventDefault();
    this.active.set(next);
  }

  protected dollars(v: number): string {
    return v.toLocaleString('en-CA', { style: 'currency', currency: 'CAD', currencyDisplay: 'narrowSymbol', maximumFractionDigits: 0 });
  }

  protected short(v: number): string {
    return Math.abs(v) >= 1e4 ? `$${(v / 1e3).toFixed(Math.abs(v) >= 1e5 ? 0 : 1)}k` : this.dollars(v);
  }

  protected day(date: string): string {
    return new Date(`${date}T00:00:00Z`).toLocaleDateString('en-CA', { month: 'short', year: 'numeric', timeZone: 'UTC' });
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
