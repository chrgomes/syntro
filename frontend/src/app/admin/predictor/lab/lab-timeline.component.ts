import { DatePipe, PercentPipe } from '@angular/common';
import {
  ChangeDetectionStrategy, Component, DestroyRef, ElementRef, afterNextRender, computed, inject, input, signal,
} from '@angular/core';

import { LabTimelinePoint } from '../models';

const HEIGHT = 260;
const M = { top: 14, right: 118, bottom: 34, left: 44 };

/**
 * The running direction hit rate, forecast by forecast, with its 95% interval as a band and a
 * coin-flip reference line. While the band covers 50%, the record can't be told from luck.
 * One series, so no legend: the line's value is labelled at its end. Hover or arrow keys for detail.
 */
@Component({
  selector: 'app-lab-timeline',
  imports: [PercentPipe, DatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (points().length > 1) {
      @let g = geo();
      <div class="wrap" (mouseleave)="active.set(null)">
        <svg [attr.width]="width()" [attr.height]="height" role="img" [attr.aria-label]="summary()"
             tabindex="0" (keydown)="key($event)" (blur)="active.set(null)">
          @for (t of yTicks; track t) {
            <line class="grid" [attr.x1]="m.left" [attr.x2]="width() - m.right" [attr.y1]="g.y(t)" [attr.y2]="g.y(t)" />
            <text class="tick" [attr.x]="m.left - 8" [attr.y]="g.y(t)" text-anchor="end" dominant-baseline="middle">{{ t | percent }}</text>
          }
          <path class="band" [attr.d]="g.band" />
          <line class="ref" [attr.x1]="m.left" [attr.x2]="width() - m.right" [attr.y1]="g.y(0.5)" [attr.y2]="g.y(0.5)" />
          <path class="line" [attr.d]="g.line" />
          @let last = points()[points().length - 1];
          <circle class="end" [attr.cx]="g.x(points().length - 1)" [attr.cy]="g.y(last.rate)" r="4" />
          <text class="end-label" [attr.x]="width() - m.right + 10" [attr.y]="g.endY" dominant-baseline="middle">
            <tspan font-weight="600">{{ last.rate | percent }}</tspan><tspan class="soft"> right</tspan>
          </text>
          <text class="ref-label" [attr.x]="width() - m.right + 10" [attr.y]="g.refY" dominant-baseline="middle">Coin flip 50%</text>
          @for (t of g.xTicks; track t.i) {
            <text class="tick" [attr.x]="g.x(t.i)" [attr.y]="height - m.bottom + 18" [attr.text-anchor]="t.anchor">{{ t.label }}</text>
          }
          @if (active(); as i) {
            <line class="cross" [attr.x1]="g.x(i - 1)" [attr.x2]="g.x(i - 1)" [attr.y1]="m.top" [attr.y2]="height - m.bottom" />
            <circle class="marker" [attr.cx]="g.x(i - 1)" [attr.cy]="g.y(points()[i - 1].rate)" r="5" />
          }
          <rect class="hit" [attr.x]="m.left" [attr.y]="m.top" [attr.width]="g.plotW" [attr.height]="g.plotH"
                (mousemove)="move($event)" />
        </svg>
        @if (active(); as i) {
          @let p = points()[i - 1];
          <div class="tip" [class.narrow]="width() < 560" [style.left.px]="width() < 560 ? null : g.x(i - 1)"
               [class.flip]="width() >= 560 && g.x(i - 1) > width() * 0.62" role="status">
            <b>Forecast {{ p.n }}</b> · {{ p.ticker }} for {{ p.date | date: 'MMM d, y' }}: {{ p.hit ? 'right' : 'wrong' }} way
            <span>Running: <b>{{ p.rate | percent }}</b> right, likely {{ p.low | percent }} to {{ p.high | percent }}</span>
          </div>
        }
      </div>
    }
  `,
  styles: `
    :host { display: block; --series: light-dark(#0b5ea8, #3d9be9); }
    .wrap { position: relative; }
    svg { display: block; overflow: visible; font-size: 12px; }
    svg:focus-visible { outline: 2px solid var(--link); outline-offset: 4px; border-radius: 4px; }
    .grid { stroke: var(--line); stroke-width: 1; }
    .tick { fill: var(--soft); font-variant-numeric: tabular-nums; }
    .band { fill: color-mix(in srgb, var(--series) 16%, transparent); }
    .line { fill: none; stroke: var(--series); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
    .ref { stroke: var(--soft); stroke-width: 1.5; stroke-dasharray: 6 4; }
    .ref-label { fill: var(--soft); }
    .end { fill: var(--series); stroke: var(--bg); stroke-width: 2; }
    .end-label { fill: var(--ink); font-size: 13px; }
    .end-label .soft { fill: var(--soft); }
    .cross { stroke: var(--soft); stroke-width: 1; }
    .marker { fill: var(--series); stroke: var(--bg); stroke-width: 2; }
    .hit { fill: transparent; cursor: crosshair; }
    .tip { position: absolute; top: 0; transform: translateX(12px); pointer-events: none; background: var(--bg);
           border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; font-size: 13px; line-height: 1.45;
           box-shadow: 0 4px 14px color-mix(in srgb, #000 12%, transparent); width: max-content; max-width: 260px; }
    .tip.flip { transform: translateX(calc(-100% - 12px)); }
    .tip.narrow { position: static; transform: none; width: auto; max-width: none; margin-top: 8px; box-shadow: none; }
    .tip span { display: block; color: var(--soft); }
  `,
})
export class LabTimelineComponent {
  readonly points = input.required<LabTimelinePoint[]>();

  protected readonly m = M;
  protected readonly height = HEIGHT;
  protected readonly yTicks = [0, 0.25, 0.5, 0.75, 1];
  protected readonly width = signal(720);
  /** 1-based forecast number under the pointer, or null. */
  protected readonly active = signal<number | null>(null);

  private readonly host = inject(ElementRef<HTMLElement>);

  protected readonly geo = computed(() => {
    const pts = this.points();
    const plotW = Math.max(120, this.width() - M.left - M.right);
    const plotH = HEIGHT - M.top - M.bottom;
    const n = pts.length;
    const x = (i: number) => M.left + (n > 1 ? (i / (n - 1)) * plotW : plotW / 2);
    const y = (v: number) => M.top + (1 - v) * plotH;
    const line = pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.rate).toFixed(1)}`).join('');
    const upper = pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.high).toFixed(1)}`).join('');
    const lower = pts.map((p, i) => `L${x(i).toFixed(1)},${y(p.low).toFixed(1)}`).reverse().join('');
    // End labels: the value beside its point, the reference label beside 50%, kept 16px apart
    let endY = y(pts[n - 1].rate);
    const refY = y(0.5);
    if (Math.abs(endY - refY) < 16) endY = refY + (endY <= refY ? -16 : 16);
    const fmt = (i: number) => new Date(pts[i].date + 'T00:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
    const xTicks = n > 2 && plotW >= 360
      ? [{ i: 0, label: `1 · ${fmt(0)}`, anchor: 'start' },
         { i: Math.floor((n - 1) / 2), label: `${Math.floor((n - 1) / 2) + 1} · ${fmt(Math.floor((n - 1) / 2))}`, anchor: 'middle' },
         { i: n - 1, label: `${n} · ${fmt(n - 1)}`, anchor: 'end' }]
      : [{ i: 0, label: `1 · ${fmt(0)}`, anchor: 'start' }, { i: n - 1, label: `${n} · ${fmt(n - 1)}`, anchor: 'end' }];
    return { x, y, line, band: `${upper}${lower}Z`, plotW, plotH, endY, refY, xTicks };
  });

  protected readonly summary = computed(() => {
    const pts = this.points();
    const last = pts[pts.length - 1];
    if (!last) return '';
    const pct = (v: number) => `${Math.round(v * 100)}%`;
    return `Running share of direction calls that were right, over ${last.n} forecasts: ${pct(last.rate)}, ` +
      `likely between ${pct(last.low)} and ${pct(last.high)}, against a coin flip at 50%.`;
  });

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
    const left = ev.clientX - svg.getBoundingClientRect().left - M.left;
    const n = this.points().length;
    const i = Math.round((left / this.geo().plotW) * (n - 1));
    this.active.set(Math.min(n, Math.max(1, i + 1)));
  }

  protected key(ev: KeyboardEvent): void {
    const n = this.points().length;
    const cur = this.active() ?? n;
    const next = ev.key === 'ArrowLeft' ? cur - 1 : ev.key === 'ArrowRight' ? cur + 1
      : ev.key === 'Home' ? 1 : ev.key === 'End' ? n : null;
    if (next === null) return;
    ev.preventDefault();
    this.active.set(Math.min(n, Math.max(1, next)));
  }
}
