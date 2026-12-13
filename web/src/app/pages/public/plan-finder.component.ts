import { CurrencyPipe, TitleCasePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { NonNullableFormBuilder, ReactiveFormsModule } from '@angular/forms';
import { errorMessage } from '../../core/http-error';
import { PLAN_CATEGORIES, PlanCategory, Recommendation } from '../../core/models';
import { PlansService } from '../../core/services/plans.service';
import { PlanCardComponent } from '../../shared/plan-card.component';

/** "Find my plan": a few questions about daily use, answered with the cheapest plan that fits. */
@Component({
  selector: 'app-plan-finder',
  imports: [ReactiveFormsModule, PlanCardComponent, CurrencyPipe, TitleCasePipe],
  template: `
    <section class="card finder" aria-labelledby="finder-h">
      <h2 id="finder-h">Find my plan</h2>
      <form [formGroup]="form" (ngSubmit)="find()" class="questions">
        <div class="field">
          <label for="f-category">Connection</label>
          <select id="f-category" formControlName="category">
            @for (c of categories; track c) {
              <option [value]="c">{{ c | titlecase }}</option>
            }
          </select>
        </div>
        <div class="field">
          <label for="f-data"
            >Data a day: <b>{{ form.controls.data_gb_per_day.value }} GB</b></label
          >
          <input
            id="f-data"
            type="range"
            min="0"
            [max]="maxData()"
            [step]="isBroadband() ? 5 : 0.5"
            formControlName="data_gb_per_day"
          />
        </div>
        @if (!isBroadband()) {
          <div class="field">
            <label for="f-calls">Call minutes a day</label>
            <input
              id="f-calls"
              type="number"
              min="0"
              max="1440"
              inputmode="numeric"
              formControlName="calls_min_per_day"
            />
          </div>
          <div class="field">
            <label for="f-sms">SMS a day</label>
            <input
              id="f-sms"
              type="number"
              min="0"
              max="1000"
              inputmode="numeric"
              formControlName="sms_per_day"
            />
          </div>
        }
        <button type="submit" class="btn" [disabled]="busy()">
          {{ busy() ? 'Finding…' : 'Show my plan' }}
        </button>
      </form>

      @if (error(); as e) {
        <p class="alert error" role="alert">{{ e }}</p>
      }
      @if (result(); as r) {
        <div class="result" aria-live="polite">
          <div class="card-slot"><app-plan-card [plan]="r.plan" /></div>
          <div>
            <h3>
              {{ r.fits ? 'Your best plan: ' + r.plan.name : 'Closest plan: ' + r.plan.name }}
            </h3>
            <ul>
              @for (reason of r.reasons; track reason) {
                <li>{{ reason }}</li>
              }
            </ul>
            <p class="muted small">
              About {{ r.monthly_cost | currency: 'INR' : 'symbol' : '1.0-0' : 'en-IN' }} a month.
              Data needs include 20% headroom.
            </p>
            @if (r.alternatives.length) {
              <p class="small">
                Also fits:
                @for (alt of r.alternatives; track alt.id; let last = $last) {
                  {{ alt.name }} ({{ alt.price | currency: 'INR' : 'symbol' : '1.0-0' : 'en-IN' }})
                  @if (!last) {
                    ·
                  }
                }
              </p>
            }
          </div>
        </div>
      }
    </section>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    .finder {
      margin-bottom: 1.5rem;
    }
    .finder h2 {
      margin-top: 0;
    }
    .questions {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(10rem, 1fr));
      gap: 0.75rem 1rem;
      align-items: end;
    }
    .questions .field {
      margin: 0;
    }
    .result {
      display: grid;
      grid-template-columns: minmax(14rem, 18rem) 1fr;
      gap: 1.25rem;
      margin-top: 1.25rem;
      padding-top: 1.25rem;
      border-top: 1px solid var(--border);
    }
    .result h3 {
      margin-top: 0;
    }
    .result ul {
      padding-left: 1.1rem;
    }
    @media (max-width: 700px) {
      .result {
        grid-template-columns: 1fr;
      }
    }
  `,
})
export class PlanFinderComponent {
  private readonly plans = inject(PlansService);
  /** Category to start with (the page's, or the customer's connection). */
  readonly category = input<PlanCategory>('prepaid');
  protected readonly categories = PLAN_CATEGORIES;
  protected readonly busy = signal(false);
  protected readonly error = signal<string | null>(null);
  protected readonly result = signal<Recommendation | null>(null);

  protected readonly form = inject(NonNullableFormBuilder).group({
    category: 'prepaid' as PlanCategory,
    data_gb_per_day: 1.5,
    calls_min_per_day: 30,
    sms_per_day: 5,
  });
  private readonly chosen = toSignal(this.form.controls.category.valueChanges, {
    initialValue: this.form.controls.category.value,
  });
  protected readonly isBroadband = computed(() => this.chosen() === 'broadband');
  protected readonly maxData = computed(() => (this.isBroadband() ? 100 : 5));

  constructor() {
    effect(() => this.form.controls.category.setValue(this.category()));
    effect(() => {
      // Keep the slider in range when switching between mobile and broadband.
      const broadband = this.isBroadband();
      this.form.controls.data_gb_per_day.setValue(broadband ? 15 : 1.5);
      this.result.set(null);
    });
  }

  protected find(): void {
    const v = this.form.getRawValue();
    const broadband = v.category === 'broadband';
    this.busy.set(true);
    this.error.set(null);
    this.plans
      .recommend(v.category, {
        data_gb_per_day: Number(v.data_gb_per_day),
        calls_min_per_day: broadband ? 0 : Math.max(0, Number(v.calls_min_per_day) || 0),
        sms_per_day: broadband ? 0 : Math.max(0, Number(v.sms_per_day) || 0),
      })
      .subscribe({
        next: (r) => {
          this.busy.set(false);
          this.result.set(r);
        },
        error: (err) => {
          this.busy.set(false);
          this.error.set(errorMessage(err));
        },
      });
  }
}
