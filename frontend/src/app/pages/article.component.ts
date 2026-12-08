import { DOCUMENT } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core';
import { toObservable, toSignal } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { catchError, map, of, startWith, switchMap, tap } from 'rxjs';
import { ApiService } from '../core/api.service';
import { formatDate, paragraphs } from '../core/format';
import { ArticleDetail } from '../core/models';
import { SeoService } from '../core/seo.service';
import { ArticleArtComponent } from '../shared/article-art.component';
import { ArticleCardComponent } from '../shared/article-card.component';

type State = { status: 'loading' } | { status: 'missing' } | { status: 'ok'; article: ArticleDetail };

@Component({
  selector: 'app-article',
  imports: [RouterLink, ArticleArtComponent, ArticleCardComponent],
  template: `
    @switch (state().status) {
      @case ('loading') { <section class="band"><p class="article note">Loading…</p></section> }
      @case ('missing') {
        <div class="phead"><div class="wrap"><h1>Article not found</h1><p>It may have been moved or unpublished.</p></div></div>
        <section class="band"><div class="wrap"><a class="btn ink" routerLink="/insights">All insights</a></div></section>
      }
      @case ('ok') {
        @let a = article()!;
        <article class="band"><div class="article">
          @if (a.is_sample) { <p class="sample">Sample article for layout only</p> }
          <p class="kicker"><a [routerLink]="['/insights']" [queryParams]="{ category: a.category.slug }">{{ a.category.name }}</a></p>
          <h1>{{ a.title }}</h1>
          <p class="note" style="margin-top:16px">
            <time [attr.datetime]="a.published_at">{{ date(a.published_at) }}</time> · By {{ a.author_name }}
            @if (a.author_role) { <span>({{ a.author_role }})</span> }
          </p>
          <app-article-art [seed]="a.id" style="aspect-ratio:16/8;border-radius:16px;margin:26px 0" />
          <div class="body">
            <p class="lead">{{ a.excerpt }}</p>
            @for (p of paras(); track $index) { <p>{{ p }}</p> }
          </div>
          <div class="share">
            <b style="margin-right:6px">Share</b>
            <button type="button" (click)="copy()">{{ copied() }}</button>
            <a [href]="'https://www.linkedin.com/sharing/share-offsite/?url=' + enc(url)" target="_blank" rel="noopener">LinkedIn</a>
            <a [href]="'https://twitter.com/intent/tweet?url=' + enc(url) + '&text=' + enc(a.title)" target="_blank" rel="noopener">X</a>
            <a [href]="'mailto:?subject=' + enc(a.title) + '&body=' + enc(url)">Email</a>
          </div>
          <p class="note">This article is for information only and is not investment advice.</p>
          <a routerLink="/insights">Back to all insights</a>
        </div></article>
        @if (a.related.length) {
          <section class="band alt"><div class="wrap">
            <h2 style="margin-bottom:24px">Related articles</h2>
            <div class="cards3">@for (r of a.related; track r.id) { <app-article-card [article]="r" /> }</div>
          </div></section>
        }
      }
    }`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ArticleComponent {
  slug = input.required<string>();
  private api = inject(ApiService);
  private seo = inject(SeoService);
  private doc = inject(DOCUMENT);

  state = toSignal(
    toObservable(this.slug).pipe(
      switchMap(slug => this.api.article(slug).pipe(
        tap(a => this.seo.set({
          title: a.seo_title || a.title,
          description: a.seo_description || a.excerpt,
          type: 'article',
          publishedTime: a.published_at,
        })),
        map(a => ({ status: 'ok', article: a }) as State),
        catchError(() => {
          this.seo.set({ title: 'Article not found', description: 'This article is not available.', noindex: true });
          return of({ status: 'missing' } as State);
        }),
        startWith({ status: 'loading' } as State),
      )),
    ),
    { initialValue: { status: 'loading' } as State },
  );
  article = computed(() => { const s = this.state(); return s.status === 'ok' ? s.article : null; });
  paras = computed(() => paragraphs(this.article()?.body ?? ''));
  copied = signal('Copy link');
  date = formatDate;
  enc = encodeURIComponent;

  get url() { return this.doc.location.href; }

  async copy() {
    try { await navigator.clipboard.writeText(this.url); this.copied.set('Link copied'); }
    catch { this.copied.set('Copy failed'); }
  }
}
