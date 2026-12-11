import { DatePipe, PercentPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { LabGroup, LabReport, ModelVersion } from '../models';
import { PredictorApiService } from '../predictor-api.service';
import { LabTimelineComponent } from './lab-timeline.component';

type Breakdown = 'byTicker' | 'byModelVersion' | 'byModel' | 'byVerdict' | 'byMonth';

/**
 * Prediction Performance Lab: how saved forecasts did against real closes, with margins of
 * error, baselines, calibration and breakdowns. Archived runs count; repeats of the same
 * stock, day and model version count once (the first run).
 */
@Component({
  selector: 'app-predictor-lab',
  imports: [FormsModule, RouterLink, PercentPipe, DatePipe, LabTimelineComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './lab.component.html',
  styleUrl: './lab.component.css',
  host: { class: 'chart-theme' },
})
export class PredictorLabComponent implements OnInit {
  private readonly api = inject(PredictorApiService);

  /** Optional ?ticker= from a link. */
  readonly tickerParam = input<string | undefined>(undefined, { alias: 'ticker' });

  readonly report = signal<LabReport | null>(null);
  readonly versions = signal<ModelVersion[]>([]);
  readonly loading = signal(false);
  readonly checking = signal(false);
  readonly error = signal('');
  readonly message = signal('');

  readonly ticker = signal('');
  readonly modelVersionId = signal(0);
  readonly since = signal('');
  readonly until = signal('');
  readonly breakdown = signal<Breakdown>('byTicker');

  readonly breakdowns: { key: Breakdown; label: string; note: string }[] = [
    { key: 'byTicker', label: 'Stock', note: 'Some stocks may simply be easier to call than others.' },
    { key: 'byModelVersion', label: 'Model version', note: 'Compare versions only over similar periods: markets change.' },
    { key: 'byModel', label: 'Headline model', note: 'The model with the lowest walk-forward error makes each headline forecast.' },
    { key: 'byVerdict', label: 'Walk-forward verdict', note: 'Does a better backtest verdict lead to better live results? If not, the verdict is not a useful filter.' },
    { key: 'byMonth', label: 'Month', note: 'A falling hit rate or rising error over time is a sign of drift.' },
  ];

  readonly rows = computed<LabGroup[]>(() => this.report()?.[this.breakdown()] ?? []);
  readonly breakdownLabel = computed(() => this.breakdowns.find((b) => b.key === this.breakdown())?.label ?? '');
  readonly breakdownNote = computed(() => this.breakdowns.find((b) => b.key === this.breakdown())?.note ?? '');
  readonly filtered = computed(() => !!(this.ticker() || this.modelVersionId() || this.since() || this.until()));

  ngOnInit(): void {
    const t = this.tickerParam();
    if (t) this.ticker.set(t.toUpperCase());
    this.api.modelVersions().subscribe({ next: (v) => this.versions.set(v), error: () => this.versions.set([]) });
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.error.set('');
    this.api.lab({
      ticker: this.ticker() || undefined,
      modelVersionId: this.modelVersionId() || undefined,
      since: this.since() || undefined,
      until: this.until() || undefined,
    }).subscribe({
      next: (r) => {
        this.report.set(r);
        this.loading.set(false);
      },
      error: (e: Error) => {
        this.error.set(e.message);
        this.loading.set(false);
      },
    });
  }

  clear(): void {
    this.ticker.set('');
    this.modelVersionId.set(0);
    this.since.set('');
    this.until.set('');
    this.load();
  }

  check(): void {
    this.checking.set(true);
    this.message.set('');
    this.error.set('');
    this.api.checkActuals().subscribe({
      next: (c) => {
        this.checking.set(false);
        const parts = [`Checked ${c.checked} due forecast${c.checked === 1 ? '' : 's'}`, `${c.updated} newly scored`];
        if (c.waiting) parts.push(`${c.waiting} still waiting for the close`);
        if (c.failed.length) parts.push(`${c.failed.length} failed (${c.failed.map((f) => f.ticker).join(', ')})`);
        this.message.set(parts.join(' · ') + '.');
        this.load();
      },
      error: (e: Error) => {
        this.checking.set(false);
        this.error.set(e.message);
      },
    });
  }

  /** Skill to the whole percent shown, so a tiny edge doesn't read as "+0%" in green. */
  roundSkill(x: number): number {
    return Math.round(x * 100) / 100 || 0;
  }

  abs(x: number | null | undefined): number {
    return Math.abs(x ?? 0);
  }

  /** "between 41% and 67%", or '' without an interval. */
  between(low: number | null | undefined, high: number | null | undefined): string {
    if (low == null || high == null) return '';
    return `${Math.round(low * 100)}% to ${Math.round(high * 100)}%`;
  }
}
