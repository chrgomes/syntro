import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import { CurrencyPipe, DatePipe, PercentPipe } from '@angular/common';

import { Forecast } from '../../models';

/** Next-day forecast per model with its 95% range. */
@Component({
  selector: 'app-forecast-card',
  imports: [CurrencyPipe, DatePipe, PercentPipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <p class="sub">
      Last close {{ forecast().lastClose | currency }} on {{ forecast().lastDate | date: 'mediumDate' }}.
      Forecast for {{ forecast().nextDate | date: 'EEE, MMM d' }}.
    </p>
    @for (m of forecast().models; track m.model) {
      <div class="model">
        <div class="head">
          <span class="name">{{ m.model }}</span>
          <span [class]="'tag ' + (m.expectedReturn >= 0 ? 'good' : 'bad')">
            {{ m.expectedReturn >= 0 ? '▲' : '▼' }} {{ m.expectedReturn | percent: '1.2-2' }}
          </span>
        </div>
        <div class="price">{{ m.price | currency }}</div>
        <div class="range">
          <span>{{ m.low | currency }}</span>
          <div class="range-bar">
            <div class="range-dot" [style.left.%]="position(m.price, m.low, m.high)"></div>
            <div class="range-close" [style.left.%]="position(forecast().lastClose, m.low, m.high)" title="Last close"></div>
          </div>
          <span>{{ m.high | currency }}</span>
        </div>
        <div class="range-caption">95% range · white tick = last close</div>
      </div>
    }
  `,
  styles: `
    .sub { margin: 0 0 12px; font-size: 13px; color: var(--text-muted); }
    .model { padding: 14px 0; border-top: 1px solid var(--grid); }
    .model:first-of-type { border-top: none; padding-top: 4px; }
    .head { display: flex; justify-content: space-between; align-items: center; }
    .name { font-size: 13px; font-weight: 600; }
    .price { font-size: 28px; font-weight: 700; font-family: var(--mono); margin: 6px 0 10px; }
    .range { display: grid; grid-template-columns: auto 1fr auto; gap: 10px; align-items: center;
      font-family: var(--mono); font-size: 11px; color: var(--text-muted); }
    .range-bar { position: relative; height: 6px; border-radius: 3px;
      background: linear-gradient(90deg, var(--negative), var(--surface-raised) 50%, var(--positive)); }
    .range-dot { position: absolute; top: 50%; width: 12px; height: 12px; border-radius: 50%;
      background: var(--accent); border: 2px solid var(--surface); transform: translate(-50%, -50%); }
    .range-close { position: absolute; top: -4px; width: 2px; height: 14px; background: var(--text);
      transform: translateX(-50%); }
    .range-caption { margin-top: 6px; font-size: 11px; color: var(--text-muted); }
  `,
})
export class ForecastCardComponent {
  readonly forecast = input.required<Forecast>();

  position(value: number, low: number, high: number): number {
    if (high <= low) return 50;
    return Math.min(100, Math.max(0, ((value - low) / (high - low)) * 100));
  }
}
