import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { catchError, of } from 'rxjs';
import { ApiService } from '../core/api.service';
import { SiteSettings } from '../core/models';

@Component({
  selector: 'app-risk-governance',
  imports: [RouterLink],
  template: `
    <div class="phead"><div class="wrap">
      <h1>Risk &amp; governance</h1>
      <p>Artificial intelligence is a decision-support capability. It does not replace accountability. These are the principles and planned controls behind responsible oversight.</p>
    </div></div>

    <section class="band"><div class="wrap">
      <div class="steps">
        @for (r of risk; track r[0]) {
          <div><h2 style="font-size:20px;font-weight:600;margin-bottom:8px">{{ r[0] }}</h2><p>{{ r[1] }}</p><span class="state">Status: planned</span></div>
        }
      </div>
      <p class="note" style="margin-top:20px">All controls above are planned. None is presented as implemented, certified or independently verified.</p>
    </div></section>

    <section class="band alt" id="disclosures"><div class="wrap">
      <p class="kicker">Legal and regulatory information</p><h2 style="margin-bottom:26px">Important disclosures</h2>
      <div class="disc">
        <div><h3>Regulatory status</h3><p>{{ settings()?.registration_status || 'Registration details will be published here once confirmed. Nothing on this website should be read as a claim of registration with any securities regulator.' }}</p></div>
        <div><h3>No offer</h3><p>This website is for information only. It is not an offer to sell, or a solicitation of an offer to buy, any security or investment product.</p></div>
        <div><h3>Forward-looking statements</h3><p>Descriptions of proposed methods and plans are forward-looking and may change. Investing involves risk, including the loss of capital.</p></div>
        <div><h3>Privacy</h3><p>Information submitted through this website is used only to respond to inquiries. Read our <a routerLink="/privacy-policy">privacy policy</a>, <a routerLink="/terms" fragment="data-security">how we protect information</a> and <a routerLink="/cookie-policy">cookie policy</a>.</p></div>
      </div>
    </div></section>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class RiskGovernanceComponent {
  settings = toSignal(inject(ApiService).settings().pipe(catchError(() => of(null as SiteSettings | null))));
  risk: [string, string][] = [
    ['Risk management philosophy', 'Risk is managed before return is pursued. Limits are set by people and applied automatically before any idea reaches a decision.'],
    ['Portfolio risk monitoring', 'Planned continuous tracking of exposure, concentration, liquidity and drawdown, with alerts to responsible staff.'],
    ['Model validation', 'Each model is to be reviewed by someone who did not build it before use, then monitored for drift.'],
    ['Human supervision', 'Every recommendation requires human approval. Reviewers can pause activity at any time.'],
    ['Operational risk', 'Planned controls for access, change management, business continuity and vendor reliance.'],
    ['Technology governance', 'Documented ownership, versioning and approval for every system and model in use.'],
    ['Data security', 'Encryption, least-privilege access and logging are design requirements for all systems.'],
    ['Compliance framework', 'A compliance program will be established with qualified advisers before any investment activity begins.'],
  ];
}
