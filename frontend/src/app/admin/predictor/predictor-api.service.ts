import { HttpClient, HttpErrorResponse, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, throwError } from 'rxjs';

import {
  ArchiveFilter,
  BacktestJob,
  BacktestRequest,
  Batch,
  CheckResult,
  HistoryPeriod,
  LabFilters,
  LabReport,
  ModelVersion,
  PredictionResult,
  Quote,
  ReviewStatus,
  RunDetail,
  RunList,
  RunSummary,
} from './models';

/** Admin Predictor API. The admin auth interceptor adds the Bearer token (URL starts with /api/admin). */
@Injectable({ providedIn: 'root' })
export class PredictorApiService {
  private readonly http = inject(HttpClient);
  private readonly base = '/api/admin/predictor';

  runDemo(): Observable<PredictionResult> {
    return this.wrap(this.http.get<PredictionResult>(`${this.base}/demo`));
  }

  runLive(ticker: string, market: string | null, period: HistoryPeriod): Observable<PredictionResult> {
    const params = new HttpParams().set('market', market ?? 'none').set('period', period);
    return this.wrap(this.http.get<PredictionResult>(`${this.base}/live/${encodeURIComponent(ticker)}`, { params }));
  }

  runUpload(stock: File, market: File | null): Observable<PredictionResult> {
    const form = new FormData();
    form.append('stock', stock, stock.name);
    if (market) form.append('market', market, market.name);
    return this.wrap(this.http.post<PredictionResult>(`${this.base}/upload`, form));
  }

  getQuote(ticker: string): Observable<Quote> {
    return this.wrap(this.http.get<Quote>(`${this.base}/quote/${encodeURIComponent(ticker)}`));
  }

  runs(opts: {
    ticker?: string;
    reviewStatus?: string;
    modelVersionId?: number;
    archived?: ArchiveFilter;
    page?: number;
    pageSize?: number;
  }): Observable<RunList> {
    let params = new HttpParams().set('page', opts.page ?? 1).set('page_size', opts.pageSize ?? 25);
    if (opts.ticker) params = params.set('ticker', opts.ticker);
    if (opts.reviewStatus) params = params.set('review_status', opts.reviewStatus);
    if (opts.modelVersionId) params = params.set('model_version_id', opts.modelVersionId);
    if (opts.archived) params = params.set('archived', opts.archived);
    return this.wrap(this.http.get<RunList>(`${this.base}/runs`, { params }));
  }

  run(id: number): Observable<RunDetail> {
    return this.wrap(this.http.get<RunDetail>(`${this.base}/runs/${id}`));
  }

  updateRun(id: number, body: { review_status?: ReviewStatus; notes?: string; archived?: boolean }): Observable<RunSummary> {
    return this.wrap(this.http.patch<RunSummary>(`${this.base}/runs/${id}`, body));
  }

  modelVersions(): Observable<ModelVersion[]> {
    return this.wrap(this.http.get<ModelVersion[]>(`${this.base}/model-versions`));
  }

  /** Starts a backtest in the background; poll backtest() for progress. */
  startBacktest(req: BacktestRequest): Observable<BacktestJob> {
    return this.wrap(this.http.post<BacktestJob>(`${this.base}/backtest`, req));
  }

  /** The running or last backtest (null before the first). */
  backtest(): Observable<BacktestJob | null> {
    return this.wrap(this.http.get<BacktestJob | null>(`${this.base}/backtest`));
  }

  lab(f: LabFilters = {}): Observable<LabReport> {
    let params = new HttpParams();
    if (f.ticker) params = params.set('ticker', f.ticker);
    if (f.modelVersionId) params = params.set('model_version_id', f.modelVersionId);
    if (f.since) params = params.set('since', f.since);
    if (f.until) params = params.set('until', f.until);
    return this.wrap(this.http.get<LabReport>(`${this.base}/lab`, { params }));
  }

  /** Starts forecasting every watched stock (or returns the batch already running). */
  startBatch(): Observable<Batch> {
    return this.wrap(this.http.post<Batch>(`${this.base}/batch`, {}));
  }

  batch(): Observable<{ batch: Batch | null }> {
    return this.wrap(this.http.get<{ batch: Batch | null }>(`${this.base}/batch`));
  }

  checkActuals(): Observable<CheckResult> {
    return this.wrap(this.http.post<CheckResult>(`${this.base}/runs/check`, {}));
  }

  private wrap<T>(req: Observable<T>): Observable<T> {
    return req.pipe(catchError((err: HttpErrorResponse) => throwError(() => new Error(this.message(err)))));
  }

  private message(err: HttpErrorResponse): string {
    if (err.status === 0) return 'Could not reach the API. Is the backend running?';
    if (typeof err.error?.detail === 'string') return err.error.detail;
    if (err.status === 504) return 'The request timed out. Try a shorter history period.';
    return `Request failed (${err.status} ${err.statusText}).`;
  }
}
