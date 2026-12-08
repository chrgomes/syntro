import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { catchError, of } from 'rxjs';
import { ApiService } from '../core/api.service';
import { Leader } from '../core/models';

@Component({
  selector: 'app-about',
  template: `
    <div class="phead"><div class="wrap">
      <h1>About SYNTRO</h1>
      <p>A technology-driven investment management organization in formation, built on the conviction that analytical innovation and human judgment work best together.</p>
    </div></div>

    <section class="band"><div class="wrap split">
      <div><p class="kicker">Company overview</p><h2>Who we are and how we work</h2></div>
      <div>
        <p class="lead">SYNTRO Capital is building an investment approach in which artificial intelligence and quantitative research do the broad, repetitive analytical work, and experienced people make and own the decisions.</p>
        <p class="soft">We are deliberate about separating what we are researching, what we have proposed and what we have actually built. Where this site describes capabilities, it says which of those three each one is.</p>
      </div>
    </div></section>

    <section class="band alt"><div class="wrap mv">
      <div><p class="kicker">Mission</p><p class="big">To advance investment intelligence through the integration of artificial intelligence, quantitative research and disciplined human oversight.</p></div>
      <div><p class="kicker">Vision</p><p class="big">To develop a technology-driven investment management organization where analytical innovation and human judgment work together.</p></div>
    </div></section>

    <section class="band"><div class="wrap split">
      <div><p class="kicker">Investment philosophy</p><h2>Discipline over prediction</h2></div>
      <div><p class="lead">Markets are uncertain, and no model removes that. Our philosophy is to gather evidence widely, test ideas rigorously, size risk conservatively and keep humans responsible for judgment calls a model cannot make.</p></div>
    </div></section>

    <section class="band dark"><div class="wrap split">
      <div><p class="kicker">Technology and human judgment</p><h2>Models propose. People decide.</h2></div>
      <div><p class="lead">Technology is a decision-support capability. It widens what we can see and speeds up analysis. It does not carry accountability. Every investment decision is intended to rest with an identified person who can explain it.</p></div>
    </div></section>

    <section class="band"><div class="wrap">
      <p class="kicker">Corporate principles</p><h2 style="margin-bottom:28px">What we hold ourselves to</h2>
      <div class="vals">
        @for (v of values; track v[0]) { <div><b>{{ v[0] }}</b><span>{{ v[1] }}</span></div> }
      </div>
    </div></section>

    <section class="band alt"><div class="wrap">
      <p class="kicker">Leadership</p><h2 style="margin-bottom:24px">Leadership team</h2>
      @if (leaders(); as list) {
        @if (list.length) {
          <div class="leaders">
            @for (l of list; track l.id) {
              <article class="leader">
                @if (l.photo_url) { <img [src]="l.photo_url" [alt]="'Portrait of ' + l.name" loading="lazy"> }
                <h3>{{ l.name }}</h3><p class="kicker" style="margin:4px 0 10px">{{ l.role }}</p>
                <p style="white-space:pre-line">{{ l.bio }}</p>
              </article>
            }
          </div>
        } @else {
          <div class="empty"><b style="color:var(--ink)">Leadership profiles are not yet published.</b><br>Profiles will appear here once verified information is supplied.</div>
        }
      }
    </div></section>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class AboutComponent {
  leaders = toSignal(inject(ApiService).leaders().pipe(catchError(() => of([] as Leader[]))));
  values: [string, string][] = [
    ['Intelligence', 'Use every relevant source of evidence.'],
    ['Discipline', 'Follow the process, especially when it is inconvenient.'],
    ['Transparency', 'Say what we know, what we don’t and what we have built.'],
    ['Accountability', 'Every decision has an owner.'],
    ['Innovation', 'Improve methods continuously and carefully.'],
    ['Risk awareness', 'Treat losses as possible in every decision.'],
  ];
}
