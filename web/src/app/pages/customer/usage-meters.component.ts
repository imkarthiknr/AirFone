import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { errorMessage } from '../../core/http-error';
import { Meter, Usage, UsageKind } from '../../core/models';
import { AccountService } from '../../core/services/account.service';
import { ToastService } from '../../core/services/toast.service';

/** Usage bursts a demo visitor can add, to watch the meters and alerts move. */
const BURSTS: { kind: UsageKind; amount: number; label: string }[] = [
  { kind: 'data', amount: 512, label: '+ 500 MB data' },
  { kind: 'calls', amount: 30, label: '+ 30 min calls' },
  { kind: 'sms', amount: 10, label: '+ 10 SMS' },
];

/** Formats an amount in a meter's unit, showing data in GB once it passes 1 GB. */
export function formatAmount(value: number, unit: string): string {
  if (unit === 'MB' && value >= 1024) {
    const gb = value / 1024;
    return `${gb >= 100 ? Math.round(gb) : gb.toFixed(1).replace(/\.0$/, '')} GB`;
  }
  return `${value} ${unit}`;
}

/** Data, calls and SMS used against the current pack, with 80% / 100% alerts. */
@Component({
  selector: 'app-usage-meters',
  imports: [RouterLink],
  template: `
    <section class="card usage" aria-labelledby="usage-h">
      <h2 id="usage-h">Usage</h2>
      @if (error(); as e) {
        <p class="alert error">{{ e }}</p>
      } @else if (usage(); as u) {
        @if (!u.bill) {
          <p class="muted">Recharge to start tracking your data, calls and SMS.</p>
        } @else {
          <ul class="meters">
            @for (m of u.meters; track m.kind + m.period) {
              <li>
                <div class="meter-head">
                  <span class="name">{{ m.label }}</span>
                  <span class="period muted small">{{ periodLabel(m) }}</span>
                  <span class="figures">{{ figures(m) }}</span>
                </div>
                @if (m.limit) {
                  <div
                    class="track"
                    role="progressbar"
                    [attr.aria-label]="m.label + ' used'"
                    aria-valuemin="0"
                    aria-valuemax="100"
                    [attr.aria-valuenow]="m.percent"
                  >
                    <span
                      class="fill"
                      [class.warn]="(m.percent ?? 0) >= 80"
                      [class.full]="(m.percent ?? 0) >= 100"
                      [style.width.%]="m.percent"
                    ></span>
                  </div>
                } @else {
                  <div class="track unlimited"><span class="fill"></span></div>
                }
              </li>
            }
          </ul>
          <p class="muted small">
            You get an SMS and e-mail at 80% and 100% of each allowance.
            <a routerLink="/addons">Add data</a> · <a routerLink="/usage">Usage history</a>
          </p>
          @if (u.can_simulate) {
            <div class="simulate">
              <span class="small">Demo: add usage</span>
              @for (b of bursts; track b.kind) {
                @if (included(u, b.kind)) {
                  <button
                    type="button"
                    class="btn ghost small"
                    [disabled]="busy()"
                    (click)="add(b.kind, b.amount)"
                  >
                    {{ b.label }}
                  </button>
                }
              }
            </div>
          }
        }
      } @else {
        <p class="muted">Loading usage…</p>
      }
    </section>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    .usage h2 {
      margin-top: 0;
    }
    .meters {
      list-style: none;
      margin: 0 0 0.75rem;
      padding: 0;
      display: grid;
      gap: 0.9rem;
    }
    .meter-head {
      display: flex;
      align-items: baseline;
      gap: 0.5rem;
      margin-bottom: 0.35rem;
    }
    .name {
      font-weight: 700;
    }
    .figures {
      margin-left: auto;
      font-weight: 600;
      font-variant-numeric: tabular-nums;
    }
    .track {
      height: 0.55rem;
      background: var(--surface-2);
      border-radius: 999px;
      overflow: hidden;
    }
    .fill {
      display: block;
      height: 100%;
      background: var(--primary);
      border-radius: inherit;
      transition: width 0.3s ease;
    }
    .fill.warn {
      background: var(--warning);
    }
    .fill.full {
      background: var(--danger);
    }
    .unlimited .fill {
      width: 100%;
      background: repeating-linear-gradient(
        45deg,
        var(--accent-soft),
        var(--accent-soft) 6px,
        var(--surface-2) 6px,
        var(--surface-2) 12px
      );
    }
    .simulate {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.5rem;
      padding-top: 0.75rem;
      border-top: 1px dashed var(--border);
    }
  `,
})
export class UsageMetersComponent {
  private readonly account = inject(AccountService);
  private readonly toast = inject(ToastService);
  protected readonly bursts = BURSTS;
  protected readonly usage = signal<Usage | null>(null);
  protected readonly error = signal<string | null>(null);
  protected readonly busy = signal(false);

  ngOnInit(): void {
    this.account.usage().subscribe({
      next: (u) => this.usage.set(u),
      error: (err) => this.error.set(errorMessage(err)),
    });
  }

  protected figures(m: Meter): string {
    if (m.limit === null) return `${formatAmount(m.used, m.unit)} · unlimited`;
    return `${formatAmount(m.used, m.unit)} of ${formatAmount(m.limit, m.unit)}`;
  }

  protected periodLabel(m: Meter): string {
    if (m.period === 'today') return 'today';
    return m.period === 'addon' ? 'until the pack ends' : 'this pack';
  }

  protected included(u: Usage, kind: UsageKind): boolean {
    return u.meters.some((m) => m.kind === kind);
  }

  protected add(kind: UsageKind, amount: number): void {
    this.busy.set(true);
    this.account.addUsage(kind, amount).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.usage.set(r);
        if (r.alerts.length) this.toast.show(r.alerts.join('. ') + '.', 'info', 6000);
      },
      error: (err) => {
        this.busy.set(false);
        this.toast.show(errorMessage(err), 'error');
      },
    });
  }
}
