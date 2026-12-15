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
  twoFactorRequired?: boolean;
}
interface Setup { secret: string; uri: string; qrSvg: string; }
interface OpenSession { id: string; current: boolean; userAgent: string; createdAt: string; lastSeenAt: string; }
interface Activity {
  id: number; at: string; action: string; label: string; detail: string; userAgent: string; place: string | null;
  thisSession: boolean;
}
/** Worth a second look when you didn't do it yourself. */
const WARN = new Set(['sign_in_failed', 'sign_in_blocked', 'account_locked', 'code_failed', 'codes_blocked',
                      'sign_in_new_device', 'password_reset_requested']);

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
      @if (acc.twoFactorRequired && !acc.twoFactor) {
        <p class="warnbox" role="note"><b>Turn on two-factor sign-in to continue.</b> It's required for this admin, so the
          other pages open once it's on.</p>
      }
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
            @if (!acc.twoFactorRequired) {
              <button class="btn line sm danger" type="button" (click)="disable()" [disabled]="busy() || pwCode.invalid">Turn off</button>
            }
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
        <h2 id="ss-h">Signed in now</h2>
        <p>Each browser signed in to the admin. A session ends when you sign out, @if (idleText()) {after
          {{ idleText() }} without use, }or at the latest 8 hours after signing in.</p>
        <ul class="sessions">
          @for (s of sessions(); track s.id) {
            <li>
              <div><b>{{ browser(s.userAgent) }}</b>
                @if (s.current) { <span class="state on">This browser</span> }
                <div class="soft small">Signed in {{ when(s.createdAt) }} · last used {{ when(s.lastSeenAt) }}</div></div>
              @if (!s.current) {
                <button class="btn line sm" type="button" (click)="endSession(s)" [disabled]="busy()">Sign out</button>
              }
            </li>
          }
        </ul>
        @if (sessions().length > 1) {
          <button class="btn line sm" type="button" (click)="signOutEverywhere()" [disabled]="busy()">Sign out everywhere else</button>
        }
        @if (ssMsg()) { <p class="note" role="status">{{ ssMsg() }}</p> }
      </section>

      <!-- activity -->
      <section class="panel" aria-labelledby="ac-h">
        <h2 id="ac-h">Recent activity</h2>
        <p>Sign-ins, wrong passwords and codes, account changes, imports and deletions, newest first. Kept for a year.
          “Place” is a tag for the network address (the same tag, the same address), not the address itself.</p>
        @if (activity().length) {
          <div class="table-wrap"><table class="activity">
            <thead><tr><th scope="col">When</th><th scope="col">What</th><th scope="col">Browser</th><th scope="col">Place</th></tr></thead>
            <tbody>
              @for (e of activity(); track e.id) {
                <tr [class.warn]="warn(e.action)">
                  <td class="nowrap">{{ when(e.at) }}</td>
                  <td>@if (warn(e.action)) { <span class="flag" aria-hidden="true">!</span> }{{ e.label }}@if (e.detail) {<span class="soft">: {{ e.detail }}</span>}
                    @if (e.thisSession) { <span class="soft small"> (this session)</span> }</td>
                  <td class="small">{{ e.userAgent ? browser(e.userAgent) : 'Command line' }}</td>
                  <td><code class="small">{{ e.place ?? '–' }}</code></td>
                </tr>
              }
            </tbody>
          </table></div>
          @if (moreActivity()) {
            <button class="btn line sm more" type="button" (click)="loadActivity(true)" [disabled]="busy()">Show older</button>
          }
        } @else { <p class="soft">Nothing yet.</p> }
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
    .small { font-size: 13px; }
    .sessions { list-style: none; margin: 0 0 14px; padding: 0; display: grid; gap: 8px; }
    .sessions li { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 10px 12px;
                   border: 1px solid var(--line); border-radius: 10px; background: var(--bg); }
    .sessions .state { margin-left: 8px; }
    .table-wrap { overflow-x: auto; }
    .activity { width: 100%; border-collapse: collapse; font-size: 14px; }
    .activity th, .activity td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--line); vertical-align: top; }
    .activity th { font-weight: 600; font-size: 13px; color: var(--soft); }
    .activity tr.warn td { background: color-mix(in srgb, var(--pink) 7%, transparent); }
    .flag { display: inline-grid; place-items: center; width: 18px; height: 18px; margin-right: 6px; border-radius: 50%;
            background: var(--pink); color: #fff; font-size: 12px; font-weight: 700; }
    .nowrap { white-space: nowrap; }
    .more { margin-top: 12px; }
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
  sessions = signal<OpenSession[]>([]);
  activity = signal<Activity[]>([]);
  moreActivity = signal(false);
  idleText = signal('30 minutes');

  pwOnly = this.fb.group({ password: ['', Validators.required] });
  codeOnly = this.fb.group({ code: ['', [Validators.required, Validators.minLength(6)]] });
  pwCode = this.fb.group({ password: ['', Validators.required], code: ['', [Validators.required, Validators.minLength(6)]] });
  pwForm = this.fb.group({ current: ['', Validators.required], password: ['', [Validators.required, Validators.minLength(12)]],
                           again: ['', Validators.required] });

  ngOnInit() {
    this.http.get<Account & { idleTimeout?: number }>('/api/admin/account').subscribe({
      next: a => {
        this.a.set(a);
        const m = Math.round((a.idleTimeout ?? 1800) / 60);
        this.idleText.set(!m ? '' : m >= 60 && m % 60 === 0 ? `${m / 60} hour${m === 60 ? '' : 's'}` : `${m} minutes`);
      },
      error: e => this.fail(e),
    });
    this.loadSessions();
    this.loadActivity();
  }

  loadSessions() {
    this.http.get<OpenSession[]>('/api/admin/account/sessions').subscribe({ next: s => this.sessions.set(s), error: e => this.fail(e) });
  }

  loadActivity(older = false) {
    const last = this.activity().at(-1);
    const params: Record<string, string> = older && last ? { before: String(last.id) } : {};
    this.http.get<{ items: Activity[]; more: boolean }>('/api/admin/account/activity', { params }).subscribe({
      next: r => { this.activity.set(older ? [...this.activity(), ...r.items] : r.items); this.moreActivity.set(r.more); },
      error: e => this.fail(e),
    });
  }

  endSession(s: OpenSession) {
    this.run(this.http.delete<void>(`/api/admin/account/sessions/${s.id}`), () => {
      this.ssMsg.set(`Signed out ${this.browser(s.userAgent)}.`);
      this.loadSessions();
      this.loadActivity();
    });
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
      this.loadSessions();
      this.loadActivity();
    });
  }

  qrSrc(svg: string): string {
    return `data:image/svg+xml;base64,${btoa(svg)}`;      // an image, so nothing in it can run
  }

  grouped(secret: string): string {
    return secret.match(/.{1,4}/g)?.join(' ') ?? secret;
  }

  warn(action: string): boolean { return WARN.has(action); }

  when(iso: string): string {
    return new Date(iso).toLocaleString('en-CA', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  }

  /** "Firefox on Windows" from a user agent: enough to recognise a browser, without the version noise. */
  browser(ua: string): string {
    if (!ua) return 'Unknown browser';
    const name = /Edg\//.test(ua) ? 'Edge' : /OPR\//.test(ua) ? 'Opera' : /Firefox\//.test(ua) ? 'Firefox'
      : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : /curl|python|httpx|requests/i.test(ua) ? 'A script' : 'A browser';
    const os = /iPhone|iPad/.test(ua) ? 'iOS' : /Android/.test(ua) ? 'Android' : /Windows/.test(ua) ? 'Windows'
      : /Mac OS X|Macintosh/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : '';
    return os ? `${name} on ${os}` : name;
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
