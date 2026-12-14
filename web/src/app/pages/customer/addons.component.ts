import { CurrencyPipe, DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { errorMessage, fieldErrors } from '../../core/http-error';
import { AddonPack, Addons } from '../../core/models';
import { AccountService } from '../../core/services/account.service';
import { ToastService } from '../../core/services/toast.service';
import {
  CardFieldsComponent,
  buildCardForm,
  cardDetails,
} from '../../shared/card-fields.component';
import { applyServerErrors } from '../../shared/field-error.component';
import { formatAmount } from './usage-meters.component';

/** Data add-ons: one-off top-ups for the pack in use, used once its own data runs out. */
@Component({
  selector: 'app-addons',
  imports: [ReactiveFormsModule, RouterLink, CurrencyPipe, DatePipe, CardFieldsComponent],
  template: `
    <div class="container page">
      <a routerLink="/dashboard" class="small">← Back to dashboard</a>
      <h1>Data add-ons</h1>
      <p class="muted lead">
        Add data to the pack you're using. It lasts until the pack ends and is used only once the
        pack's own data (today's, on a daily pack) runs out.
      </p>
      @if (error(); as e) {
        <p class="alert error">{{ e }}</p>
      } @else if (addons(); as a) {
        @if (!a.can_top_up) {
          <p class="alert info">
            You need an active pack with a set amount of data to add more.
            <a routerLink="/plans">Choose a plan</a>
          </p>
        }
        <div class="packs" role="radiogroup" aria-label="Add-on packs">
          @for (p of a.packs; track p.id) {
            <button
              type="button"
              role="radio"
              class="card pack"
              [class.chosen]="chosen()?.id === p.id"
              [attr.aria-checked]="chosen()?.id === p.id"
              [disabled]="!a.can_top_up"
              (click)="chosen.set(p)"
            >
              <span class="size">{{ size(p.data_mb) }}</span>
              <span class="price">{{
                p.price | currency: 'INR' : 'symbol' : '1.0-0' : 'en-IN'
              }}</span>
              <span class="muted small">{{ perGb(p) }}/GB</span>
            </button>
          }
        </div>

        @if (chosen(); as p) {
          <form class="card pay" [formGroup]="form" (ngSubmit)="buy()" novalidate>
            <h2>Pay for {{ p.name }}</h2>
            <app-card-fields [form]="form" />
            @if (payError(); as e) {
              <p class="alert error" role="alert">{{ e }}</p>
            }
            <button type="submit" class="btn block" [disabled]="paying()">
              {{
                paying()
                  ? 'Processing…'
                  : 'Pay ' + (p.price | currency: 'INR' : 'symbol' : '1.0-0' : 'en-IN')
              }}
            </button>
          </form>
        }

        <section class="card" aria-labelledby="bought-h">
          <h2 id="bought-h">Your add-ons</h2>
          @if (a.purchases.length) {
            <div class="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Add-on</th>
                    <th class="num">Amount</th>
                    <th>Bought</th>
                    <th>Invoice</th>
                  </tr>
                </thead>
                <tbody>
                  @for (b of a.purchases; track b.id) {
                    <tr>
                      <td>{{ b.name }}</td>
                      <td class="num">
                        {{ b.amount | currency: 'INR' : 'symbol' : '1.0-0' : 'en-IN' }}
                      </td>
                      <td>{{ b.created_at | date: 'd MMM y' }}</td>
                      <td class="mono">{{ b.invoice_no }}</td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          } @else {
            <p class="muted">You haven't bought any add-ons yet.</p>
          }
        </section>
      } @else {
        <p class="muted">Loading add-ons…</p>
      }
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  styles: `
    .lead {
      max-width: 60ch;
    }
    .packs {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 1rem;
      margin: 1rem 0;
    }
    .pack {
      display: grid;
      gap: 0.25rem;
      text-align: left;
      font: inherit;
      color: inherit;
      cursor: pointer;
    }
    .pack:disabled {
      cursor: not-allowed;
      opacity: 0.6;
    }
    .pack.chosen {
      border-color: var(--primary);
      box-shadow: 0 0 0 2px var(--primary);
    }
    .size {
      font-size: 1.4rem;
      font-weight: 800;
    }
    .price {
      font-weight: 700;
    }
    .pay {
      max-width: 34rem;
      margin-bottom: 1rem;
    }
  `,
})
export class AddonsComponent {
  private readonly account = inject(AccountService);
  private readonly toast = inject(ToastService);
  protected readonly addons = signal<Addons | null>(null);
  protected readonly error = signal<string | null>(null);
  protected readonly chosen = signal<AddonPack | null>(null);
  protected readonly paying = signal(false);
  protected readonly payError = signal<string | null>(null);
  protected readonly form = buildCardForm(inject(NonNullableFormBuilder));

  ngOnInit(): void {
    this.load();
  }

  protected size(mb: number): string {
    return formatAmount(mb, 'MB');
  }

  protected perGb(p: AddonPack): string {
    return '₹' + ((p.price * 1024) / p.data_mb).toFixed(1).replace(/\.0$/, '');
  }

  protected buy(): void {
    const pack = this.chosen();
    if (!pack) return;
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    this.paying.set(true);
    this.payError.set(null);
    this.account.buyAddon(pack.id, cardDetails(this.form)).subscribe({
      next: (bought) => {
        this.paying.set(false);
        this.chosen.set(null);
        this.form.reset();
        this.toast.show(`${bought.name} added. A receipt was sent by e-mail and SMS.`);
        this.load();
      },
      error: (err) => {
        this.paying.set(false);
        applyServerErrors(this.form, fieldErrors(err));
        this.payError.set(errorMessage(err));
      },
    });
  }

  private load(): void {
    this.account.addons().subscribe({
      next: (a) => this.addons.set(a),
      error: (err) => this.error.set(errorMessage(err)),
    });
  }
}
