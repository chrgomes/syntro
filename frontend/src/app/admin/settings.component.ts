import { ChangeDetectionStrategy, ChangeDetectorRef, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AdminApiService } from '../core/admin-api.service';
import { errorMessage } from '../core/format';
import { SETTING_LABELS, SettingKey, SiteSettings } from '../core/models';

@Component({
  selector: 'app-admin-settings',
  imports: [FormsModule],
  template: `
    <h1>Site settings</h1>
    <p class="note" style="margin-bottom:18px">Corporate details shown on the Contact page, footer and disclosures. Leave a field empty and the site shows “to be published”. Do not enter details that are not yet confirmed.</p>
    <form class="form" (ngSubmit)="save()">
      @for (k of keys; track k) {
        <div>
          <label [for]="'s-' + k">{{ labels[k] }}</label>
          @if (k === 'office_address' || k === 'registration_status') {
            <textarea [id]="'s-' + k" [name]="k" [(ngModel)]="values[k]" style="min-height:90px"></textarea>
          } @else {
            <input [id]="'s-' + k" [name]="k" [(ngModel)]="values[k]">
          }
        </div>
      }
      @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
      @if (saved()) { <p class="ok" role="status">Saved. Visitors see the new details on their next page load.</p> }
      <div><button class="btn ink" type="submit">Save settings</button></div>
    </form>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class SettingsComponent {
  private api = inject(AdminApiService);
  private cdr = inject(ChangeDetectorRef);
  labels = SETTING_LABELS;
  keys = Object.keys(SETTING_LABELS) as SettingKey[];
  values: Record<SettingKey, string> = { office_address: '', phone: '', contact_email: '', registration_status: '', linkedin_url: '' };
  saved = signal(false);
  error = signal('');

  constructor() {
    this.api.settings().subscribe({
      next: s => { this.assign(s); this.saved.set(false); },
      error: e => this.error.set(errorMessage(e)),
    });
  }

  private assign(s: SiteSettings) {
    for (const k of this.keys) this.values[k] = s[k] ?? '';
    this.values = { ...this.values };
    this.cdr.markForCheck();
  }

  save() {
    this.saved.set(false);
    this.error.set('');
    if (this.values.linkedin_url && !this.values.linkedin_url.startsWith('https://')) {
      this.error.set('The LinkedIn URL must start with https://');
      return;
    }
    this.api.saveSettings(this.values).subscribe({
      next: s => { this.assign(s); this.saved.set(true); },
      error: e => this.error.set(errorMessage(e)),
    });
  }
}
