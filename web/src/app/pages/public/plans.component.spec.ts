import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter, withComponentInputBinding } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { PlansComponent } from './plans.component';

const mk = (id: number, category: string, price: number) => ({
  id,
  category,
  name: `P${id}`,
  price,
  validity_days: 28,
  data: '1GB/day',
  calls: 'Unlimited',
  sms: null,
  speed: category === 'broadband' ? '150 Mbps' : null,
  post_fup_speed: null,
  is_popular: false,
  cost_per_day: +(price / 28).toFixed(2),
  data_gb_per_day: 1,
  data_gb_total: 28,
});

describe('PlansComponent', () => {
  let http: HttpTestingController;
  let harness: RouterTestingHarness;
  const settle = async () => {
    harness.detectChanges();
    await harness.fixture.whenStable();
  };
  const setup = async () => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(
          [
            { path: 'plans', component: PlansComponent },
            { path: 'plans/:category', component: PlansComponent },
          ],
          withComponentInputBinding(),
        ),
      ],
    });
    http = TestBed.inject(HttpTestingController);
    harness = await RouterTestingHarness.create();
  };

  it('compares up to three ticked plans, marking the best value', async () => {
    await setup();
    await harness.navigateByUrl('/plans/prepaid', PlansComponent);
    http
      .expectOne('/api/v1/plans')
      .flush([
        mk(1, 'prepaid', 99),
        mk(2, 'prepaid', 199),
        mk(3, 'prepaid', 299),
        mk(4, 'prepaid', 399),
      ]);
    await settle();
    const el = harness.routeNativeElement!;
    const boxes = () => [...el.querySelectorAll<HTMLInputElement>('app-plan-card input')];
    expect(boxes().length).toBe(4);

    boxes()[0].click();
    await settle();
    expect(el.querySelector('.compare-bar')?.textContent).toContain('Pick one more');

    boxes()[1].click();
    boxes()[2].click();
    await settle();
    expect(el.querySelector('.compare-bar')?.textContent).toContain('3/3');
    expect(boxes()[3].disabled).toBe(true);

    const compare = [...el.querySelectorAll<HTMLButtonElement>('.compare-bar button')].find(
      (b) => b.textContent?.trim() === 'Compare',
    )!;
    compare.click();
    await settle();
    const table = el.querySelector('dialog table')!;
    expect([...table.querySelectorAll('thead th')].map((t) => t.textContent?.trim())).toEqual([
      '',
      'P1 prepaid',
      'P2 prepaid',
      'P3 prepaid',
    ]);
    // P1 is cheapest, so its price and cost-per-day cells are marked best.
    const priceRow = [...table.querySelectorAll('tbody tr')][0];
    expect(priceRow.querySelectorAll('td')[0].classList).toContain('best');
    http.verify();
  });

  it('finds the best plan from daily usage', async () => {
    await setup();
    await harness.navigateByUrl('/plans/prepaid', PlansComponent);
    http.expectOne('/api/v1/plans').flush([mk(1, 'prepaid', 99)]);
    await settle();
    const el = harness.routeNativeElement!;
    [...el.querySelectorAll<HTMLButtonElement>('button')]
      .find((b) => b.textContent?.includes('Find my plan'))!
      .click();
    await settle();
    el.querySelector<HTMLFormElement>('app-plan-finder form')!.dispatchEvent(new Event('submit'));
    const req = http.expectOne((r) => r.url === '/api/v1/plans/recommend');
    expect(req.request.params.get('category')).toBe('prepaid');
    expect(req.request.params.get('data_gb_per_day')).toBe('1.5');
    req.flush({
      plan: mk(1, 'prepaid', 99),
      fits: true,
      reasons: ['Lowest cost that covers you.'],
      monthly_cost: 106,
      alternatives: [],
      need: { data_gb_per_day: 1.5, call_min_per_day: 30, sms_per_day: 5 },
    });
    await settle();
    expect(el.querySelector('app-plan-finder')?.textContent).toContain('Your best plan: P1');
    http.verify();
  });

  it('groups all plans, and filters by the :category route param', async () => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(
          [
            { path: 'plans', component: PlansComponent },
            { path: 'plans/:category', component: PlansComponent },
          ],
          withComponentInputBinding(),
        ),
      ],
    });
    const http = TestBed.inject(HttpTestingController);
    const harness = await RouterTestingHarness.create();

    await harness.navigateByUrl('/plans', PlansComponent);
    http
      .expectOne('/api/v1/plans')
      .flush([mk(1, 'prepaid', 99), mk(2, 'postpaid', 400), mk(3, 'broadband', 777)]);
    harness.detectChanges();
    await harness.fixture.whenStable();
    const el = harness.routeNativeElement!;
    expect(el.querySelectorAll('app-plan-card').length).toBe(3);
    expect([...el.querySelectorAll('section.group h2')].map((h) => h.textContent)).toEqual([
      'Prepaid',
      'Postpaid',
      'Broadband',
    ]);

    await harness.navigateByUrl('/plans/broadband', PlansComponent);
    harness.detectChanges();
    await harness.fixture.whenStable();
    const el2 = harness.routeNativeElement!;
    expect(el2.querySelector('h1')?.textContent).toContain('Broadband plans');
    expect(el2.querySelectorAll('app-plan-card').length).toBe(1);
    expect(el2.textContent).toContain('150 Mbps');
    http.verify();
  });
});
