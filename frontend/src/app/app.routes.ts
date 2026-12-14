import { Routes } from '@angular/router';
import { SeoData } from './core/seo.service';

const seo = (title: string, description: string): { seo: SeoData } => ({ seo: { title, description } });

export const routes: Routes = [
  {
    path: '',
    loadComponent: () => import('./pages/home.component').then(m => m.HomeComponent),
    data: seo('SYNTRO Capital | Intelligence in Motion',
      'A modern approach to quantitative investment management, combining artificial intelligence, systematic research and human investment oversight.'),
  },
  {
    path: 'about',
    loadComponent: () => import('./pages/about.component').then(m => m.AboutComponent),
    data: seo('About SYNTRO', 'Our identity, mission, vision, investment philosophy and corporate principles.'),
  },
  {
    path: 'intelligence',
    loadComponent: () => import('./pages/intelligence.component').then(m => m.IntelligenceComponent),
    data: seo('Intelligence', 'The technology and analytical philosophy behind SYNTRO, and the status of each capability.'),
  },
  {
    path: 'investment-approach',
    loadComponent: () => import('./pages/investment-approach.component').then(m => m.InvestmentApproachComponent),
    data: seo('Investment Approach', 'Our proposed systematic investment methodology, with human review at its centre.'),
  },
  {
    path: 'risk-governance',
    loadComponent: () => import('./pages/risk-governance.component').then(m => m.RiskGovernanceComponent),
    data: seo('Risk & Governance', 'How SYNTRO approaches risk, model validation, human supervision and governance.'),
  },
  {
    path: 'insights',
    loadComponent: () => import('./pages/insights.component').then(m => m.InsightsComponent),
    data: seo('Insights', 'Research, perspectives and news from SYNTRO Capital.'),
  },
  {
    path: 'insights/:slug',
    loadComponent: () => import('./pages/article.component').then(m => m.ArticleComponent),
  },
  {
    path: 'contact',
    loadComponent: () => import('./pages/contact.component').then(m => m.ContactComponent),
    data: seo('Contact', 'Institutional, business partnership and general inquiries.'),
  },
  {
    path: 'privacy-policy',
    loadComponent: () => import('./pages/legal.component').then(m => m.LegalComponent),
    data: { doc: 'privacy', ...seo('Privacy policy', 'How SYNTRO Capital collects, uses and protects personal information, and your choices.') },
  },
  {
    path: 'terms',
    loadComponent: () => import('./pages/legal.component').then(m => m.LegalComponent),
    data: { doc: 'terms', ...seo('Terms and conditions', 'The terms that apply when you use the SYNTRO Capital website.') },
  },
  {
    path: 'payment-policy',
    loadComponent: () => import('./pages/legal.component').then(m => m.LegalComponent),
    data: { doc: 'payments', ...seo('Payment policy', 'How payments to SYNTRO Capital work, and how to protect yourself from payment fraud.') },
  },
  {
    path: 'data-processing-agreement',
    loadComponent: () => import('./pages/legal.component').then(m => m.LegalComponent),
    data: { doc: 'dpa', ...seo('Data processing agreement', 'The terms under which SYNTRO Capital processes personal information for clients, and what it requires of its service providers.') },
  },
  {
    path: 'cookie-policy',
    loadComponent: () => import('./pages/legal.component').then(m => m.LegalComponent),
    data: { doc: 'cookies', ...seo('Cookies and consent', 'What the SYNTRO Capital website saves in your browser, why, and your choices.') },
  },
  {
    path: 'third-party-disclosure',
    loadComponent: () => import('./pages/legal.component').then(m => m.LegalComponent),
    data: { doc: 'thirdparty', ...seo('Third-party disclosure', 'The outside companies involved in running the SYNTRO Capital website, what they receive, and our relationships with other firms.') },
  },
  {
    path: 'data-security',
    loadComponent: () => import('./pages/legal.component').then(m => m.LegalComponent),
    data: { doc: 'security', ...seo('Data security policy', 'How SYNTRO Capital protects information, and how to report a security concern.') },
  },
  {
    path: 'intellectual-property',
    loadComponent: () => import('./pages/legal.component').then(m => m.LegalComponent),
    data: { doc: 'ip', ...seo('Intellectual property', 'Who owns the content of the SYNTRO Capital website, how you may use it, and how to report an infringement.') },
  },
  { path: 'admin', loadChildren: () => import('./admin/admin.routes').then(m => m.ADMIN_ROUTES) },
  {
    path: '**',
    loadComponent: () => import('./pages/not-found.component').then(m => m.NotFoundComponent),
    data: { seo: { title: 'Page not found', description: 'This page does not exist.', noindex: true } },
  },
];
