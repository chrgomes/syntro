import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { Router } from '@angular/router';
import { AuthService } from '../core/auth';
import { errorMessage } from '../core/format';

@Component({
  selector: 'app-admin-login',
  imports: [ReactiveFormsModule],
  template: `
    <div class="band dark" style="min-height:100svh;display:grid;place-items:center">
      <form class="form" [formGroup]="form" (ngSubmit)="submit()" style="width:min(100%,420px);color:var(--ink)">
        <img src="brand/syntro-mark-black.png" width="56" height="56" alt="SYNTRO Capital"><h1 style="font-size:30px;font-weight:300">SYNTRO admin</h1>
        <div><label for="a-email">Email</label><input id="a-email" type="email" formControlName="email" autocomplete="username"></div>
        <div><label for="a-pass">Password</label><input id="a-pass" type="password" formControlName="password" autocomplete="current-password"></div>
        @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
        <button class="btn ink" type="submit" [disabled]="busy() || form.invalid">{{ busy() ? 'Signing in…' : 'Sign in' }}</button>
      </form>
    </div>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LoginComponent {
  private auth = inject(AuthService);
  private router = inject(Router);
  form = inject(FormBuilder).nonNullable.group({
    email: ['', [Validators.required, Validators.email]],
    password: ['', Validators.required],
  });
  busy = signal(false);
  error = signal('');

  submit() {
    const { email, password } = this.form.getRawValue();
    this.busy.set(true);
    this.error.set('');
    this.auth.login(email, password).subscribe({
      next: () => this.router.navigateByUrl('/admin'),
      error: e => { this.busy.set(false); this.error.set(errorMessage(e, 'Sign-in failed.')); },
    });
  }
}
