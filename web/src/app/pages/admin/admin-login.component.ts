import { Component, computed, inject, input, signal, ChangeDetectionStrategy } from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { AuthService } from '../../core/auth/auth.service';
import { safeReturnUrl } from '../../core/auth/guards';
import { errorMessage, fieldErrors } from '../../core/http-error';
import { MetaService } from '../../core/services/meta.service';
import { FieldErrorComponent } from '../../shared/field-error.component';
import { LogoComponent } from '../../shared/logo.component';

@Component({
  selector: 'app-admin-login',
  imports: [ReactiveFormsModule, RouterLink, FieldErrorComponent, LogoComponent],
  template: `
    <div class="wrap">
      <form class="card narrow" [formGroup]="form" (ngSubmit)="submit()" novalidate>
        <a routerLink="/" class="brand"><app-logo /></a>
        <h1>Admin login</h1>
        <div class="field">
          <label for="username">Username</label>
          <input id="username" formControlName="username" autocomplete="username" />
          <app-field-error [control]="form.controls.username" />
        </div>
        <div class="field">
          <label for="password">Password</label>
          <input
            id="password"
            type="password"
            formControlName="password"
            autocomplete="current-password"
          />
          <app-field-error [control]="form.controls.password" />
        </div>
        @if (needsCode()) {
          <div class="field">
            <label for="code">Authenticator code</label>
            <input
              id="code"
              formControlName="code"
              inputmode="numeric"
              autocomplete="one-time-code"
              placeholder="123456"
              aria-describedby="code-help"
            />
            <p id="code-help" class="muted small">
              The 6-digit code from your authenticator app. Lost your phone? Enter one of your
              recovery codes instead.
            </p>
          </div>
        }
        @if (error(); as e) {
          <p class="alert error" role="alert">{{ e }}</p>
        }
        <button type="submit" class="btn block" [disabled]="busy()">Log in</button>
        @if (demoAdmin(); as d) {
          <button
            type="button"
            class="btn secondary block demo"
            [disabled]="busy()"
            (click)="tryDemo(d.username, d.password)"
          >
            Try the demo admin
          </button>
        }
        <p class="small"><a routerLink="/login">Customer login →</a></p>
      </form>
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  styles: `
    .wrap {
      min-height: 100vh;
      display: grid;
      place-items: center;
      padding: 1rem;
      background: var(--hero);
    }
    .card {
      width: 100%;
    }
    .demo {
      margin-top: 0.6rem;
    }
    .brand {
      display: inline-block;
      margin-bottom: 1rem;
      text-decoration: none;
    }
  `,
})
export class AdminLoginComponent {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);
  readonly returnUrl = input<string | undefined>(undefined);
  private readonly meta = inject(MetaService);
  protected readonly demoAdmin = computed(() => this.meta.meta()?.demo_admin ?? null);
  protected readonly busy = signal(false);
  protected readonly error = signal<string | null>(null);
  /** True once the password checked out and the account has two-step sign-in on. */
  protected readonly needsCode = signal(false);
  protected readonly form = inject(NonNullableFormBuilder).group({
    username: ['', Validators.required],
    password: ['', Validators.required],
    code: [''],
  });

  protected tryDemo(username: string, password: string): void {
    this.form.patchValue({ username, password, code: '' });
    this.submit();
  }

  protected submit(): void {
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    const { username, password, code } = this.form.getRawValue();
    if (this.needsCode() && !code.trim()) {
      this.error.set('Enter the code from your authenticator app.');
      return;
    }
    this.busy.set(true);
    this.error.set(null);
    this.auth.adminLogin(username, password, code.trim() || undefined).subscribe({
      next: () => this.router.navigateByUrl(safeReturnUrl(this.returnUrl(), '/admin')),
      error: (err) => {
        this.busy.set(false);
        if (fieldErrors(err)['code'] === 'required') {
          // Right password; this admin uses two-step sign-in. Ask for the code.
          this.needsCode.set(true);
          this.error.set(null);
          setTimeout(() => document.getElementById('code')?.focus());
          return;
        }
        this.error.set(errorMessage(err));
      },
    });
  }
}
