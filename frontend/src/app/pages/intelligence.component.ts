import { ChangeDetectionStrategy, Component } from '@angular/core';
import { Maturity, StatusChipComponent } from '../shared/status-chip.component';

interface Capability { name: string; status: Maturity; what: string; use: string; }

@Component({
  selector: 'app-intelligence',
  imports: [StatusChipComponent],
  template: `
    <div class="phead"><div class="wrap">
      <h1>Intelligence</h1>
      <p>The technology and analytical philosophy behind SYNTRO: what each capability is for, how it supports research and decisions, and how far along it is.</p>
      <div class="legend">
        <span><app-status status="res" /> being studied</span>
        <span><app-status status="prop" /> designed, not yet built</span>
        <span><app-status status="impl" /> live and verified</span>
      </div>
      <p class="note" style="margin-top:12px">
        @if (implementedCount === 0) { No capability is marked Implemented yet. }
        AI does not predict markets with certainty and does not eliminate investment risk.
      </p>
    </div></div>

    <section class="band"><div class="wrap caps">
      @for (c of caps; track c.name) {
        <div class="cap">
          <header><h2 style="font-size:20px;font-weight:600">{{ c.name }}</h2><app-status [status]="c.status" /></header>
          <p>{{ c.what }}</p>
          <div class="eg">{{ c.use }}</div>
        </div>
      }
    </div></section>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class IntelligenceComponent {
  // Update a status here only when the capability's state has been verified.
  caps: Capability[] = [
    { name: 'Artificial Intelligence', status: 'res', what: 'Broad models that read structured and unstructured information, including news, filings and economic data, and summarise what changed.', use: 'Supports research by widening coverage; it does not make decisions.' },
    { name: 'Machine Learning', status: 'res', what: 'Statistical models that learn relationships from historical data, such as how assets have tended to respond to rate changes.', use: 'Helps rank ideas; relationships can break when markets change.' },
    { name: 'Predictive Analytics', status: 'prop', what: 'Probabilistic estimates of ranges and likelihoods, never certainties, used as one input among many.', use: 'Frames scenarios for reviewers rather than forecasting prices.' },
    { name: 'Pattern Recognition', status: 'res', what: 'Detecting recurring structures in prices, volatility and cross-asset behaviour, and flagging unusual conditions.', use: 'Prompts closer human review when markets behave abnormally.' },
    { name: 'Quantitative Research', status: 'prop', what: 'Formal hypothesis testing with out-of-sample validation and explicit assumptions about costs.', use: 'Filters out ideas that only worked by chance.' },
    { name: 'Data Processing', status: 'prop', what: 'Pipelines that clean, align and version data, with checks for gaps and look-ahead bias.', use: 'Makes every analysis reproducible and auditable.' },
    { name: 'Model Development', status: 'prop', what: 'A documented lifecycle: design, independent validation, approval, monitoring and retirement.', use: 'Ensures no model is used without review.' },
    { name: 'Human Oversight', status: 'prop', what: 'Named reviewers who can approve, adjust or reject any model output and must record why.', use: 'Keeps accountability with people at every step.' },
  ];
  implementedCount = this.caps.filter(c => c.status === 'impl').length;
}
