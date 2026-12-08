import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, shareReplay } from 'rxjs';
import { ArticleDetail, ArticleSummary, Category, InquiryInput, Leader, Page, SiteSettings } from './models';

/** Public API: CMS content and the contact form. */
@Injectable({ providedIn: 'root' })
export class ApiService {
  private http = inject(HttpClient);
  private settings$?: Observable<SiteSettings>;
  private categories$?: Observable<Category[]>;

  settings(): Observable<SiteSettings> {
    return (this.settings$ ??= this.http.get<SiteSettings>('/api/settings').pipe(shareReplay(1)));
  }

  categories(): Observable<Category[]> {
    return (this.categories$ ??= this.http.get<Category[]>('/api/categories').pipe(shareReplay(1)));
  }

  articles(opts: { q?: string; category?: string; page?: number; pageSize?: number } = {}) {
    let params = new HttpParams().set('page', opts.page ?? 1).set('page_size', opts.pageSize ?? 9);
    if (opts.q) params = params.set('q', opts.q);
    if (opts.category) params = params.set('category', opts.category);
    return this.http.get<Page<ArticleSummary>>('/api/articles', { params });
  }

  article(slug: string) {
    return this.http.get<ArticleDetail>(`/api/articles/${encodeURIComponent(slug)}`);
  }

  leaders() {
    return this.http.get<Leader[]>('/api/leaders');
  }

  contactToken() {
    return this.http.get<{ token: string }>('/api/contact/token');
  }

  submitInquiry(body: InquiryInput) {
    return this.http.post<{ ok: boolean; message: string }>('/api/contact', body);
  }
}
