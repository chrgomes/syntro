import { ChangeDetectionStrategy, Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { Subject, catchError, debounceTime, distinctUntilChanged, of } from 'rxjs';
import { ApiService } from '../core/api.service';
import { formatDate } from '../core/format';
import { ArticleSummary, Category } from '../core/models';
import { ArticleArtComponent } from '../shared/article-art.component';
import { ArticleCardComponent } from '../shared/article-card.component';

const PAGE_SIZE = 9;

@Component({
  selector: 'app-insights',
  imports: [RouterLink, ArticleCardComponent, ArticleArtComponent],
  template: `
    <div class="phead"><div class="wrap">
      <h1>Insights</h1>
      <p>Research, perspectives and news from SYNTRO Capital.</p>
    </div></div>

    <section class="band"><div class="wrap">
      <div class="tools">
        <label class="sr-only" for="insight-search">Search insights</label>
        <input id="insight-search" type="search" placeholder="Search insights" [value]="q()" (input)="search$.next($any($event.target).value)">
        <div class="chips" role="group" aria-label="Filter by category">
          <button type="button" [attr.aria-pressed]="!cat()" (click)="setCategory(null)">All</button>
          @for (c of categories(); track c.id) {
            <button type="button" [attr.aria-pressed]="cat() === c.slug" (click)="setCategory(c.slug)">{{ c.name }}</button>
          }
        </div>
      </div>

      @if (featured(); as f) {
        <a class="feat" [routerLink]="['/insights', f.slug]">
          <app-article-art [seed]="f.id" />
          <div>
            <small style="color:var(--link);font-weight:600">Featured · {{ f.category.name }}</small>
            <h3>{{ f.title }}</h3>
            <p class="soft">{{ f.excerpt }}</p>
            <span class="note">{{ date(f.published_at) }} · {{ f.author_name }}</span>
          </div>
        </a>
      }

      <div class="cards3">@for (a of rest(); track a.id) { <app-article-card [article]="a" /> }</div>

      @if (error()) {
        <p class="empty">Insights could not be loaded. Please try again shortly.</p>
      } @else if (!loading() && !items().length) {
        <p class="empty">{{ q() || cat() ? 'No articles match your search. Try another word or category.' : 'Research and insights will be published here soon.' }}</p>
      }
      @if (items().length < total()) {
        <p style="text-align:center;margin-top:32px"><button class="btn line" type="button" [disabled]="loading()" (click)="load(false)">{{ loading() ? 'Loading…' : 'Load more' }}</button></p>
      }
      <p class="note" aria-live="polite" style="margin-top:16px">{{ total() }} {{ total() === 1 ? 'article' : 'articles' }}</p>
    </div></section>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class InsightsComponent {
  private api = inject(ApiService);
  private router = inject(Router);
  private route = inject(ActivatedRoute);
  private destroyRef = inject(DestroyRef);

  categories = toSignal(this.api.categories().pipe(catchError(() => of([] as Category[]))), { initialValue: [] });
  q = signal('');
  cat = signal<string | null>(null);
  items = signal<ArticleSummary[]>([]);
  total = signal(0);
  page = signal(1);
  loading = signal(false);
  error = signal(false);
  search$ = new Subject<string>();
  date = formatDate;

  featured = computed(() => (!this.q() && !this.cat() ? this.items().find(a => a.featured) : undefined));
  rest = computed(() => this.items().filter(a => a !== this.featured()));

  constructor() {
    // Search and category live in the URL so filtered views can be shared.
    this.route.queryParamMap.pipe(takeUntilDestroyed()).subscribe(p => {
      this.q.set(p.get('q') ?? '');
      this.cat.set(p.get('category'));
      this.load(true);
    });
    this.search$.pipe(debounceTime(300), distinctUntilChanged(), takeUntilDestroyed()).subscribe(v =>
      this.router.navigate([], { queryParams: { q: v.trim() || null }, queryParamsHandling: 'merge', replaceUrl: true }));
  }

  setCategory(slug: string | null) {
    this.router.navigate([], { queryParams: { category: slug }, queryParamsHandling: 'merge' });
  }

  load(reset: boolean) {
    const page = reset ? 1 : this.page() + 1;
    this.loading.set(true);
    this.error.set(false);
    this.api.articles({ q: this.q(), category: this.cat() ?? undefined, page, pageSize: PAGE_SIZE })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: r => {
          this.items.set(reset ? r.items : [...this.items(), ...r.items]);
          this.total.set(r.total);
          this.page.set(page);
          this.loading.set(false);
        },
        error: () => { this.loading.set(false); this.error.set(true); },
      });
  }
}
