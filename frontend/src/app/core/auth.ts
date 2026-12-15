import { HttpClient, HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { DestroyRef, Injectable, NgZone, computed, inject, signal } from '@angular/core';
import { CanActivateChildFn, CanActivateFn, Router } from '@angular/router';
import { Observable, catchError, map, throwError } from 'rxjs';

const KEY = 'syntro_admin_session';
const DEVICE_KEY = 'syntro_device';
interface Session { token: string; expires: number; idle: number; setup2fa?: boolean; }
export interface TokenReply {
  access_token?: string; expires_in?: number; idle_timeout?: number; mfa_required?: boolean; mfa_token?: string;
  setup_2fa?: boolean;
}
export type LoginStep = 'done' | { mfaToken: string };
/** Reached before signing in (no token added, and a 401 there isn't a lost session), or sent with the token by hand. */
const PUBLIC = ['/api/admin/login', '/api/admin/login/2fa', '/api/admin/password/forgot', '/api/admin/password/reset',
                '/api/admin/logout'];
/** Input this recent counts as someone at the screen: requests then keep the session alive. */
const ACTIVE_MS = 60_000;
const ACTIVITY_EVENTS = ['pointerdown', 'keydown', 'wheel', 'touchstart'] as const;

/**
 * Admin session. The token lives in sessionStorage, so it ends when the tab closes. The server ends it
 * after a while without use; requests made while nobody is touching the page (timers refreshing quotes)
 * say so, so they don't keep an unattended session open.
 */
@Injectable({ providedIn: 'root' })
export class AuthService {
  private http = inject(HttpClient);
  private router = inject(Router);
  private session = signal<Session | null>(this.read());
  private lastInput = Date.now();
  readonly loggedIn = computed(() => { const s = this.session(); return !!s && s.expires > Date.now(); });
  /** Two-factor sign-in is required and still off: only Account is open until it's turned on. */
  readonly needsTwoFactor = computed(() => !!this.session()?.setup2fa);

  constructor() {
    const zone = inject(NgZone);
    zone.runOutsideAngular(() => {                 // no change detection for every key press
      const seen = () => { this.lastInput = Date.now(); };
      for (const e of ACTIVITY_EVENTS) document.addEventListener(e, seen, { passive: true, capture: true });
      const timer = setInterval(() => this.checkIdle(zone), 30_000);
      inject(DestroyRef).onDestroy(() => {
        clearInterval(timer);
        for (const e of ACTIVITY_EVENTS) document.removeEventListener(e, seen, { capture: true });
      });
    });
  }

  token(): string | null { return this.loggedIn() ? this.session()!.token : null; }

  /** Nobody has touched the page for a minute: a request now is a timer's, not a person's. */
  background(): boolean { return Date.now() - this.lastInput > ACTIVE_MS; }

  /** The password step. Emits 'done' when signed in, or the token for the second step when two-factor is on. */
  login(email: string, password: string): Observable<LoginStep> {
    return this.http.post<TokenReply>('/api/admin/login', { email, password, device: this.device() }).pipe(
      map(r => (r.mfa_required ? { mfaToken: r.mfa_token! } : this.store(r))),
    );
  }

  /** The second step: a code from the authenticator app, or a recovery code. */
  verify(mfaToken: string, code: string): Observable<{ recoveryCodesLeft: number; usedRecoveryCode: boolean }> {
    return this.http.post<TokenReply & { recoveryCodesLeft: number; usedRecoveryCode?: boolean }>('/api/admin/login/2fa',
      { mfa_token: mfaToken, code }).pipe(
      map(r => { this.store(r); return { recoveryCodesLeft: r.recoveryCodesLeft, usedRecoveryCode: !!r.usedRecoveryCode }; }),
    );
  }

  /** Keeps a new session token (after changing the password, which ends the old one). */
  store(r: TokenReply): 'done' {
    const s: Session = { token: r.access_token!, expires: Date.now() + (r.expires_in ?? 0) * 1000,
                         idle: (r.idle_timeout ?? 0) * 1000, setup2fa: !!r.setup_2fa };
    try { sessionStorage.setItem(KEY, JSON.stringify(s)); } catch { /* storage unavailable */ }
    this.lastInput = Date.now();
    this.session.set(s);
    return 'done';
  }

  /** The server says two-factor must be turned on first (the session predates the rule): go to Account. */
  requireTwoFactor() {
    const s = this.session();
    if (s && !s.setup2fa) {
      const next = { ...s, setup2fa: true };
      try { sessionStorage.setItem(KEY, JSON.stringify(next)); } catch { /* storage unavailable */ }
      this.session.set(next);
    }
    if (!this.router.url.startsWith('/admin/account')) this.router.navigateByUrl('/admin/account');
  }

  /**
   * Signs out: ends the session on the server too (unless the server already ended it), then forgets it here.
   * `ended` says why, for the sign-in page ('idle': after a while without use).
   */
  logout(redirect = true, ended = '') {
    const token = this.session()?.token;
    if (token && !ended) {
      this.http.post('/api/admin/logout', {}, { headers: { Authorization: `Bearer ${token}` } }).subscribe({ error: () => undefined });
    }
    try { sessionStorage.removeItem(KEY); } catch { /* ignore */ }
    this.session.set(null);
    if (redirect) this.router.navigateByUrl(ended === 'idle' ? '/admin/login?ended=idle' : '/admin/login');
  }

  /** The browser's own random id, kept across sessions, so sign-in can tell a new browser from a known one. */
  private device(): string | null {
    try {
      let id = localStorage.getItem(DEVICE_KEY);
      if (!id || id.length < 16) {
        id = crypto.randomUUID();
        localStorage.setItem(DEVICE_KEY, id);
      }
      return id;
    } catch { return null; }
  }

  private checkIdle(zone: NgZone) {
    const s = this.session();
    if (!s || !s.idle || Date.now() - this.lastInput < s.idle) return;
    zone.run(() => this.logout(true, 'idle'));     // the server ends it too; this just stops showing the data
  }

  private read(): Session | null {
    try {
      const s = JSON.parse(sessionStorage.getItem(KEY) ?? 'null') as Session | null;
      return s && typeof s.token === 'string' && s.expires > Date.now() ? { ...s, idle: s.idle ?? 0 } : null;
    } catch { return null; }
  }
}

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  if (!req.url.startsWith('/api/admin') || PUBLIC.includes(req.url.split('?')[0])) return next(req);
  const auth = inject(AuthService);
  const token = auth.token();
  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  if (auth.background()) headers['X-Syntro-Background'] = '1';
  return next(req.clone({ setHeaders: headers })).pipe(
    catchError((err: HttpErrorResponse) => {
      if (err.status === 401) auth.logout(true, err.headers?.get('X-Session-Ended') || 'ended');
      else if (err.status === 403 && err.headers?.get('X-Syntro-Setup') === '2fa') auth.requireTwoFactor();
      return throwError(() => err);
    }),
  );
};

export const authGuard: CanActivateFn = () => {
  const auth = inject(AuthService);
  return auth.loggedIn() ? true : inject(Router).parseUrl('/admin/login');
};

/** While two-factor is required but off, every admin page but Account sends you there. */
export const twoFactorGuard: CanActivateChildFn = (_route, state) => {
  const auth = inject(AuthService);
  return !auth.needsTwoFactor() || state.url.startsWith('/admin/account') ? true : inject(Router).parseUrl('/admin/account');
};
