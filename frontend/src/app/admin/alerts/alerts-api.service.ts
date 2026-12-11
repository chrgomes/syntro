import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { Observable, Subscription, catchError, filter, of, switchMap, tap, throwError, timer } from 'rxjs';

import { AppNotification, CheckResult, CheckerStatus, NewAlert, PriceAlert } from './alerts.models';

const UNREAD_POLL_MS = 60_000;

/** Price alerts, notifications and the background checker. Keeps the unread count for the sidebar. */
@Injectable({ providedIn: 'root' })
export class AlertsApiService {
  private readonly http = inject(HttpClient);
  private readonly base = '/api/admin';
  private poll?: Subscription;

  /** Unread notifications, for the sidebar badge. */
  readonly unread = signal(0);

  /** Polls the unread count while the admin area is open (skipped while the tab is hidden). */
  watchUnread(): void {
    if (this.poll) return;
    this.poll = timer(0, UNREAD_POLL_MS)
      .pipe(
        filter(() => typeof document === 'undefined' || !document.hidden),
        switchMap(() => this.notifications(1).pipe(catchError(() => of(null)))),
      )
      .subscribe();
  }

  stopWatching(): void {
    this.poll?.unsubscribe();
    this.poll = undefined;
  }

  alerts(): Observable<PriceAlert[]> {
    return this.wrap(this.http.get<PriceAlert[]>(`${this.base}/alerts`));
  }

  create(a: NewAlert): Observable<PriceAlert> {
    return this.wrap(this.http.post<PriceAlert>(`${this.base}/alerts`, a));
  }

  update(id: number, changes: Partial<Pick<PriceAlert, 'active' | 'threshold' | 'repeat' | 'note'>>): Observable<PriceAlert> {
    return this.wrap(this.http.patch<PriceAlert>(`${this.base}/alerts/${id}`, changes));
  }

  remove(id: number): Observable<void> {
    return this.wrap(this.http.delete<void>(`${this.base}/alerts/${id}`));
  }

  check(): Observable<CheckResult> {
    return this.wrap(this.http.post<CheckResult>(`${this.base}/alerts/check`, {}));
  }

  status(): Observable<CheckerStatus> {
    return this.wrap(this.http.get<CheckerStatus>(`${this.base}/alerts/status`));
  }

  notifications(limit = 50): Observable<{ unread: number; items: AppNotification[] }> {
    return this.wrap(this.http.get<{ unread: number; items: AppNotification[] }>(`${this.base}/notifications`, { params: { limit } }))
      .pipe(tap((r) => this.unread.set(r.unread)));
  }

  markRead(ids?: number[]): Observable<{ unread: number }> {
    return this.wrap(this.http.post<{ unread: number }>(`${this.base}/notifications/read`, ids ? { ids } : {}))
      .pipe(tap((r) => this.unread.set(r.unread)));
  }

  private wrap<T>(req: Observable<T>): Observable<T> {
    return req.pipe(catchError((err: HttpErrorResponse) => throwError(() => new Error(this.message(err)))));
  }

  private message(err: HttpErrorResponse): string {
    if (err.status === 0) return 'Could not reach the API. Is the backend running?';
    const detail = err.error?.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail.length) {
      return detail.map((d: { loc?: unknown[]; msg?: string }) => `${String(d.loc?.at(-1) ?? 'value')}: ${d.msg}`).join('; ');
    }
    return `Request failed (${err.status} ${err.statusText}).`;
  }
}
