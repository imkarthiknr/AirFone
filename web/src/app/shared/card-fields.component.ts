import { ChangeDetectionStrategy, Component, input, signal } from '@angular/core';
import {
  FormControl,
  FormGroup,
  NonNullableFormBuilder,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { CardDetails } from '../core/models';
import { FieldErrorComponent } from './field-error.component';
import { cardBrand, cardNumberValidator, digitsOnly, notExpired } from './validators';

export type CardForm = FormGroup<{
  cardholder_name: FormControl<string>;
  number: FormControl<string>;
  exp_month: FormControl<string>;
  exp_year: FormControl<string>;
  cvv: FormControl<string>;
}>;

/** The card form used wherever a customer pays (recharges and add-ons). */
export function buildCardForm(fb: NonNullableFormBuilder): CardForm {
  return fb.group(
    {
      cardholder_name: ['', [Validators.required, Validators.minLength(2)]],
      number: ['', [Validators.required, cardNumberValidator]],
      exp_month: ['', Validators.required],
      exp_year: ['', Validators.required],
      cvv: ['', [Validators.required, Validators.pattern(/^\d{3,4}$/)]],
    },
    { validators: notExpired },
  );
}

/** What the API takes: digits only, numbers as numbers. */
export function cardDetails(form: CardForm): CardDetails {
  const v = form.getRawValue();
  return {
    cardholder_name: v.cardholder_name,
    number: digitsOnly(v.number),
    exp_month: Number(v.exp_month),
    exp_year: Number(v.exp_year),
    cvv: v.cvv,
  };
}

const MONTHS = Array.from({ length: 12 }, (_, i) => ({
  value: String(i + 1),
  label:
    new Date(2000, i, 1).toLocaleString('en', { month: 'short' }) +
    ` (${String(i + 1).padStart(2, '0')})`,
}));

/** Card fields with live grouping and brand detection. Cards are checked by the mock gateway. */
@Component({
  selector: 'app-card-fields',
  imports: [ReactiveFormsModule, FieldErrorComponent],
  template: `
    <ng-container [formGroup]="form()">
      <p class="alert info small">
        Demo gateway: use <b class="mono">4242 4242 4242 4242</b> to succeed or
        <b class="mono">4000 0000 0000 0002</b> to see a decline. Any future expiry, any CVV.
      </p>
      <div class="field">
        <label for="cardholder">Name on card</label>
        <input id="cardholder" formControlName="cardholder_name" autocomplete="cc-name" />
        <app-field-error [control]="form().controls.cardholder_name" />
      </div>
      <div class="field">
        <label for="number"
          >Card number
          @if (brand()) {
            <span class="badge">{{ brand() }}</span>
          }
        </label>
        <input
          id="number"
          formControlName="number"
          inputmode="numeric"
          autocomplete="cc-number"
          placeholder="1234 5678 9012 3456"
          (input)="formatNumber()"
        />
        <app-field-error [control]="form().controls.number" />
      </div>
      <div class="grid-3">
        <div class="field">
          <label for="exp_month">Exp. month</label>
          <select id="exp_month" formControlName="exp_month" autocomplete="cc-exp-month">
            <option value="">Month</option>
            @for (m of months; track m.value) {
              <option [value]="m.value">{{ m.label }}</option>
            }
          </select>
          <app-field-error [control]="form().controls.exp_month" />
        </div>
        <div class="field">
          <label for="exp_year">Exp. year</label>
          <select id="exp_year" formControlName="exp_year" autocomplete="cc-exp-year">
            <option value="">Year</option>
            @for (y of years; track y) {
              <option [value]="y">{{ y }}</option>
            }
          </select>
          <app-field-error [control]="form().controls.exp_year" />
        </div>
        <div class="field">
          <label for="cvv">CVV</label>
          <input
            id="cvv"
            formControlName="cvv"
            inputmode="numeric"
            autocomplete="cc-csc"
            type="password"
            maxlength="4"
          />
          <app-field-error [control]="form().controls.cvv" patternMessage="3 or 4 digits." />
        </div>
      </div>
      @if (form().hasError('expired') && form().controls.exp_year.touched) {
        <p class="field-error" role="alert">This card has expired.</p>
      }
    </ng-container>
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
})
export class CardFieldsComponent {
  readonly form = input.required<CardForm>();
  protected readonly brand = signal('');
  protected readonly months = MONTHS;
  protected readonly years = Array.from({ length: 12 }, (_, i) =>
    String(new Date().getFullYear() + i),
  );

  protected formatNumber(): void {
    const c = this.form().controls.number;
    const digits = digitsOnly(c.value).slice(0, 19);
    const grouped = digits.replace(/(\d{4})(?=\d)/g, '$1 ');
    if (grouped !== c.value) c.setValue(grouped, { emitEvent: false });
    this.brand.set(cardBrand(digits));
  }
}
