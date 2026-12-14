import { Component, computed, inject, input, signal, ChangeDetectionStrategy } from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { AuthService } from '../../core/auth/auth.service';
import { safeReturnUrl } from '../../core/auth/guards';
import { errorMessage } from '../../core/http-error';
import { DemoAccount } from '../../core/models';
import { MetaService } from '../../core/services/meta.service';
import { FieldErrorComponent } from '../../shared/field-error.component';

@Component({
  selector: 'app-login',
  imports: [ReactiveFormsModule, RouterLink, FieldErrorComponent],
  template: `
    <div class="container page">
      <form class="card narrow" [formGroup]="form" (ngSubmit)="submit()" novalidate>
        <h1>Log in</h1>
        <p class="muted">Use your AirFone mobile number.</p>
        <div class="field">
          <label for="mobile">Mobile number</label>
          <input
            id="mobile"
            formControlName="mobile_no"
            inputmode="numeric"
            autocomplete="username"
            placeholder="10-digit number"
          />
          <app-field-error
            [control]="form.controls.mobile_no"
            patternMessage="Enter your 10-digit AirFone number."
          />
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
        <a routerLink="/forgot-password" class="small">Forgot password?</a>
        @if (error(); as e) {
          <p class="alert error" role="alert">{{ e }}</p>
        }
        <div class="actions">
          <button type="submit" class="btn block" [disabled]="busy()">
            {{ busy() ? 'Signing in…' : 'Log in' }}
          </button>
        </div>
        @if (demoAccounts().length) {
          <section class="demo" aria-labelledby="demo-h">
            <h2 id="demo-h">Try a demo account</h2>
            <p class="muted small">
              One tap signs you in.
              {{
                meta.persistent()
                  ? 'Demo accounts reset every night.'
                  : 'Changes reset when the server restarts.'
              }}
            </p>
            <div class="demo-buttons">
              @for (a of demoAccounts(); track a.mobile_no) {
                <button
                  type="button"
                  class="btn secondary small"
                  [disabled]="busy()"
                  (click)="tryDemo(a)"
                >
                  {{ a.label }}
                </button>
              }
            </div>
          </section>
        }
        <p class="muted small center">
          New to AirFone? <a routerLink="/register">Get a connection</a>
        </p>
      </form>
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  styles: `
    .center {
      text-align: center;
      margin-top: 1rem;
    }
    .demo {
      margin-top: 1.25rem;
      padding-top: 1rem;
      border-top: 1px solid var(--border);
    }
    .demo h2 {
      font-size: 1rem;
      margin: 0 0 0.25rem;
    }
    .demo-buttons {
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
      margin-top: 0.6rem;
    }
  `,
})
export class LoginComponent {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);
  /** Query params bound via withComponentInputBinding. */
  readonly returnUrl = input<string | undefined>(undefined);
  readonly mobile = input<string | undefined>(undefined);

  protected readonly meta = inject(MetaService);
  protected readonly demoAccounts = computed(() => this.meta.meta()?.demo_accounts ?? []);
  protected readonly busy = signal(false);
  protected readonly error = signal<string | null>(null);
  protected readonly form = inject(NonNullableFormBuilder).group({
    mobile_no: ['', [Validators.required, Validators.pattern(/^[6-9]\d{9}$/)]],
    password: ['', Validators.required],
  });

  ngOnInit(): void {
    if (this.mobile()) this.form.controls.mobile_no.setValue(this.mobile()!);
  }

  protected tryDemo(account: DemoAccount): void {
    this.form.setValue({ mobile_no: account.mobile_no, password: account.password });
    this.submit();
  }

  protected submit(): void {
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    const { mobile_no, password } = this.form.getRawValue();
    this.busy.set(true);
    this.error.set(null);
    this.auth.login(mobile_no, password).subscribe({
      next: () => this.router.navigateByUrl(safeReturnUrl(this.returnUrl(), '/dashboard')),
      error: (err) => {
        this.busy.set(false);
        this.error.set(errorMessage(err));
      },
    });
  }
}
