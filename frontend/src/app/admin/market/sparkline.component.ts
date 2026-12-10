import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import { SparkPoint } from './market.models';

const W = 120;
const H = 32;

/** Small trend line of recent closes: green when up over the period, red when down. */
@Component({
  selector: 'app-sparkline',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (path(); as p) {
      <svg [attr.viewBox]="'0 0 ' + w + ' ' + h" [attr.width]="w" [attr.height]="h" role="img" [attr.aria-label]="label()">
        <path [attr.d]="p" fill="none" [attr.stroke]="up() ? 'var(--positive)' : 'var(--negative)'" stroke-width="1.5"
              stroke-linejoin="round" stroke-linecap="round" />
      </svg>
    } @else {
      <span class="soft" style="font-size:12px">no saved prices</span>
    }
  `,
  styles: `:host { display: inline-flex; vertical-align: middle; } svg { display: block; overflow: visible; }`,
})
export class SparklineComponent {
  readonly points = input.required<SparkPoint[]>();
  readonly w = W;
  readonly h = H;

  readonly change = computed(() => {
    const p = this.points();
    return p.length > 1 ? p[p.length - 1].close / p[0].close - 1 : null;
  });

  readonly up = computed(() => (this.change() ?? 0) >= 0);

  readonly label = computed(() => {
    const c = this.change();
    return c === null ? 'Trend' : `${this.points().length}-day trend: ${c >= 0 ? 'up' : 'down'} ${Math.abs(c * 100).toFixed(1)}%`;
  });

  readonly path = computed(() => {
    const p = this.points();
    if (p.length < 2) return null;
    const closes = p.map((x) => x.close);
    const min = Math.min(...closes);
    const span = Math.max(...closes) - min || 1;
    return closes
      .map((c, i) => `${i ? 'L' : 'M'}${((i / (closes.length - 1)) * W).toFixed(1)},${(H - 2 - ((c - min) / span) * (H - 4)).toFixed(1)}`)
      .join('');
  });
}
