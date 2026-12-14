import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { errorMessage, fieldErrors } from '../../core/http-error';
import { Family, FamilyMember } from '../../core/models';
import { AccountService } from '../../core/services/account.service';
import { ToastService } from '../../core/services/toast.service';
import { FieldErrorComponent, applyServerErrors } from '../../shared/field-error.component';
import { formatAmount } from './usage-meters.component';

/**
 * Family plans: a postpaid owner shares one pack with other AirFone postpaid numbers. The owner
 * invites by mobile number; the invitee accepts here and from then on uses the owner's pack.
 */
@Component({
  selector: 'app-family',
  imports: [ReactiveFormsModule, RouterLink, DatePipe, FieldErrorComponent],
  template: `
    <div class="container page">
      <a routerLink="/dashboard" class="small">← Back to dashboard</a>
      <h1>Family plan</h1>
      @if (error(); as e) {
        <p class="alert error">{{ e }}</p>
      } @else if (family(); as f) {
        @switch (f.role) {
          @case ('invited') {
            <section class="card invite" aria-labelledby="invite-h">
              <h2 id="invite-h">{{ f.owner_name }} invited you to their family plan</h2>
              <p>
                Accept to use {{ f.owner_name }}'s {{ f.plan_name ?? 'family' }} pack for your data,
                calls and SMS. {{ f.owner_name }} pays for it and can see how much data you use.
                Your own auto-renew turns off, and you can leave at any time.
              </p>
              @if (!f.pack_active) {
                <p class="alert info">Their family pack isn't active right now.</p>
              }
              <div class="actions">
                <button
                  type="button"
                  class="btn"
                  [disabled]="busy() || !f.pack_active"
                  (click)="answer(true)"
                >
                  Accept invite
                </button>
                <button type="button" class="btn ghost" [disabled]="busy()" (click)="answer(false)">
                  Decline
                </button>
              </div>
            </section>
          }
          @case ('member') {
            <section class="card" aria-labelledby="member-h">
              <h2 id="member-h">You share {{ f.owner_name }}'s {{ f.plan_name ?? 'pack' }}</h2>
              @if (f.pack_active) {
                <p>
                  Your data, calls and SMS come from {{ f.owner_name }}'s pack, and they pay for it.
                  See what's left on your <a routerLink="/dashboard">dashboard</a>.
                </p>
              } @else {
                <p class="alert info">
                  {{ f.owner_name }}'s family pack has ended. Until they renew it, recharge your own
                  number or leave the family.
                </p>
              }
              <button type="button" class="btn ghost" [disabled]="busy()" (click)="leave()">
                Leave family
              </button>
            </section>
          }
          @case ('owner') {
            <section class="card" aria-labelledby="owner-h">
              <div class="head">
                <h2 id="owner-h">{{ f.plan_name }}</h2>
                <span class="muted">{{ joined(f) }} of {{ f.slots }} places used</span>
              </div>
              @if (!f.pack_active) {
                <p class="alert info">
                  Your current pack isn't a family plan, so nobody can share it right now.
                  <a routerLink="/plans/postpaid">Recharge with a Family plan</a>
                </p>
              }
              <div class="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Name</th>
                      <th>Number</th>
                      <th>Status</th>
                      <th class="num">Data this pack</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    @for (m of f.members; track m.id) {
                      <tr>
                        <td>{{ m.name }}</td>
                        <td class="mono">{{ m.mobile_no }}</td>
                        <td>
                          @switch (m.status) {
                            @case ('owner') {
                              <span class="badge">You</span>
                            }
                            @case ('active') {
                              <span class="badge active">Sharing</span>
                              @if (m.joined_at) {
                                <span class="muted small">
                                  since {{ m.joined_at | date: 'd MMM' }}</span
                                >
                              }
                            }
                            @default {
                              <span class="badge open">Invited</span>
                            }
                          }
                        </td>
                        <td class="num">{{ data(m) }}</td>
                        <td>
                          @if (m.status !== 'owner') {
                            <button
                              type="button"
                              class="btn ghost small"
                              [disabled]="busy()"
                              (click)="remove(m)"
                            >
                              {{ m.status === 'active' ? 'Remove' : 'Withdraw invite' }}
                            </button>
                          }
                        </td>
                      </tr>
                    }
                  </tbody>
                </table>
              </div>
            </section>
            @if (f.pack_active && f.members.length - 1 < f.slots) {
              <form class="card invite-form" [formGroup]="form" (ngSubmit)="invite()" novalidate>
                <h2>Invite someone</h2>
                <p class="muted small">
                  They need an active AirFone postpaid number that isn't in another family. They'll
                  get an SMS and accept from their own account.
                </p>
                <div class="field">
                  <label for="invite-mobile">Mobile number</label>
                  <input
                    id="invite-mobile"
                    formControlName="mobile_no"
                    inputmode="numeric"
                    maxlength="10"
                    autocomplete="off"
                  />
                  <app-field-error
                    [control]="form.controls.mobile_no"
                    patternMessage="Enter a 10-digit mobile number."
                  />
                </div>
                <button type="submit" class="btn" [disabled]="busy()">Send invite</button>
              </form>
            }
          }
          @default {
            <section class="card" aria-labelledby="none-h">
              <h2 id="none-h">Share one pack with your family</h2>
              <p>
                Family 699 and Family 999 are postpaid plans you can share with up to 2 or 3 more
                AirFone postpaid numbers. You pay one bill, everyone uses the same data, and you can
                see who used how much.
              </p>
              <a class="btn" routerLink="/plans/postpaid">See Family plans</a>
            </section>
          }
        }
      } @else {
        <p class="muted">Loading…</p>
      }
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  styles: `
    .card {
      margin-top: 1rem;
      max-width: 52rem;
    }
    .head {
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 1rem;
    }
    .actions {
      display: flex;
      gap: 0.75rem;
    }
    .invite-form {
      max-width: 28rem;
    }
  `,
})
export class FamilyComponent {
  private readonly account = inject(AccountService);
  private readonly toast = inject(ToastService);
  protected readonly family = signal<Family | null>(null);
  protected readonly error = signal<string | null>(null);
  protected readonly busy = signal(false);
  protected readonly form = inject(NonNullableFormBuilder).group({
    mobile_no: ['', [Validators.required, Validators.pattern(/^[6-9]\d{9}$/)]],
  });

  ngOnInit(): void {
    this.account.family().subscribe({
      next: (f) => this.family.set(f),
      error: (err) => this.error.set(errorMessage(err)),
    });
  }

  protected joined(f: Family): number {
    return f.members.filter((m) => m.status !== 'owner').length;
  }

  protected data(m: FamilyMember): string {
    return m.status === 'invited' ? '—' : formatAmount(m.data_used_mb, 'MB');
  }

  protected invite(): void {
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    const mobile = this.form.getRawValue().mobile_no;
    this.run(this.account.inviteToFamily(mobile), `Invite sent to ${mobile}.`, () => {
      this.form.reset();
    });
  }

  protected answer(accept: boolean): void {
    this.run(
      this.account.answerFamilyInvite(accept),
      accept ? 'You joined the family plan.' : 'Invite declined.',
    );
  }

  protected leave(): void {
    this.run(this.account.leaveFamily(), 'You left the family plan.');
  }

  protected remove(m: FamilyMember): void {
    const done = m.status === 'active' ? `${m.name} was removed.` : 'Invite withdrawn.';
    this.run(this.account.removeFamilyMember(m.id), done);
  }

  private run(call: ReturnType<AccountService['family']>, done: string, after?: () => void) {
    this.busy.set(true);
    call.subscribe({
      next: (f) => {
        this.busy.set(false);
        this.family.set(f);
        this.toast.show(done);
        after?.();
      },
      error: (err) => {
        this.busy.set(false);
        applyServerErrors(this.form, fieldErrors(err));
        this.toast.show(errorMessage(err), 'error');
      },
    });
  }
}
