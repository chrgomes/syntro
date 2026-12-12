import { ViewportScroller } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, NavigationEnd, Router, RouterOutlet } from '@angular/router';
import { filter, map } from 'rxjs';
import { SeoData, SeoService } from './core/seo.service';
import { FooterComponent } from './shared/footer.component';
import { HeaderComponent } from './shared/header.component';

@Component({
  selector: 'app-root',
  imports: [RouterOutlet, HeaderComponent, FooterComponent],
  template: `
    @if (!isAdmin()) {
      <a class="sr-only" href="#main">Skip to content</a>
      <app-header />
    }
    <main id="main"><router-outlet /></main>
    @if (!isAdmin()) { <app-footer /> }`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class AppComponent {
  private router = inject(Router);
  private route = inject(ActivatedRoute);
  private seo = inject(SeoService);

  private nav$ = this.router.events.pipe(filter((e): e is NavigationEnd => e instanceof NavigationEnd));
  isAdmin = toSignal(this.nav$.pipe(map(e => e.urlAfterRedirects.startsWith('/admin'))), { initialValue: false });

  constructor() {
    // Links to a section (#disclosures, a policy's headings) land below the sticky header, not under it.
    inject(ViewportScroller).setOffset([0, 88]);
    // Static pages declare their SEO in route data; the article page sets its own after loading.
    this.nav$.subscribe(() => {
      let r = this.route;
      while (r.firstChild) r = r.firstChild;
      const seo = r.snapshot.data['seo'] as SeoData | undefined;
      if (seo) this.seo.set(seo);
    });
  }
}
