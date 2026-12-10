import { HttpClient, HttpErrorResponse, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, throwError } from 'rxjs';

import { PriceHistory, QuotesResponse, RefreshResult, WatchlistItem, WatchlistResponse } from './market.models';

/** Admin market dashboard API. The admin auth interceptor adds the Bearer token. */
@Injectable({ providedIn: 'root' })
export class MarketApiService {
  private readonly http = inject(HttpClient);
  private readonly base = '/api/admin/market';

  watchlist(): Observable<WatchlistResponse> {
    return this.wrap(this.http.get<WatchlistResponse>(`${this.base}/watchlist`));
  }

  add(ticker: string, note: string): Observable<WatchlistItem> {
    return this.wrap(this.http.post<WatchlistItem>(`${this.base}/watchlist`, { ticker, note }));
  }

  updateNote(id: number, note: string): Observable<WatchlistItem> {
    return this.wrap(this.http.patch<WatchlistItem>(`${this.base}/watchlist/${id}`, { note }));
  }

  remove(id: number): Observable<void> {
    return this.wrap(this.http.delete<void>(`${this.base}/watchlist/${id}`));
  }

  refresh(): Observable<RefreshResult> {
    return this.wrap(this.http.post<RefreshResult>(`${this.base}/refresh`, {}));
  }

  quotes(tickers: string[]): Observable<QuotesResponse> {
    const params = new HttpParams().set('tickers', tickers.join(','));
    return this.wrap(this.http.get<QuotesResponse>(`${this.base}/quotes`, { params }));
  }

  history(ticker: string, period = '1y'): Observable<PriceHistory> {
    const params = new HttpParams().set('period', period);
    return this.wrap(this.http.get<PriceHistory>(`${this.base}/history/${encodeURIComponent(ticker)}`, { params }));
  }

  private wrap<T>(req: Observable<T>): Observable<T> {
    return req.pipe(catchError((err: HttpErrorResponse) => throwError(() => new Error(this.message(err)))));
  }

  private message(err: HttpErrorResponse): string {
    if (err.status === 0) return 'Could not reach the API. Is the backend running?';
    if (typeof err.error?.detail === 'string') return err.error.detail;
    return `Request failed (${err.status} ${err.statusText}).`;
  }
}
