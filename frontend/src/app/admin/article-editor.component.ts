import { ChangeDetectionStrategy, Component, inject, input, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { catchError, of } from 'rxjs';
import { AdminApiService } from '../core/admin-api.service';
import { ApiService } from '../core/api.service';
import { errorMessage, fieldErrors } from '../core/format';
import { ArticleAdmin, ArticleInput, Category } from '../core/models';

@Component({
  selector: 'app-article-editor',
  imports: [ReactiveFormsModule, RouterLink],
  template: `
    <p><a routerLink="/admin/articles">← All articles</a></p>
    <h1>{{ id() ? 'Edit article' : 'New article' }}</h1>
    <form class="form" [formGroup]="form" (ngSubmit)="save()">
      <div><label for="e-title">Title</label><input id="e-title" formControlName="title" maxlength="200"><div class="err">{{ errs()['title'] }}</div></div>
      <div class="row2">
        <div><label for="e-slug">URL slug</label><input id="e-slug" formControlName="slug" maxlength="160" placeholder="Generated from the title if empty"><div class="err">{{ errs()['slug'] }}</div></div>
        <div><label for="e-cat">Category</label>
          <select id="e-cat" formControlName="category_id">
            <option [ngValue]="0" disabled>Choose a category</option>
            @for (c of categories(); track c.id) { <option [ngValue]="c.id">{{ c.name }}</option> }
          </select><div class="err">{{ errs()['category_id'] }}</div></div>
      </div>
      <div><label for="e-excerpt">Summary</label><textarea id="e-excerpt" formControlName="excerpt" maxlength="400" style="min-height:90px"></textarea><div class="err">{{ errs()['excerpt'] }}</div></div>
      <div><label for="e-body">Body</label><textarea id="e-body" formControlName="body" style="min-height:320px"></textarea>
        <p class="note">Plain text. Leave a blank line between paragraphs.</p><div class="err">{{ errs()['body'] }}</div></div>
      <div class="row2">
        <div><label for="e-author">Author</label><input id="e-author" formControlName="author_name" maxlength="120"><div class="err">{{ errs()['author_name'] }}</div></div>
        <div><label for="e-role">Author role (optional)</label><input id="e-role" formControlName="author_role" maxlength="120"></div>
      </div>
      <div class="row2">
        <div><label for="e-seo-title">SEO title (optional)</label><input id="e-seo-title" formControlName="seo_title" maxlength="200"></div>
        <div><label for="e-date">Publication date (optional)</label><input id="e-date" type="date" formControlName="published_date"></div>
      </div>
      <div><label for="e-seo-desc">SEO description (optional)</label><textarea id="e-seo-desc" formControlName="seo_description" maxlength="300" style="min-height:80px"></textarea></div>
      <label class="chk" for="e-featured"><input id="e-featured" type="checkbox" formControlName="featured"><span>Featured article (replaces the current featured article)</span></label>
      <label class="chk" for="e-pub"><input id="e-pub" type="checkbox" formControlName="published"><span>Published (visible on the public site)</span></label>
      @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
      @if (saved()) { <p class="ok" role="status">Saved.</p> }
      <div class="toolbar">
        <button class="btn ink" type="submit" [disabled]="busy()">Save</button>
        @if (current(); as a) {
          @if (a.published) { <a class="btn line" [routerLink]="['/insights', a.slug]" target="_blank" rel="noopener">View on site</a> }
          <button class="btn danger" type="button" (click)="remove()">Delete</button>
        }
      </div>
    </form>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ArticleEditorComponent {
  id = input<string>();
  private admin = inject(AdminApiService);
  private router = inject(Router);
  categories = toSignal(inject(ApiService).categories().pipe(catchError(() => of([] as Category[]))), { initialValue: [] });
  current = signal<ArticleAdmin | null>(null);
  busy = signal(false);
  saved = signal(false);
  error = signal('');
  errs = signal<Record<string, string>>({});

  form = inject(FormBuilder).nonNullable.group({
    title: ['', [Validators.required, Validators.minLength(3)]],
    slug: [''],
    category_id: [0, Validators.min(1)],
    excerpt: ['', [Validators.required, Validators.minLength(10)]],
    body: ['', [Validators.required, Validators.minLength(20)]],
    author_name: ['SYNTRO Research Team', Validators.required],
    author_role: [''],
    seo_title: [''],
    seo_description: [''],
    published_date: [''],
    featured: [false],
    published: [false],
  });

  ngOnInit() {
    const id = Number(this.id());
    if (id) {
      this.admin.article(id).subscribe({
        next: a => this.fill(a),
        error: e => this.error.set(errorMessage(e, 'Article not found.')),
      });
    }
  }

  private fill(a: ArticleAdmin) {
    this.current.set(a);
    this.form.setValue({
      title: a.title, slug: a.slug, category_id: a.category_id, excerpt: a.excerpt, body: a.body,
      author_name: a.author_name, author_role: a.author_role ?? '', seo_title: a.seo_title ?? '',
      seo_description: a.seo_description ?? '', published_date: a.published_at?.slice(0, 10) ?? '',
      featured: a.featured, published: a.published,
    });
  }

  save() {
    this.saved.set(false);
    this.error.set('');
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      this.error.set('Fill in the title, category, summary (10+ characters), body (20+ characters) and author.');
      return;
    }
    const v = this.form.getRawValue();
    const body: ArticleInput = {
      title: v.title, slug: v.slug.trim() || null, excerpt: v.excerpt, body: v.body, category_id: v.category_id,
      author_name: v.author_name, author_role: v.author_role.trim() || null, featured: v.featured,
      published: v.published, published_at: v.published_date ? `${v.published_date}T09:00:00` : null,
      seo_title: v.seo_title.trim() || null, seo_description: v.seo_description.trim() || null,
    };
    const cur = this.current();
    this.busy.set(true);
    (cur ? this.admin.updateArticle(cur.id, body) : this.admin.createArticle(body)).subscribe({
      next: a => {
        this.busy.set(false);
        this.errs.set({});
        this.fill(a);
        this.saved.set(true);
        if (!cur) this.router.navigate(['/admin/articles', a.id], { replaceUrl: true });
      },
      error: e => {
        this.busy.set(false);
        this.errs.set(fieldErrors(e));
        this.error.set(errorMessage(e, 'Could not save. Check the highlighted fields.'));
      },
    });
  }

  remove() {
    const a = this.current();
    if (!a || !confirm(`Delete "${a.title}"? This cannot be undone.`)) return;
    this.admin.deleteArticle(a.id).subscribe({
      next: () => this.router.navigateByUrl('/admin/articles'),
      error: e => this.error.set(errorMessage(e)),
    });
  }
}
