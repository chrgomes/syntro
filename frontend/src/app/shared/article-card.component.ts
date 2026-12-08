import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ArticleSummary } from '../core/models';
import { formatDate } from '../core/format';
import { ArticleArtComponent } from './article-art.component';

@Component({
  selector: 'app-article-card',
  imports: [RouterLink, ArticleArtComponent],
  template: `
    @let a = article();
    <a class="art" [routerLink]="['/insights', a.slug]">
      <app-article-art [seed]="a.id" />
      <small>{{ a.category.name }}</small>
      <h3>{{ a.title }}</h3>
      <p>{{ a.excerpt }}</p>
      <span class="meta">{{ date(a.published_at) }} · {{ a.author_name }}</span>
    </a>`,
  styles: [':host{display:flex}:host>a{flex:1}'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ArticleCardComponent {
  article = input.required<ArticleSummary>();
  date = formatDate;
}
