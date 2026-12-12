import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import { AbstractControl, FormBuilder, ReactiveFormsModule, ValidationErrors, Validators } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { catchError, of } from 'rxjs';
import { ApiService } from '../core/api.service';
import { errorMessage, fieldErrors } from '../core/format';
import { INQUIRY_CATEGORIES, InquiryCategory, SiteSettings } from '../core/models';

const FREE = ['gmail.com', 'googlemail.com', 'yahoo.com', 'yahoo.ca', 'hotmail.com', 'outlook.com', 'live.com',
  'msn.com', 'icloud.com', 'me.com', 'aol.com', 'proton.me', 'protonmail.com', 'gmx.com', 'mail.com', 'yandex.com'];

function businessEmail(c: AbstractControl<string>): ValidationErrors | null {
  const v = (c.value ?? '').trim().toLowerCase();
  if (!v) return null;
  if (!/^[a-z0-9._%+'-]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$/.test(v)) return { email: true };
  return FREE.includes(v.split('@')[1]) ? { freeEmail: true } : null;
}

const MESSAGES: Record<string, Record<string, string>> = {
  full_name: { required: 'Enter your full name.', minlength: 'Enter your full name.' },
  organization: { required: 'Enter your organization.' },
  email: { required: 'Enter your business email.', email: 'Enter a valid email address.', freeEmail: 'Please use your business email address.' },
  category: { required: 'Choose an inquiry category.' },
  subject: { required: 'Add a short subject.', minlength: 'Add a short subject.' },
  message: { required: 'Write your message.', minlength: 'Please write at least 20 characters.' },
  consent: { required: 'Consent is required so we can respond.' },
};

const FIELD_IDS: Record<string, string> = {
  full_name: 'f-name', organization: 'f-org', email: 'f-email', category: 'f-cat',
  subject: 'f-subj', message: 'f-msg', consent: 'f-consent',
};

const PRESET: Record<string, InquiryCategory> = {
  institutional: 'Institutional inquiry', partnership: 'Business partnership', general: 'General inquiry',
};

@Component({
  selector: 'app-contact',
  imports: [ReactiveFormsModule, RouterLink],
  template: `
    <div class="phead"><div class="wrap">
      <h1>Contact</h1>
      <p>A direct line for institutional investors, prospective partners and general questions.</p>
    </div></div>

    <section class="band"><div class="wrap cgrid">
      <div>
        <p class="lead" style="margin-bottom:22px">Tell us who you are and what you would like to discuss. A member of the team will reply to your business email.</p>
        <div class="chan"><h3>Institutional inquiries</h3><p>Allocators, consultants and family offices interested in our approach.</p></div>
        <div class="chan"><h3>Business partnership inquiries</h3><p>Data, technology, research and service-provider partnerships.</p></div>
        <div class="chan"><h3>General inquiries</h3><p>Media, careers and everything else.</p></div>
        <div class="chan">
          <h3>Corporate details</h3>
          @let s = settings();
          <p style="white-space:pre-line">Office: {{ s?.office_address || 'to be published' }}</p>
          <p>Phone: {{ s?.phone || 'to be published' }}</p>
          <p>Email: {{ s?.contact_email || 'to be published' }}</p>
        </div>
      </div>

      @if (sent()) {
        <div class="form" role="status">
          <h2>Thank you</h2>
          <p class="ok">Your inquiry has been received. A member of the team will reply to your business email.</p>
          <p><button class="btn line" type="button" (click)="reset()">Send another inquiry</button></p>
        </div>
      } @else {
        <form class="form" [formGroup]="form" (ngSubmit)="submit()" novalidate>
          <div class="row2">
            <div><label for="f-name">Full name</label><input id="f-name" formControlName="full_name" autocomplete="name" maxlength="120" [attr.aria-invalid]="!!err('full_name')" aria-describedby="e-name"><div class="err" id="e-name">{{ err('full_name') }}</div></div>
            <div><label for="f-org">Organization</label><input id="f-org" formControlName="organization" autocomplete="organization" maxlength="160" [attr.aria-invalid]="!!err('organization')" aria-describedby="e-org"><div class="err" id="e-org">{{ err('organization') }}</div></div>
          </div>
          <div class="row2">
            <div><label for="f-email">Business email</label><input id="f-email" type="email" formControlName="email" autocomplete="email" maxlength="254" [attr.aria-invalid]="!!err('email')" aria-describedby="e-email"><div class="err" id="e-email">{{ err('email') }}</div></div>
            <div><label for="f-cat">Inquiry category</label>
              <select id="f-cat" formControlName="category" [attr.aria-invalid]="!!err('category')" aria-describedby="e-cat">
                <option value="">Choose a category</option>
                @for (c of categories; track c) { <option [value]="c">{{ c }}</option> }
              </select><div class="err" id="e-cat">{{ err('category') }}</div></div>
          </div>
          <div><label for="f-subj">Subject</label><input id="f-subj" formControlName="subject" maxlength="120" [attr.aria-invalid]="!!err('subject')" aria-describedby="e-subj"><div class="err" id="e-subj">{{ err('subject') }}</div></div>
          <div><label for="f-msg">Message</label><textarea id="f-msg" formControlName="message" maxlength="3000" [attr.aria-invalid]="!!err('message')" aria-describedby="e-msg"></textarea><div class="err" id="e-msg">{{ err('message') }}</div></div>
          <div class="hp" aria-hidden="true"><label for="f-web">Website</label><input id="f-web" formControlName="website" tabindex="-1" autocomplete="off"></div>
          <div>
            <label class="chk" for="f-consent"><input id="f-consent" type="checkbox" formControlName="consent" [attr.aria-invalid]="!!err('consent')" aria-describedby="e-consent"><span>I agree that SYNTRO Capital may store and use this information to respond to my inquiry, as described in the <a routerLink="/privacy-policy" target="_blank">privacy policy</a>.</span></label>
            <div class="err" id="e-consent">{{ err('consent') }}</div>
          </div>
          <div><button class="btn ink" type="submit" [disabled]="busy()">{{ busy() ? 'Sending…' : 'Send inquiry' }}</button></div>
          @if (formError()) { <p class="err" role="alert">{{ formError() }}</p> }
        </form>
      }
    </div></section>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ContactComponent {
  private api = inject(ApiService);
  private fb = inject(FormBuilder).nonNullable;

  settings = toSignal(this.api.settings().pipe(catchError(() => of(null as SiteSettings | null))));
  categories = INQUIRY_CATEGORIES;
  busy = signal(false);
  sent = signal(false);
  formError = signal('');
  serverErrors = signal<Record<string, string>>({});
  submitted = signal(false);
  private token = '';

  form = this.fb.group({
    full_name: ['', [Validators.required, Validators.minLength(2)]],
    organization: ['', Validators.required],
    email: ['', [Validators.required, businessEmail]],
    category: ['' as InquiryCategory | '', Validators.required],
    subject: ['', [Validators.required, Validators.minLength(3)]],
    message: ['', [Validators.required, Validators.minLength(20)]],
    consent: [false, Validators.requiredTrue],
    website: [''],
  });

  constructor() {
    const preset = PRESET[inject(ActivatedRoute).snapshot.queryParamMap.get('category') ?? ''];
    if (preset) this.form.controls.category.setValue(preset);
    this.fetchToken();
    this.form.valueChanges.pipe(takeUntilDestroyed()).subscribe(() => { if (Object.keys(this.serverErrors()).length) this.serverErrors.set({}); });
  }

  err(name: keyof typeof MESSAGES): string {
    const c = this.form.get(name);
    const server = this.serverErrors()[name];
    if (server) return server;
    if (!c || !c.errors || !(this.submitted() || c.touched)) return '';
    const key = Object.keys(c.errors)[0];
    return MESSAGES[name][key] ?? 'Check this field.';
  }

  submit() {
    this.submitted.set(true);
    this.formError.set('');
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      const first = Object.keys(this.form.controls).find(k => this.form.get(k)?.invalid);
      if (first && FIELD_IDS[first]) document.getElementById(FIELD_IDS[first])?.focus();
      return;
    }
    const v = this.form.getRawValue();
    this.busy.set(true);
    this.api.submitInquiry({ ...v, email: v.email.trim(), category: v.category as InquiryCategory, form_token: this.token }).subscribe({
      next: () => { this.busy.set(false); this.sent.set(true); },
      error: e => {
        this.busy.set(false);
        if (e.status === 422) {
          this.serverErrors.set(fieldErrors(e));
          this.formError.set('Please correct the highlighted fields.');
        } else if (e.status === 400) {
          this.fetchToken();
          this.formError.set('Your form session expired. Please press Send again.');
        } else {
          this.formError.set(errorMessage(e, 'We could not send your inquiry. Please try again later.'));
        }
      },
    });
  }

  reset() {
    this.form.reset();
    this.submitted.set(false);
    this.sent.set(false);
    this.fetchToken();
  }

  private fetchToken() {
    this.api.contactToken().subscribe({ next: r => (this.token = r.token), error: () => (this.token = '') });
  }
}
