import { CurrencyPipe } from '@angular/common';
import { Component, computed, inject, input, signal, ChangeDetectionStrategy } from '@angular/core';
import { toObservable, toSignal } from '@angular/core/rxjs-interop';
import { NonNullableFormBuilder, ReactiveFormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { catchError, map, of, switchMap } from 'rxjs';
import { errorMessage, fieldErrors } from '../../core/http-error';
import { AccountSummary, Plan } from '../../core/models';
import { AccountService } from '../../core/services/account.service';
import { PlansService } from '../../core/services/plans.service';
import { ToastService } from '../../core/services/toast.service';
import {
  CardFieldsComponent,
  buildCardForm,
  cardDetails,
} from '../../shared/card-fields.component';
import { applyServerErrors } from '../../shared/field-error.component';

/**
 * Recharge: the original Bill (confirm number + amount) and Payment (card) pages in one flow.
 * Cards are validated client-side and by the API's mock gateway; nothing card-related is stored
 * except brand and last four digits.
 */
@Component({
  selector: 'app-recharge',
  imports: [ReactiveFormsModule, RouterLink, CurrencyPipe, CardFieldsComponent],
  template: `
    <div class="container page">
      <a routerLink="/plans" class="small">← Back to plans</a>
      <h1>Recharge</h1>
      @if (loadError(); as e) {
        <p class="alert error">{{ e }}</p>
      } @else if (plan(); as p) {
        <div class="layout">
          <section class="card summary" aria-labelledby="order">
            <h2 id="order">Order summary</h2>
            <dl>
              <div>
                <dt>Mobile number</dt>
                <dd class="mono">{{ account()?.customer?.mobile_no ?? '…' }}</dd>
              </div>
              <div>
                <dt>Plan</dt>
                <dd>
                  {{ p.name }} <span class="badge {{ p.category }}">{{ p.category }}</span>
                </dd>
              </div>
              <div>
                <dt>Benefits</dt>
                <dd>{{ benefits() }}</dd>
              </div>
              <div>
                <dt>Validity</dt>
                <dd>{{ p.validity_days }} days</dd>
              </div>
              <div class="total">
                <dt>Amount</dt>
                <dd>{{ p.price | currency: 'INR' : 'symbol' : '1.0-0' : 'en-IN' }}</dd>
              </div>
            </dl>
            @if (mismatch()) {
              <p class="alert error" role="alert">
                Your connection is {{ account()!.customer.connection_type }}. Pick a
                <a [routerLink]="['/plans', account()!.customer.connection_type]"
                  >{{ account()!.customer.connection_type }} plan</a
                >.
              </p>
            }
          </section>

          <form class="card" [formGroup]="form" (ngSubmit)="pay()" novalidate>
            <h2>Payment</h2>
            <app-card-fields [form]="form.controls.card" />
            <label class="renew">
              <input type="checkbox" formControlName="auto_renew" />
              <span>
                Renew automatically with this card the day before the pack ends. You can turn this
                off any time from your dashboard.
              </span>
            </label>
            @if (error(); as e) {
              <p class="alert error" role="alert">{{ e }}</p>
            }
            <button type="submit" class="btn block" [disabled]="paying() || mismatch()">
              {{
                paying()
                  ? 'Processing…'
                  : 'Pay ' + (p.price | currency: 'INR' : 'symbol' : '1.0-0' : 'en-IN')
              }}
            </button>
            <p class="muted small secure">
              🔒 Card details are sent once for authorisation and never stored.
            </p>
          </form>
        </div>
      } @else {
        <p class="muted">Loading plan…</p>
      }
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  styles: `
    .layout {
      display: grid;
      grid-template-columns: 1fr 1.25fr;
      gap: 1rem;
      align-items: start;
      margin-top: 1rem;
    }
    dl {
      display: grid;
      gap: 0.6rem;
      margin: 0;
    }
    dl div {
      display: flex;
      justify-content: space-between;
      gap: 1rem;
    }
    dt {
      color: var(--muted);
    }
    dd {
      margin: 0;
      text-align: right;
      font-weight: 600;
    }
    .total {
      padding-top: 0.75rem;
      border-top: 1px solid var(--border);
      font-size: 1.2rem;
    }
    .renew {
      display: flex;
      gap: 0.6rem;
      align-items: start;
      margin: 0.25rem 0 1rem;
      font-size: 0.92rem;
      cursor: pointer;
    }
    .renew input {
      margin-top: 0.2rem;
    }
    .secure {
      text-align: center;
      margin-top: 0.75rem;
    }
    @media (max-width: 860px) {
      .layout {
        grid-template-columns: 1fr;
      }
    }
  `,
})
export class RechargeComponent {
  private readonly plans = inject(PlansService);
  private readonly accountService = inject(AccountService);
  private readonly router = inject(Router);
  private readonly toast = inject(ToastService);

  /** Route param `planId`. */
  readonly planId = input.required<string>();

  protected readonly loadError = signal<string | null>(null);
  protected readonly plan = toSignal(
    toObservable(this.planId).pipe(
      switchMap((id) =>
        this.plans.get(Number(id)).pipe(
          catchError((err) => {
            this.loadError.set(errorMessage(err));
            return of(null);
          }),
        ),
      ),
    ),
    { initialValue: null as Plan | null },
  );
  protected readonly account = toSignal(
    this.accountService.summary().pipe(catchError(() => of(null))),
    { initialValue: null as AccountSummary | null },
  );
  protected readonly mismatch = computed(() => {
    const p = this.plan();
    const a = this.account();
    return !!p && !!a && p.category !== a.customer.connection_type;
  });
  protected readonly benefits = computed(() => {
    const p = this.plan();
    if (!p) return '';
    return p.speed
      ? `${p.speed}, ${p.data}, ${p.post_fup_speed} after FUP`
      : [p.data + ' data', p.calls && `${p.calls} calls`, p.sms && `${p.sms} SMS`]
          .filter(Boolean)
          .join(', ');
  });

  protected readonly paying = signal(false);
  protected readonly error = signal<string | null>(null);
  private readonly fb = inject(NonNullableFormBuilder);
  protected readonly form = this.fb.group({
    card: buildCardForm(this.fb),
    auto_renew: [false],
  });

  protected pay(): void {
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    this.paying.set(true);
    this.error.set(null);
    this.accountService
      .recharge(
        this.plan()!.id,
        cardDetails(this.form.controls.card),
        this.form.getRawValue().auto_renew,
      )
      .subscribe({
        next: (bill) => {
          this.toast.show('Recharge successful! A receipt was sent by e-mail and SMS.');
          this.router.navigate(['/recharge/success', bill.id]);
        },
        error: (err) => {
          this.paying.set(false);
          applyServerErrors(this.form.controls.card, fieldErrors(err));
          this.error.set(errorMessage(err));
        },
      });
  }
}
