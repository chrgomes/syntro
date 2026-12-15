import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { catchError, of } from 'rxjs';
import { ApiService } from '../core/api.service';
import { SiteSettings } from '../core/models';

@Component({
  selector: 'app-footer',
  imports: [RouterLink],
  template: `
    @let s = settings();
    <footer>
      <div class="cols">
        <div>
          <a class="logo" routerLink="/"><img src="brand/syntro-mark-white.png" width="28" height="28" alt="">SYNTRO <small>Capital</small></a>
          <p>Artificial intelligence, systematic research and human investment oversight.</p>
        </div>
        <div><h4>Company</h4><a routerLink="/about">About</a><a routerLink="/intelligence">Intelligence</a><a routerLink="/investment-approach">Investment approach</a></div>
        <div><h4>Governance</h4><a routerLink="/risk-governance">Risk &amp; governance</a><a routerLink="/risk-governance" fragment="disclosures">Disclosures</a><a routerLink="/insights">Insights</a></div>
        <div>
          <h4>Contact</h4>
          <a routerLink="/contact">Send an inquiry</a>
          @if (s?.contact_email; as email) { <a [href]="'mailto:' + email">{{ email }}</a> }
          @if (s?.phone; as phone) { <span class="t">{{ phone }}</span> }
          <span class="t">{{ s?.office_address || 'Office details to be published' }}</span>
          @if (isHttps(s?.linkedin_url)) { <a [href]="s!.linkedin_url" rel="noopener" target="_blank">LinkedIn</a> }
        </div>
      </div>
      <nav class="policies" aria-label="Legal">
        <a routerLink="/privacy-policy">Privacy policy</a>
        <a routerLink="/terms">Terms and conditions</a>
        <a routerLink="/payment-policy">Payment policy</a>
        <a routerLink="/cookie-policy">Cookies</a>
        <a routerLink="/data-security">Data security</a>
        <a routerLink="/data-processing-agreement">Data processing agreement</a>
        <a routerLink="/third-party-disclosure">Third-party disclosure</a>
        <a routerLink="/intellectual-property">Intellectual property</a>
      </nav>
      <div class="legal">
        © {{ year }} SYNTRO Capital. For information only; not an offer or solicitation.
        {{ s?.registration_status || 'Regulatory registration details will be published once confirmed.' }}
        Investing involves risk, including loss of capital.
      </div>
    </footer>`,
  styles: [`
    footer{background:var(--sea);color:#c4d6ea;padding:56px max(5vw,16px) 36px}
    .cols{max-width:1240px;margin:0 auto;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,200px),1fr));gap:28px}
    h4{margin:0 0 12px;color:#fff;font-size:16px}
    a{color:#c4d6ea;text-decoration:none;display:block;padding:4px 0}
    a:hover{color:#fff}
    .t{display:block;padding:4px 0;font-size:15px;white-space:pre-line}
    .logo{display:flex;align-items:center;gap:10px;color:#fff;font-weight:700;font-size:20px;letter-spacing:.06em}
    .logo small{font-weight:400;letter-spacing:0;color:#9fb8d3;font-size:15px}
    p{margin-top:12px;font-size:15px}
    .policies{max-width:1240px;margin:36px auto 0;padding-top:22px;border-top:1px solid #1d3f66;display:flex;flex-wrap:wrap;gap:6px 24px}
    .policies a{display:inline-block;font-size:15px;color:#fff}
    .policies a:hover{text-decoration:underline}
    .legal{max-width:1240px;margin:14px auto 0;font-size:14px;color:#9fb8d3}
  `],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class FooterComponent {
  settings = toSignal(inject(ApiService).settings().pipe(catchError(() => of(null as SiteSettings | null))), { initialValue: null });
  year = new Date().getFullYear();
  isHttps = (u: string | null | undefined) => !!u && u.startsWith('https://');
}
