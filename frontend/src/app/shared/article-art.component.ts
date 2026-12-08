import { ChangeDetectionStrategy, Component, ElementRef, effect, inject, input } from '@angular/core';

/** Seeded geometric thumbnail so every article has artwork without stock images. */
@Component({
  selector: 'app-article-art',
  template: '',
  host: { class: 'art-pic', 'aria-hidden': 'true' },
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ArticleArtComponent {
  seed = input.required<number>();
  private el = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  constructor() {
    effect(() => { this.el.innerHTML = art(this.seed() * 977 + 31); });
  }
}

function art(seed: number): string {
  let s = Math.abs(Math.floor(seed)) % 2147483646 + 1;
  const r = () => (s = (s * 16807) % 2147483647) / 2147483647;
  let dots = '';
  for (let i = 0; i < 18; i++) dots += `<circle cx="${(r() * 320).toFixed(0)}" cy="${(r() * 180).toFixed(0)}" r="1.6" fill="#8fd3ff" opacity=".5"/>`;
  let lines = '';
  for (let k = 0; k < 4; k++) {
    let y = 60 + r() * 70, d = `M0 ${y.toFixed(1)}`;
    for (let x = 20; x <= 320; x += 20) { y = Math.max(20, Math.min(160, y + (r() - 0.5) * 26)); d += ` L${x} ${y.toFixed(1)}`; }
    lines += `<path d="${d}" fill="none" stroke="${k ? '#8fd3ff' : '#ff5c8a'}" stroke-width="${k ? 1.2 : 2.4}" opacity="${k ? 0.35 + k * 0.12 : 1}"/>`;
  }
  return `<svg viewBox="0 0 320 180" preserveAspectRatio="xMidYMid slice"><rect width="320" height="180" fill="#0a2540"/>${dots}${lines}</svg>`;
}
