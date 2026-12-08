import { ChangeDetectionStrategy, Component, DestroyRef, ElementRef, afterNextRender, inject } from '@angular/core';

/** Abstract geometric hero: a node lattice and price-like ribbons that scroll as a seamless loop. */
@Component({
  selector: 'app-hero-ticker',
  template: '',
  styles: [':host{display:block}:host ::ng-deep svg{width:100%;height:100%;display:block}'],
  host: { 'aria-hidden': 'true' },
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class HeroTickerComponent {
  private el = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  constructor() {
    const destroyRef = inject(DestroyRef);
    afterNextRender(() => {
      const ro = new ResizeObserver(() => this.draw());
      ro.observe(this.el);
      destroyRef.onDestroy(() => ro.disconnect());
    });
  }

  private draw() {
    const W = Math.round(this.el.clientWidth), H = Math.round(this.el.clientHeight);
    if (!W || !H) return;
    let s = 7;
    const r = () => (s = (s * 16807) % 2147483647) / 2147483647;

    let grid = '';
    const step = W < 600 ? 44 : 56;
    for (let x = step / 2; x < W; x += step)
      for (let y = step / 2; y < H; y += step)
        grid += `<circle cx="${x.toFixed(0)}" cy="${y.toFixed(0)}" r="1.1" fill="#8fd3ff" opacity="${(0.12 + r() * 0.25).toFixed(2)}"/>`;

    let tri = '';
    for (let i = 0; i < 9; i++) {
      const cx = W * (0.55 + r() * 0.42), cy = H * (0.08 + r() * 0.5), z = 30 + r() * 80;
      tri += `<polygon points="${cx},${cy - z} ${cx + z * 0.9},${cy + z * 0.6} ${cx - z * 0.9},${cy + z * 0.6}" fill="#8fd3ff" opacity="${(0.03 + r() * 0.06).toFixed(3)}" stroke="#8fd3ff" stroke-opacity=".18"/>`;
    }

    // Each line is generated across one width, its drift removed so the end meets the start,
    // then drawn twice side by side; the group scrolls left by exactly one width and repeats.
    let paths = '';
    const seg = 28;
    for (let k = 0; k < 7; k++) {
      let y = H * (0.22 + k * 0.085);
      const ys = [y];
      for (let i = 1; i <= seg; i++) { y += (r() - 0.47) * H * 0.05; ys.push(y); }
      const drift = ys[seg] - ys[0];
      const yy = ys.map((v, i) => Math.max(H * 0.08, Math.min(H * 0.9, v - (drift * i) / seg)));
      const pts: [number, number][] = [];
      for (let c = 0; c < 2; c++) for (let i = c ? 1 : 0; i <= seg; i++) pts.push([c * W + (i * W) / seg, yy[i]]);
      const d = 'M' + pts.map(p => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(' L');
      const main = k === 3;
      paths += `<path class="${main ? 'draw' : ''}" pathLength="1" d="${d}" fill="none" stroke="${main ? '#ff5c8a' : '#8fd3ff'}" stroke-width="${main ? 2.6 : 1.1}" opacity="${main ? 1 : (0.18 + k * 0.06).toFixed(2)}"/>`;
      if (main) for (let i = 4; i < pts.length; i += 6)
        paths += `<circle class="mk" cx="${pts[i][0].toFixed(1)}" cy="${pts[i][1].toFixed(1)}" r="5" fill="#0a2540" stroke="#ff5c8a" stroke-width="2"/>`;
    }

    // Generated entirely from numbers above; no user content is interpolated.
    this.el.innerHTML = `<svg viewBox="0 0 ${W} ${H}"><defs><radialGradient id="hero-glow" cx="78%" cy="28%" r="60%"><stop offset="0" stop-color="#1b4c80"/><stop offset="1" stop-color="#0a2540"/></radialGradient></defs><rect width="${W}" height="${H}" fill="url(#hero-glow)"/>${grid}${tri}<g class="tick" style="--dx:-${W}px;animation-duration:${Math.round(W / 28)}s">${paths}</g></svg>`;
  }
}
