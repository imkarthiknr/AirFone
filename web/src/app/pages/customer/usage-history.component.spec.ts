import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { UsageHistoryComponent, barPath, niceMax } from './usage-history.component';

const days = (n: number) =>
  Array.from({ length: n }, (_, i) => ({
    day: `2026-12-${String(i + 1).padStart(2, '0')}`,
    data_mb: i === 2 ? 3072 : 1024,
    call_min: 10,
    sms: 0,
  }));

describe('chart helpers', () => {
  it('rounds the axis up to 1, 2 or 5 steps', () => {
    expect(niceMax(0)).toEqual({ max: 4, step: 1 });
    expect(niceMax(3072)).toEqual({ max: 4000, step: 1000 });
    expect(niceMax(130)).toEqual({ max: 200, step: 50 });
  });

  it('rounds only the top of a bar and skips empty ones', () => {
    expect(barPath(10, 50, 20, 100)).toBe('M10,100V54Q10,50 14,50H26Q30,50 30,54V100Z');
    expect(barPath(10, 100, 20, 100)).toBe('');
  });
});

describe('UsageHistoryComponent', () => {
  const setup = async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    const fixture = TestBed.createComponent(UsageHistoryComponent);
    fixture.detectChanges();
    const http = TestBed.inject(HttpTestingController);
    return { fixture, http, el: fixture.nativeElement as HTMLElement };
  };

  it('draws a bar per day with totals, and switches measure and period', async () => {
    const { fixture, http, el } = await setup();
    http.expectOne('/api/v1/me/usage/history?days=30').flush({ days: days(30) });
    await fixture.whenStable();
    expect(el.querySelectorAll('path.bar').length).toBe(30);
    expect(el.textContent).toContain('32 GB'); // 29 × 1 GB + 3 GB
    expect(el.textContent).toContain('3 Dec'); // busiest day
    expect(el.querySelectorAll('tbody tr').length).toBe(30);

    const tabs = [...el.querySelectorAll<HTMLButtonElement>('[role=tab]')];
    tabs[1].click();
    await fixture.whenStable();
    expect(el.textContent).toContain('300 min');

    const hit = el.querySelector<SVGRectElement>('rect.hit')!;
    hit.dispatchEvent(new Event('mouseenter'));
    await fixture.whenStable();
    expect(el.querySelector('.tip')?.textContent).toContain('10 min');

    el.querySelector<HTMLButtonElement>('[aria-pressed=false]')!.click();
    http.expectOne('/api/v1/me/usage/history?days=7').flush({ days: days(7) });
    await fixture.whenStable();
    expect(el.querySelectorAll('path.bar').length).toBe(7);
    http.verify();
  });
});
