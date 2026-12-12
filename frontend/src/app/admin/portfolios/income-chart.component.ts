import {
  ChangeDetectionStrategy, Component, DestroyRef, ElementRef, afterNextRender, computed, inject, input, signal,
} from '@angular/core';

import { money } from './money';
import { Currency } from './portfolio.models';

const HEIGHT = 220;
const M = { top: 14, right: 8, bottom: 28, left: 56 };
const GAP = 2;

export interface IncomeMonth { month: string; received: number; expected: number }

/**
 * Dividends by month: received (from the ledger) for the last twelve months, then expected for the
 * next twelve, on one money axis. The current month can hold both, stacked. Hover or arrow keys
 * show each month.
 */
@Component({
  selector: 'app-income-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <ul class="legend">
      <li><span class="sw got"></span>Received</li>
      <li><span class="sw exp"></span>Expected (by ex-date)</li>
    </ul>
    @if (hasAny()) {
      @let g = geo();
      <div class="wrap" (mouseleave)="active.set(null)">
        <svg [attr.width]="width()" [attr.height]="height" role="img" [attr.aria-label]="summary()" tabindex="0"
             (keydown)="key($event)" (blur)="active.set(null)">
          <defs>
            <pattern id="inc-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="6" height="6" class="hatch-bg" /><line x1="0" y1="0" x2="0" y2="6" class="hatch-ln" />
            </pattern>
          </defs>
          @for (t of g.ticks; track t) {
            <line class="grid" [attr.x1]="m.left" [attr.x2]="width() - m.right" [attr.y1]="g.y(t)" [attr.y2]="g.y(t)" />
            <text class="tick" [attr.x]="m.left - 8" [attr.y]="g.y(t)" text-anchor="end" dominant-baseline="middle">{{ short(t) }}</text>
          }
          @for (b of g.bars; track b.month; let i = $index) {
            @if (b.got) { <path class="got" [class.dim]="active() !== null && active() !== i" [attr.d]="b.got" /> }
            @if (b.exp) { <path class="exp" [class.dim]="active() !== null && active() !== i" [attr.d]="b.exp" /> }
          }
          <line class="now" [attr.x1]="g.nowX" [attr.x2]="g.nowX" [attr.y1]="m.top" [attr.y2]="height - m.bottom" />
          <text class="tick" [attr.x]="g.nowX + 4" [attr.y]="m.top + 8">now</text>
          @for (t of g.xTicks; track t.i) {
            <text class="tick" [attr.x]="t.x" [attr.y]="height - 8" text-anchor="middle">{{ t.label }}</text>
          }
          @for (b of g.bars; track b.month; let i = $index) {
            <rect class="hit" [attr.x]="b.x - g.step / 2" [attr.y]="m.top" [attr.width]="g.step" [attr.height]="g.plotH"
                  (mouseenter)="active.set(i)" />
          }
        </svg>
        @if (active() !== null) {
          @let b = months()[active()!];
          <div class="tip" [style.left.px]="g.bars[active()!].x" [class.flip]="g.bars[active()!].x > width() * 0.6" role="status">
            <b>{{ label(b.month, true) }}</b>
            @if (b.received) { <span>Received <b>{{ money(b.received, currency()) }}</b></span> }
            @if (b.expected) { <span>Expected <b>{{ money(b.expected, currency()) }}</b></span> }
            @if (!b.received && !b.expected) { <span>Nothing</span> }
          </div>
        }
      </div>
    } @else {
      <p class="note">No dividends received in the last year and none expected.</p>
    }
  `,
  styles: `
    :host { display: block; --bar: var(--series-1); }
    .legend { list-style: none; display: flex; gap: 16px; margin: 0 0 6px; padding: 0; font-size: 12px; color: var(--soft); }
    .legend li { display: inline-flex; align-items: center; gap: 6px; }
    .sw { width: 12px; height: 12px; border-radius: 3px; display: inline-block; }
    .sw.got { background: var(--bar); }
    .sw.exp { background: repeating-linear-gradient(45deg, color-mix(in srgb, var(--bar) 55%, transparent) 0 2px, color-mix(in srgb, var(--bar) 18%, transparent) 2px 5px);
              box-shadow: inset 0 0 0 1px var(--bar); }
    .wrap { position: relative; }
    svg { display: block; overflow: visible; font-size: 12px; }
    svg:focus-visible { outline: 2px solid var(--link); outline-offset: 4px; border-radius: 4px; }
    .grid { stroke: var(--line); stroke-width: 1; }
    .tick { fill: var(--soft); font-variant-numeric: tabular-nums; }
    .got { fill: var(--bar); }
    .exp { fill: url(#inc-hatch); stroke: var(--bar); stroke-width: 1; }
    .hatch-bg { fill: color-mix(in srgb, var(--bar) 18%, transparent); }
    .hatch-ln { stroke: color-mix(in srgb, var(--bar) 60%, transparent); stroke-width: 2.5; }
    .dim { opacity: 0.45; }
    .now { stroke: var(--soft); stroke-width: 1; stroke-dasharray: 3 3; }
    .hit { fill: transparent; }
    .tip { position: absolute; top: 0; transform: translateX(10px); pointer-events: none; background: var(--bg);
           border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; font-size: 13px; line-height: 1.5;
           box-shadow: 0 4px 14px color-mix(in srgb, #000 12%, transparent); width: max-content; }
    .tip.flip { transform: translateX(calc(-100% - 10px)); }
    .tip span { display: block; color: var(--soft); }
  `,
})
export class IncomeChartComponent {
  readonly months = input.required<IncomeMonth[]>();
  readonly currency = input.required<Currency>();

  protected readonly m = M;
  protected readonly height = HEIGHT;
  protected readonly width = signal(720);
  protected readonly active = signal<number | null>(null);
  protected readonly money = money;

  protected readonly hasAny = computed(() => this.months().some((b) => b.received > 0 || b.expected > 0));

  protected readonly geo = computed(() => {
    const ms = this.months();
    const n = ms.length;
    const plotW = Math.max(120, this.width() - M.left - M.right);
    const plotH = HEIGHT - M.top - M.bottom;
    const hi0 = Math.max(...ms.map((b) => b.received + b.expected), 1);
    const ticks = niceTicks(0, hi0, 4);
    const hi = Math.max(hi0, ticks.at(-1)!);
    const step = plotW / n;
    const bw = Math.max(3, Math.min(28, step * 0.62));
    const y = (v: number) => M.top + (1 - v / hi) * plotH;
    const base = y(0);
    const bars = ms.map((b, i) => {
      const x = M.left + step * (i + 0.5);
      const gotTop = y(b.received);
      const hasGot = b.received > 0;
      const expBottom = hasGot ? gotTop - GAP : base;
      const expTop = y(b.received + b.expected) - (hasGot ? GAP : 0);
      return {
        month: b.month, x,
        got: hasGot ? bar(x - bw / 2, bw, gotTop, base, !(b.expected > 0)) : '',
        exp: b.expected > 0 && expBottom - expTop > 0.5 ? bar(x - bw / 2, bw, expTop, expBottom, true) : '',
      };
    });
    const nowI = ms.findIndex((b) => b.month === thisMonth());
    const now = new Date();
    const frac = (now.getDate() - 0.5) / new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate();
    const nowX = M.left + step * ((nowI < 0 ? n / 2 : nowI) + frac);
    const every = step >= 34 ? 2 : step >= 18 ? 3 : 6;
    const xTicks = ms.map((b, i) => ({ i, x: M.left + step * (i + 0.5), label: this.label(b.month, b.month.endsWith('-01') || i === 0) }))
      .filter((t) => t.i % every === 0);
    return { y, bars, ticks, step, plotH, nowX, xTicks };
  });

  protected readonly summary = computed(() => {
    const ms = this.months();
    const got = ms.reduce((s, b) => s + b.received, 0);
    const exp = ms.reduce((s, b) => s + b.expected, 0);
    const c = this.currency();
    return `Dividends by month: ${money(got, c)} received in the last twelve months, ${money(exp, c)} expected in the next twelve.`;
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

  protected key(ev: KeyboardEvent): void {
    const n = this.months().length;
    const cur = this.active();
    const next = ev.key === 'ArrowRight' ? (cur === null ? 0 : Math.min(n - 1, cur + 1))
      : ev.key === 'ArrowLeft' ? (cur === null ? n - 1 : Math.max(0, cur - 1))
      : ev.key === 'Escape' ? null : undefined;
    if (next === undefined) return;
    ev.preventDefault();
    this.active.set(next);
  }

  protected short(v: number): string {
    const c = this.currency();
    if (Math.abs(v) >= 1e4) return money(v / 1e3, c, false, 0) + 'k';
    return money(v, c, false, 0);
  }

  protected label(month: string, withYear = false): string {
    return new Date(`${month}-01T00:00:00Z`).toLocaleDateString('en-CA', {
      month: 'short', ...(withYear ? { year: 'numeric' } : {}), timeZone: 'UTC',
    });
  }
}

function thisMonth(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

/** A bar from top to bottom, its top corners rounded (4px) when `round`. */
function bar(x: number, w: number, top: number, bottom: number, round: boolean): string {
  const h = bottom - top;
  const r = round ? Math.min(4, w / 2, h) : 0;
  return `M${x},${bottom}V${top + r}` + (r ? `Q${x},${top} ${x + r},${top}` : '') + `H${x + w - r}` +
    (r ? `Q${x + w},${top} ${x + w},${top + r}` : '') + `V${bottom}Z`;
}

function niceTicks(min: number, max: number, count: number): number[] {
  const raw = (max - min) / Math.max(count, 1);
  const mag = Math.pow(10, Math.floor(Math.log10(raw || 1)));
  const stepV = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  const ticks: number[] = [];
  for (let v = 0; v <= max + stepV * 0.5; v += stepV) ticks.push(Number(v.toFixed(10)));
  return ticks;
}
