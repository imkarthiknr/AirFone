import { CurrencyPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Plan } from '../../core/models';

interface Row {
  label: string;
  values: string[];
  /** Index of the column that wins this row, if any. */
  best: number | null;
}

function bestIndex(values: (number | null)[], better: 'low' | 'high'): number | null {
  const scored = values.map((v, i) => ({ v: v ?? (better === 'high' ? Infinity : -Infinity), i }));
  const sorted = [...scored].sort((a, b) => (better === 'low' ? a.v - b.v : b.v - a.v));
  if (sorted.length < 2 || sorted[0].v === sorted[1].v) return null;
  return sorted[0].i;
}

function gb(value: number | null, suffix = ''): string {
  return value === null ? 'Unlimited' : `${value} GB${suffix}`;
}

/** Side-by-side table of up to three plans, with the best value in each row marked. */
@Component({
  selector: 'app-plan-compare',
  imports: [RouterLink],
  template: `
    <div class="table-wrap">
      <table>
        <caption class="visually-hidden">
          Plan comparison
        </caption>
        <thead>
          <tr>
            <th scope="col"></th>
            @for (p of plans(); track p.id) {
              <th scope="col">
                {{ p.name }}
                <span class="badge {{ p.category }}">{{ p.category }}</span>
              </th>
            }
          </tr>
        </thead>
        <tbody>
          @for (row of rows(); track row.label) {
            <tr>
              <th scope="row">{{ row.label }}</th>
              @for (v of row.values; track $index) {
                <td [class.best]="row.best === $index">
                  {{ v }}
                  @if (row.best === $index) {
                    <span class="visually-hidden">(best)</span>
                  }
                </td>
              }
            </tr>
          }
          <tr>
            <th scope="row"></th>
            @for (p of plans(); track p.id) {
              <td>
                <a class="btn small" [routerLink]="['/recharge', p.id]">Recharge</a>
              </td>
            }
          </tr>
        </tbody>
      </table>
    </div>
    <p class="muted small">Green marks the best value in each row.</p>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: `
    table {
      width: 100%;
      border-collapse: collapse;
    }
    th,
    td {
      padding: 0.55rem 0.75rem;
      text-align: left;
      border-bottom: 1px solid var(--border);
      vertical-align: top;
    }
    thead th {
      font-size: 1rem;
    }
    tbody th {
      color: var(--muted);
      font-weight: 600;
      white-space: nowrap;
    }
    td.best {
      color: var(--success);
      font-weight: 700;
      background: var(--success-soft);
    }
    .badge {
      margin-left: 0.3rem;
    }
  `,
})
export class PlanCompareComponent {
  readonly plans = input.required<Plan[]>();
  private readonly inr = new CurrencyPipe('en-IN');

  protected readonly rows = computed<Row[]>(() => {
    const ps = this.plans();
    const money = (n: number, digits = '1.0-0') =>
      this.inr.transform(n, 'INR', 'symbol', digits, 'en-IN') ?? '';
    const rows: Row[] = [
      {
        label: 'Price',
        values: ps.map((p) => money(p.price)),
        best: bestIndex(
          ps.map((p) => p.price),
          'low',
        ),
      },
      { label: 'Validity', values: ps.map((p) => `${p.validity_days} days`), best: null },
      {
        label: 'Cost per day',
        values: ps.map((p) => money(p.cost_per_day, '1.2-2')),
        best: bestIndex(
          ps.map((p) => p.cost_per_day),
          'low',
        ),
      },
      {
        label: 'Data per day',
        values: ps.map((p) => gb(p.data_gb_per_day)),
        best: bestIndex(
          ps.map((p) => p.data_gb_per_day),
          'high',
        ),
      },
      {
        label: 'Total data',
        values: ps.map((p) => gb(p.data_gb_total)),
        best: bestIndex(
          ps.map((p) => p.data_gb_total),
          'high',
        ),
      },
    ];
    if (ps.some((p) => p.speed)) {
      rows.push({ label: 'Speed', values: ps.map((p) => p.speed ?? '—'), best: null });
      rows.push({
        label: 'After FUP',
        values: ps.map((p) => p.post_fup_speed ?? '—'),
        best: null,
      });
    }
    if (ps.some((p) => p.calls || p.sms)) {
      rows.push({ label: 'Calls', values: ps.map((p) => p.calls ?? '—'), best: null });
      rows.push({ label: 'SMS', values: ps.map((p) => p.sms ?? '—'), best: null });
    }
    return rows;
  });
}
