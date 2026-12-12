import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';
import { RouterLink } from '@angular/router';

import { ToolsApiService } from './tools-api.service';
import { DigestSettings } from './tools.models';

/** Weekly digest email: when it goes and to whom, a preview, and send now. */
@Component({
  selector: 'app-digest',
  imports: [FormsModule, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <a routerLink="/admin/alerts" class="back">← Alerts</a>
    <h1>Weekly digest</h1>
    <p class="soft lead-in">One email a week: how every portfolio did, the biggest movers among your holdings, score changes of
      10 points or more, the week's alerts and orders, trades to add a lesson or a stop to, the coming week's earnings and
      ex-dividend dates, and any contribution room exceeded. Amounts in CAD.</p>

    @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
    @if (s(); as st) {
      @if (!st.mailConfigured) {
        <p class="warnbox" role="note">Email isn't set up yet: set <code>SMTP_HOST</code> and <code>MAIL_FROM</code> (and the login, if
          your server needs one) in <code>backend/.env</code>, then restart the API. Until then you can still preview it here.</p>
      }
      <form class="panel set" (ngSubmit)="save()">
        <label class="chk"><input type="checkbox" name="enabled" [(ngModel)]="enabled" /> Send the weekly digest</label>
        <div class="row">
          <div><label for="dg-day">Day</label>
            <select id="dg-day" name="weekday" [(ngModel)]="weekday" [disabled]="!enabled">
              @for (w of st.weekdays; track w; let i = $index) { <option [ngValue]="i">{{ w }}</option> }
            </select></div>
          <div><label for="dg-hour">From</label>
            <select id="dg-hour" name="hour" [(ngModel)]="hour" [disabled]="!enabled">
              @for (h of hours; track h) { <option [ngValue]="h">{{ hourLabel(h) }}</option> }
            </select></div>
          <div class="grow"><label for="dg-to">Send to</label>
            <input id="dg-to" name="to" type="text" inputmode="email" autocomplete="email" maxlength="500" [(ngModel)]="to"
                   placeholder="Leave empty for the alert email addresses" /></div>
        </div>
        <div class="actions">
          <button class="btn ink sm" type="submit" [disabled]="busy()">{{ busy() ? 'Saving…' : 'Save' }}</button>
          <button class="btn line sm" type="button" (click)="send()" [disabled]="sending() || !st.mailConfigured || !st.recipients.length">
            {{ sending() ? 'Sending…' : 'Send one now' }}</button>
          @if (msg()) { <span class="note" role="status">{{ msg() }}</span> }
        </div>
        <p class="note">
          @if (st.recipients.length) { Goes to {{ st.recipients.join(', ') }}. } @else { No recipient yet: enter an address. }
          Sent by the background checker while the API runs, on the server's clock, once that day.
          @if (st.lastSent) { Last sent {{ st.lastSent }}. }
        </p>
      </form>

      <section class="block" aria-labelledby="pv-h">
        <div class="pv-head"><h2 id="pv-h">Preview</h2>
          <button class="btn line sm" type="button" (click)="preview()" [disabled]="previewing()">{{ previewing() ? 'Building…' : 'Refresh preview' }}</button></div>
        @if (html(); as h) {
          <iframe #frame title="Digest preview" [srcdoc]="h" sandbox="allow-same-origin" (load)="fit(frame)"></iframe>
        } @else if (previewing()) {
          <p class="note" role="status">Building the digest…</p>
        }
      </section>
    }
  `,
  styles: `
    :host { display: block; }
    .back { display: inline-block; margin-bottom: 10px; font-size: 14px; }
    h1 { margin-bottom: 6px; }
    .lead-in { max-width: 72ch; margin: 0 0 6px; }
    .warnbox { background: color-mix(in srgb, var(--pink) 14%, transparent); border-radius: 10px; padding: 12px 14px; font-size: 14px; margin-top: 16px; }
    .set { display: grid; gap: 14px; }
    .set .chk { align-items: center; margin: 0; }
    .row { display: flex; flex-wrap: wrap; gap: 12px 16px; align-items: end; }
    .row label { font-size: 14px; }
    .row select { width: auto; min-height: 42px; padding: 6px 10px; }
    .row input { min-height: 42px; padding: 8px 12px; }
    .grow { flex: 1 1 260px; }
    .actions { display: flex; flex-wrap: wrap; gap: 10px 14px; align-items: center; }
    .set .note { margin: 0; }
    .block { margin-top: 28px; }
    .pv-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 10px; }
    h2 { font-size: 22px; font-weight: 600; margin: 0; }
    iframe { width: 100%; height: 900px; border: 1px solid var(--line); border-radius: 12px; background: #f4f7fa; display: block; }
  `,
})
export class DigestComponent implements OnInit {
  private readonly api = inject(ToolsApiService);
  private readonly sanitizer = inject(DomSanitizer);

  readonly s = signal<DigestSettings | null>(null);
  readonly html = signal<SafeHtml | null>(null);
  readonly error = signal('');
  readonly msg = signal('');
  readonly busy = signal(false);
  readonly sending = signal(false);
  readonly previewing = signal(false);
  readonly hours = Array.from({ length: 24 }, (_, i) => i);
  enabled = false;
  weekday = 0;
  hour = 7;
  to = '';

  ngOnInit(): void {
    this.api.digestSettings().subscribe({
      next: (s) => { this.fill(s); this.preview(); },
      error: (e: Error) => this.error.set(e.message),
    });
  }

  hourLabel(h: number): string {
    return new Date(2000, 0, 1, h).toLocaleTimeString('en-CA', { hour: 'numeric', minute: '2-digit' });
  }

  save(): void {
    this.busy.set(true);
    this.msg.set('');
    this.api.saveDigestSettings({ enabled: this.enabled, weekday: this.weekday, hour: this.hour, to: this.to }).subscribe({
      next: (s) => {
        this.busy.set(false);
        this.error.set('');
        this.fill(s);
        this.msg.set(s.enabled ? `Saved: ${s.weekdays[s.weekday]}s from ${this.hourLabel(s.hour)}.` : 'Saved: the digest is off.');
      },
      error: (e: Error) => { this.busy.set(false); this.error.set(e.message); },
    });
  }

  send(): void {
    this.sending.set(true);
    this.msg.set('');
    this.api.sendDigest().subscribe({
      next: (r) => {
        this.sending.set(false);
        this.error.set('');
        this.msg.set(`Sent to ${r.to.join(', ')}.`);
        this.api.digestSettings().subscribe((s) => this.fill(s));
      },
      error: (e: Error) => { this.sending.set(false); this.error.set(e.message); },
    });
  }

  preview(): void {
    this.previewing.set(true);
    this.api.digestPreview().subscribe({
      next: (h) => {
        this.previewing.set(false);
        // our own server's HTML (every value escaped there), shown in a sandboxed frame with no scripts
        this.html.set(this.sanitizer.bypassSecurityTrustHtml(h));
      },
      error: (e: Error) => { this.previewing.set(false); this.error.set(e.message); },
    });
  }

  /** Grows the frame to the email's height. Same origin, but no scripts run inside (sandboxed). */
  fit(frame: HTMLIFrameElement): void {
    const h = frame.contentDocument?.documentElement.scrollHeight;
    if (h) frame.style.height = `${h + 4}px`;
  }

  private fill(s: DigestSettings): void {
    this.s.set(s);
    this.enabled = s.enabled;
    this.weekday = s.weekday;
    this.hour = s.hour;
    this.to = s.to;
  }
}
