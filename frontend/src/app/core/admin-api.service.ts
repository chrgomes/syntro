import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { ArticleAdmin, ArticleInput, Inquiry, InquiryStatus, LeaderAdmin, Page, SiteSettings } from './models';

@Injectable({ providedIn: 'root' })
export class AdminApiService {
  private http = inject(HttpClient);
  private base = '/api/admin';

  inquiries(opts: { status?: string; q?: string; page?: number }) {
    let params = new HttpParams().set('page', opts.page ?? 1).set('page_size', 25);
    if (opts.status) params = params.set('status', opts.status);
    if (opts.q) params = params.set('q', opts.q);
    return this.http.get<Page<Inquiry>>(`${this.base}/inquiries`, { params });
  }
  updateInquiry(id: number, body: { status?: InquiryStatus; notes?: string }) {
    return this.http.patch<Inquiry>(`${this.base}/inquiries/${id}`, body);
  }
  deleteInquiry(id: number) {
    return this.http.delete<void>(`${this.base}/inquiries/${id}`);
  }
  exportInquiries(status?: string) {
    let params = new HttpParams();
    if (status) params = params.set('status', status);
    return this.http.get(`${this.base}/inquiries/export.csv`, { params, responseType: 'blob' });
  }

  articles() { return this.http.get<ArticleAdmin[]>(`${this.base}/articles`); }
  article(id: number) { return this.http.get<ArticleAdmin>(`${this.base}/articles/${id}`); }
  createArticle(body: ArticleInput) { return this.http.post<ArticleAdmin>(`${this.base}/articles`, body); }
  updateArticle(id: number, body: ArticleInput) { return this.http.put<ArticleAdmin>(`${this.base}/articles/${id}`, body); }
  deleteArticle(id: number) { return this.http.delete<void>(`${this.base}/articles/${id}`); }

  leaders() { return this.http.get<LeaderAdmin[]>(`${this.base}/leaders`); }
  createLeader(body: Omit<LeaderAdmin, 'id'>) { return this.http.post<LeaderAdmin>(`${this.base}/leaders`, body); }
  updateLeader(id: number, body: Omit<LeaderAdmin, 'id'>) { return this.http.put<LeaderAdmin>(`${this.base}/leaders/${id}`, body); }
  deleteLeader(id: number) { return this.http.delete<void>(`${this.base}/leaders/${id}`); }

  settings() { return this.http.get<SiteSettings>(`${this.base}/settings`); }
  saveSettings(values: Partial<SiteSettings>) { return this.http.put<SiteSettings>(`${this.base}/settings`, { values }); }
}
