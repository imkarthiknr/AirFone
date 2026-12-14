import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { Observable } from 'rxjs';
import { errorMessage } from '../../core/http-error';
import { AdminProfile, TwoStepSetup } from '../../core/models';
import { AdminService } from '../../core/services/admin.service';
import { MetaService } from '../../core/services/meta.service';
import { ToastService } from '../../core/services/toast.service';

/** Turn two-step sign-in (a code from an authenticator app) on or off for this admin. */
@Component({
  selector: 'app-two-step',
  imports: [ReactiveFormsModule],
  template: `
    <section class="card">
      <h2>Two-step sign-in</h2>
      @if (codes(); as list) {
        <p class="alert success" role="status">Two-step sign-in is on.</p>
        <p>
          Save these recovery codes somewhere safe, like a password manager. Each one signs you in
          once if you lose your phone. They won't be shown again.
        </p>
        <ul class="codes mono">
          @for (c of list; track c) {
            <li>{{ c }}</li>
          }
        </ul>
        <button type="button" class="btn secondary" (click)="copy(list)">Copy codes</button>
        <button type="button" class="btn ghost" (click)="codes.set(null)">I've saved them</button>
      } @else if (profile().totp_enabled) {
        <p>
          On. Signing in asks for a code from your authenticator app.
          <span class="muted">{{ profile().recovery_codes_left }} recovery codes left.</span>
        </p>
        <form [formGroup]="off" (ngSubmit)="disable()" novalidate>
          <div class="field">
            <label for="off-password">Password</label>
            <input
              id="off-password"
              type="password"
              formControlName="password"
              autocomplete="current-password"
            />
          </div>
          <div class="field">
            <label for="off-code">Authenticator or recovery code</label>
            <input id="off-code" formControlName="code" autocomplete="one-time-code" />
          </div>
          <button type="submit" class="btn danger" [disabled]="busy()">
            Turn off two-step sign-in
          </button>
        </form>
      } @else if (setup(); as s) {
        <ol>
          <li>Open an authenticator app, such as Google Authenticator or 1Password.</li>
          <li>Scan this QR code, or type the key in by hand.</li>
          <li>Enter the 6-digit code it shows.</li>
        </ol>
        <img [src]="s.qr_code" width="200" height="200" alt="QR code for your authenticator app" />
        <p class="small">
          Key: <code class="mono">{{ spaced(s.secret) }}</code>
        </p>
        <form [formGroup]="on" (ngSubmit)="confirm()" novalidate>
          <div class="field">
            <label for="on-code">Code from the app</label>
            <input
              id="on-code"
              formControlName="code"
              inputmode="numeric"
              autocomplete="one-time-code"
              placeholder="123456"
            />
          </div>
          <button type="submit" class="btn" [disabled]="busy()">Turn on</button>
          <button type="button" class="btn ghost" (click)="setup.set(null)">Cancel</button>
        </form>
      } @else {
        <p>
          Off. Turn it on so that a stolen password alone can't open the admin console. Other
          devices will be signed out.
        </p>
        @if (isDemo()) {
          <p class="muted small">Not available for the shared demo admin.</p>
        }
        <button type="button" class="btn" [disabled]="busy() || isDemo()" (click)="start()">
          Set up two-step sign-in
        </button>
      }
      @if (error(); as e) {
        <p class="alert error" role="alert">{{ e }}</p>
      }
    </section>
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  styles: `
    img {
      display: block;
      margin: 0.5rem 0;
      image-rendering: pixelated;
      background: #fff;
      border-radius: 8px;
    }
    .codes {
      display: grid;
      grid-template-columns: repeat(2, max-content);
      gap: 0.3rem 1.5rem;
      padding-left: 1.2rem;
    }
    button + button {
      margin-left: 0.5rem;
    }
  `,
})
export class TwoStepComponent {
  private readonly admin = inject(AdminService);
  private readonly toast = inject(ToastService);
  private readonly meta = inject(MetaService);
  private readonly fb = inject(NonNullableFormBuilder);
  readonly profile = input.required<AdminProfile>();
  readonly changed = output<void>();
  protected readonly setup = signal<TwoStepSetup | null>(null);
  protected readonly codes = signal<string[] | null>(null);
  protected readonly busy = signal(false);
  protected readonly error = signal<string | null>(null);
  protected readonly isDemo = computed(() => !!this.meta.meta()?.demo_mode);
  protected readonly on = this.fb.group({ code: ['', Validators.required] });
  protected readonly off = this.fb.group({
    password: ['', Validators.required],
    code: ['', Validators.required],
  });

  protected spaced(secret: string): string {
    return secret.replace(/(.{4})/g, '$1 ').trim();
  }

  protected start(): void {
    this.call(this.admin.startTwoStep(), (s) => this.setup.set(s));
  }

  protected confirm(): void {
    if (this.on.invalid) return;
    this.call(this.admin.confirmTwoStep(this.on.getRawValue().code.trim()), (r) => {
      this.setup.set(null);
      this.on.reset();
      this.codes.set(r.recovery_codes);
      this.changed.emit();
    });
  }

  protected disable(): void {
    if (this.off.invalid) return;
    const { password, code } = this.off.getRawValue();
    this.call(this.admin.disableTwoStep(password, code.trim()), () => {
      this.off.reset();
      this.toast.show('Two-step sign-in is off.');
      this.changed.emit();
    });
  }

  protected copy(list: string[]): void {
    navigator.clipboard?.writeText(list.join('\n')).then(
      () => this.toast.show('Recovery codes copied.'),
      () => undefined,
    );
  }

  private call<T>(obs: Observable<T>, done: (value: T) => void): void {
    this.busy.set(true);
    this.error.set(null);
    obs.subscribe({
      next: (v) => {
        this.busy.set(false);
        done(v);
      },
      error: (err) => {
        this.busy.set(false);
        this.error.set(errorMessage(err));
      },
    });
  }
}
