import { HttpClient } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, OnInit, inject, input, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { AuthService, TokenReply } from '../core/auth';
import { errorMessage } from '../core/format';

interface Account {
  email: string;
  twoFactor: boolean;
  settingUp: boolean;
  recoveryCodesLeft: number;
  passwordChangedAt: string | null;
  emailConfigured: boolean;
  minPassword: number;
}
interface Setup { secret: string; uri: string; qrSvg: string; }

/** The admin's own sign-in: two-factor, recovery codes, password, sessions. */
@Component({
  selector: 'app-account',
  imports: [ReactiveFormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h1>Account</h1>
    @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
    @if (a(); as acc) {
      <p class="soft">Signed in as <b>{{ acc.email }}</b>.</p>
      @if (recovery() === 'low' && acc.twoFactor) {
        <p class="warnbox" role="note">You signed in with a recovery code and have {{ acc.recoveryCodesLeft }} left. Make a new set below.</p>
      }

      <!-- two-factor -->
      <section class="panel" aria-labelledby="tf-h">
        <div class="sec-head"><h2 id="tf-h">Two-factor sign-in</h2>
          <span class="state" [class.on]="acc.twoFactor">{{ acc.twoFactor ? '✓ On' : 'Off' }}</span></div>

        @if (codes(); as list) {
          <div class="codes-box">
            <p><b>Save these recovery codes now.</b> Each one signs you in once if you lose your phone. They won't be shown again.</p>
            <ol class="codes">@for (c of list; track c) { <li><code>{{ c }}</code></li> }</ol>
            <div class="row">
              <button class="btn line sm" type="button" (click)="copy(list)">{{ copied() ? 'Copied' : 'Copy' }}</button>
              <button class="btn line sm" type="button" (click)="download(list)">Download .txt</button>
              <button class="btn ink sm" type="button" (click)="codes.set(null)">I've saved them</button>
            </div>
          </div>
        } @else if (!acc.twoFactor) {
          @if (!setup()) {
            <p>Sign-in will also ask for a 6-digit code from an authenticator app on your phone (Google Authenticator,
              Microsoft Authenticator, 1Password, Authy…), so a stolen password isn't enough.</p>
            <form class="row" [formGroup]="pwOnly" (ngSubmit)="startSetup()">
              <div><label for="tf-pw">Your password</label>
                <input id="tf-pw" type="password" formControlName="password" autocomplete="current-password"></div>
              <button class="btn ink sm" type="submit" [disabled]="busy() || pwOnly.invalid">Set up</button>
            </form>
          } @else {
            @let s = setup()!;
            <ol class="setup-steps">
              <li>In the authenticator app, add an account and scan this code.
                <div class="qr"><img [src]="qrSrc(s.qrSvg)" width="220" height="220" alt="QR code for the authenticator app">
                  <div class="manual"><span class="soft">Can't scan it? Enter this key instead (time-based):</span>
                    <code class="key">{{ grouped(s.secret) }}</code></div></div></li>
              <li>Enter the 6-digit code the app shows.
                <form class="row" [formGroup]="codeOnly" (ngSubmit)="enable()">
                  <div><label for="tf-code">Code</label>
                    <input id="tf-code" formControlName="code" inputmode="numeric" autocomplete="one-time-code" maxlength="7" class="code"></div>
                  <button class="btn ink sm" type="submit" [disabled]="busy() || codeOnly.invalid">Turn on</button>
                  <button class="btn line sm" type="button" (click)="setup.set(null)">Cancel</button>
                </form></li>
            </ol>
          }
        } @else {
          <p>Sign-in asks for a code from your authenticator app. <b>{{ acc.recoveryCodesLeft }}</b> of 10 recovery codes left.</p>
          <form class="row" [formGroup]="pwCode">
            <div><label for="tf-pw2">Your password</label>
              <input id="tf-pw2" type="password" formControlName="password" autocomplete="current-password"></div>
            <div><label for="tf-c2">Code from the app, or a recovery code</label>
              <input id="tf-c2" formControlName="code" autocomplete="one-time-code" maxlength="20" class="code"></div>
            <button class="btn line sm" type="button" (click)="newCodes()" [disabled]="busy() || pwCode.invalid">New recovery codes</button>
            <button class="btn line sm danger" type="button" (click)="disable()" [disabled]="busy() || pwCode.invalid">Turn off</button>
          </form>
        }
        @if (tfMsg()) { <p class="note" role="status">{{ tfMsg() }}</p> }
      </section>

      <!-- password -->
      <section class="panel" aria-labelledby="pw-h">
        <h2 id="pw-h">Password</h2>
        @if (acc.passwordChangedAt) { <p class="soft">Last changed {{ changed(acc.passwordChangedAt) }}.</p> }
        <form class="row" [formGroup]="pwForm" (ngSubmit)="changePassword()">
          <div><label for="pw-cur">Current password</label>
            <input id="pw-cur" type="password" formControlName="current" autocomplete="current-password"></div>
          <div><label for="pw-new">New password</label>
            <input id="pw-new" type="password" formControlName="password" autocomplete="new-password"></div>
          <div><label for="pw-again">Again</label>
            <input id="pw-again" type="password" formControlName="again" autocomplete="new-password"></div>
          <button class="btn ink sm" type="submit" [disabled]="busy() || pwForm.invalid">Change password</button>
        </form>
        <p class="note">At least {{ acc.minPassword }} characters; a few random words work well. Other sessions end; this one stays.
          @if (!acc.emailConfigured) { Email isn't set up, so “Forgot your password?” can't send a link: on the computer
            running the API, <code>python -m app.manage reset-password</code> does it instead. }</p>
        @if (pwMsg()) { <p class="note" role="status">{{ pwMsg() }}</p> }
      </section>

      <!-- sessions -->
      <section class="panel" aria-labelledby="ss-h">
        <h2 id="ss-h">Sessions</h2>
        <p>Signed in on another computer or a browser you don't use any more? End every session except this one.</p>
        <button class="btn line sm" type="button" (click)="signOutEverywhere()" [disabled]="busy()">Sign out everywhere else</button>
        @if (ssMsg()) { <p class="note" role="status">{{ ssMsg() }}</p> }
      </section>
    }
  `,
  styles: `
    :host { display: block; max-width: 860px; }
    h1 { margin-bottom: 6px; }
    h2 { font-size: 20px; font-weight: 600; margin: 0 0 8px; }
    .panel p { margin: 0 0 12px; }
    .sec-head { display: flex; align-items: center; gap: 12px; margin-bottom: 8px; }
    .sec-head h2 { margin: 0; }
    .state { font-size: 13px; font-weight: 600; padding: 2px 10px; border-radius: 999px; background: var(--bg); border: 1px solid var(--line); }
    .state.on { background: #1f8a5b; color: #fff; border-color: transparent; }
    .row { display: flex; flex-wrap: wrap; gap: 10px 14px; align-items: flex-end; }
    .row > div { flex: 1 1 200px; }
    .row label { font-size: 14px; }
    .row input { min-height: 42px; padding: 8px 12px; }
    .code { letter-spacing: .1em; font-variant-numeric: tabular-nums; }
    .setup-steps { margin: 0; padding-left: 20px; display: grid; gap: 16px; }
    .setup-steps li > form { margin-top: 10px; }
    .setup-steps .row > div { flex: 0 1 220px; }
    .qr { display: flex; flex-wrap: wrap; gap: 16px 24px; align-items: center; margin-top: 10px; }
    .qr img { background: #fff; border-radius: 10px; border: 1px solid var(--line); }
    .manual { display: grid; gap: 6px; max-width: 360px; font-size: 14px; }
    .key { font-size: 15px; word-spacing: .2em; background: var(--bg); padding: 8px 10px; border-radius: 8px; }
    .codes-box { background: var(--bg); border: 2px solid var(--pink); border-radius: 12px; padding: 16px; }
    .codes { columns: 2; margin: 0 0 14px; padding-left: 26px; font-size: 17px; line-height: 1.9; }
    .warnbox { background: color-mix(in srgb, var(--pink) 14%, transparent); border-radius: 10px; padding: 12px 14px; }
    .danger { color: var(--err); }
    .note { margin: 10px 0 0; }
    @media (max-width: 480px) { .codes { columns: 1; } }
  `,
})
export class AccountComponent implements OnInit {
  private http = inject(HttpClient);
  private auth = inject(AuthService);
  private fb = inject(FormBuilder).nonNullable;
  readonly recovery = input('');                // ?recovery=low after signing in with a recovery code

  a = signal<Account | null>(null);
  setup = signal<Setup | null>(null);
  codes = signal<string[] | null>(null);
  busy = signal(false);
  error = signal('');
  tfMsg = signal('');
  pwMsg = signal('');
  ssMsg = signal('');
  copied = signal(false);

  pwOnly = this.fb.group({ password: ['', Validators.required] });
  codeOnly = this.fb.group({ code: ['', [Validators.required, Validators.minLength(6)]] });
  pwCode = this.fb.group({ password: ['', Validators.required], code: ['', [Validators.required, Validators.minLength(6)]] });
  pwForm = this.fb.group({ current: ['', Validators.required], password: ['', [Validators.required, Validators.minLength(12)]],
                           again: ['', Validators.required] });

  ngOnInit() {
    this.http.get<Account>('/api/admin/account').subscribe({ next: a => this.a.set(a), error: e => this.fail(e) });
  }

  startSetup() {
    this.run(this.http.post<Setup>('/api/admin/account/2fa/setup', this.pwOnly.getRawValue()), s => {
      this.setup.set(s);
      this.pwOnly.reset();
    });
  }

  enable() {
    this.run(this.http.post<TokenReply & { recoveryCodes: string[]; account: Account }>('/api/admin/account/2fa/enable',
      this.codeOnly.getRawValue()), r => {
      this.auth.store(r);
      this.a.set(r.account);
      this.setup.set(null);
      this.codes.set(r.recoveryCodes);
      this.codeOnly.reset();
      this.tfMsg.set('Two-factor sign-in is on. Other sessions have ended and will need a code to sign in again.');
    });
  }

  newCodes() {
    this.run(this.http.post<{ recoveryCodes: string[]; account: Account }>('/api/admin/account/2fa/recovery-codes',
      this.pwCode.getRawValue()), r => {
      this.a.set(r.account);
      this.codes.set(r.recoveryCodes);
      this.pwCode.reset();
      this.tfMsg.set('New recovery codes made. The old ones no longer work.');
    });
  }

  disable() {
    if (!confirm('Turn off two-factor sign-in? Your password alone will be enough to sign in.')) return;
    this.run(this.http.post<Account>('/api/admin/account/2fa/disable', this.pwCode.getRawValue()), a => {
      this.a.set(a);
      this.pwCode.reset();
      this.tfMsg.set('Two-factor sign-in is off.');
    });
  }

  changePassword() {
    const { current, password, again } = this.pwForm.getRawValue();
    if (password !== again) { this.error.set('The two new passwords don’t match.'); return; }
    this.run(this.http.post<TokenReply & { account: Account }>('/api/admin/account/password', { current, password }), r => {
      this.auth.store(r);
      this.a.set(r.account);
      this.pwForm.reset();
      this.pwMsg.set('Password changed. Other sessions have ended.');
    });
  }

  signOutEverywhere() {
    this.run(this.http.post<TokenReply>('/api/admin/account/sign-out-everywhere', {}), r => {
      this.auth.store(r);
      this.ssMsg.set('Done: every other session has ended.');
    });
  }

  qrSrc(svg: string): string {
    return `data:image/svg+xml;base64,${btoa(svg)}`;      // an image, so nothing in it can run
  }

  grouped(secret: string): string {
    return secret.match(/.{1,4}/g)?.join(' ') ?? secret;
  }

  changed(iso: string): string {
    return new Date(iso).toLocaleString('en-CA', { dateStyle: 'medium', timeStyle: 'short' });
  }

  copy(list: string[]) {
    navigator.clipboard?.writeText(list.join('\n')).then(() => this.copied.set(true), () => undefined);
  }

  download(list: string[]) {
    const text = `SYNTRO admin recovery codes (${this.a()?.email})\nEach works once.\n\n${list.join('\n')}\n`;
    const url = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
    const link = Object.assign(document.createElement('a'), { href: url, download: 'syntro-recovery-codes.txt' });
    link.click();
    URL.revokeObjectURL(url);
  }

  private run<T>(req: import('rxjs').Observable<T>, ok: (r: T) => void) {
    this.busy.set(true);
    this.error.set('');
    this.tfMsg.set('');
    this.pwMsg.set('');
    this.ssMsg.set('');
    req.subscribe({ next: r => { this.busy.set(false); ok(r); }, error: e => { this.busy.set(false); this.fail(e); } });
  }

  private fail(e: unknown) {
    this.error.set(errorMessage(e, 'Something went wrong.'));
  }
}
