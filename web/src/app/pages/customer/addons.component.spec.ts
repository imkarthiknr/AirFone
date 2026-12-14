import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { AddonsComponent } from './addons.component';

const addons = (canTopUp: boolean, purchases: unknown[] = []) => ({
  packs: [
    { id: 1, name: '1GB add-on', data_mb: 1024, price: 19 },
    { id: 2, name: '6GB add-on', data_mb: 6144, price: 61 },
  ],
  can_top_up: canTopUp,
  purchases,
});

describe('AddonsComponent', () => {
  const setup = () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    const fixture = TestBed.createComponent(AddonsComponent);
    fixture.detectChanges();
    return {
      fixture,
      http: TestBed.inject(HttpTestingController),
      el: fixture.nativeElement as HTMLElement,
    };
  };
  const fill = (el: HTMLElement, id: string, value: string) => {
    const input = el.querySelector<HTMLInputElement | HTMLSelectElement>(`#${id}`)!;
    input.value = value;
    input.dispatchEvent(new Event(input.tagName === 'SELECT' ? 'change' : 'input'));
  };

  it('needs an active pack with set data', async () => {
    const { fixture, http, el } = setup();
    http.expectOne('/api/v1/me/addons').flush(addons(false));
    await fixture.whenStable();
    expect(el.textContent).toContain('You need an active pack');
    expect(el.querySelector<HTMLButtonElement>('[role=radio]')!.disabled).toBe(true);
    http.verify();
  });

  it('buys the chosen pack with the card and reloads the list', async () => {
    const { fixture, http, el } = setup();
    http.expectOne('/api/v1/me/addons').flush(addons(true));
    await fixture.whenStable();
    expect(el.textContent).toContain('₹19/GB');
    expect(el.textContent).toContain('6 GB');
    el.querySelectorAll<HTMLButtonElement>('[role=radio]')[0].click();
    await fixture.whenStable();
    expect(el.textContent).toContain('Pay for 1GB add-on');

    fill(el, 'cardholder', 'Asha Verma');
    fill(el, 'number', '4242 4242 4242 4242');
    fill(el, 'exp_month', '12');
    fill(el, 'exp_year', String(new Date().getFullYear() + 1));
    fill(el, 'cvv', '123');
    await fixture.whenStable();
    el.querySelector('form')!.dispatchEvent(new Event('submit'));
    const req = http.expectOne('/api/v1/me/addons');
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual({
      addon_id: 1,
      card: {
        cardholder_name: 'Asha Verma',
        number: '4242424242424242',
        exp_month: 12,
        exp_year: new Date().getFullYear() + 1,
        cvv: '123',
      },
    });
    req.flush({ id: 7, name: '1GB add-on' });
    const purchase = {
      id: 7,
      invoice_no: 'ADD2612ABCD',
      name: '1GB add-on',
      data_mb: 1024,
      amount: 19,
      created_at: '2026-12-14T10:00:00Z',
    };
    http.expectOne('/api/v1/me/addons').flush(addons(true, [purchase]));
    await fixture.whenStable();
    expect(el.textContent).toContain('ADD2612ABCD');
    expect(el.querySelector('form')).toBeNull();
    http.verify();
  });
});
