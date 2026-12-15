import { inject } from '@angular/core';
import { Router, Routes } from '@angular/router';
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
    data: { doc: 'terms', ...seo('Terms and conditions', 'The terms that apply when you use the SYNTRO Capital website, including intellectual property and the third parties involved.') },
  },
  {
    path: 'payment-policy',
    loadComponent: () => import('./pages/legal.component').then(m => m.LegalComponent),
    data: { doc: 'payments', ...seo('Payment policy', 'How payments to SYNTRO Capital work, and how to protect yourself from payment fraud.') },
  },
  {
    path: 'data-policy',
    loadComponent: () => import('./pages/legal.component').then(m => m.LegalComponent),
    data: { doc: 'data', ...seo('Data policy', 'How SYNTRO Capital protects information, and the terms under which it processes personal information for clients.') },
  },
  {
    path: 'cookie-policy',
    loadComponent: () => import('./pages/legal.component').then(m => m.LegalComponent),
    data: { doc: 'cookies', ...seo('Cookies and consent', 'What the SYNTRO Capital website saves in your browser, why, and your choices.') },
  },
  // Old addresses of documents that are now sections of others.
  { path: 'data-security', redirectTo: () => inject(Router).createUrlTree(['/data-policy'], { fragment: 'data-security' }) },
  { path: 'data-processing-agreement', redirectTo: () => inject(Router).createUrlTree(['/data-policy'], { fragment: 'processing' }) },
  { path: 'third-party-disclosure', redirectTo: () => inject(Router).createUrlTree(['/terms'], { fragment: 'third-parties' }) },
  { path: 'intellectual-property', redirectTo: () => inject(Router).createUrlTree(['/terms'], { fragment: 'ip' }) },
  { path: 'admin', loadChildren: () => import('./admin/admin.routes').then(m => m.ADMIN_ROUTES) },
  {
    path: '**',
    loadComponent: () => import('./pages/not-found.component').then(m => m.NotFoundComponent),
    data: { seo: { title: 'Page not found', description: 'This page does not exist.', noindex: true } },
  },
];
