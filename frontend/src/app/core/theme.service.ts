import { Injectable, computed, signal } from '@angular/core';

export type Theme = 'light' | 'dark';
const KEY = 'syntro-theme';

/**
 * Light or dark mode. By default the site follows the system setting; the toggle sets an
 * explicit choice, kept in localStorage. Choosing what the system already shows clears the
 * choice, so the site goes back to following the system. public/theme.js applies a saved
 * choice before first paint.
 */
@Injectable({ providedIn: 'root' })
export class ThemeService {
  private readonly media = window.matchMedia('(prefers-color-scheme: dark)');
  readonly system = signal<Theme>(this.media.matches ? 'dark' : 'light');
  /** The explicit choice, or null when following the system. */
  readonly choice = signal<Theme | null>(this.read());
  readonly theme = computed<Theme>(() => this.choice() ?? this.system());

  constructor() {
    this.media.addEventListener('change', (e) => this.system.set(e.matches ? 'dark' : 'light'));
    this.apply();
  }

  toggle(): void {
    const next: Theme = this.theme() === 'dark' ? 'light' : 'dark';
    this.choice.set(next === this.system() ? null : next);
    try {
      const c = this.choice();
      if (c) localStorage.setItem(KEY, c);
      else localStorage.removeItem(KEY);
    } catch {
      /* storage unavailable: the choice lasts for this visit */
    }
    this.apply();
  }

  /** Forgets the saved choice: the site follows the system setting again. */
  forget(): void {
    this.choice.set(null);
    try { localStorage.removeItem(KEY); } catch { /* nothing saved */ }
    this.apply();
  }

  private read(): Theme | null {
    try {
      const t = localStorage.getItem(KEY);
      return t === 'light' || t === 'dark' ? t : null;
    } catch {
      return null;
    }
  }

  private apply(): void {
    const c = this.choice();
    if (c) document.documentElement.dataset['theme'] = c;
    else delete document.documentElement.dataset['theme'];
  }
}
