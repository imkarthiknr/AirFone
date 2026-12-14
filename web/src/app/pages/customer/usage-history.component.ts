import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { errorMessage } from '../../core/http-error';
import { UsageDay } from '../../core/models';
import { AccountService } from '../../core/services/account.service';
import { formatAmount } from './usage-meters.component';

type Kind = 'data_mb' | 'call_min' | 'sms';

const KINDS: { key: Kind; label: string; unit: string }[] = [
  { key: 'data_mb', label: 'Data', unit: 'MB' },
  { key: 'call_min', label: 'Calls', unit: 'min' },
  { key: 'sms', label: 'SMS', unit: 'SMS' },
];

// Chart geometry, in SVG user units.
const W = 640;
const H = 220;
const PAD = { top: 12, right: 8, bottom: 26, left: 52 };
const PLOT_W = W - PAD.left - PAD.right;
const PLOT_H = H - PAD.top - PAD.bottom;

/** A round axis maximum (1, 2 or 5 × 10ⁿ steps) with four gridlines. */
export function niceMax(value: number): { max: number; step: number } {
  if (value <= 0) return { max: 4, step: 1 };
  const rough = value / 4;
  const mag = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= rough)!;
  return { max: step * 4, step };
}

/** A bar whose top corners are rounded (4px) and whose base sits square on the axis. */
export function barPath(x: number, y: number, w: number, base: number): string {
  const h = base - y;
  if (h <= 0) return '';
  const r = Math.min(4, w / 2, h);
  return (
    `M${x},${base}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}` +
    `Q${x + w},${y} ${x + w},${y + r}V${base}Z`
  );
}

/** The customer's own day-by-day usage: one bar per day, one measure at a time. */
@Component({
  selector: 'app-usage-history',
  imports: [RouterLink, DatePipe],
  template: `
    <div class="container page">
      <a routerLink="/dashboard" class="small">← Back to dashboard</a>
      <div class="page-head">
        <div>
          <h1>Usage history</h1>
          <p class="muted">Your own use each day. On a family plan, this is yours only.</p>
        </div>
        <div class="seg" role="group" aria-label="Period">
          @for (d of [7, 30]; track d) {
            <button
              type="button"
              class="btn ghost small"
              [attr.aria-pressed]="days() === d"
              (click)="setDays(d)"
            >
              {{ d }} days
            </button>
          }
        </div>
      </div>

      @if (error(); as e) {
        <p class="alert error">{{ e }}</p>
      } @else if (history(); as h) {
        <section class="card" aria-labelledby="chart-h">
          <div class="seg tabs" role="tablist" aria-label="Measure">
            @for (k of kinds; track k.key) {
              <button
                type="button"
                role="tab"
                class="btn ghost small"
                [attr.aria-selected]="kind().key === k.key"
                (click)="kind.set(k); hovered.set(null)"
              >
                {{ k.label }}
              </button>
            }
          </div>
          <h2 id="chart-h" class="sr-only">{{ kind().label }} per day</h2>
          <div class="stats">
            <div>
              <div class="label muted small">Total</div>
              <div class="value">{{ fmt(total()) }}</div>
            </div>
            <div>
              <div class="label muted small">Daily average</div>
              <div class="value">{{ fmt(average()) }}</div>
            </div>
            <div>
              <div class="label muted small">Busiest day</div>
              <div class="value">
                @if (peak(); as p) {
                  {{ p.day | date: 'd MMM' }}
                } @else {
                  —
                }
              </div>
            </div>
          </div>

          <div class="chart" (mouseleave)="hovered.set(null)">
            @let i = hovered();
            @if (i !== null) {
              <div class="tip" role="status" [style.left.%]="tipLeft(i)">
                <b>{{ h[i].day | date: 'EEE d MMM' }}</b> · {{ fmt(h[i][kind().key]) }}
              </div>
            }
            <svg
              [attr.viewBox]="'0 0 ' + w + ' ' + h_"
              role="img"
              [attr.aria-label]="kind().label + ' per day for the last ' + days() + ' days'"
            >
              @for (t of ticks(); track t) {
                <line
                  class="grid"
                  [attr.x1]="pad.left"
                  [attr.x2]="w - pad.right"
                  [attr.y1]="y(t)"
                  [attr.y2]="y(t)"
                />
                <text class="axis" [attr.x]="pad.left - 8" [attr.y]="y(t) + 4" text-anchor="end">
                  {{ fmt(t) }}
                </text>
              }
              @for (d of h; track d.day; let i = $index) {
                <path
                  class="bar"
                  [class.dim]="hovered() !== null && hovered() !== i"
                  [attr.d]="bar(d, i)"
                />
                <rect
                  class="hit"
                  [attr.x]="pad.left + i * slot()"
                  [attr.y]="pad.top"
                  [attr.width]="slot()"
                  [attr.height]="plotH"
                  tabindex="0"
                  [attr.aria-label]="(d.day | date: 'd MMM') + ': ' + fmt(d[kind().key])"
                  (mouseenter)="hovered.set(i)"
                  (focus)="hovered.set(i)"
                  (blur)="hovered.set(null)"
                />
              }
              <line
                class="baseline"
                [attr.x1]="pad.left"
                [attr.x2]="w - pad.right"
                [attr.y1]="base"
                [attr.y2]="base"
              />
              @for (i of xLabels(); track i) {
                <text
                  class="axis"
                  [attr.x]="pad.left + (i + 0.5) * slot()"
                  [attr.y]="h_ - 8"
                  text-anchor="middle"
                >
                  {{ h[i].day | date: 'd MMM' }}
                </text>
              }
            </svg>
          </div>

          <details>
            <summary class="small">Show as a table</summary>
            <div class="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Day</th>
                    <th class="num">Data</th>
                    <th class="num">Calls</th>
                    <th class="num">SMS</th>
                  </tr>
                </thead>
                <tbody>
                  @for (d of h; track d.day) {
                    <tr>
                      <td>{{ d.day | date: 'EEE d MMM' }}</td>
                      <td class="num">{{ amount(d.data_mb, 'MB') }}</td>
                      <td class="num">{{ amount(d.call_min, 'min') }}</td>
                      <td class="num">{{ amount(d.sms, 'SMS') }}</td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          </details>
        </section>
      } @else {
        <p class="muted">Loading usage…</p>
      }
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  styles: `
    .seg {
      display: flex;
      gap: 0.4rem;
    }
    .seg [aria-pressed='true'],
    .seg [aria-selected='true'] {
      background: var(--primary-soft);
      border-color: var(--primary);
      color: var(--primary-strong);
    }
    .tabs {
      margin-bottom: 1rem;
    }
    .stats {
      display: flex;
      flex-wrap: wrap;
      gap: 2rem;
      margin-bottom: 0.75rem;
    }
    .stats .value {
      font-size: 1.25rem;
      font-weight: 700;
      font-variant-numeric: tabular-nums;
    }
    .chart {
      position: relative;
      padding-top: 2rem;
    }
    svg {
      width: 100%;
      height: auto;
      display: block;
    }
    .grid {
      stroke: var(--border);
      stroke-width: 1;
    }
    .baseline {
      stroke: var(--muted);
      stroke-width: 1;
    }
    .axis {
      fill: var(--muted);
      font-size: 11px;
      font-variant-numeric: tabular-nums;
    }
    .bar {
      fill: var(--primary);
      transition: opacity 0.15s;
    }
    .bar.dim {
      opacity: 0.45;
    }
    .hit {
      fill: transparent;
      outline: none;
    }
    .hit:focus-visible {
      stroke: var(--text);
      stroke-width: 1;
    }
    .tip {
      position: absolute;
      top: 0;
      transform: translateX(-50%);
      white-space: nowrap;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      box-shadow: var(--shadow);
      padding: 0.25rem 0.6rem;
      font-size: 0.85rem;
      pointer-events: none;
    }
    details {
      margin-top: 1rem;
    }
    .sr-only {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip: rect(0 0 0 0);
    }
  `,
})
export class UsageHistoryComponent {
  private readonly account = inject(AccountService);
  protected readonly kinds = KINDS;
  protected readonly w = W;
  protected readonly h_ = H;
  protected readonly pad = PAD;
  protected readonly plotH = PLOT_H;
  protected readonly base = PAD.top + PLOT_H;

  protected readonly days = signal(30);
  protected readonly kind = signal(KINDS[0]);
  protected readonly history = signal<UsageDay[] | null>(null);
  protected readonly error = signal<string | null>(null);
  protected readonly hovered = signal<number | null>(null);

  private readonly values = computed(() => (this.history() ?? []).map((d) => d[this.kind().key]));
  protected readonly total = computed(() => this.values().reduce((a, b) => a + b, 0));
  protected readonly average = computed(() =>
    this.values().length ? Math.round(this.total() / this.values().length) : 0,
  );
  protected readonly peak = computed(() => {
    const h = this.history() ?? [];
    const best = Math.max(0, ...this.values());
    return best ? h[this.values().indexOf(best)] : null;
  });
  private readonly scale = computed(() => niceMax(Math.max(0, ...this.values())));
  protected readonly ticks = computed(() => {
    const { max, step } = this.scale();
    return Array.from({ length: Math.round(max / step) + 1 }, (_, i) => i * step);
  });
  protected readonly slot = computed(() => PLOT_W / Math.max(1, this.values().length));
  /** First, middle and last day, so the axis stays readable on a phone. */
  protected readonly xLabels = computed(() => {
    const n = this.values().length;
    return n ? [...new Set([0, Math.floor((n - 1) / 2), n - 1])] : [];
  });

  ngOnInit(): void {
    this.load();
  }

  protected setDays(d: number): void {
    if (d === this.days()) return;
    this.days.set(d);
    this.hovered.set(null);
    this.load();
  }

  protected y(value: number): number {
    return this.base - (value / this.scale().max) * PLOT_H;
  }

  protected bar(d: UsageDay, i: number): string {
    const slot = this.slot();
    const gap = Math.max(2, slot * 0.25);
    return barPath(
      PAD.left + i * slot + gap / 2,
      this.y(d[this.kind().key]),
      slot - gap,
      this.base,
    );
  }

  protected tipLeft(i: number): number {
    const center = PAD.left + (i + 0.5) * this.slot();
    return Math.min(88, Math.max(12, (center / W) * 100));
  }

  protected fmt(value: number): string {
    return formatAmount(value, this.kind().unit);
  }

  protected amount(value: number, unit: string): string {
    return formatAmount(value, unit);
  }

  private load(): void {
    this.history.set(null);
    this.account.usageHistory(this.days()).subscribe({
      next: (h) => this.history.set(h),
      error: (err) => this.error.set(errorMessage(err)),
    });
  }
}
