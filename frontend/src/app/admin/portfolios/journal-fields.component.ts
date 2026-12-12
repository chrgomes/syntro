import { ChangeDetectionStrategy, Component, computed, input, model } from '@angular/core';
import { FormsModule } from '@angular/forms';

import { money } from './money';
import { Currency, NoteDraft } from './portfolio.models';

export function blankNote(): NoteDraft {
  return { setup: '', reason: '', stop: null, target: null, confidence: null, lesson: '' };
}

/** Whether a draft holds anything worth saving. */
export function hasNote(n: NoteDraft | null | undefined): boolean {
  return !!n && !!(n.setup.trim() || n.reason.trim() || n.lesson.trim() || n.stop || n.target || n.confidence);
}

/** A draft with blank numbers as null, ready to send. */
export function cleanNote(n: NoteDraft): NoteDraft {
  const num = (v: number | null) => (v === null || v === undefined || (v as unknown) === '' || Number.isNaN(Number(v)) ? null : Number(v));
  return { setup: n.setup.trim(), reason: n.reason.trim(), lesson: n.lesson.trim(), stop: num(n.stop), target: num(n.target),
           confidence: num(n.confidence) };
}

let uid = 0;

/**
 * The trade journal's fields for a buy or sell: setup tag, confidence, stop and target (buys), the
 * reason and what was learned. Shows the risk-to-reward of the plan when the price is known.
 */
@Component({
  selector: 'app-journal-fields',
  imports: [FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let v = value();
    <div class="jf">
      <div><label [for]="id + 'setup'">Setup</label>
        <input [id]="id + 'setup'" maxlength="40" placeholder="e.g. Breakout" [attr.list]="id + 'setups'" autocomplete="off"
               [ngModel]="v.setup" (ngModelChange)="set('setup', $event)" [ngModelOptions]="{ standalone: true }" />
        <datalist [id]="id + 'setups'">@for (s of setups(); track s) { <option [value]="s"></option> }</datalist></div>
      <div><label [for]="id + 'conf'">Confidence</label>
        <select [id]="id + 'conf'" [ngModel]="v.confidence" (ngModelChange)="set('confidence', $event)" [ngModelOptions]="{ standalone: true }">
          <option [ngValue]="null">–</option>
          @for (c of [1, 2, 3, 4, 5]; track c) { <option [ngValue]="c">{{ c }} · {{ confLabel[c] }}</option> }
        </select></div>
      @if (kind() === 'buy') {
        <div><label [for]="id + 'stop'">Stop{{ currency() ? ' (' + currency() + ')' : '' }}</label>
          <input [id]="id + 'stop'" type="number" min="0" step="any" placeholder="exit if wrong"
                 [ngModel]="v.stop" (ngModelChange)="set('stop', $event)" [ngModelOptions]="{ standalone: true }" /></div>
        <div><label [for]="id + 'target'">Target{{ currency() ? ' (' + currency() + ')' : '' }}</label>
          <input [id]="id + 'target'" type="number" min="0" step="any" placeholder="take profit"
                 [ngModel]="v.target" (ngModelChange)="set('target', $event)" [ngModelOptions]="{ standalone: true }" /></div>
      }
      <div class="wide"><label [for]="id + 'reason'">{{ kind() === 'buy' ? 'Why now' : 'Why sell' }}</label>
        <textarea [id]="id + 'reason'" rows="2" maxlength="2000" [ngModel]="v.reason" (ngModelChange)="set('reason', $event)"
                  [ngModelOptions]="{ standalone: true }"></textarea></div>
      @if (withLesson() || kind() === 'sell') {
        <div class="wide"><label [for]="id + 'lesson'">What I learned</label>
          <textarea [id]="id + 'lesson'" rows="2" maxlength="2000" [ngModel]="v.lesson" (ngModelChange)="set('lesson', $event)"
                    [ngModelOptions]="{ standalone: true }"></textarea></div>
      }
    </div>
    @if (plan(); as p) { <p class="plan" [class.bad]="p.bad">{{ p.text }}</p> }
  `,
  styles: `
    :host { display: block; }
    .jf { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 10px; }
    .jf .wide { grid-column: 1 / -1; }
    .jf label { font-size: 13px; }
    .jf input, .jf select, .jf textarea { width: 100%; min-width: 0; }
    textarea { resize: vertical; font: inherit; min-height: 0; height: 64px; }
    .plan { font-size: 13px; color: var(--soft); margin: 8px 0 0; }
    .plan.bad { color: var(--err); }
  `,
})
export class JournalFieldsComponent {
  readonly value = model.required<NoteDraft>();
  readonly kind = input<'buy' | 'sell'>('buy');
  /** The trade's price per share, when known, for the plan's risk and reward. */
  readonly price = input<number | null>(null);
  readonly currency = input<Currency | null>(null);
  readonly setups = input<string[]>([]);
  readonly withLesson = input(false);

  protected readonly id = `jf${++uid}-`;
  protected readonly confLabel: Record<number, string> = { 1: 'a hunch', 2: 'low', 3: 'medium', 4: 'high', 5: 'very high' };

  protected readonly plan = computed(() => {
    const v = this.value();
    const price = this.price();
    if (this.kind() !== 'buy' || !price) return null;
    const stop = Number(v.stop) || null;
    const target = Number(v.target) || null;
    const c = this.currency() ?? 'USD';
    if (stop && stop >= price) return { text: `The stop should be below the price (${money(price, c)}).`, bad: true };
    if (target && target <= price) return { text: `The target should be above the price (${money(price, c)}).`, bad: true };
    if (!stop && !target) return null;
    const parts: string[] = [];
    if (stop) parts.push(`risks ${money(price - stop, c)} a share (${(((price - stop) / price) * 100).toFixed(1)}%)`);
    if (target) parts.push(`aims for ${money(target - price, c)} (${(((target - price) / price) * 100).toFixed(1)}%)`);
    const ratio = stop && target ? ` · reward to risk ${((target - price) / (price - stop)).toFixed(1)} : 1` : '';
    return { text: `From ${money(price, c)}: ${parts.join(', ')}${ratio}.`, bad: false };
  });

  protected set<K extends keyof NoteDraft>(k: K, v: NoteDraft[K]): void {
    this.value.set({ ...this.value(), [k]: v });
  }
}
