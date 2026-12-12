import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, throwError } from 'rxjs';

import { Calendar, CalendarSettings, DigestSent, DigestSettings, SavedScreen, ScreenFilters, Screener, SortKey } from './tools.models';

/** The earnings and dividend calendar, the screener and the weekly digest. The auth interceptor adds the token. */
@Injectable({ providedIn: 'root' })
export class ToolsApiService {
  private readonly http = inject(HttpClient);
  private readonly base = '/api/admin';

  calendar(days: number): Observable<Calendar> {
    return this.wrap(this.http.get<Calendar>(`${this.base}/calendar`, { params: { days } }));
  }

  saveCalendarSettings(s: CalendarSettings): Observable<CalendarSettings> {
    return this.wrap(this.http.put<CalendarSettings>(`${this.base}/calendar/settings`, s));
  }

  screener(): Observable<Screener> {
    return this.wrap(this.http.get<Screener>(`${this.base}/market/screener`));
  }

  saveScreen(name: string, filters: ScreenFilters, sort: SortKey, desc: boolean): Observable<SavedScreen> {
    return this.wrap(this.http.post<SavedScreen>(`${this.base}/market/screener/saved`, { name, filters, sort, desc }));
  }

  deleteScreen(id: number): Observable<void> {
    return this.wrap(this.http.delete<void>(`${this.base}/market/screener/saved/${id}`));
  }

  digestSettings(): Observable<DigestSettings> {
    return this.wrap(this.http.get<DigestSettings>(`${this.base}/digest/settings`));
  }

  saveDigestSettings(s: { enabled: boolean; weekday: number; hour: number; to: string }): Observable<DigestSettings> {
    return this.wrap(this.http.put<DigestSettings>(`${this.base}/digest/settings`, s));
  }

  digestPreview(): Observable<string> {
    return this.wrap(this.http.get(`${this.base}/digest/preview`, { responseType: 'text' }));
  }

  sendDigest(): Observable<DigestSent> {
    return this.wrap(this.http.post<DigestSent>(`${this.base}/digest/send`, {}));
  }

  private wrap<T>(req: Observable<T>): Observable<T> {
    return req.pipe(catchError((err: HttpErrorResponse) => throwError(() => new Error(this.message(err)))));
  }

  private message(err: HttpErrorResponse): string {
    if (err.status === 0) return 'Could not reach the API. Is the backend running?';
    let detail = err.error?.detail;
    if (typeof err.error === 'string') {
      try { detail = JSON.parse(err.error).detail; } catch { /* not JSON */ }
    }
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail.length) {
      return detail.map((d: { loc?: unknown[]; msg?: string }) => `${String(d.loc?.at(-1) ?? 'value')}: ${d.msg}`).join('; ');
    }
    return `Request failed (${err.status} ${err.statusText}).`;
  }
}
