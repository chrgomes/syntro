import { ChangeDetectionStrategy, Component, signal } from '@angular/core';
import { RouterLink, RouterLinkActive } from '@angular/router';

@Component({
  selector: 'app-header',
  imports: [RouterLink, RouterLinkActive],
  template: `
    <header class="nav">
      <div class="bar">
        <a class="logo" routerLink="/" aria-label="SYNTRO Capital home" (click)="open.set(false)">
          <svg width="30" height="30" viewBox="0 0 30 30" aria-hidden="true"><path d="M3 22 L11 8 L19 18 L27 5" fill="none" stroke="#8fd3ff" stroke-width="2.4" stroke-linejoin="round"/><circle cx="19" cy="18" r="3.4" fill="#ff5c8a"/></svg>
          SYNTRO <small>Capital</small>
        </a>
        <button class="tog" type="button" aria-controls="main-menu" [attr.aria-expanded]="open()" (click)="open.set(!open())">Menu</button>
        <nav id="main-menu" class="menu" [class.open]="open()" aria-label="Main">
          @for (l of links; track l.path) {
            <a [routerLink]="l.path" routerLinkActive="on" ariaCurrentWhenActive="page"
               [routerLinkActiveOptions]="{ exact: l.path === '/' }" (click)="open.set(false)">{{ l.label }}</a>
          }
        </nav>
      </div>
    </header>`,
  styles: [`
    .nav{position:sticky;top:0;z-index:10;background:var(--sea);color:#fff;border-bottom:1px solid #1d3f66}
    .bar{display:flex;align-items:center;gap:24px;min-height:68px;padding-inline:max(5vw,16px);position:relative}
    .logo{display:flex;align-items:center;gap:10px;color:#fff;text-decoration:none;font-weight:700;font-size:20px;letter-spacing:.06em;margin-right:auto}
    .logo small{font-weight:400;letter-spacing:0;color:#9fb8d3;font-size:15px}
    .menu{display:flex;gap:4px;flex-wrap:wrap}
    .menu a{color:#c9dbee;text-decoration:none;padding:10px 12px;border-radius:8px;font-size:15px;white-space:nowrap}
    .menu a:hover{color:#fff;background:#12345a}
    .menu a.on{color:#fff;box-shadow:inset 0 -2px 0 var(--pink)}
    .tog{display:none;background:none;border:1px solid #3b5f87;color:#fff;border-radius:8px;min-height:44px;padding:0 14px;font:600 15px 'Hanken Grotesk',sans-serif}
    @media(max-width:1020px){.tog{display:block}.menu{display:none;position:absolute;left:0;right:0;top:68px;background:var(--sea);flex-direction:column;padding:8px max(5vw,16px) 18px;border-bottom:1px solid #1d3f66}.menu.open{display:flex}.menu a{padding:12px}}
  `],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class HeaderComponent {
  open = signal(false);
  links = [
    { path: '/', label: 'Home' },
    { path: '/about', label: 'About' },
    { path: '/intelligence', label: 'Intelligence' },
    { path: '/investment-approach', label: 'Investment approach' },
    { path: '/risk-governance', label: 'Risk & governance' },
    { path: '/insights', label: 'Insights' },
    { path: '/contact', label: 'Contact' },
  ];
}
