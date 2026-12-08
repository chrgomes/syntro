import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { catchError, map, of } from 'rxjs';
import { ApiService } from '../core/api.service';
import { ArticleSummary } from '../core/models';
import { ArticleCardComponent } from '../shared/article-card.component';
import { HeroTickerComponent } from '../shared/hero-ticker.component';
import { Maturity, StatusChipComponent } from '../shared/status-chip.component';

@Component({
  selector: 'app-home',
  imports: [RouterLink, HeroTickerComponent, StatusChipComponent, ArticleCardComponent],
  template: `
    <section class="hero">
      <app-hero-ticker />
      <div class="txt">
        <h1>INTELLIGENCE IN MOTION.</h1>
        <p>A modern approach to quantitative investment management, combining artificial intelligence, systematic research and human investment oversight.</p>
        <div class="ctas">
          <a class="btn p" routerLink="/investment-approach">Explore Our Approach</a>
          <a class="btn g" routerLink="/intelligence">Our Intelligence</a>
        </div>
      </div>
    </section>

    <section class="band"><div class="wrap split">
      <div><p class="kicker">Who we are</p><h2>An investment organization built around the meeting point of models and judgment.</h2></div>
      <div>
        <p class="lead">SYNTRO Capital is developing a technology-driven approach to investment management. Our work combines artificial intelligence and quantitative research with disciplined human oversight, so that analytical scale never comes at the cost of accountability.</p>
        <p class="note">SYNTRO is at an early stage. This site describes our philosophy and proposed methods; it does not describe a live investment program, and it is not an offer of any investment product.</p>
      </div>
    </div></section>

    <section class="band alt"><div class="wrap">
      <p class="kicker">Investment philosophy</p>
      <h2 style="max-width:22ch;margin-bottom:34px">Evidence first, conviction second, accountability always.</h2>
      <div class="pillars">
        <div><b>Systematic by design</b><p>Ideas become testable hypotheses before they become positions.</p></div>
        <div><b>Diversified thinking</b><p>Many independent signals, weighed together, rather than one bold forecast.</p></div>
        <div><b>Humble about models</b><p>Every model is assumed to be wrong somewhere; we design for finding where.</p></div>
        <div><b>People decide</b><p>Technology informs; a named person is responsible for every decision.</p></div>
      </div>
    </div></section>

    <section class="band"><div class="wrap grid">
      <div class="rule"><p class="kicker">AI intelligence</p><h3>Breadth at machine speed</h3><p class="soft" style="margin-top:10px">Models read prices, economic data and text across markets, surfacing ideas no individual could track alone.</p><a routerLink="/intelligence">How we use AI</a></div>
      <div class="rule"><p class="kicker">Quantitative research</p><h3>Ideas that survive testing</h3><p class="soft" style="margin-top:10px">Each hypothesis is backtested, stress-tested and challenged before it is considered for use.</p><a routerLink="/investment-approach">Our research process</a></div>
      <div class="rule"><p class="kicker">Human oversight</p><h3>Judgment where it counts</h3><p class="soft" style="margin-top:10px">Portfolio managers review model output, apply context and remain accountable for every decision.</p><a routerLink="/risk-governance">Oversight and governance</a></div>
    </div></section>

    <section class="band dark"><div class="wrap split">
      <div><p class="kicker">Risk management</p><h2>Risk is designed in, not added on.</h2></div>
      <div>
        <p class="lead">We intend to apply limits before ideas reach a decision-maker, monitor exposures continuously and keep a full record of every recommendation, decision and reason.</p>
        <p class="kicker" style="margin-top:28px">Investment methodology</p>
        <div class="loopbar" aria-label="Methodology steps">
          <span>Market data</span><span>Research</span><span>AI analysis</span><span class="h">Human review</span><span>Risk assessment</span><span>Decision</span><span>Monitoring</span>
        </div>
        <p class="note" style="margin-top:14px;color:#9fb8d3">Conceptual process. Not a description of an operating system.</p>
        <a class="btn p" routerLink="/investment-approach" style="margin-top:10px">See the full methodology</a>
      </div>
    </div></section>

    <section class="band alt"><div class="wrap">
      <p class="kicker">Technology ecosystem</p><h2 style="margin-bottom:30px">The layers we are building on</h2>
      <div class="cards3">
        @for (e of eco; track e.name) {
          <div class="rule">
            <div style="display:flex;justify-content:space-between;gap:10px;align-items:center;margin-bottom:8px"><h3>{{ e.name }}</h3><app-status [status]="e.status" /></div>
            <p class="soft">{{ e.text }}</p>
          </div>
        }
      </div>
    </div></section>

    <section class="band"><div class="wrap">
      <div class="cta" style="margin-bottom:26px">
        <div><p class="kicker">Latest research and insights</p><h2>From the research desk</h2></div>
        <a class="btn ink" routerLink="/insights">All insights</a>
      </div>
      @if (latest(); as list) {
        @if (list.length) {
          <div class="cards3">@for (a of list; track a.id) { <app-article-card [article]="a" /> }</div>
        } @else {
          <p class="empty">Research and insights will be published here soon.</p>
        }
      }
    </div></section>

    <section class="band dark"><div class="wrap cta">
      <div><h2 style="max-width:20ch">Institutional inquiries</h2><p class="lead" style="margin-top:12px">For allocators, consultants and partners interested in our approach.</p></div>
      <a class="btn p" routerLink="/contact" [queryParams]="{ category: 'institutional' }">Start an inquiry</a>
    </div></section>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class HomeComponent {
  latest = toSignal(
    inject(ApiService).articles({ pageSize: 3 }).pipe(map(p => p.items), catchError(() => of([] as ArticleSummary[]))),
  );
  eco: { name: string; text: string; status: Maturity }[] = [
    { name: 'Data layer', text: 'Market prices, economic releases and text sources, cleaned and versioned.', status: 'prop' },
    { name: 'Research environment', text: 'Reproducible notebooks and backtesting for testing hypotheses.', status: 'prop' },
    { name: 'Model layer', text: 'Machine-learning and language models that score and explain ideas.', status: 'res' },
    { name: 'Decision workflow', text: 'A review queue where people approve, change or reject proposals.', status: 'prop' },
    { name: 'Risk engine', text: 'Pre-decision limits and continuous exposure monitoring.', status: 'prop' },
    { name: 'Governance record', text: 'A complete, time-stamped log of recommendations and decisions.', status: 'prop' },
  ];
}
