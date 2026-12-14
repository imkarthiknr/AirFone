import { DatePipe, KeyValuePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { errorMessage } from '../../core/http-error';
import { AuditEvent, Page } from '../../core/models';
import { AdminService } from '../../core/services/admin.service';

/** Problem actions get a red badge so a burst of failures or a lock-out stands out. */
const WARNING_ACTIONS = new Set([
  'login_failed',
  'two_step_failed',
  'account_locked',
  'login_blocked',
  'rate_limited',
  'refresh_reuse_detected',
]);

/** The security audit log: sign-ins, failures, lock-outs, password and two-step changes. */
@Component({
  selector: 'app-admin-security-log',
  imports: [DatePipe, KeyValuePipe, FormsModule],
  template: `
    <div class="page-head">
      <div>
        <h1>Security log</h1>
        <p class="muted">
          Sign-ins, wrong passwords, lock-outs and password changes for every account, kept for 90
          days.
        </p>
      </div>
    </div>
    <form class="filters" (ngSubmit)="load(1)">
      <label>
        <span class="muted small">What</span>
        <select [(ngModel)]="action" name="action" (change)="load(1)">
          <option [ngValue]="null">Everything</option>
          @for (a of actions() | keyvalue; track a.key) {
            <option [ngValue]="a.key">{{ a.value }}</option>
          }
        </select>
      </label>
      <label>
        <span class="muted small">Account (mobile number or username)</span>
        <input [(ngModel)]="actor" name="actor" placeholder="e.g. 9000000001" />
      </label>
      <button type="submit" class="btn secondary">Filter</button>
    </form>
    @if (error(); as e) {
      <p class="alert error">{{ e }}</p>
    }
    @if (page(); as p) {
      <div class="card table-wrap">
        <table>
          <thead>
            <tr>
              <th>When</th>
              <th>What</th>
              <th>Account</th>
              <th>From</th>
            </tr>
          </thead>
          <tbody>
            @for (e of p.items; track e.id) {
              <tr>
                <td class="small">{{ e.created_at | date: 'd MMM, h:mm:ss a' }}</td>
                <td>
                  <span class="badge" [class.inactive]="warning(e)">{{ e.description }}</span>
                  @if (e.detail) {
                    <span class="muted small"> · {{ e.detail }}</span>
                  }
                </td>
                <td>
                  @if (e.actor_label) {
                    <span class="mono">{{ e.actor_label }}</span>
                    <span class="muted small"> ({{ e.actor_type }})</span>
                  } @else {
                    <span class="muted">Unknown account</span>
                  }
                </td>
                <td class="small">
                  {{ e.device || '—' }}
                  @if (e.ip) {
                    <span class="muted mono"> · {{ e.ip }}</span>
                  }
                </td>
              </tr>
            } @empty {
              <tr>
                <td colspan="4" class="empty">Nothing recorded yet.</td>
              </tr>
            }
          </tbody>
        </table>
        @if (p.pages > 1) {
          <nav class="pager">
            <button class="btn ghost small" [disabled]="p.page <= 1" (click)="load(p.page - 1)">
              ← Newer
            </button>
            <span class="muted">Page {{ p.page }} of {{ p.pages }}</span>
            <button
              class="btn ghost small"
              [disabled]="p.page >= p.pages"
              (click)="load(p.page + 1)"
            >
              Older →
            </button>
          </nav>
        }
      </div>
    }
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  styles: `
    .filters {
      display: flex;
      flex-wrap: wrap;
      gap: 0.75rem;
      align-items: end;
      margin-bottom: 1rem;
    }
    .filters label {
      display: grid;
      gap: 0.25rem;
    }
  `,
})
export class AdminSecurityLogComponent implements OnInit {
  private readonly admin = inject(AdminService);
  protected readonly page = signal<Page<AuditEvent> | null>(null);
  protected readonly actions = signal<Record<string, string>>({});
  protected readonly error = signal<string | null>(null);
  protected action: string | null = null;
  protected actor = '';

  ngOnInit(): void {
    this.admin.auditActions().subscribe((a) => this.actions.set(a));
    this.load(1);
  }

  protected warning(e: AuditEvent): boolean {
    return WARNING_ACTIONS.has(e.action);
  }

  protected load(n: number): void {
    this.error.set(null);
    this.admin.auditEvents({ action: this.action, actor: this.actor.trim(), page: n }).subscribe({
      next: (p) => this.page.set(p),
      error: (err) => this.error.set(errorMessage(err)),
    });
  }
}
