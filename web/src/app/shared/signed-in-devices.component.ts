import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { Observable } from 'rxjs';
import { errorMessage } from '../core/http-error';
import { SignedInSession } from '../core/models';
import { SessionsService } from '../core/services/sessions.service';
import { ToastService } from '../core/services/toast.service';

/** "Where you're signed in": every device with a live session, and a way to end them. */
@Component({
  selector: 'app-signed-in-devices',
  imports: [DatePipe],
  template: `
    <section class="card">
      <h2>Where you're signed in</h2>
      <p class="muted small">
        Sessions stay signed in for a while so you don't have to log in every visit. Sign out any
        device you don't recognise. Changing your password signs out the others too.
      </p>
      @if (error(); as e) {
        <p class="alert error" role="alert">{{ e }}</p>
      }
      <ul>
        @for (s of sessions(); track s.id) {
          <li>
            <div>
              <strong>{{ s.device }}</strong>
              @if (s.current) {
                <span class="badge active">This device</span>
              }
              <div class="muted small">
                Last active {{ s.last_used_at | date: 'd MMM, h:mm a' }} · signed in
                {{ s.created_at | date: 'd MMM y' }}
                @if (s.ip) {
                  · {{ s.ip }}
                }
              </div>
            </div>
            @if (!s.current) {
              <button
                type="button"
                class="btn ghost small"
                [disabled]="busy()"
                (click)="end(s)"
                [attr.aria-label]="'Sign out ' + s.device"
              >
                Sign out
              </button>
            }
          </li>
        } @empty {
          <li class="muted">Loading…</li>
        }
      </ul>
      @if (others() > 0) {
        <button type="button" class="btn secondary" [disabled]="busy()" (click)="endOthers()">
          Sign out all other devices
        </button>
      }
    </section>
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  styles: `
    ul {
      list-style: none;
      margin: 0 0 1rem;
      padding: 0;
      display: grid;
      gap: 0.75rem;
    }
    li {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 1rem;
    }
    .badge {
      margin-left: 0.4rem;
    }
  `,
})
export class SignedInDevicesComponent implements OnInit {
  private readonly api = inject(SessionsService);
  private readonly toast = inject(ToastService);
  protected readonly sessions = signal<SignedInSession[]>([]);
  protected readonly others = signal(0);
  protected readonly busy = signal(false);
  protected readonly error = signal<string | null>(null);

  ngOnInit(): void {
    this.load();
  }

  private load(): void {
    this.api.list().subscribe({
      next: (list) => {
        this.sessions.set(list);
        this.others.set(list.filter((s) => !s.current).length);
      },
      error: (err) => this.error.set(errorMessage(err)),
    });
  }

  protected end(s: SignedInSession): void {
    this.run(this.api.end(s.id), `Signed out ${s.device}.`);
  }

  protected endOthers(): void {
    this.run(this.api.endOthers(), 'Signed out of all other devices.');
  }

  private run(call: Observable<unknown>, done: string): void {
    this.busy.set(true);
    this.error.set(null);
    call.subscribe({
      next: () => {
        this.busy.set(false);
        this.toast.show(done);
        this.load();
      },
      error: (err) => {
        this.busy.set(false);
        this.error.set(errorMessage(err));
      },
    });
  }
}
