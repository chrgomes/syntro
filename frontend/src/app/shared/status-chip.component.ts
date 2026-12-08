import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

/** Maturity label required by the spec: research vs proposed vs actually implemented. */
export type Maturity = 'res' | 'prop' | 'impl';
const LABEL: Record<Maturity, string> = { res: 'Research', prop: 'Proposed', impl: 'Implemented' };

@Component({
  selector: 'app-status',
  template: `<span [class]="'st ' + status()">{{ label() }}</span>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class StatusChipComponent {
  status = input.required<Maturity>();
  label = computed(() => LABEL[this.status()]);
}
