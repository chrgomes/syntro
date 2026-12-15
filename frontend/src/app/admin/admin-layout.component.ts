import { ChangeDetectionStrategy, Component, OnDestroy, effect, inject } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { AuthService } from '../core/auth';
import { ThemeToggleComponent } from '../shared/theme-toggle.component';
import { AlertsApiService } from './alerts/alerts-api.service';

@Component({
  selector: 'app-admin-layout',
  imports: [RouterOutlet, RouterLink, RouterLinkActive, ThemeToggleComponent],
  template: `
    <div class="admin">
      <aside aria-label="Admin">
        <strong style="display:flex;align-items:center;gap:10px;color:#fff;font-size:18px;padding:6px 12px 16px;letter-spacing:.06em"><img src="brand/syntro-mark-white.png" width="28" height="28" alt="">SYNTRO admin</strong>
        <a routerLink="inquiries" routerLinkActive="active">Inquiries</a>
        <a routerLink="articles" routerLinkActive="active">Articles</a>
        <a routerLink="leadership" routerLinkActive="active">Leadership</a>
        <a routerLink="settings" routerLinkActive="active">Site settings</a>
        <a routerLink="market" routerLinkActive="active">Market</a>
        <a routerLink="portfolios" routerLinkActive="active">Portfolios</a>
        <a routerLink="predictor" routerLinkActive="active">Predictor</a>
        <a routerLink="alerts" routerLinkActive="active" class="nav-badge">Alerts
          @if (alertsApi.unread()) { <span class="badge" [attr.aria-label]="alertsApi.unread() + ' unread'">{{ alertsApi.unread() }}</span> }</a>
        <span class="spacer"></span>
        <span class="theme-row"><app-theme-toggle [showText]="true" /></span>
        <a routerLink="account" routerLinkActive="active">Account</a>
        <a routerLink="/" target="_blank" rel="noopener">View site</a>
        <a href="" (click)="$event.preventDefault(); auth.logout()">Sign out</a>
      </aside>
      <div class="content"><router-outlet /></div>
    </div>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class AdminLayoutComponent implements OnDestroy {
  auth = inject(AuthService);
  alertsApi = inject(AlertsApiService);

  constructor() {
    // the unread count needs the rest of the admin, closed until two-factor is on (when it's required)
    effect(() => { if (this.auth.needsTwoFactor()) this.alertsApi.stopWatching(); else this.alertsApi.watchUnread(); });
  }

  ngOnDestroy(): void {
    this.alertsApi.stopWatching();
  }
}
