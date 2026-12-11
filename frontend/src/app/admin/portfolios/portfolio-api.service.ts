import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, throwError } from 'rxjs';

import { NewEntry, NewPortfolio, PortfolioDetail, PortfolioListItem, TradeResult } from './portfolio.models';

/** Admin portfolios API. The admin auth interceptor adds the Bearer token. */
@Injectable({ providedIn: 'root' })
export class PortfolioApiService {
  private readonly http = inject(HttpClient);
  private readonly base = '/api/admin/portfolios';

  list(): Observable<PortfolioListItem[]> {
    return this.wrap(this.http.get<PortfolioListItem[]>(this.base));
  }

  create(p: NewPortfolio): Observable<PortfolioDetail> {
    return this.wrap(this.http.post<PortfolioDetail>(this.base, p));
  }

  get(id: number): Observable<PortfolioDetail> {
    return this.wrap(this.http.get<PortfolioDetail>(`${this.base}/${id}`));
  }

  update(id: number, changes: { name?: string; note?: string }): Observable<PortfolioDetail> {
    return this.wrap(this.http.patch<PortfolioDetail>(`${this.base}/${id}`, changes));
  }

  remove(id: number): Observable<void> {
    return this.wrap(this.http.delete<void>(`${this.base}/${id}`));
  }

  addEntry(id: number, entry: NewEntry): Observable<PortfolioDetail> {
    return this.wrap(this.http.post<PortfolioDetail>(`${this.base}/${id}/transactions`, entry));
  }

  removeEntry(id: number, entryId: number): Observable<PortfolioDetail> {
    return this.wrap(this.http.delete<PortfolioDetail>(`${this.base}/${id}/transactions/${entryId}`));
  }

  /** Paper portfolios: buy or sell at the live price. */
  trade(id: number, side: 'buy' | 'sell', ticker: string, quantity: number): Observable<TradeResult> {
    return this.wrap(this.http.post<TradeResult>(`${this.base}/${id}/trade`, { side, ticker, quantity }));
  }

  refresh(id: number): Observable<{ refreshed: string[]; failed: { ticker: string; error: string }[]; portfolio: PortfolioDetail }> {
    return this.wrap(this.http.post<{ refreshed: string[]; failed: { ticker: string; error: string }[]; portfolio: PortfolioDetail }>(
      `${this.base}/${id}/refresh`, {}));
  }

  private wrap<T>(req: Observable<T>): Observable<T> {
    return req.pipe(catchError((err: HttpErrorResponse) => throwError(() => new Error(this.message(err)))));
  }

  private message(err: HttpErrorResponse): string {
    if (err.status === 0) return 'Could not reach the API. Is the backend running?';
    const detail = err.error?.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail.length) {
      // FastAPI validation errors: name the field and say what's wrong with it
      return detail.map((d: { loc?: unknown[]; msg?: string }) => `${String(d.loc?.at(-1) ?? 'value')}: ${d.msg}`).join('; ');
    }
    return `Request failed (${err.status} ${err.statusText}).`;
  }
}
