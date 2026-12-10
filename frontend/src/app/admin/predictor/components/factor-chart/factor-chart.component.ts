import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { PercentPipe } from '@angular/common';

import { FactorImportance } from '../../models';

/**
 * Diverging bar chart: how much worse the model gets without each factor group.
 * Bars to the right = the group helps; to the left = it adds noise.
 */
@Component({
  selector: 'app-factor-chart',
  imports: [PercentPipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="axis">
      <span>Adds noise</span>
      <span>Helps</span>
    </div>
    @for (row of rows(); track row.group) {
      <div class="row" [title]="row.features.join(', ')">
        <span class="label">{{ row.group }}</span>
        <div class="track">
          <div class="center"></div>
          <div
            class="bar"
            [class.positive]="row.change > 0"
            [style.left.%]="row.change > 0 ? 50 : 50 - row.pct"
            [style.width.%]="row.pct"
          ></div>
        </div>
        <span class="value" [class]="'tag ' + row.verdictClass">
          {{ row.change > 0 ? '+' : '' }}{{ row.change | percent: '1.2-2' }}
        </span>
      </div>
    }
    <p class="note">
      Error change when the group is removed, tested on the first 80% of history. Hover a row to see its
      features.
    </p>
  `,
  styles: `
    :host { display: block; }
    .axis {
      display: flex; justify-content: space-between;
      font-size: 11px; color: var(--text-muted);
      margin: 0 92px 6px 104px;
    }
    .row {
      display: grid; grid-template-columns: 96px 1fr 84px;
      align-items: center; gap: 8px; padding: 6px 0;
    }
    .label { font-size: 13px; font-weight: 500; }
    .track { position: relative; height: 18px; background: var(--surface-raised); border-radius: 4px; }
    .center { position: absolute; left: 50%; top: -3px; bottom: -3px; width: 1px; background: var(--text-muted); }
    .bar { position: absolute; top: 3px; bottom: 3px; border-radius: 3px; background: var(--negative); opacity: 0.85; }
    .bar.positive { background: var(--positive); }
    .value { justify-self: end; font-family: var(--mono); font-size: 12px; }
    .note { margin: 12px 0 0; font-size: 12px; color: var(--text-muted); }
  `,
})
export class FactorChartComponent {
  readonly factors = input.required<FactorImportance[]>();

  readonly rows = computed(() => {
    const items = this.factors();
    const max = Math.max(...items.map((f) => Math.abs(f.change)), 1e-9);
    return items.map((f) => ({
      ...f,
      pct: (Math.abs(f.change) / max) * 48,
      verdictClass: f.verdict === 'helps' ? 'good' : f.verdict === 'hurts' ? 'bad' : 'neutral',
    }));
  });
}
