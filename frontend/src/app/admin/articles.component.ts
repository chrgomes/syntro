import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { AdminApiService } from '../core/admin-api.service';
import { errorMessage } from '../core/format';
import { ArticleAdmin } from '../core/models';

@Component({
  selector: 'app-admin-articles',
  imports: [RouterLink, DatePipe],
  template: `
    <div class="cta" style="margin-bottom:18px"><h1 style="margin:0">Articles</h1><a class="btn ink sm" routerLink="new">New article</a></div>
    @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
    <div class="scroll">
      <table class="stack">
        <thead><tr><th>Title</th><th>Category</th><th>Status</th><th>Published</th><th>Updated</th></tr></thead>
        <tbody>
          @for (a of items(); track a.id) {
            <tr>
              <td data-l="Title"><a [routerLink]="[a.id]">{{ a.title }}</a>
                @if (a.featured) { <span class="pill" style="margin-left:6px">Featured</span> }
                @if (a.is_sample) { <span class="pill" style="margin-left:6px">Sample</span> }</td>
              <td data-l="Category">{{ a.category.name }}</td>
              <td data-l="Status"><span class="pill" [class.pub]="a.published">{{ a.published ? 'Published' : 'Draft' }}</span></td>
              <td data-l="Published" style="white-space:nowrap">{{ a.published_at ? (a.published_at + 'Z' | date: 'mediumDate') : '—' }}</td>
              <td data-l="Updated" style="white-space:nowrap">{{ a.updated_at + 'Z' | date: 'medium' }}</td>
            </tr>
          } @empty {
            <tr><td colspan="5" class="soft">{{ loading() ? 'Loading…' : 'No articles yet. Create the first one.' }}</td></tr>
          }
        </tbody>
      </table>
    </div>
    <p class="note" style="margin-top:14px">Articles marked Sample came from the seed script. Edit them with real content or delete them before launch.</p>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ArticlesComponent {
  items = signal<ArticleAdmin[]>([]);
  loading = signal(true);
  error = signal('');

  constructor() {
    inject(AdminApiService).articles().subscribe({
      next: r => { this.items.set(r); this.loading.set(false); },
      error: e => { this.loading.set(false); this.error.set(errorMessage(e)); },
    });
  }
}
