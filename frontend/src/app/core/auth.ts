import { HttpClient, HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { catchError, map, throwError } from 'rxjs';

const KEY = 'syntro_admin_session';
interface Session { token: string; expires: number; }

/** Admin session. The token lives in sessionStorage, so it ends when the tab closes. */
@Injectable({ providedIn: 'root' })
export class AuthService {
  private http = inject(HttpClient);
  private router = inject(Router);
  private session = signal<Session | null>(this.read());
  readonly loggedIn = computed(() => { const s = this.session(); return !!s && s.expires > Date.now(); });

  token(): string | null { return this.loggedIn() ? this.session()!.token : null; }

  login(email: string, password: string) {
    return this.http.post<{ access_token: string; expires_in: number }>('/api/admin/login', { email, password }).pipe(
      map(r => {
        const s = { token: r.access_token, expires: Date.now() + r.expires_in * 1000 };
        try { sessionStorage.setItem(KEY, JSON.stringify(s)); } catch { /* storage unavailable */ }
        this.session.set(s);
        return true;
      }),
    );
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
  if (!req.url.startsWith('/api/admin') || req.url.endsWith('/login')) return next(req);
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
