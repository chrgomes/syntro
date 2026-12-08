import { ChangeDetectionStrategy, Component } from '@angular/core';

@Component({
  selector: 'app-investment-approach',
  template: `
    <div class="phead"><div class="wrap">
      <h1>Investment approach</h1>
      <p>Our proposed systematic methodology, from raw market data to ongoing evaluation, with a human decision at its centre.</p>
      <ol class="route" aria-label="Conceptual investment process">
        @for (s of stations; track s.name; let i = $index) {
          <li class="stn" [class.h]="s.human"><i>{{ i + 1 }}</i><b>{{ s.name }}</b><span>{{ s.sub }}</span></li>
        }
      </ol>
      <p class="note">Conceptual process only. It shows how we intend to work; it does not represent an operating investment system.</p>
    </div></div>

    <section class="band"><div class="wrap">
      <div class="steps">
        @for (s of sections; track s[0]) { <div><h2 style="font-size:20px;font-weight:600;margin-bottom:8px">{{ s[0] }}</h2><p>{{ s[1] }}</p></div> }
      </div>
      <p class="note" style="margin-top:20px">Specific strategies, instruments, allocations and return targets will only be published once approved and substantiated.</p>
    </div></section>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class InvestmentApproachComponent {
  stations = [
    { name: 'Market Data', sub: 'Collect and clean', human: false },
    { name: 'Quantitative Research', sub: 'Form hypotheses', human: false },
    { name: 'AI Analysis', sub: 'Score and explain', human: false },
    { name: 'Human Review', sub: 'Challenge and decide', human: true },
    { name: 'Risk Assessment', sub: 'Apply limits', human: false },
    { name: 'Investment Decision', sub: 'Record and own', human: false },
    { name: 'Monitoring', sub: 'Measure and learn', human: false },
  ];
  sections: [string, string][] = [
    ['Investment philosophy', 'We favour many small, independent, well-tested sources of return over a few large forecasts, and we keep decisions explainable.'],
    ['Quantitative research', 'Ideas start as written hypotheses with a reason they should work and a test that could prove them wrong.'],
    ['Market data analysis', 'Data is checked for gaps, errors and look-ahead bias before any research uses it.'],
    ['Strategy development', 'Promising hypotheses are turned into rules, with assumptions about costs and liquidity stated up front.'],
    ['Backtesting and simulation', 'Rules are tested on history and simulated scenarios, with out-of-sample checks to guard against overfitting. Past results do not guarantee future results.'],
    ['Portfolio construction', 'Positions are sized against risk, correlation and concentration limits rather than conviction alone.'],
    ['Execution methodology', 'Orders are intended to be placed in ways that limit market impact and cost, under human approval.'],
    ['Ongoing strategy evaluation', 'Every strategy is reviewed regularly, including whether human decisions improved or weakened outcomes.'],
  ];
}
