import { DOCUMENT } from '@angular/common';
import { Injectable, inject } from '@angular/core';
import { Meta, Title } from '@angular/platform-browser';

export interface SeoData {
  title: string;
  description: string;
  type?: 'website' | 'article';
  noindex?: boolean;
  publishedTime?: string | null;
}

const SITE = 'SYNTRO Capital';

@Injectable({ providedIn: 'root' })
export class SeoService {
  private title = inject(Title);
  private meta = inject(Meta);
  private doc = inject(DOCUMENT);

  set(d: SeoData) {
    const full = d.title.includes(SITE) ? d.title : `${d.title} | ${SITE}`;
    const url = this.doc.location.origin + this.doc.location.pathname;
    this.title.setTitle(full);
    this.meta.updateTag({ name: 'description', content: d.description });
    this.meta.updateTag({ name: 'robots', content: d.noindex ? 'noindex, nofollow' : 'index, follow' });
    this.meta.updateTag({ property: 'og:site_name', content: SITE });
    this.meta.updateTag({ property: 'og:title', content: full });
    this.meta.updateTag({ property: 'og:description', content: d.description });
    this.meta.updateTag({ property: 'og:type', content: d.type ?? 'website' });
    this.meta.updateTag({ property: 'og:url', content: url });
    this.meta.updateTag({ name: 'twitter:card', content: 'summary' });
    this.meta.updateTag({ name: 'twitter:title', content: full });
    this.meta.updateTag({ name: 'twitter:description', content: d.description });
    if (d.publishedTime) this.meta.updateTag({ property: 'article:published_time', content: d.publishedTime });
    else this.meta.removeTag("property='article:published_time'");

    let link = this.doc.querySelector<HTMLLinkElement>('link[rel=canonical]');
    if (!link) {
      link = this.doc.createElement('link');
      link.rel = 'canonical';
      this.doc.head.appendChild(link);
    }
    link.href = url;
  }
}
