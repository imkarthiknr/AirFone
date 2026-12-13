import { TitleCasePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  inject,
  input,
  signal,
  viewChild,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { RouterLink, RouterLinkActive } from '@angular/router';
import { catchError, map, of, startWith } from 'rxjs';
import { AuthService } from '../../core/auth/auth.service';
import { errorMessage } from '../../core/http-error';
import { PLAN_CATEGORIES, Plan, PlanCategory } from '../../core/models';
import { PlansService } from '../../core/services/plans.service';
import { PlanCardComponent } from '../../shared/plan-card.component';
import { PlanCompareComponent } from './plan-compare.component';
import { PlanFinderComponent } from './plan-finder.component';

/** Most plans a visitor can compare side by side. */
export const MAX_COMPARE = 3;

type State = { plans: Plan[]; loading: boolean; error: string | null };

/** /plans and /plans/:category (the original Plans, Prepaid, Postpaid and Broadband pages). */
@Component({
  selector: 'app-plans',
  imports: [
    RouterLink,
    RouterLinkActive,
    PlanCardComponent,
    PlanCompareComponent,
    PlanFinderComponent,
    TitleCasePipe,
  ],
  template: `
    <div class="container page">
      <div class="page-head">
        <div>
          <h1>{{ title() }}</h1>
          <p class="muted">{{ subtitle() }}</p>
        </div>
        <button
          type="button"
          class="btn secondary"
          (click)="finderOpen.set(!finderOpen())"
          [attr.aria-expanded]="finderOpen()"
        >
          {{ finderOpen() ? 'Hide plan finder' : 'Find my plan' }}
        </button>
      </div>
      @if (finderOpen()) {
        <app-plan-finder [category]="finderCategory()" />
      }
      <nav class="tabs" aria-label="Plan categories">
        <a routerLink="/plans" routerLinkActive="active" [routerLinkActiveOptions]="{ exact: true }"
          >All</a
        >
        @for (c of categories; track c) {
          <a [routerLink]="['/plans', c]" routerLinkActive="active">{{ c | titlecase }}</a>
        }
      </nav>

      @if (auth.isCustomer()) {
        <p class="alert info small">
          You can recharge plans that match your connection type. Pick a plan to continue.
        </p>
      }
      @if (state().error; as e) {
        <p class="alert error">{{ e }}</p>
      } @else if (state().loading) {
        <p class="muted">Loading plans…</p>
      } @else {
        @for (group of groups(); track group.category) {
          <section class="group" [attr.aria-labelledby]="'h-' + group.category">
            @if (!category()) {
              <h2 [id]="'h-' + group.category">{{ group.category | titlecase }}</h2>
            }
            <div class="grid-3">
              @for (p of group.plans; track p.id) {
                <app-plan-card
                  [plan]="p"
                  [comparable]="true"
                  [compared]="compareIds().includes(p.id)"
                  [compareDisabled]="compareIds().length >= maxCompare"
                  (compareChange)="toggleCompare(p.id, $event)"
                />
              }
            </div>
          </section>
        }
      }

      @if (comparing().length) {
        <div class="compare-bar" role="region" aria-label="Plans to compare">
          <span class="small">
            <b>{{ comparing().length }}/{{ maxCompare }}</b>
            @for (p of comparing(); track p.id; let last = $last) {
              {{ p.name }}{{ last ? '' : ',' }}
            }
          </span>
          <span class="bar-actions">
            <button type="button" class="btn ghost small" (click)="compareIds.set([])">
              Clear
            </button>
            <button
              type="button"
              class="btn small"
              [disabled]="comparing().length < 2"
              (click)="openCompare()"
            >
              {{ comparing().length < 2 ? 'Pick one more' : 'Compare' }}
            </button>
          </span>
        </div>
      }
      <dialog #compareDialog class="compare-dialog" aria-labelledby="compare-h">
        <div class="dialog-head">
          <h2 id="compare-h">Compare plans</h2>
          <button type="button" class="btn ghost small" (click)="compareDialog.close()">
            Close
          </button>
        </div>
        @if (compareOpen()) {
          <app-plan-compare [plans]="comparing()" />
        }
      </dialog>
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  styles: `
    .group {
      margin-bottom: 2.25rem;
    }
    .group h2 {
      margin-bottom: 0.9rem;
    }
    .compare-bar {
      position: sticky;
      bottom: 1rem;
      z-index: 4;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 0.75rem;
      padding: 0.75rem 1rem;
      background: var(--surface);
      border: 1px solid var(--primary);
      border-radius: var(--radius);
      box-shadow: var(--shadow);
    }
    .bar-actions {
      display: flex;
      gap: 0.5rem;
    }
    .compare-dialog {
      width: min(56rem, calc(100vw - 2rem));
      padding: 1.25rem;
      border: 1px solid var(--border);
      border-radius: var(--radius);
      background: var(--surface);
      color: var(--text);
    }
    .compare-dialog::backdrop {
      background: rgb(16 24 40 / 45%);
    }
    .dialog-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 0.75rem;
    }
    .dialog-head h2 {
      margin: 0;
    }
  `,
})
export class PlansComponent {
  protected readonly auth = inject(AuthService);
  /** Route param (component input binding); undefined on /plans. */
  readonly category = input<PlanCategory | undefined>(undefined);
  protected readonly categories = PLAN_CATEGORIES;
  protected readonly maxCompare = MAX_COMPARE;
  protected readonly finderOpen = signal(false);
  protected readonly compareIds = signal<number[]>([]);
  protected readonly compareOpen = signal(false);
  private readonly dialog = viewChild<ElementRef<HTMLDialogElement>>('compareDialog');

  protected readonly state = toSignal(
    inject(PlansService)
      .all()
      .pipe(
        map((plans): State => ({ plans, loading: false, error: null })),
        startWith<State>({ plans: [], loading: true, error: null }),
        catchError((err) => of<State>({ plans: [], loading: false, error: errorMessage(err) })),
      ),
    { requireSync: true },
  );

  /** The finder starts on this page's category. */
  protected readonly finderCategory = computed<PlanCategory>(() => this.category() ?? 'prepaid');

  /** Ticked plans, in the order they were ticked. */
  protected readonly comparing = computed(() => {
    const plans = this.state().plans;
    return this.compareIds()
      .map((id) => plans.find((p) => p.id === id))
      .filter((p): p is Plan => !!p);
  });

  protected toggleCompare(id: number, on: boolean): void {
    this.compareIds.update((ids) =>
      on
        ? ids.includes(id) || ids.length >= MAX_COMPARE
          ? ids
          : [...ids, id]
        : ids.filter((x) => x !== id),
    );
  }

  protected openCompare(): void {
    const el = this.dialog()?.nativeElement;
    if (!el) return;
    this.compareOpen.set(true);
    el.addEventListener('close', () => this.compareOpen.set(false), { once: true });
    if (typeof el.showModal === 'function') el.showModal();
    else el.setAttribute('open', '');
  }

  protected readonly groups = computed(() => {
    const cats = this.category() ? [this.category()!] : this.categories;
    return cats.map((c) => ({
      category: c,
      plans: this.state().plans.filter((p) => p.category === c),
    }));
  });

  protected readonly title = computed(() => {
    switch (this.category()) {
      case 'prepaid':
        return 'Prepaid plans';
      case 'postpaid':
        return 'Postpaid plans';
      case 'broadband':
        return 'Broadband plans';
      default:
        return 'All plans';
    }
  });

  protected readonly subtitle = computed(() => {
    switch (this.category()) {
      case 'prepaid':
        return 'Unlimited calls with daily data. Recharge only when you need to.';
      case 'postpaid':
        return 'Monthly and annual plans billed to your number.';
      case 'broadband':
        return 'Fiber to your home with generous monthly data.';
      default:
        return 'Prepaid, postpaid and fiber broadband, all in one place.';
    }
  });
}
