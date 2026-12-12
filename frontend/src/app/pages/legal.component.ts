import { ChangeDetectionStrategy, Component, computed, inject, input } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { catchError, of } from 'rxjs';
import { ApiService } from '../core/api.service';
import { SiteSettings } from '../core/models';

export type LegalDoc = 'privacy' | 'terms' | 'payments';

/** A paragraph, or a list when it is an array. */
type Block = string | string[];
interface Section { id: string; title: string; body: Block[]; }
interface Doc { title: string; intro: string; sections: Section[]; }

const UPDATED = '2026-12-12';
const CONTACT = '{contact}';      // replaced with the contact details from the site settings

const DOCS: Record<LegalDoc, Doc> = {
  privacy: {
    title: 'Privacy policy',
    intro: 'How SYNTRO Capital collects, uses and protects personal information on this website, and the choices you have.',
    sections: [
      { id: 'who', title: 'Who we are', body: [
        'This website is operated by SYNTRO Capital (“SYNTRO”, “we”, “us”). We are responsible for the personal information described in this policy, and we handle it in line with Canada’s Personal Information Protection and Electronic Documents Act (PIPEDA) and other privacy laws that apply.',
      ] },
      { id: 'collect', title: 'What we collect', body: [
        'We only collect what we need to answer you and to keep the website secure:',
        [
          'When you send an inquiry: your name, organization, email address, the type of inquiry, the subject and your message, and the date and time you gave consent.',
          'To protect the contact form from spam and abuse: a one-way hashed form of your IP address (we don’t store the address itself) and the browser description your browser sends (its “user agent”).',
          'Basic technical records kept by our hosting servers, such as the time of a request and any errors, used only to run and secure the website.',
        ],
        'You can read the website without telling us who you are. We don’t ask for, and you shouldn’t send, sensitive information such as financial account numbers, government identification or health information.',
      ] },
      { id: 'cookies', title: 'Cookies and similar technologies', body: [
        'We don’t use advertising or analytics cookies, and we don’t track you across other websites. If you choose a light or dark appearance, that choice is saved in your own browser (local storage) so it applies on your next visit; it is never sent to us. You can clear it at any time in your browser settings.',
      ] },
      { id: 'use', title: 'How we use it', body: [
        [
          'To read and respond to your inquiry, and to follow up on it.',
          'To keep a record of our correspondence with you.',
          'To protect the website and our visitors from spam, fraud and misuse.',
          'To meet our legal and regulatory obligations.',
        ],
        'We don’t sell or rent personal information, and we don’t use it for marketing unless you ask us to keep you informed.',
      ] },
      { id: 'consent', title: 'Consent', body: [
        'We ask for your consent on the contact form before we store your inquiry. You can withdraw it at any time by contacting us; we will then stop using your information and delete it, unless the law requires us to keep it.',
      ] },
      { id: 'share', title: 'Who we share it with', body: [
        'Your information is seen only by authorized SYNTRO personnel. We use a small number of service providers to run the website, such as our hosting provider and the email service that delivers notifications of new inquiries to our team. They process information only on our instructions and must protect it. These providers may store or process information outside your province or outside Canada, where it may be subject to the laws of that place.',
        'We may also disclose information when the law requires it, or to protect our rights, our visitors or the public.',
      ] },
      { id: 'keep', title: 'How long we keep it', body: [
        'We keep inquiries for as long as we need them to respond to you and to keep a record of our dealings, and for any longer period the law requires. When we no longer need them, we delete them. You can ask us to delete your inquiry sooner.',
      ] },
      { id: 'protect', title: 'How we protect it', body: [
        'Information is sent to us over encrypted connections. Access to stored inquiries is limited to authorized personnel using protected administrator accounts, and we review our safeguards as the business develops. No system is completely secure; if a breach creates a real risk of significant harm to you, we will notify you and the Office of the Privacy Commissioner of Canada as the law requires.',
      ] },
      { id: 'rights', title: 'Your rights', body: [
        'You can ask to see the personal information we hold about you, ask us to correct it, or ask us to delete it, and you can withdraw your consent. We will respond within 30 days. We may need to confirm your identity first.',
        'If you aren’t satisfied with our answer, you can contact the Office of the Privacy Commissioner of Canada (priv.gc.ca).',
      ] },
      { id: 'children', title: 'Children', body: [
        'This website is intended for adults and institutional investors. We don’t knowingly collect information from anyone under 18.',
      ] },
      { id: 'changes', title: 'Changes to this policy', body: [
        'We may update this policy as our website and business change. The date at the top shows when it was last updated. Significant changes will be noted on this page.',
      ] },
      { id: 'contact', title: 'Contact us', body: [CONTACT] },
    ],
  },
  terms: {
    title: 'Terms and conditions',
    intro: 'The terms that apply when you use this website. By using it, you agree to them; if you don’t agree, please don’t use the website.',
    sections: [
      { id: 'about', title: 'About these terms', body: [
        'These terms apply to the website operated by SYNTRO Capital (“SYNTRO”, “we”, “us”). Our privacy policy and payment policy also apply and form part of these terms.',
      ] },
      { id: 'information', title: 'Information only, not advice or an offer', body: [
        'Everything on this website is general information. It is not investment, financial, legal, tax or accounting advice, and it does not take into account anyone’s objectives, financial situation or needs.',
        'Nothing on this website is an offer to sell, or a solicitation of an offer to buy, any security, fund or investment service, in any jurisdiction. SYNTRO’s regulatory registration status is shown in our disclosures, and nothing on this website should be read as a claim of registration with any securities regulator that is not stated there.',
        'Descriptions of our methods, technology and plans are forward-looking. They describe intentions, may change, and are not promises of future results. Investing involves risk, including the loss of capital. Past or simulated performance does not guarantee future results.',
      ] },
      { id: 'reliance', title: 'No reliance', body: [
        'We work to keep the website accurate and up to date, but we don’t guarantee that it is complete, current or free of errors. You should not rely on it when making investment decisions, and you should get advice from a qualified professional who knows your circumstances.',
      ] },
      { id: 'ip', title: 'Our content', body: [
        'The website and its content, including text, graphics, the SYNTRO name and logo, are owned by SYNTRO or used with permission and are protected by copyright and trademark law. You may view and print pages for your own, non-commercial use. You may not copy, republish, sell or modify our content, or use our name or logo, without our written permission.',
      ] },
      { id: 'use', title: 'Acceptable use', body: [
        'You agree not to:',
        [
          'use the website for anything unlawful, misleading or fraudulent, or to impersonate anyone;',
          'try to gain access to areas of the website or systems that aren’t meant for you, or interfere with their security or operation;',
          'collect content or data from the website by automated means (scraping) without our permission;',
          'send spam, harmful code or abusive messages through the contact form.',
        ],
      ] },
      { id: 'links', title: 'Links to other websites', body: [
        'The website may link to websites we don’t control. We aren’t responsible for their content, products or privacy practices, and a link isn’t an endorsement.',
      ] },
      { id: 'liability', title: 'Disclaimer and limitation of liability', body: [
        'The website is provided “as is” and “as available”, without warranties of any kind, to the extent the law allows. We don’t promise that it will always be available, uninterrupted or free of viruses.',
        'To the extent the law allows, SYNTRO and its directors, officers, employees and service providers are not liable for any loss or damage, direct or indirect, that arises from using or being unable to use the website, or from relying on its content. Nothing in these terms limits any liability that cannot be limited by law.',
      ] },
      { id: 'changes', title: 'Changes', body: [
        'We may change these terms, or the website, at any time. The date at the top shows when the terms were last updated. Continuing to use the website after a change means you accept the new terms.',
      ] },
      { id: 'law', title: 'Governing law', body: [
        'These terms are governed by the laws of Canada and of the province in which SYNTRO Capital is established, and the courts of that province have jurisdiction over any dispute about them. If any part of these terms can’t be enforced, the rest still applies.',
      ] },
      { id: 'contact', title: 'Contact us', body: [CONTACT] },
    ],
  },
  payments: {
    title: 'Payment policy',
    intro: 'How payments to SYNTRO Capital work, and how to protect yourself from payment scams that use our name.',
    sections: [
      { id: 'website', title: 'No payments through this website', body: [
        'This website does not sell anything and does not accept payments. It never asks for credit card, bank account or other payment details, and it does not hold or transfer money or investments for anyone.',
      ] },
      { id: 'services', title: 'Fees for future services', body: [
        'SYNTRO does not currently charge for anything offered through this website, and no fee is payable to send us an inquiry or to talk with us.',
        'If SYNTRO offers services for a fee in future, the fees will be set out in a written agreement before any service starts or any payment is due. That agreement will state:',
        [
          'what each fee is for, how it is calculated, and when it is payable;',
          'how payments are made, using only bank accounts in SYNTRO Capital’s name, confirmed to you in writing;',
          'any taxes that apply, and how and when invoices are issued;',
          'how fees are refunded or adjusted if the agreement ends early, or if there is an error.',
        ],
        'If anything in this policy differs from a signed agreement, the agreement applies.',
      ] },
      { id: 'scams', title: 'Protect yourself from payment fraud', body: [
        'Criminals sometimes pretend to be investment firms. SYNTRO will never:',
        [
          'ask you to pay, or to change payment details, by email, text message, phone call or social media alone;',
          'ask for payment in cryptocurrency, gift cards, prepaid cards or money transfer services;',
          'ask you to send money to a personal account or an account in someone else’s name;',
          'promise guaranteed returns, or pressure you to pay quickly.',
        ],
        'If you receive a request like this that claims to come from SYNTRO, don’t pay. Contact us using only the details on this website to check it, and report it to the Canadian Anti-Fraud Centre (antifraudcentre.ca) and your local police.',
      ] },
      { id: 'errors', title: 'Mistakes and disputes', body: [
        'If you believe you have been charged in error, or have a question about an invoice, contact us and we will look into it promptly and correct any mistake.',
      ] },
      { id: 'changes', title: 'Changes to this policy', body: [
        'We may update this policy. The date at the top shows when it was last updated.',
      ] },
      { id: 'contact', title: 'Contact us', body: [CONTACT] },
    ],
  },
};

/** The privacy policy, terms and conditions, and payment policy: one page per document, picked by route data. */
@Component({
  selector: 'app-legal',
  imports: [RouterLink],
  template: `
    @let d = data();
    <div class="phead"><div class="wrap">
      <h1>{{ d.title }}</h1>
      <p>{{ d.intro }}</p>
      <p class="note">Last updated {{ updated }}</p>
    </div></div>

    <section class="band"><div class="wrap legal">
      <nav class="toc" aria-label="On this page">
        <p class="toc-h">On this page</p>
        <ol>@for (s of d.sections; track s.id) { <li><a [routerLink]="[]" [fragment]="s.id">{{ s.title }}</a></li> }</ol>
        <p class="toc-h other">Also see</p>
        <ul>
          @for (o of others(); track o[0]) { <li><a [routerLink]="'/' + o[0]">{{ o[1] }}</a></li> }
          <li><a routerLink="/risk-governance" fragment="disclosures">Important disclosures</a></li>
        </ul>
      </nav>
      <div class="doc">
        @for (s of d.sections; track s.id) {
          <section [id]="s.id">
            <h2>{{ s.title }}</h2>
            @for (b of s.body; track $index) {
              @if (isList(b)) {
                <ul>@for (li of b; track $index) { <li>{{ li }}</li> }</ul>
              } @else if (b === contact) {
                <p>{{ contactLead[doc()] }}</p>
                <ul class="contact">
                  @if (settings()?.contact_email; as email) { <li>Email: <a [href]="'mailto:' + email">{{ email }}</a></li> }
                  @if (settings()?.office_address; as addr) { <li class="addr">Mail: SYNTRO Capital, {{ addr }}</li> }
                  <li>Or use our <a routerLink="/contact">contact form</a>.</li>
                </ul>
              } @else {
                <p>{{ b }}</p>
              }
            }
          </section>
        }
      </div>
    </div></section>`,
  styles: [`
    .legal{display:grid;grid-template-columns:240px minmax(0,1fr);gap:clamp(28px,5vw,64px);align-items:start}
    .toc{position:sticky;top:96px;font-size:15px}
    .toc-h{font-weight:600;margin:0 0 8px;color:var(--ink)}
    .toc-h.other{margin-top:22px}
    .toc ol,.toc ul{margin:0;padding-left:18px;display:grid;gap:6px;color:var(--soft)}
    .toc a{color:var(--soft);text-decoration:none}
    .toc a:hover{color:var(--link);text-decoration:underline}
    .doc{max-width:72ch}
    .doc section{padding:0 0 26px;scroll-margin-top:96px}
    .doc section+section{border-top:1px solid var(--line);padding-top:24px}
    .doc h2{font-size:clamp(22px,2.2vw,26px);font-weight:600;margin:0 0 12px}
    .doc p,.doc li{font-size:17px;line-height:1.65;color:var(--ink)}
    .doc p{margin:0 0 12px}
    .doc ul{margin:0 0 12px;padding-left:22px;display:grid;gap:6px}
    .contact{list-style:none;padding-left:0!important}
    .addr{white-space:pre-line}
    @media(max-width:860px){.legal{grid-template-columns:1fr}.toc{position:static;border-bottom:1px solid var(--line);padding-bottom:20px}}
  `],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LegalComponent {
  readonly doc = input<LegalDoc>('privacy');          // from the route's data
  readonly settings = toSignal(inject(ApiService).settings().pipe(catchError(() => of(null as SiteSettings | null))), { initialValue: null });
  readonly data = computed(() => DOCS[this.doc()] ?? DOCS.privacy);
  readonly others = computed(() => (Object.keys(DOCS) as LegalDoc[]).filter(k => k !== this.doc())
    .map(k => [LINKS[k], DOCS[k].title] as const));
  readonly contact = CONTACT;
  readonly contactLead: Record<LegalDoc, string> = {
    privacy: 'For questions about this policy, or to see, correct or delete your information, or withdraw your consent:',
    terms: 'For questions about these terms, or to ask permission to use our content:',
    payments: 'For questions about this policy, or to check that a payment request really comes from us:',
  };
  readonly updated = new Date(`${UPDATED}T12:00:00`).toLocaleDateString('en-CA', { year: 'numeric', month: 'long', day: 'numeric' });

  isList(b: Block): b is string[] { return Array.isArray(b); }
}

/** Paths of the documents, used by the routes, the footer and the links between them. */
export const LINKS: Record<LegalDoc, string> = { privacy: 'privacy-policy', terms: 'terms', payments: 'payment-policy' };
