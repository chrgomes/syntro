import { HttpClient } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, OnInit, inject, input, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { errorMessage } from '../core/format';

const STYLES = `
  .auth-page { min-height: 100svh; display: grid; place-items: center; }
  .auth-card { width: min(100%, 440px); color: var(--ink); }
  h1 { font-size: 30px; font-weight: 300; margin: 0; }
  .auth-card p { margin: 0; color: var(--soft); }
  .auth-card p.err { color: var(--err); }
  .auth-card a { color: var(--link); }
  .auth-card p.ok { color: var(--okfg); }
  .small { font-size: 14px; }
  .code { letter-spacing: .08em; }
`;

/** Asks for a reset link by email. */
@Component({
  selector: 'app-forgot-password',
  imports: [ReactiveFormsModule, RouterLink],
  template: `
    <div class="band dark auth-page">
      <form class="form auth-card" [formGroup]="form" (ngSubmit)="submit()">
        <h1>Reset your password</h1>
        @if (sent()) {
          <p class="ok" role="status">{{ sent() }}</p>
          <p class="soft small">Nothing arriving? Check the spam folder, or on the computer that runs the API, run
            <code>python -m app.manage reset-password</code>.</p>
        } @else {
          <p class="soft">Enter the admin email address and we'll send a link to choose a new password.</p>
          <div><label for="f-email">Email</label><input id="f-email" type="email" formControlName="email" autocomplete="username"></div>
          @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
          <button class="btn ink" type="submit" [disabled]="busy() || form.invalid">{{ busy() ? 'Sending…' : 'Send the link' }}</button>
        }
        <a routerLink="/admin/login" class="small">← Back to sign in</a>
      </form>
    </div>`,
  styles: STYLES,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ForgotPasswordComponent {
  private http = inject(HttpClient);
  form = inject(FormBuilder).nonNullable.group({ email: ['', [Validators.required, Validators.email]] });
  busy = signal(false);
  error = signal('');
  sent = signal('');

  submit() {
    this.busy.set(true);
    this.error.set('');
    this.http.post<{ message: string }>('/api/admin/password/forgot', this.form.getRawValue()).subscribe({
      next: r => { this.busy.set(false); this.sent.set(r.message); },
      error: e => { this.busy.set(false); this.error.set(errorMessage(e, 'Couldn’t send the link.')); },
    });
  }
}

/** The page the emailed link opens: a new password, and a code when two-factor is on. */
@Component({
  selector: 'app-reset-password',
  imports: [ReactiveFormsModule, RouterLink],
  template: `
    <div class="band dark auth-page">
      <form class="form auth-card" [formGroup]="form" (ngSubmit)="submit()">
        <h1>Choose a new password</h1>
        @if (checking()) {
          <p class="soft" role="status">Checking the link…</p>
        } @else if (done()) {
          <p class="ok" role="status">{{ done() }}</p>
          <a routerLink="/admin/login" class="btn ink">Sign in</a>
        } @else if (!valid()) {
          <p class="err" role="alert">This link has expired or was already used.</p>
          <a routerLink="/admin/forgot-password" class="btn ink">Ask for a new link</a>
        } @else {
          <div><label for="r-pass">New password</label>
            <input id="r-pass" type="password" formControlName="password" autocomplete="new-password" [attr.minlength]="min()">
            <span class="soft small">At least {{ min() }} characters. A few random words work well.</span></div>
          <div><label for="r-pass2">Again</label>
            <input id="r-pass2" type="password" formControlName="again" autocomplete="new-password"></div>
          @if (needsCode()) {
            <div><label for="r-code">Code from your authenticator app, or a recovery code</label>
              <input id="r-code" formControlName="code" autocomplete="one-time-code" maxlength="20" class="code"></div>
          }
          @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
          <button class="btn ink" type="submit" [disabled]="busy() || form.invalid">{{ busy() ? 'Saving…' : 'Save the new password' }}</button>
          <p class="soft small">Every signed-in session ends, here and on other devices.</p>
        }
        <a routerLink="/admin/login" class="small">← Back to sign in</a>
      </form>
    </div>`,
  styles: STYLES,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ResetPasswordComponent implements OnInit {
  private http = inject(HttpClient);
  readonly token = input('');                  // ?token=, bound by the router
  form = inject(FormBuilder).nonNullable.group({
    password: ['', [Validators.required, Validators.minLength(12)]],
    again: ['', Validators.required],
    code: [''],
  });
  checking = signal(true);
  valid = signal(false);
  needsCode = signal(false);
  min = signal(12);
  busy = signal(false);
  error = signal('');
  done = signal('');

  ngOnInit() {
    if (!this.token()) { this.checking.set(false); return; }
    this.http.get<{ valid: boolean; needsCode: boolean; minPassword?: number }>('/api/admin/password/reset',
      { params: { token: this.token() } }).subscribe({
      next: r => {
        this.checking.set(false);
        this.valid.set(r.valid);
        this.needsCode.set(r.needsCode);
        if (r.minPassword) this.min.set(r.minPassword);
        if (r.needsCode) this.form.controls.code.addValidators([Validators.required, Validators.minLength(6)]);
        this.form.controls.code.updateValueAndValidity();
      },
      error: () => this.checking.set(false),
    });
  }

  submit() {
    const { password, again, code } = this.form.getRawValue();
    if (password !== again) { this.error.set('The two passwords don’t match.'); return; }
    this.busy.set(true);
    this.error.set('');
    this.http.post<{ message: string }>('/api/admin/password/reset', { token: this.token(), password, code: code || null }).subscribe({
      next: r => { this.busy.set(false); this.done.set(r.message); },
      error: e => { this.busy.set(false); this.error.set(errorMessage(e, 'Couldn’t change the password.')); },
    });
  }
}
