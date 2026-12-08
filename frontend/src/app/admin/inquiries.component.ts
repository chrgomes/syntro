import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AdminApiService } from '../core/admin-api.service';
import { errorMessage } from '../core/format';
import { INQUIRY_STATUSES, Inquiry, InquiryStatus } from '../core/models';

@Component({
  selector: 'app-inquiries',
  imports: [FormsModule, DatePipe],
  template: `
    <h1>Inquiries</h1>
    <div class="toolbar">
      <div><label for="i-status">Status</label>
        <select id="i-status" [ngModel]="status()" (ngModelChange)="status.set($event); load(1)">
          <option value="">All</option>
          @for (s of statuses; track s.value) { <option [value]="s.value">{{ s.label }}</option> }
        </select></div>
      <div><label for="i-q">Search</label>
        <input id="i-q" type="search" placeholder="Name, organization, email, subject" [ngModel]="q()" (ngModelChange)="q.set($event)" (keyup.enter)="load(1)"></div>
      <button class="btn line sm" type="button" (click)="load(1)">Search</button>
      <button class="btn line sm" type="button" (click)="exportCsv()">Export CSV</button>
    </div>
    @if (error()) { <p class="err" role="alert">{{ error() }}</p> }

    <div class="scroll">
      <table class="stack">
        <thead><tr><th>Received</th><th>Name</th><th>Organization</th><th>Category</th><th>Subject</th><th>Status</th></tr></thead>
        <tbody>
          @for (i of items(); track i.id) {
            <tr class="click" [class.sel]="selected()?.id === i.id" (click)="select(i)" (keyup.enter)="select(i)" tabindex="0">
              <td data-l="Received" style="white-space:nowrap">{{ i.created_at + 'Z' | date: 'medium' }}</td>
              <td data-l="Name">{{ i.full_name }}</td>
              <td data-l="Organization">{{ i.organization }}</td>
              <td data-l="Category">{{ i.category }}</td>
              <td data-l="Subject">{{ i.subject }}</td>
              <td data-l="Status"><span class="pill" [class.new]="i.status === 'new'">{{ label(i.status) }}</span></td>
            </tr>
          } @empty {
            <tr><td colspan="6" class="soft">{{ loading() ? 'Loading…' : 'No inquiries found.' }}</td></tr>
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
      <section class="panel" aria-label="Inquiry detail">
        <h2 style="font-size:24px;font-weight:600">{{ s.subject }}</h2>
        <p class="note">#{{ s.id }} · {{ s.category }} · received {{ s.created_at + 'Z' | date: 'medium' }} · consent recorded {{ s.consent_at + 'Z' | date: 'medium' }}</p>
        <p><b>{{ s.full_name }}</b>, {{ s.organization }} · <a [href]="'mailto:' + s.email">{{ s.email }}</a></p>
        <p style="white-space:pre-wrap;background:var(--bg);border-radius:10px;padding:14px">{{ s.message }}</p>
        <div class="row2">
          <div><label for="d-status">Status</label>
            <select id="d-status" [(ngModel)]="editStatus">@for (st of statuses; track st.value) { <option [value]="st.value">{{ st.label }}</option> }</select></div>
        </div>
        <div style="margin-top:12px"><label for="d-notes">Internal notes</label><textarea id="d-notes" [(ngModel)]="editNotes" maxlength="5000"></textarea></div>
        <div class="toolbar" style="margin-top:14px">
          <button class="btn ink sm" type="button" (click)="save()">Save</button>
          <button class="btn danger sm" type="button" (click)="remove()">Delete</button>
          <button class="btn line sm" type="button" (click)="selected.set(null)">Close</button>
          @if (saved()) { <span class="note" role="status">Saved</span> }
        </div>
      </section>
    }`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class InquiriesComponent {
  private api = inject(AdminApiService);
  statuses = INQUIRY_STATUSES;
  status = signal('');
  q = signal('');
  items = signal<Inquiry[]>([]);
  total = signal(0);
  page = signal(1);
  loading = signal(false);
  error = signal('');
  selected = signal<Inquiry | null>(null);
  saved = signal(false);
  editStatus: InquiryStatus = 'new';
  editNotes = '';

  constructor() { this.load(1); }

  label(v: string) { return INQUIRY_STATUSES.find(s => s.value === v)?.label ?? v; }

  load(page: number) {
    this.loading.set(true);
    this.api.inquiries({ status: this.status(), q: this.q(), page }).subscribe({
      next: r => { this.items.set(r.items); this.total.set(r.total); this.page.set(page); this.loading.set(false); this.error.set(''); },
      error: e => { this.loading.set(false); this.error.set(errorMessage(e)); },
    });
  }

  select(i: Inquiry) {
    this.selected.set(i);
    this.editStatus = i.status;
    this.editNotes = i.notes;
    this.saved.set(false);
  }

  save() {
    const s = this.selected();
    if (!s) return;
    this.api.updateInquiry(s.id, { status: this.editStatus, notes: this.editNotes }).subscribe({
      next: u => { this.items.update(list => list.map(x => (x.id === u.id ? u : x))); this.selected.set(u); this.saved.set(true); },
      error: e => this.error.set(errorMessage(e)),
    });
  }

  remove() {
    const s = this.selected();
    if (!s || !confirm(`Permanently delete the inquiry from ${s.full_name}? This cannot be undone.`)) return;
    this.api.deleteInquiry(s.id).subscribe({
      next: () => { this.selected.set(null); this.load(this.page()); },
      error: e => this.error.set(errorMessage(e)),
    });
  }

  exportCsv() {
    this.api.exportInquiries(this.status() || undefined).subscribe({
      next: blob => {
        const url = URL.createObjectURL(blob);
        const a = Object.assign(document.createElement('a'), { href: url, download: 'syntro-inquiries.csv' });
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      },
      error: e => this.error.set(errorMessage(e)),
    });
  }
}
