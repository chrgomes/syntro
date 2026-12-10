import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import { DecimalPipe, PercentPipe } from '@angular/common';

import { ModelScore } from '../../models';

/** Walk-forward scores for each model compared with the naive baseline. */
@Component({
  selector: 'app-metrics-table',
  imports: [DecimalPipe, PercentPipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <table>
      <thead>
        <tr>
          <th>Model</th>
          <th class="num">Price MAE</th>
          <th class="num">vs naive</th>
          <th class="num">Direction</th>
        </tr>
      </thead>
      <tbody>
        @for (s of scores(); track s.model) {
          <tr [class.baseline]="s.direction === null">
            <td>{{ s.model }}</td>
            <td class="num">{{ s.mae | number: '1.3-3' }}</td>
            <td class="num">
              @if (s.direction === null) {
                <span class="muted">baseline</span>
              } @else {
                <span [class]="'tag ' + (s.vsNaive < 0 ? 'good' : 'bad')">
                  {{ s.vsNaive > 0 ? '+' : '' }}{{ s.vsNaive | percent: '1.1-1' }}
                </span>
              }
            </td>
            <td class="num">
              @if (s.direction === null) {
                <span class="muted">n/a</span>
              } @else {
                <span [class.good-text]="(s.direction ?? 0) > 0.52">{{ s.direction | percent: '1.1-1' }}</span>
              }
            </td>
          </tr>
        }
      </tbody>
    </table>
  `,
  styles: `
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th {
      text-align: left; font-weight: 500; color: var(--text-muted);
      font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em;
      padding: 0 8px 8px; border-bottom: 1px solid var(--border);
    }
    td { padding: 10px 8px; border-bottom: 1px solid var(--grid); }
    tr:last-child td { border-bottom: none; }
    .num { text-align: right; font-family: var(--mono); }
    th.num { font-family: inherit; }
    .baseline td { color: var(--text-muted); }
    .muted { color: var(--text-muted); }
    .good-text { color: var(--positive); }
  `,
})
export class MetricsTableComponent {
  readonly scores = input.required<ModelScore[]>();
}
