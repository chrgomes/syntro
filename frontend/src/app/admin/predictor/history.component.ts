import { CurrencyPipe, DatePipe, PercentPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { ArchiveFilter, ModelVersion, REVIEW_STATUSES, ReviewStatus, RunSummary, TrackRecord } from './models';
import { PredictorApiService } from './predictor-api.service';

const DIRECTION_LABEL: Record<RunSummary['direction'], string> = { up: '↑ Up', down: '↓ Down', flat: '→ Flat' };

const VERDICT_LABEL: Record<RunSummary['verdict'], string> = {
  good: 'Edge confirmed',
  warn: 'Weak edge',
  bad: 'No edge',
};

/** Saved Predictor runs: track record, scoring against real closes, admin review and notes. */
@Component({
  selector: 'app-predictor-history',
  imports: [FormsModule, DatePipe, CurrencyPipe, PercentPipe, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="head">
      <div>
        <h1>Forecast history</h1>
        <p class="soft">Every live and uploaded run is saved permanently, with the model version that made it. Once a forecast day has passed, check the real close to see how it did.</p>
      </div>
      <div class="links">
        <a routerLink="../lab" class="btn line sm">Performance Lab</a>
        <a routerLink=".." class="btn line sm">Back to Predictor</a>
      </div>
    </div>

    <section class="record" aria-label="Track record">
      <div><span>Scored forecasts</span><b>{{ record().scored }}</b></div>
      <div><span>Beat "no change"</span><b>{{ record().scored ? (record().beatNaive | percent: '1.0-0') : '–' }}</b></div>
      <div><span>Direction right</span><b>{{ record().scored ? (record().directionHit | percent: '1.0-0') : '–' }}</b></div>
      <div><span>Inside 95% range</span><b>{{ record().scored ? (record().inRange | percent: '1.0-0') : '–' }}</b></div>
      <div>
        <span>Avg error vs naive</span>
        <b>
          @if (record().scored) {
            {{ record().meanAbsError | percent: '1.2-2' }} <small class="soft">/ {{ record().meanAbsNaiveError | percent: '1.2-2' }}</small>
          } @else { – }
        </b>
      </div>
    </section>
    <p class="note">
      A model only has an edge if it beats "no change" more than half the time and its average error is lower than the naive one, over many forecasts.
      Archived runs always count here, so hiding a miss can't improve the record.
    </p>

    @if (versions().length) {
      <details class="versions">
        <summary>Model versions ({{ versions().length }})</summary>
        <div class="scroll">
          <table>
            <thead><tr><th>Version</th><th>Recorded</th><th>Runs</th><th>Scored</th><th>Beat "no change"</th><th>Direction right</th><th>Avg error vs naive</th></tr></thead>
            <tbody>
              @for (v of versions(); track v.id) {
                <tr>
                  <td><b>{{ v.name }} v{{ v.version }}</b>@if (v.current) { <span class="pill new">current</span> }
                    <span class="soft desc">{{ v.description }}</span></td>
                  <td style="white-space:nowrap">{{ v.created_at + 'Z' | date: 'MMM d, y' }}</td>
                  <td>{{ v.runs }}</td>
                  <td>{{ v.trackRecord.scored }}</td>
                  <td>{{ v.trackRecord.scored ? (v.trackRecord.beatNaive | percent: '1.0-0') : '–' }}</td>
                  <td>{{ v.trackRecord.scored ? (v.trackRecord.directionHit | percent: '1.0-0') : '–' }}</td>
                  <td>
                    @if (v.trackRecord.scored) {
                      {{ v.trackRecord.meanAbsError | percent: '1.2-2' }} <span class="soft">/ {{ v.trackRecord.meanAbsNaiveError | percent: '1.2-2' }}</span>
                    } @else { – }
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </details>
    }

    <div class="toolbar">
      <div><label for="h-ticker">Ticker</label>
        <input id="h-ticker" type="search" placeholder="e.g. AAPL" [ngModel]="ticker()" (ngModelChange)="ticker.set($event)" (keyup.enter)="load(1)"></div>
      <div><label for="h-status">Review</label>
        <select id="h-status" [ngModel]="status()" (ngModelChange)="status.set($event); load(1)">
          <option value="">All</option>
          @for (s of statuses; track s.value) { <option [value]="s.value">{{ s.label }}</option> }
        </select></div>
      <div><label for="h-model">Model</label>
        <select id="h-model" [ngModel]="modelVersionId()" (ngModelChange)="modelVersionId.set(+$event); load(1)">
          <option [value]="0">All versions</option>
          @for (v of versions(); track v.id) { <option [value]="v.id">{{ v.name }} v{{ v.version }}</option> }
        </select></div>
      <div><label for="h-archived">Show</label>
        <select id="h-archived" [ngModel]="archived()" (ngModelChange)="archived.set($event); load(1)">
          <option value="active">Active runs</option>
          <option value="archived">Archived runs</option>
          <option value="all">All runs</option>
        </select></div>
      <button class="btn line sm" type="button" (click)="load(1)">Filter</button>
      <button class="btn ink sm" type="button" (click)="check()" [disabled]="checking()">
        {{ checking() ? 'Checking…' : 'Check real closes' }}
      </button>
    </div>
    @if (message()) { <p class="note" role="status">{{ message() }}</p> }
    @if (error()) { <p class="err" role="alert">{{ error() }}</p> }

    <div class="scroll">
      <table class="stack">
        <thead>
          <tr><th>Run</th><th>Stock</th><th>Forecast for</th><th>Last close</th><th>Forecast</th><th>Actual</th><th>Result</th><th>Verdict</th><th>Review</th></tr>
        </thead>
        <tbody>
          @for (r of items(); track r.id) {
            <tr class="click" [class.sel]="selected()?.id === r.id" (click)="select(r)" (keyup.enter)="select(r)" tabindex="0">
              <td data-l="Run" style="white-space:nowrap">#{{ r.id }} · {{ r.created_at + 'Z' | date: 'MMM d, HH:mm' }}
                <span class="soft range">v{{ r.model_version.version }}@if (r.archived_at) { · <span class="pill">Archived</span> }</span></td>
              <td data-l="Stock"><b>{{ r.ticker ?? r.label }}</b>@if (r.market) { <span class="soft"> vs {{ r.market }}</span> }</td>
              <td data-l="Forecast for">{{ r.next_date | date: 'MMM d, y' }}</td>
              <td data-l="Last close">{{ r.last_close | currency }}</td>
              <td data-l="Forecast">{{ r.forecast_price | currency }}
                <span class="soft range">{{ r.forecast_low | currency }}–{{ r.forecast_high | currency }}</span>
                <span class="soft range" [title]="'Chance the called direction is right, from the forecast range'">{{ directionLabel[r.direction] }} · {{ r.confidence | percent: '1.0-0' }} sure</span></td>
              <td data-l="Actual">{{ r.actual_close !== null ? (r.actual_close | currency) : (r.source === 'upload' ? 'n/a' : 'pending') }}</td>
              <td data-l="Result">
                @if (r.score; as s) {
                  <span class="pill" [class.good]="s.beatNaive" [class.bad]="!s.beatNaive">{{ s.beatNaive ? 'Beat naive' : 'Missed' }}</span>
                  <span class="soft"> {{ s.directionHit ? '↗ direction' : '✗ direction' }}</span>
                } @else { <span class="soft">–</span> }
              </td>
              <td data-l="Verdict"><span class="pill" [class]="'pill v-' + r.verdict">{{ verdictLabel[r.verdict] }}</span></td>
              <td data-l="Review"><span class="pill" [class.new]="r.review_status === 'pending'">{{ statusLabel(r.review_status) }}</span></td>
            </tr>
          } @empty {
            <tr><td colspan="9" class="soft">{{ loading() ? 'Loading…' : 'No saved runs yet. Run a live ticker or upload a CSV on the Predictor page.' }}</td></tr>
          }
        </tbody>
      </table>
    </div>
    <p class="note" style="margin-top:12px">
      {{ total() }} total
      @if (page() > 1) { · <button class="btn line sm" type="button" (click)="load(page() - 1)">Previous</button> }
      @if (page() * 25 < total()) { · <button class="btn line sm" type="button" (click)="load(page() + 1)">Next</button> }
    </p>

    @if (selected(); as s) {
      <section class="panel" aria-label="Run detail">
        <h2 style="font-size:24px;font-weight:600">Run #{{ s.id }} · {{ s.ticker ?? s.label }}</h2>
        <p class="note">
          {{ s.source === 'live' ? 'Live data' : 'Uploaded CSV' }} · created {{ s.created_at + 'Z' | date: 'medium' }} ·
          model {{ s.model_version.name }} v{{ s.model_version.version }} ·
          {{ s.model }} forecast {{ s.forecast_price | currency }} for {{ s.next_date | date: 'mediumDate' }}
          (95% range {{ s.forecast_low | currency }}–{{ s.forecast_high | currency }})
        </p>
        @if (s.archived_at) {
          <p class="note">Archived {{ s.archived_at + 'Z' | date: 'medium' }}. Hidden from the default list; still counted in the track record.</p>
        }
        @if (s.score; as sc) {
          <p>
            Actual close {{ s.actual_close | currency }}: forecast error {{ sc.error | percent: '1.2-2' }} vs
            {{ sc.naiveError | percent: '1.2-2' }} for "no change" ·
            {{ sc.directionHit ? 'direction right' : 'direction wrong' }} ·
            {{ sc.inRange ? 'inside' : 'outside' }} the 95% range
          </p>
        }
        <div class="row2">
          <div><label for="d-review">Review status</label>
            <select id="d-review" [(ngModel)]="editStatus">
              @for (st of statuses; track st.value) { <option [value]="st.value">{{ st.label }}</option> }
            </select></div>
        </div>
        <label for="d-notes" style="margin-top:14px">Notes</label>
        <textarea id="d-notes" rows="4" maxlength="4000" [(ngModel)]="editNotes" placeholder="What did you conclude from this forecast?"></textarea>
        <div class="actions">
          <button class="btn ink sm" type="button" (click)="save(s)">Save</button>
          <a class="btn line sm" [routerLink]="['..']" [queryParams]="{ run: s.id }">Open in Predictor</a>
          <button class="btn line sm" type="button" (click)="toggleArchive(s)">{{ s.archived_at ? 'Restore' : 'Archive' }}</button>
        </div>
      </section>
    }
  `,
  styles: `
    .head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; }
    .head h1 { margin-bottom: 6px; }
    .head p { margin: 0 0 18px; }
    .links { display: flex; gap: 8px; flex-wrap: wrap; justify-content: flex-end; }
    .record { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin-bottom: 8px; }
    .record div { background: var(--panel); border-radius: 12px; padding: 14px 16px; display: flex; flex-direction: column; gap: 2px; }
    .record span { font-size: 13px; color: var(--soft); }
    .record b { font-size: 24px; font-weight: 600; }
    .record small { font-size: 14px; font-weight: 400; }
    .range { display: block; font-size: 12px; }
    .pill.good { background: color-mix(in srgb, #1f8a5b 18%, transparent); border-color: transparent; }
    .pill.bad { background: color-mix(in srgb, var(--err) 14%, transparent); border-color: transparent; }
    .pill.v-good { background: color-mix(in srgb, #1f8a5b 18%, transparent); border-color: transparent; }
    .pill.v-warn { background: color-mix(in srgb, #d98a00 20%, transparent); border-color: transparent; }
    .pill.v-bad { background: transparent; }
    .actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 14px; }
    .versions { margin: 4px 0 18px; }
    .versions summary { cursor: pointer; font-weight: 600; padding: 6px 0; }
    .versions .desc { display: block; font-size: 12px; max-width: 46ch; white-space: normal; }
  `,
})
export class PredictorHistoryComponent implements OnInit {
  readonly directionLabel = DIRECTION_LABEL;
  private readonly api = inject(PredictorApiService);

  readonly statuses = REVIEW_STATUSES;
  readonly verdictLabel = VERDICT_LABEL;

  readonly items = signal<RunSummary[]>([]);
  readonly total = signal(0);
  readonly page = signal(1);
  readonly record = signal<TrackRecord>({ scored: 0 });
  readonly ticker = signal('');
  readonly status = signal('');
  readonly modelVersionId = signal(0);
  readonly archived = signal<ArchiveFilter>('active');
  readonly versions = signal<ModelVersion[]>([]);
  readonly selected = signal<RunSummary | null>(null);
  readonly loading = signal(false);
  readonly checking = signal(false);
  readonly error = signal('');
  readonly message = signal('');

  editStatus: ReviewStatus = 'pending';
  editNotes = '';

  ngOnInit(): void {
    this.load(1);
    this.loadVersions();
  }

  loadVersions(): void {
    this.api.modelVersions().subscribe({ next: (v) => this.versions.set(v), error: () => this.versions.set([]) });
  }

  load(page: number): void {
    this.loading.set(true);
    this.error.set('');
    this.api
      .runs({
        ticker: this.ticker().trim().toUpperCase() || undefined,
        reviewStatus: this.status() || undefined,
        modelVersionId: this.modelVersionId() || undefined,
        archived: this.archived(),
        page,
      })
      .subscribe({
        next: (r) => {
          this.items.set(r.items);
          this.total.set(r.total);
          this.page.set(r.page);
          this.record.set(r.trackRecord);
          this.loading.set(false);
          const sel = this.selected();
          if (sel) this.selected.set(r.items.find((i) => i.id === sel.id) ?? null);
        },
        error: (e: Error) => {
          this.error.set(e.message);
          this.loading.set(false);
        },
      });
  }

  select(r: RunSummary): void {
    this.selected.set(r);
    this.editStatus = r.review_status;
    this.editNotes = r.notes;
  }

  statusLabel(s: ReviewStatus): string {
    return REVIEW_STATUSES.find((x) => x.value === s)?.label ?? s;
  }

  save(r: RunSummary): void {
    this.api.updateRun(r.id, { review_status: this.editStatus, notes: this.editNotes }).subscribe({
      next: (updated) => {
        this.items.update((list) => list.map((i) => (i.id === updated.id ? updated : i)));
        this.selected.set(updated);
        this.message.set(`Run #${updated.id} saved.`);
      },
      error: (e: Error) => this.error.set(e.message),
    });
  }

  /** Runs are never deleted: archiving hides one from the default list, restoring brings it back. */
  toggleArchive(r: RunSummary): void {
    const archive = !r.archived_at;
    this.api.updateRun(r.id, { archived: archive }).subscribe({
      next: (updated) => {
        this.selected.set(updated);
        this.message.set(`Run #${r.id} ${archive ? 'archived' : 'restored'}.`);
        this.load(this.page());
      },
      error: (e: Error) => this.error.set(e.message),
    });
  }

  check(): void {
    this.checking.set(true);
    this.error.set('');
    this.api.checkActuals().subscribe({
      next: (c) => {
        this.checking.set(false);
        const parts = [`Checked ${c.checked} due run${c.checked === 1 ? '' : 's'}`, `${c.updated} scored`];
        if (c.waiting) parts.push(`${c.waiting} still waiting for the close`);
        if (c.failed.length) parts.push(`${c.failed.length} failed (${c.failed.map((f) => f.ticker).join(', ')})`);
        this.message.set(parts.join(' · ') + '.');
        this.load(this.page());
        this.loadVersions();
      },
      error: (e: Error) => {
        this.checking.set(false);
        this.error.set(e.message);
      },
    });
  }
}
