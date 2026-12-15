import { Routes } from '@angular/router';
import { authGuard, twoFactorGuard } from '../core/auth';

const noindex = (title: string) => ({ seo: { title: `${title} · Admin`, description: 'SYNTRO Capital administration.', noindex: true } });

export const ADMIN_ROUTES: Routes = [
  {
    path: 'login',
    loadComponent: () => import('./login.component').then(m => m.LoginComponent),
    data: noindex('Sign in'),
  },
  { path: 'forgot-password', loadComponent: () => import('./password-reset.component').then(m => m.ForgotPasswordComponent), data: noindex('Forgot password') },
  { path: 'reset-password', loadComponent: () => import('./password-reset.component').then(m => m.ResetPasswordComponent), data: noindex('Reset password') },
  {
    path: '',
    canActivate: [authGuard],
    canActivateChild: [twoFactorGuard],
    loadComponent: () => import('./admin-layout.component').then(m => m.AdminLayoutComponent),
    children: [
      { path: '', pathMatch: 'full', redirectTo: 'inquiries' },
      { path: 'inquiries', loadComponent: () => import('./inquiries.component').then(m => m.InquiriesComponent), data: noindex('Inquiries') },
      { path: 'articles', loadComponent: () => import('./articles.component').then(m => m.ArticlesComponent), data: noindex('Articles') },
      { path: 'articles/new', loadComponent: () => import('./article-editor.component').then(m => m.ArticleEditorComponent), data: noindex('New article') },
      { path: 'articles/:id', loadComponent: () => import('./article-editor.component').then(m => m.ArticleEditorComponent), data: noindex('Edit article') },
      { path: 'leadership', loadComponent: () => import('./leaders.component').then(m => m.LeadersComponent), data: noindex('Leadership') },
      { path: 'account', loadComponent: () => import('./account.component').then(m => m.AccountComponent), data: noindex('Account') },
      { path: 'settings', loadComponent: () => import('./settings.component').then(m => m.SettingsComponent), data: noindex('Site settings') },
      { path: 'market', loadComponent: () => import('./market/market.component').then(m => m.MarketComponent), data: noindex('Market') },
      { path: 'market/overview', loadComponent: () => import('./market/overview/overview.component').then(m => m.MarketOverviewComponent), data: noindex('Market overview') },
      { path: 'market/screener', loadComponent: () => import('./tools/screener.component').then(m => m.ScreenerComponent), data: noindex('Screener') },
      { path: 'market/stock/:ticker', loadComponent: () => import('./market/stock/stock.component').then(m => m.StockComponent), data: noindex('Stock') },
      { path: 'portfolios', loadComponent: () => import('./portfolios/portfolios.component').then(m => m.PortfoliosComponent), data: noindex('Portfolios') },
      { path: 'portfolios/tax', loadComponent: () => import('./portfolios/tax-report.component').then(m => m.TaxReportComponent), data: noindex('Capital gains report') },
      { path: 'portfolios/overview', loadComponent: () => import('./portfolios/overview/overview.component').then(m => m.PortfoliosOverviewComponent), data: noindex('Overview') },
      { path: 'portfolios/calendar', loadComponent: () => import('./tools/calendar.component').then(m => m.CalendarComponent), data: noindex('Earnings and dividends') },
      { path: 'portfolios/journal', loadComponent: () => import('./portfolios/journal/journal.component').then(m => m.JournalComponent), data: noindex('Trade journal') },
      { path: 'portfolios/:id', loadComponent: () => import('./portfolios/portfolio-detail.component').then(m => m.PortfolioDetailComponent), data: noindex('Portfolio') },
      { path: 'predictor', loadComponent: () => import('./predictor/predictor.component').then(m => m.PredictorComponent), data: noindex('Predictor') },
      { path: 'predictor/lab', loadComponent: () => import('./predictor/lab/lab.component').then(m => m.PredictorLabComponent), data: noindex('Performance Lab') },
      { path: 'alerts', loadComponent: () => import('./alerts/alerts.component').then(m => m.AlertsComponent), data: noindex('Alerts') },
      { path: 'alerts/digest', loadComponent: () => import('./tools/digest.component').then(m => m.DigestComponent), data: noindex('Weekly digest') },
      { path: 'predictor/backtest', loadComponent: () => import('./predictor/backtest/backtest.component').then(m => m.PredictorBacktestComponent), data: noindex('Backtest') },
      { path: 'predictor/history', loadComponent: () => import('./predictor/history.component').then(m => m.PredictorHistoryComponent), data: noindex('Forecast history') },
    ],
  },
];
