import { HttpClient, HttpErrorResponse, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, throwError } from 'rxjs';

import { AccountType, ActionPick, BenchmarkComparison, ContributionRoom, Income, Overview, RebalancePlan, RoomType, Targets, CorporateActions, Journal, NoteDraft, ImportOptions, ImportPreview, ImportResult, NewEntry, NewOrder, NewPortfolio, OrderResult, PortfolioDetail, TaxReport, PortfolioListItem, PortfolioRisk, PositionSize, TradeResult, WhatIf } from './portfolio.models';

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

  update(id: number, changes: { name?: string; note?: string; account_type?: AccountType; benchmark?: string }): Observable<PortfolioDetail> {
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
  trade(id: number, side: 'buy' | 'sell', ticker: string, quantity: number, journal?: NoteDraft | null): Observable<TradeResult> {
    return this.wrap(this.http.post<TradeResult>(`${this.base}/${id}/trade`, { side, ticker, quantity, journal: journal ?? null }));
  }

  /** Adds or changes a buy's or sell's journal note. */
  saveNote(id: number, entryId: number, note: NoteDraft): Observable<PortfolioDetail> {
    return this.wrap(this.http.put<PortfolioDetail>(`${this.base}/${id}/transactions/${entryId}/journal`, note));
  }

  deleteNote(id: number, entryId: number): Observable<PortfolioDetail> {
    return this.wrap(this.http.delete<PortfolioDetail>(`${this.base}/${id}/transactions/${entryId}/journal`));
  }

  journal(portfolioId?: number | null): Observable<Journal> {
    const params = portfolioId ? new HttpParams().set('portfolio_id', portfolioId) : undefined;
    return this.wrap(this.http.get<Journal>('/api/admin/journal', { params }));
  }

  journalCsv(portfolioId?: number | null): Observable<Blob> {
    const params = portfolioId ? new HttpParams().set('portfolio_id', portfolioId) : undefined;
    return this.wrap(this.http.get('/api/admin/journal/export.csv', { params, responseType: 'blob' }));
  }

  benchmark(id: number, ticker?: string | null): Observable<BenchmarkComparison> {
    const params = ticker ? new HttpParams().set('ticker', ticker) : undefined;
    return this.wrap(this.http.get<BenchmarkComparison>(`${this.base}/${id}/benchmark`, { params }));
  }

  targets(id: number): Observable<Targets> {
    return this.wrap(this.http.get<Targets>(`${this.base}/${id}/targets`));
  }

  saveTargets(id: number, t: Targets): Observable<Targets> {
    return this.wrap(this.http.put<Targets>(`${this.base}/${id}/targets`, t));
  }

  /** Trades back to the targets: "cash" buys only, "full" sells too. */
  rebalance(id: number, mode: 'cash' | 'full', newCash: number, whole: boolean): Observable<RebalancePlan> {
    const params = new HttpParams().set('mode', mode).set('new_cash', newCash).set('whole', whole);
    return this.wrap(this.http.get<RebalancePlan>(`${this.base}/${id}/rebalance`, { params }));
  }

  income(id: number): Observable<Income> {
    return this.wrap(this.http.get<Income>(`${this.base}/${id}/income`));
  }

  /** Every tracked portfolio (and paper ones, if asked) in one currency. */
  overview(currency: 'CAD' | 'USD', includePaper: boolean): Observable<Overview> {
    const params = new HttpParams().set('currency', currency).set('include_paper', includePaper);
    return this.wrap(this.http.get<Overview>('/api/admin/overview', { params }));
  }

  room(): Observable<ContributionRoom[]> {
    return this.wrap(this.http.get<ContributionRoom[]>('/api/admin/contribution-room'));
  }

  saveRoom(type: RoomType, amount: number, asOf: string, lifetime: number | null): Observable<ContributionRoom[]> {
    return this.wrap(this.http.put<ContributionRoom[]>(`/api/admin/contribution-room/${type}`, { amount, as_of: asOf, lifetime }));
  }

  deleteRoom(type: RoomType): Observable<ContributionRoom[]> {
    return this.wrap(this.http.delete<ContributionRoom[]>(`/api/admin/contribution-room/${type}`));
  }

  /** Paper portfolios: a limit or stop order, filled in the background once its price is met. */
  placeOrder(id: number, order: NewOrder): Observable<OrderResult> {
    return this.wrap(this.http.post<OrderResult>(`${this.base}/${id}/orders`, order));
  }

  cancelOrder(id: number, orderId: number): Observable<PortfolioDetail> {
    return this.wrap(this.http.delete<PortfolioDetail>(`${this.base}/${id}/orders/${orderId}`));
  }

  /** Tracked portfolios: what a broker CSV would add, without saving. */
  importPreview(id: number, file: File, options: Partial<ImportOptions>): Observable<ImportPreview> {
    return this.wrap(this.http.post<ImportPreview>(`${this.base}/${id}/import/preview`, this.importForm(file, options)));
  }

  /** Saves the CSV's ready rows, all or nothing. */
  importCommit(id: number, file: File, options: Partial<ImportOptions>): Observable<ImportResult> {
    return this.wrap(this.http.post<ImportResult>(`${this.base}/${id}/import`, this.importForm(file, options)));
  }

  /** Capital gains across the tracked portfolios marked taxable. */
  taxReport(year: number): Observable<TaxReport> {
    return this.wrap(this.http.get<TaxReport>('/api/admin/tax-report', { params: { year } }));
  }

  taxCsv(year: number): Observable<Blob> {
    return this.wrap(this.http.get('/api/admin/tax-report/export.csv', { params: { year }, responseType: 'blob' }));
  }

  actions(id: number): Observable<CorporateActions> {
    return this.wrap(this.http.get<CorporateActions>(`${this.base}/${id}/actions`));
  }

  applyActions(id: number, items: ActionPick[]): Observable<{ added: number; actions: CorporateActions; portfolio: PortfolioDetail }> {
    return this.wrap(this.http.post<{ added: number; actions: CorporateActions; portfolio: PortfolioDetail }>(
      `${this.base}/${id}/actions/apply`, { items }));
  }

  dismissActions(id: number, ids: string[]): Observable<{ dismissed: number; actions: CorporateActions }> {
    return this.wrap(this.http.post<{ dismissed: number; actions: CorporateActions }>(`${this.base}/${id}/actions/dismiss`, { ids }));
  }

  restoreActions(id: number): Observable<{ restored: number; actions: CorporateActions }> {
    return this.wrap(this.http.post<{ restored: number; actions: CorporateActions }>(`${this.base}/${id}/actions/restore`, {}));
  }

  private importForm(file: File, options: Partial<ImportOptions>): FormData {
    const form = new FormData();
    form.append('file', file, file.name);
    form.append('options', JSON.stringify(options));
    return form;
  }

  refresh(id: number): Observable<{ refreshed: string[]; failed: { ticker: string; error: string }[]; portfolio: PortfolioDetail }> {
    return this.wrap(this.http.post<{ refreshed: string[]; failed: { ticker: string; error: string }[]; portfolio: PortfolioDetail }>(
      `${this.base}/${id}/refresh`, {}));
  }

  /** VaR, risk contributions, stress tests and shocks for today's holdings. */
  risk(id: number): Observable<PortfolioRisk> {
    return this.wrap(this.http.get<PortfolioRisk>(`${this.base}/${id}/risk`));
  }

  /** Shares to buy from a risk budget and a stop (an ATR multiple below the entry by default). */
  size(id: number, q: { ticker: string; riskPct: number; maxPct: number; atrMult: number; entry?: number | null; stop?: number | null }): Observable<PositionSize> {
    let params = new HttpParams().set('ticker', q.ticker).set('risk_pct', q.riskPct).set('max_pct', q.maxPct).set('atr_mult', q.atrMult);
    if (q.entry) params = params.set('entry', q.entry);
    if (q.stop) params = params.set('stop', q.stop);
    return this.wrap(this.http.get<PositionSize>(`${this.base}/${id}/size`, { params }));
  }

  whatIf(id: number, t: { side: 'buy' | 'sell'; ticker: string; quantity: number; price?: number | null; fee?: number | null }): Observable<WhatIf> {
    return this.wrap(this.http.post<WhatIf>(`${this.base}/${id}/what-if`, t));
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
