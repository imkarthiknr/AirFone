import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { ToastService } from '../../core/services/toast.service';
import { UsageMetersComponent, formatAmount } from './usage-meters.component';

const usage = (used: number, canSimulate: boolean) => ({
  bill: { id: 1 },
  can_simulate: canSimulate,
  meters: [
    {
      kind: 'data',
      label: 'Data',
      unit: 'MB',
      period: 'today',
      used,
      limit: 2048,
      percent: Math.min(100, Math.round((used * 100) / 2048)),
      pack_used: used,
    },
    {
      kind: 'calls',
      label: 'Calls',
      unit: 'min',
      period: 'pack',
      used: 40,
      limit: null,
      percent: null,
      pack_used: 40,
    },
  ],
});

describe('formatAmount', () => {
  it('shows data in GB past 1 GB', () => {
    expect(formatAmount(512, 'MB')).toBe('512 MB');
    expect(formatAmount(1536, 'MB')).toBe('1.5 GB');
    expect(formatAmount(2048, 'MB')).toBe('2 GB');
    expect(formatAmount(30, 'min')).toBe('30 min');
  });
});

describe('UsageMetersComponent', () => {
  const setup = () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    const fixture = TestBed.createComponent(UsageMetersComponent);
    fixture.detectChanges();
    return { fixture, http: TestBed.inject(HttpTestingController) };
  };

  it('draws a bar per allowance and hides the demo buttons off the demo server', async () => {
    const { fixture, http } = setup();
    http.expectOne('/api/v1/me/usage').flush(usage(1536, false));
    await fixture.whenStable();
    const el: HTMLElement = fixture.nativeElement;
    expect(el.textContent).toContain('1.5 GB of 2 GB');
    expect(el.textContent).toContain('40 min · unlimited');
    expect(el.querySelector('[role=progressbar]')?.getAttribute('aria-valuenow')).toBe('75');
    expect(el.querySelector('.simulate')).toBeNull();
    http.verify();
  });

  it('adds demo usage and shows the alerts it set off', async () => {
    const { fixture, http } = setup();
    http.expectOne('/api/v1/me/usage').flush(usage(1536, true));
    await fixture.whenStable();
    const el: HTMLElement = fixture.nativeElement;
    const buttons = [...el.querySelectorAll<HTMLButtonElement>('.simulate button')];
    expect(buttons.map((b) => b.textContent?.trim())).toEqual(['+ 500 MB data', '+ 30 min calls']);

    buttons[0].click();
    const req = http.expectOne('/api/v1/me/usage');
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual({ kind: 'data', amount: 512 });
    req.flush({ ...usage(2048, true), alerts: ["You've used all of today's data"] });
    await fixture.whenStable();
    expect(el.textContent).toContain('2 GB of 2 GB');
    expect(el.querySelector('.fill.full')).not.toBeNull();
    expect(TestBed.inject(ToastService).current()?.text).toContain("used all of today's data");
    http.verify();
  });

  it('shows add-on data as its own meter', async () => {
    const { fixture, http } = setup();
    const body = usage(2048, false);
    body.meters.push({
      kind: 'data',
      label: 'Add-on data',
      unit: 'MB',
      period: 'addon',
      used: 512,
      limit: 1024,
      percent: 50,
      pack_used: 512,
    });
    http.expectOne('/api/v1/me/usage').flush(body);
    await fixture.whenStable();
    const el: HTMLElement = fixture.nativeElement;
    expect(el.querySelectorAll('.meters li').length).toBe(3);
    expect(el.textContent).toContain('Add-on data');
    expect(el.textContent).toContain('until the pack ends');
    expect(el.textContent).toContain('512 MB of 1 GB');
    http.verify();
  });
});
