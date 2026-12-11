import { ChangeDetectionStrategy, Component, computed, inject, input } from '@angular/core';
import { ThemeService } from '../core/theme.service';

/** Switches between light and dark mode; follows the system setting until used. */
@Component({
  selector: 'app-theme-toggle',
  template: `
    <button type="button" class="theme-tog" (click)="theme.toggle()" [attr.aria-label]="label()" [title]="title()">
      @if (theme.theme() === 'dark') {
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><circle cx="12" cy="12" r="4.5"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8"/></svg>
      } @else {
        <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z"/></svg>
      }
      @if (showText()) { <span>{{ theme.theme() === 'dark' ? 'Light mode' : 'Dark mode' }}</span> }
    </button>`,
  styles: [`
    :host { display: contents; }
    .theme-tog { display: inline-flex; align-items: center; gap: 8px; background: none; border: 1px solid #3b5f87; color: #fff;
                 border-radius: 8px; min-height: 44px; min-width: 44px; justify-content: center; padding: 0 12px; font: 500 15px var(--font); cursor: pointer; }
    .theme-tog:hover { background: #12345a; }
    .theme-tog:focus-visible { outline: 2px solid var(--sky); outline-offset: 2px; }
    svg { fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; flex: none; }
  `],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ThemeToggleComponent {
  readonly theme = inject(ThemeService);
  readonly showText = input(false);
  readonly label = computed(() => `Switch to ${this.theme.theme() === 'dark' ? 'light' : 'dark'} mode`);
  readonly title = computed(() =>
    this.theme.choice() === null
      ? `${this.label()} (now following your system setting)`
      : `${this.label()} (switching to your system's mode follows it again)`,
  );
}
