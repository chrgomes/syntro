import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { catchError, of } from 'rxjs';
import { ApiService } from '../core/api.service';
import { SiteSettings } from '../core/models';
import { ThemeService } from '../core/theme.service';

export type LegalDoc = 'privacy' | 'terms' | 'payments' | 'dpa' | 'cookies' | 'thirdparty' | 'security' | 'ip';

/** A paragraph, or a list when it is an array. */
type Block = string | string[];
interface Section { id: string; title: string; body: Block[]; }
interface Doc { title: string; intro: string; sections: Section[]; }

const UPDATED: Record<LegalDoc, string> = {
  privacy: '2026-12-14', terms: '2026-12-14', payments: '2026-12-12', dpa: '2026-12-14', cookies: '2026-12-14',
  thirdparty: '2026-12-14', security: '2026-12-14', ip: '2026-12-14',
};
const CONTACT = '{contact}';      // replaced with the contact details from the site settings
const STORAGE = '{storage}';      // the table of what the website saves in the browser
const CLEAR = '{clear}';          // the button that clears it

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
        'We don’t use cookies, we don’t use advertising or analytics technologies, and we don’t track you across other websites. If you choose a light or dark appearance, that choice is saved in your own browser (local storage) so it applies on your next visit; it is never sent to us. Our cookies and consent page has the details, and a button to clear it.',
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
        'These terms apply to the website operated by SYNTRO Capital (“SYNTRO”, “we”, “us”). Our privacy policy, payment policy, cookies and consent page, and intellectual property page also apply and form part of these terms.',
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
        'The website and its content, including text, graphics, the SYNTRO name and logo, are owned by SYNTRO or used with permission and are protected by copyright and trademark law. You may view and print pages for your own, non-commercial use. You may not copy, republish, sell or modify our content, or use our name or logo, without our written permission. Our intellectual property page sets out what you may do and how to ask.',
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
  dpa: {
    title: 'Data processing agreement',
    intro: 'The terms under which SYNTRO Capital processes personal information on behalf of a client, and what we require of the service providers that process personal information for us.',
    sections: [
      { id: 'scope', title: 'What this agreement covers', body: [
        'This agreement applies when SYNTRO Capital (“SYNTRO”, “we”, “us”) processes personal information on behalf of a client under a written services agreement (the “client”), for example information about the client’s own investors or staff. In that relationship the client decides why and how the information is used, and SYNTRO processes it only to provide the agreed services.',
        'It forms part of the services agreement. If the services agreement contains its own data processing terms, those terms apply where they differ from this page. For personal information that SYNTRO collects for its own purposes, such as inquiries sent through this website, our privacy policy applies instead.',
      ] },
      { id: 'instructions', title: 'Processing only on instructions', body: [
        'We will:',
        [
          'process the client’s personal information only to provide the services and on the client’s documented instructions, and not for our own purposes;',
          'tell the client promptly if we believe an instruction breaks the law that applies;',
          'not sell the information, and not combine it with information from other sources except as the services require.',
        ],
      ] },
      { id: 'confidentiality', title: 'Confidentiality', body: [
        'Only SYNTRO personnel who need the information to provide the services can access it, and each of them is bound by a duty of confidentiality that continues after their role ends.',
      ] },
      { id: 'safeguards', title: 'Security safeguards', body: [
        'We protect the information with safeguards suited to its sensitivity, as described in our data security policy, including encrypted connections, two-factor sign-in for administrator accounts, access limited by role, and a log of sign-ins and changes. We review these safeguards regularly and as the services change.',
      ] },
      { id: 'subprocessors', title: 'Service providers (subprocessors)', body: [
        'We use service providers only where the services need them, such as hosting and email delivery. Before a provider processes a client’s personal information, we:',
        [
          'check that it can protect the information to a standard comparable to ours;',
          'bind it by written contract to process the information only on our instructions, keep it confidential and protect it;',
          'remain responsible to the client for its work.',
        ],
        'Our third-party disclosure page lists the kinds of providers we use. We will tell the client before adding or replacing a provider that processes its information, so the client can object.',
      ] },
      { id: 'location', title: 'Where information is processed', body: [
        'We aim to keep client information in Canada. If a provider stores or processes it outside Canada, we will tell the client where, and the information may then be subject to the laws of that place, including access by its authorities. Where a client is subject to Quebec’s privacy law or to the laws of another country, the services agreement will include any additional terms those laws require.',
      ] },
      { id: 'requests', title: 'Helping with individuals’ requests', body: [
        'If someone asks us to see, correct or delete personal information we process for a client, we will pass the request to the client without delay and help the client respond, rather than answering it ourselves, unless the client asks us to.',
      ] },
      { id: 'breach', title: 'Breaches', body: [
        'If we become aware of unauthorized access to, or loss or disclosure of, a client’s personal information, we will tell the client without undue delay, give it the information we have about what happened and what we are doing, and help it meet any duty to notify individuals or the Office of the Privacy Commissioner of Canada.',
      ] },
      { id: 'end', title: 'Returning and deleting information', body: [
        'When the services end, we will return the client’s personal information or delete it, as the client chooses, unless the law requires us to keep it. Anything we must keep stays protected under this agreement until it is deleted.',
      ] },
      { id: 'audit', title: 'Records and reviews', body: [
        'We keep records of the processing we do for each client. On reasonable notice, we will give a client the information it needs to confirm that we are meeting this agreement, and answer its reasonable questions about our safeguards.',
      ] },
      { id: 'changes', title: 'Changes to this agreement', body: [
        'We may update this page. A change applies to an existing client only once the client has been told about it, and never reduces the protection a client already has.',
      ] },
      { id: 'contact', title: 'Contact us', body: [CONTACT] },
    ],
  },
  cookies: {
    title: 'Cookies and consent',
    intro: 'What this website saves in your browser, why, and the choices you have.',
    sections: [
      { id: 'short', title: 'In short', body: [
        'This website does not use cookies. It does not use advertising, analytics or tracking technologies, and it does not let other companies track you here. The only thing it may save in your browser is your choice of light or dark appearance.',
      ] },
      { id: 'saved', title: 'What we save, and why', body: [STORAGE] },
      { id: 'consent', title: 'Consent', body: [
        'Because we only save what is needed for the website to do what you ask, and nothing is used to identify or track you, we don’t show a cookie banner or ask for your consent.',
        'If we ever add anything optional, such as visitor statistics, we will update this page first, and we will ask for your consent before turning it on in your browser. Saying no will never stop you from using the website.',
      ] },
      { id: 'others', title: 'Other websites', body: [
        'The “share” links on our articles open LinkedIn or X only when you click them. Nothing from those services loads on our pages before that. Once you are on their websites, their own cookie and privacy policies apply.',
      ] },
      { id: 'choices', title: 'Your choices', body: [
        'You can clear what this website saved at any time with the button below, or in your browser’s settings, where you can also block websites from saving anything. The website still works if you do; it just won’t remember your appearance choice.',
        CLEAR,
      ] },
      { id: 'changes', title: 'Changes to this page', body: [
        'We will update this page before anything about what we save changes. The date at the top shows when it was last updated.',
      ] },
      { id: 'contact', title: 'Contact us', body: [CONTACT] },
    ],
  },
  thirdparty: {
    title: 'Third-party disclosure',
    intro: 'The outside companies involved in running this website and our research, what (if anything) they receive about you, and our relationships with other firms.',
    sections: [
      { id: 'summary', title: 'In short', body: [
        'We don’t sell, rent or trade personal information, and we don’t share it with anyone for their own marketing. A small number of service providers help us run the website. They receive personal information only where their service needs it, and only to provide that service to us.',
      ] },
      { id: 'providers', title: 'Service providers that may handle personal information', body: [
        [
          'Hosting: the company whose servers run this website and store its database, including inquiries sent through the contact form.',
          'Email delivery: the service that delivers notifications of new inquiries to our team, and our replies to you. It handles your name, email address and message.',
        ],
        'Each provider is bound by contract to use the information only to provide its service to us, to keep it confidential and to protect it, as set out in our data processing agreement. Some providers may store or process information outside Canada.',
      ] },
      { id: 'research', title: 'Data providers for our own research', body: [
        'Our internal research tools use market data from outside sources, such as Yahoo Finance and, optionally, Alpha Vantage for news. We only request market information from them, such as prices and company news. We never send them personal information about visitors or clients.',
      ] },
      { id: 'none', title: 'What we don’t use', body: [
        'The website loads no outside fonts, analytics, advertising, social media widgets or embedded content. The share links on articles go to LinkedIn or X only if you click them.',
      ] },
      { id: 'legal', title: 'When the law requires it', body: [
        'We may disclose information if the law requires it, for example in response to a court order or a lawful request from a regulator or the police, or where necessary to protect our rights, our visitors or the public. Where the law allows, we will tell you first.',
      ] },
      { id: 'business', title: 'If our business changes', body: [
        'If SYNTRO merges with, or is acquired by, another organization, personal information may pass to it as part of the transaction. It would remain protected by our privacy policy, and we would tell you before it is used in any new way.',
      ] },
      { id: 'relationships', title: 'Our relationships with other firms', body: [
        'SYNTRO is independent. We don’t receive payment, referral fees or other benefits for mentioning any company, security, product or service on this website, and a mention is not an endorsement or a recommendation. If that ever changes, we will disclose the relationship next to the mention.',
        'Information that comes from third parties, such as market data, is believed to be reliable but is not guaranteed by us or by them, and may be delayed or contain errors.',
      ] },
      { id: 'changes', title: 'Changes to this page', body: [
        'We will update this page when we add or replace a provider that handles personal information. The date at the top shows when it was last updated.',
      ] },
      { id: 'contact', title: 'Contact us', body: [CONTACT] },
    ],
  },
  security: {
    title: 'Data security policy',
    intro: 'How SYNTRO Capital protects the information on this website and in our systems, and how to report a security concern.',
    sections: [
      { id: 'approach', title: 'Our approach', body: [
        'We collect as little personal information as we can, keep it only as long as we need it, and protect what we keep with safeguards suited to its sensitivity. Security is reviewed as our systems and business change.',
      ] },
      { id: 'transit', title: 'Information in transit', body: [
        'The website is served only over encrypted connections (HTTPS), and browsers are told to use encryption on every visit. Information you send through the contact form is encrypted on its way to us.',
      ] },
      { id: 'access', title: 'Who can access information', body: [
        [
          'Only authorized SYNTRO personnel can reach stored information, through protected administrator accounts.',
          'Administrator sign-in can require a second step with a code from an authenticator app, and passwords must be long. Passwords are stored only in a strongly hashed form, never as written.',
          'Repeated wrong passwords lock the account for a while, and sign-in attempts are rate-limited.',
          'Sessions end when someone signs out, and automatically after a period without use.',
          'A new device signing in, a locked account, or a change to sign-in settings triggers an email alert.',
        ],
      ] },
      { id: 'storage', title: 'Information we store', body: [
        [
          'We store IP addresses only as a one-way, keyed hash, never the address itself.',
          'The secrets behind two-factor sign-in are kept encrypted, and recovery and password-reset codes are stored only as hashes.',
          'Each security job, such as signing sessions or encrypting secrets, uses its own key, so one key on its own can’t unlock the others.',
          'Personal information is deleted when we no longer need it, as described in our privacy policy.',
        ],
      ] },
      { id: 'monitoring', title: 'Monitoring and records', body: [
        'Sign-ins, failed attempts, changes to account settings, imports and deletions are written to an audit log that authorized personnel review. The log is kept for a year, and records places only as a hashed tag, not as an address.',
      ] },
      { id: 'application', title: 'Protecting the website itself', body: [
        [
          'The website tells browsers to block content from unexpected places, not to show our pages inside other websites, and not to give pages access to the camera, microphone or location.',
          'Oversized requests are refused, and the contact form is protected against automated spam.',
          'The software we depend on is kept up to date and checked against lists of known vulnerabilities.',
        ],
      ] },
      { id: 'providers', title: 'Service providers', body: [
        'Providers that handle personal information for us must protect it to a standard comparable to ours, under written contract. See our third-party disclosure and data processing agreement.',
      ] },
      { id: 'breach', title: 'If something goes wrong', body: [
        'If we learn of unauthorized access to personal information, we act at once to contain it, find out what happened and prevent it happening again. If a breach creates a real risk of significant harm, we notify the people affected and the Office of the Privacy Commissioner of Canada, as the law requires, and keep a record of every breach.',
      ] },
      { id: 'report', title: 'Reporting a security concern', body: [
        'If you believe you have found a security weakness in this website, please tell us privately using the details below, with enough information for us to reproduce it. Please don’t access or change information that isn’t yours, disrupt the website, or share the weakness publicly before we have had a reasonable chance to fix it. We will acknowledge your report and keep you informed.',
      ] },
      { id: 'limits', title: 'Limits', body: [
        'No system is completely secure, and we can’t guarantee that information will never be accessed without authorization. Please don’t send us sensitive information, such as financial account numbers or government identification, through the contact form.',
      ] },
      { id: 'changes', title: 'Changes to this policy', body: [
        'We may update this policy as our safeguards change. The date at the top shows when it was last updated.',
      ] },
      { id: 'contact', title: 'Contact us', body: [CONTACT] },
    ],
  },
  ip: {
    title: 'Intellectual property',
    intro: 'Who owns the content of this website, how you may use it, and how to tell us about a possible infringement.',
    sections: [
      { id: 'ownership', title: 'What we own', body: [
        'The content of this website, including its text, articles, research, graphics, design, software and the selection and arrangement of its content, is owned by SYNTRO Capital (“SYNTRO”, “we”, “us”) or licensed to us, and is protected by Canadian and international copyright law.',
      ] },
      { id: 'marks', title: 'Our name and logo', body: [
        'SYNTRO, SYNTRO Capital and the SYNTRO logo are trademarks of SYNTRO Capital. You may not use them, or anything confusingly similar, in a way that suggests a connection with us or our endorsement, including in domain names, social media accounts, advertising or investment materials, without our written permission.',
      ] },
      { id: 'use', title: 'How you may use our content', body: [
        'You may view, download and print pages for your own personal, non-commercial use, and share links to them. You may quote short passages of an article with credit to SYNTRO Capital and a link to the original, where the law allows (for example, for research, criticism, review or news reporting).',
        'Without our written permission, you may not:',
        [
          'copy, republish, sell, license or distribute our content, in whole or in substantial part;',
          'change our content, or present it as your own or as someone else’s;',
          'collect content from the website by automated means, or use it to train or build software, models or databases;',
          'remove or hide any copyright, trademark or other notice.',
        ],
      ] },
      { id: 'third', title: 'Third-party content', body: [
        'Some content, such as market data and company names and logos, belongs to others and is used with permission or as the law allows. It remains their property and is subject to their own terms. Third-party names and trademarks are used only to identify their owners and don’t imply any relationship with or endorsement by them.',
      ] },
      { id: 'submissions', title: 'What you send us', body: [
        'You keep ownership of anything you send us. If you send ideas, suggestions or feedback about our website or services, you agree that we may use them without any obligation to you. Please don’t send us confidential or proprietary information through the contact form unless we have agreed to receive it.',
      ] },
      { id: 'permission', title: 'Asking for permission', body: [
        'To ask permission to republish an article, use our name or logo, or license our content, contact us with a description of what you would like to use and how.',
      ] },
      { id: 'infringement', title: 'Reporting an infringement', body: [
        'If you believe content on this website infringes your copyright or other rights, contact us with: the work you believe is infringed; where it appears on our website; your contact details; and a statement that you believe in good faith the use isn’t authorized. We will review it promptly and remove or correct content where appropriate.',
        'If you believe someone is using SYNTRO’s name, logo or content without permission, or impersonating us, please tell us.',
      ] },
      { id: 'changes', title: 'Changes to this page', body: [
        'We may update this page. The date at the top shows when it was last updated.',
      ] },
      { id: 'contact', title: 'Contact us', body: [CONTACT] },
    ],
  },
};

/** The policy pages (privacy, terms, payments, data processing, cookies, third parties, security, intellectual
 *  property): one page per document, picked by route data. */
@Component({
  selector: 'app-legal',
  imports: [RouterLink],
  template: `
    @let d = data();
    <div class="phead"><div class="wrap">
      <h1>{{ d.title }}</h1>
      <p>{{ d.intro }}</p>
      <p class="note">Last updated {{ updated() }}</p>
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
              } @else if (b === storage) {
                <div class="table-wrap"><table class="saved">
                  <thead><tr><th scope="col">Name</th><th scope="col">What it’s for</th><th scope="col">Kept</th><th scope="col">Who</th></tr></thead>
                  <tbody>
                    @for (r of saved; track r[0]) {
                      <tr><td><code>{{ r[0] }}</code></td><td>{{ r[1] }}</td><td>{{ r[2] }}</td><td>{{ r[3] }}</td></tr>
                    }
                  </tbody>
                </table></div>
                <p>None of these are cookies: they stay in your browser and are not sent to us with each visit. None is used
                  for advertising, analytics or tracking.</p>
              } @else if (b === clear) {
                <p class="clear"><button class="btn line" type="button" (click)="clearSaved()">Clear what this website saved</button>
                  @if (cleared()) { <span role="status">Done: what this website saved in this browser is cleared.</span> }</p>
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
    .table-wrap{overflow-x:auto;margin:0 0 12px}
    .saved{width:100%;border-collapse:collapse;font-size:15px}
    .saved th,.saved td{text-align:left;vertical-align:top;padding:10px 12px;border-bottom:1px solid var(--line);line-height:1.5}
    .saved th{font-weight:600;color:var(--soft);font-size:14px}
    .clear{display:flex;flex-wrap:wrap;align-items:center;gap:10px 16px}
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
  readonly storage = STORAGE;
  readonly clear = CLEAR;
  private readonly theme = inject(ThemeService);
  readonly cleared = signal(false);
  /** Everything the website saves in a browser: [name, purpose, how long, for whom]. */
  readonly saved = [
    ['syntro-theme', 'Your choice of light or dark appearance, if you made one.', 'Until you clear it', 'Every visitor'],
    ['syntro-indicators', 'Which chart indicators are switched on in the admin research pages.', 'Until you clear it', 'SYNTRO staff only'],
    ['syntro_device', 'A random code that lets the admin sign-in tell a known browser from a new one.', 'Until you clear it', 'SYNTRO staff only'],
    ['syntro_admin_session', 'Keeps a staff member signed in to the admin.', 'Until the tab closes or they sign out', 'SYNTRO staff only'],
  ] as const;
  readonly contactLead: Record<LegalDoc, string> = {
    privacy: 'For questions about this policy, or to see, correct or delete your information, or withdraw your consent:',
    terms: 'For questions about these terms, or to ask permission to use our content:',
    payments: 'For questions about this policy, or to check that a payment request really comes from us:',
    dpa: 'For questions about this agreement, or to ask for a signed copy for your services agreement:',
    cookies: 'For questions about what this website saves in your browser:',
    thirdparty: 'For questions about the providers we use, or to ask for the current list:',
    security: 'To report a security concern, or for questions about this policy:',
    ip: 'To ask permission to use our content, or to report an infringement:',
  };
  readonly updated = computed(() => new Date(`${UPDATED[this.doc()] ?? UPDATED.privacy}T12:00:00`)
    .toLocaleDateString('en-CA', { year: 'numeric', month: 'long', day: 'numeric' }));

  /** Removes everything this website saved in the browser, except a staff member's current sign-in. */
  clearSaved() {
    this.theme.forget();
    try {
      for (const key of Object.keys(localStorage)) if (key.startsWith('syntro')) localStorage.removeItem(key);
    } catch { /* storage unavailable: nothing saved */ }
    this.cleared.set(true);
  }

  isList(b: Block): b is string[] { return Array.isArray(b); }
}

/** Paths of the documents, used by the routes, the footer and the links between them. */
export const LINKS: Record<LegalDoc, string> = {
  privacy: 'privacy-policy', terms: 'terms', payments: 'payment-policy', dpa: 'data-processing-agreement',
  cookies: 'cookie-policy', thirdparty: 'third-party-disclosure', security: 'data-security', ip: 'intellectual-property',
};
