import { HttpClient, HttpErrorResponse, HttpParams, HttpResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, throwError } from 'rxjs';

import {
  IndicatorHistory,
  MarketAnalytics,
  MarketOverview,
  PriceHistory,
  QuotesResponse,
  RefreshResult,
  ScoresResponse,
  StockDetail,
  StockProfile,
  WatchlistItem,
  WatchlistResponse,
} from './market.models';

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

  /** Daily bars with technical indicators, and a reading of each for the latest day. */
  indicators(ticker: string, period = '1y'): Observable<IndicatorHistory> {
    const params = new HttpParams().set('period', period);
    return this.wrap(this.http.get<IndicatorHistory>(`${this.base}/indicators/${encodeURIComponent(ticker)}`, { params }));
  }

  analytics(): Observable<MarketAnalytics> {
    return this.wrap(this.http.get<MarketAnalytics>(`${this.base}/analytics`));
  }

  /** Opportunity scores for the watchlist and benchmarks (saves the day's first snapshot). */
  scores(): Observable<ScoresResponse> {
    return this.wrap(this.http.get<ScoresResponse>(`${this.base}/scores`));
  }

  saveScoreWeights(weights: Record<string, number>): Observable<ScoresResponse> {
    return this.wrap(this.http.put<ScoresResponse>(`${this.base}/scores/weights`, { weights }));
  }

  /** Indexes, sectors and large US and Canadian stocks, from saved prices. */
  overview(): Observable<MarketOverview> {
    return this.wrap(this.http.get<MarketOverview>(`${this.base}/overview`));
  }

  /** Fetches recent prices for the overview (slow the first time), then returns it. */
  refreshOverview(): Observable<MarketOverview> {
    return this.wrap(this.http.post<MarketOverview>(`${this.base}/overview/refresh`, {}));
  }

  /** One stock in full: stats, risk, score, forecasts, peers. */
  stock(ticker: string): Observable<StockDetail> {
    return this.wrap(this.http.get<StockDetail>(`${this.base}/stock/${encodeURIComponent(ticker)}`));
  }

  /** What the company or fund is, from the data provider. */
  profile(ticker: string): Observable<StockProfile> {
    return this.wrap(this.http.get<StockProfile>(`${this.base}/stock/${encodeURIComponent(ticker)}/profile`));
  }

  /** The research export (zip of Parquet files), with the server's file name. */
  exportResearch(): Observable<HttpResponse<Blob>> {
    return this.wrap(this.http.get(`${this.base}/export.zip`, { responseType: 'blob', observe: 'response' }));
  }

  /** The full QuantStats report for a ticker, as one self-contained HTML page. */
  report(ticker: string): Observable<string> {
    return this.http.get(`${this.base}/report/${encodeURIComponent(ticker)}`, { responseType: 'text' }).pipe(
      catchError((err: HttpErrorResponse) => {
        // with a text response the error body arrives as a string, not parsed JSON
        let detail: unknown = err.error;
        try { detail = typeof detail === 'string' ? JSON.parse(detail) : detail; } catch { /* not JSON */ }
        return throwError(() => new Error(this.message(new HttpErrorResponse({
          error: detail, status: err.status, statusText: err.statusText }))));
      }),
    );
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
