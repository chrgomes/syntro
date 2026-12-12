import { HttpClient, HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { Observable, catchError, map, throwError } from 'rxjs';

const KEY = 'syntro_admin_session';
interface Session { token: string; expires: number; }
export interface TokenReply { access_token?: string; expires_in?: number; mfa_required?: boolean; mfa_token?: string; }
export type LoginStep = 'done' | { mfaToken: string };
/** Reached before signing in: no token, and a 401 there isn't a lost session. */
const PUBLIC = ['/api/admin/login', '/api/admin/login/2fa', '/api/admin/password/forgot', '/api/admin/password/reset'];

/** Admin session. The token lives in sessionStorage, so it ends when the tab closes. */
@Injectable({ providedIn: 'root' })
export class AuthService {
  private http = inject(HttpClient);
  private router = inject(Router);
  private session = signal<Session | null>(this.read());
  readonly loggedIn = computed(() => { const s = this.session(); return !!s && s.expires > Date.now(); });

  token(): string | null { return this.loggedIn() ? this.session()!.token : null; }

  /** The password step. Emits 'done' when signed in, or the token for the second step when two-factor is on. */
  login(email: string, password: string): Observable<LoginStep> {
    return this.http.post<TokenReply>('/api/admin/login', { email, password }).pipe(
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
    const s = { token: r.access_token!, expires: Date.now() + (r.expires_in ?? 0) * 1000 };
    try { sessionStorage.setItem(KEY, JSON.stringify(s)); } catch { /* storage unavailable */ }
    this.session.set(s);
    return 'done';
  }

  logout(redirect = true) {
    try { sessionStorage.removeItem(KEY); } catch { /* ignore */ }
    this.session.set(null);
    if (redirect) this.router.navigateByUrl('/admin/login');
  }

  private read(): Session | null {
    try {
      const s = JSON.parse(sessionStorage.getItem(KEY) ?? 'null') as Session | null;
      return s && typeof s.token === 'string' && s.expires > Date.now() ? s : null;
    } catch { return null; }
  }
}

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  if (!req.url.startsWith('/api/admin') || PUBLIC.includes(req.url.split('?')[0])) return next(req);
  const auth = inject(AuthService);
  const token = auth.token();
  const authed = token ? req.clone({ setHeaders: { Authorization: `Bearer ${token}` } }) : req;
  return next(authed).pipe(
    catchError((err: HttpErrorResponse) => {
      if (err.status === 401) auth.logout();
      return throwError(() => err);
    }),
  );
};

export const authGuard: CanActivateFn = () => {
  const auth = inject(AuthService);
  return auth.loggedIn() ? true : inject(Router).parseUrl('/admin/login');
};
