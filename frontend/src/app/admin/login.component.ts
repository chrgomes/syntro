import { ChangeDetectionStrategy, Component, inject, input, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { AuthService } from '../core/auth';
import { errorMessage } from '../core/format';

/** Sign in: email and password, then (with two-factor on) a code from the authenticator app or a recovery code. */
@Component({
  selector: 'app-admin-login',
  imports: [ReactiveFormsModule, RouterLink],
  template: `
    <div class="band dark auth-page">
      @if (!mfaToken()) {
        <form class="form auth-card" [formGroup]="form" (ngSubmit)="submit()">
          <img src="brand/syntro-mark-black.png" width="56" height="56" alt="SYNTRO Capital"><h1>SYNTRO admin</h1>
          @if (ended() === 'idle' && !error()) {
            <p class="note" role="status">You were signed out after a while without activity. Sign in again to carry on.</p>
          }
          <div><label for="a-email">Email</label><input id="a-email" type="email" formControlName="email" autocomplete="username"></div>
          <div><label for="a-pass">Password</label><input id="a-pass" type="password" formControlName="password" autocomplete="current-password"></div>
          @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
          <button class="btn ink" type="submit" [disabled]="busy() || form.invalid">{{ busy() ? 'Signing in…' : 'Sign in' }}</button>
          <a routerLink="/admin/forgot-password" class="small">Forgot your password?</a>
        </form>
      } @else {
        <form class="form auth-card" [formGroup]="codeForm" (ngSubmit)="verify()">
          <img src="brand/syntro-mark-black.png" width="56" height="56" alt="SYNTRO Capital"><h1>Two-factor sign-in</h1>
          @if (!recovery()) {
            <p class="soft">Enter the 6-digit code from your authenticator app.</p>
            <div><label for="a-code">Code</label>
              <input id="a-code" formControlName="code" inputmode="numeric" autocomplete="one-time-code" maxlength="7"
                     pattern="[0-9 ]*" placeholder="123456" class="code" autofocus></div>
          } @else {
            <p class="soft">Enter one of the recovery codes you saved when you set up two-factor sign-in. Each works once.</p>
            <div><label for="a-rcode">Recovery code</label>
              <input id="a-rcode" formControlName="code" autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="20"
                     placeholder="abcde-fghjk" class="code" autofocus></div>
          }
          @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
          <button class="btn ink" type="submit" [disabled]="busy() || codeForm.invalid">{{ busy() ? 'Checking…' : 'Continue' }}</button>
          <div class="links">
            <button type="button" class="linkish small" (click)="toggleRecovery()">{{ recovery() ? 'Use the app instead' : 'Lost your phone? Use a recovery code' }}</button>
            <button type="button" class="linkish small" (click)="restart()">Start over</button>
          </div>
        </form>
      }
    </div>`,
  styles: `
    .auth-page { min-height: 100svh; display: grid; place-items: center; }
    .auth-card { width: min(100%, 420px); color: var(--ink); }
    h1 { font-size: 30px; font-weight: 300; margin: 0; }
    .auth-card p { margin: 0; color: var(--soft); }
  .auth-card p.err { color: var(--err); }
  .auth-card p.ok { color: var(--okfg); }
    .auth-card p.note { color: var(--ink); background: var(--bg); border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; font-size: 15px; }
    .code { font-size: 22px; letter-spacing: .12em; font-variant-numeric: tabular-nums; }
    .small { font-size: 14px; }
    .auth-card a { color: var(--link); }
    .links { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LoginComponent {
  private auth = inject(AuthService);
  private router = inject(Router);
  private fb = inject(FormBuilder).nonNullable;
  readonly ended = input('');                   // ?ended=idle after the session ran out unused
  form = this.fb.group({
    email: ['', [Validators.required, Validators.email]],
    password: ['', Validators.required],
  });
  codeForm = this.fb.group({ code: ['', [Validators.required, Validators.minLength(6)]] });
  busy = signal(false);
  error = signal('');
  mfaToken = signal('');
  recovery = signal(false);

  submit() {
    const { email, password } = this.form.getRawValue();
    this.busy.set(true);
    this.error.set('');
    this.auth.login(email, password).subscribe({
      next: step => {
        this.busy.set(false);
        if (step === 'done') this.router.navigateByUrl('/admin');
        else { this.mfaToken.set(step.mfaToken); this.form.controls.password.reset(); }
      },
      error: e => { this.busy.set(false); this.error.set(errorMessage(e, 'Sign-in failed.')); },
    });
  }

  verify() {
    this.busy.set(true);
    this.error.set('');
    this.auth.verify(this.mfaToken(), this.codeForm.getRawValue().code).subscribe({
      next: r => {
        const low = r.usedRecoveryCode && r.recoveryCodesLeft <= 3;
        this.router.navigateByUrl(low ? '/admin/account?recovery=low' : '/admin');
      },
      error: e => {
        this.busy.set(false);
        this.codeForm.reset();
        if (e?.status === 401) { this.restart(); }
        this.error.set(errorMessage(e, 'That code didn’t work.'));
      },
    });
  }

  toggleRecovery() { this.recovery.update(v => !v); this.codeForm.reset(); this.error.set(''); }

  restart() { this.mfaToken.set(''); this.recovery.set(false); this.codeForm.reset(); }
}
