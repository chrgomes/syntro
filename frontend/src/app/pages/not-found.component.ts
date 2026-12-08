import { ChangeDetectionStrategy, Component } from '@angular/core';
import { RouterLink } from '@angular/router';

@Component({
  selector: 'app-not-found',
  imports: [RouterLink],
  template: `
    <div class="phead"><div class="wrap"><h1>Page not found</h1><p>The page you were looking for does not exist or has moved.</p></div></div>
    <section class="band"><div class="wrap"><a class="btn ink" routerLink="/">Back to home</a></div></section>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NotFoundComponent {}
