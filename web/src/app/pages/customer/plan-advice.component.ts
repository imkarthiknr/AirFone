import { CurrencyPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { catchError, map, of } from 'rxjs';
import { MyRecommendation } from '../../core/models';
import { AccountService } from '../../core/services/account.service';

/** "Best plan for you": the cheapest plan that covers the last 30 days of usage. */
@Component({
  selector: 'app-plan-advice',
  imports: [RouterLink, CurrencyPipe],
  template: `
    <section class="card advice" aria-labelledby="advice-h">
      <h2 id="advice-h">Best plan for you</h2>
      @if (advice(); as a) {
        @if (a.recommendation; as r) {
          @if (isCurrent()) {
            <p>
              <b>{{ r.plan.name }}</b
              >, your current plan, is already the best fit for how you use your number.
            </p>
          } @else {
            <p class="pick">
              <b>{{ r.plan.name }}</b>
              <span class="muted"
                >{{ r.plan.price | currency: 'INR' : 'symbol' : '1.0-0' : 'en-IN' }} /
                {{ r.plan.validity_days }} days</span
              >
            </p>
            @if (saving() > 0) {
              <p class="save">
                About {{ saving() | currency: 'INR' : 'symbol' : '1.0-0' : 'en-IN' }} a month less
                than {{ a.current_plan_name }}.
              </p>
            }
          }
          <ul class="small">
            @for (reason of r.reasons; track reason) {
              <li>{{ reason }}</li>
            }
          </ul>
          <p class="muted small">Based on {{ a.days_of_history }} days of your usage.</p>
          @if (!isCurrent()) {
            <a class="btn small" [routerLink]="['/recharge', r.plan.id]">Switch at next recharge</a>
          }
        } @else {
          <p class="muted">
            Once you've used your number for a few days, we'll suggest the cheapest plan that covers
            you.
          </p>
        }
      } @else {
        <p class="muted">Working out your best plan…</p>
      }
    </section>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    .advice h2 {
      margin-top: 0;
    }
    .pick {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 0.5rem;
      margin: 0 0 0.25rem;
      font-size: 1.15rem;
    }
    .save {
      margin: 0 0 0.5rem;
      color: var(--success);
      font-weight: 700;
    }
    ul {
      margin: 0.25rem 0 0.5rem;
      padding-left: 1.1rem;
    }
  `,
})
export class PlanAdviceComponent {
  protected readonly advice = toSignal(
    inject(AccountService)
      .recommendation()
      .pipe(
        map((a): MyRecommendation | null => a),
        catchError(() =>
          of<MyRecommendation>({
            days_of_history: 0,
            recommendation: null,
            current_plan_name: null,
            current_monthly_cost: null,
          }),
        ),
      ),
    { initialValue: null },
  );

  protected readonly isCurrent = computed(() => {
    const a = this.advice();
    return !!a?.recommendation && a.recommendation.plan.name === a.current_plan_name;
  });

  protected readonly saving = computed(() => {
    const a = this.advice();
    if (!a?.recommendation || a.current_monthly_cost === null) return 0;
    return a.current_monthly_cost - a.recommendation.monthly_cost;
  });
}
