import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { FamilyComponent } from './family.component';

const owner = (members: unknown[]) => ({
  role: 'owner',
  owner_name: 'Kavya Iyer',
  plan_name: 'Family 999',
  pack_active: true,
  slots: 3,
  members: [
    {
      id: 5,
      name: 'Kavya Iyer',
      mobile_no: '9000000005',
      status: 'owner',
      joined_at: null,
      data_used_mb: 15360,
    },
    ...members,
  ],
});
const arjun = {
  id: 6,
  name: 'Arjun Iyer',
  mobile_no: '9000000006',
  status: 'active',
  joined_at: '2026-12-10T09:00:00Z',
  data_used_mb: 7270,
};

describe('FamilyComponent', () => {
  const setup = () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    const fixture = TestBed.createComponent(FamilyComponent);
    fixture.detectChanges();
    return {
      fixture,
      http: TestBed.inject(HttpTestingController),
      el: fixture.nativeElement as HTMLElement,
    };
  };

  it('shows the owner who uses how much and sends invites', async () => {
    const { fixture, http, el } = setup();
    http.expectOne('/api/v1/me/family').flush(owner([arjun]));
    await fixture.whenStable();
    expect(el.textContent).toContain('1 of 3 places used');
    expect(el.textContent).toContain('15 GB');
    expect(el.textContent).toContain('7.1 GB');
    expect(el.textContent).toContain('Sharing');

    const input = el.querySelector<HTMLInputElement>('#invite-mobile')!;
    input.value = '9123456789';
    input.dispatchEvent(new Event('input'));
    await fixture.whenStable();
    el.querySelector('form')!.dispatchEvent(new Event('submit'));
    const req = http.expectOne('/api/v1/me/family/invites');
    expect(req.request.body).toEqual({ mobile_no: '9123456789' });
    req.flush(
      owner([
        arjun,
        { ...arjun, id: 9, mobile_no: '9123456789', status: 'invited', joined_at: null },
      ]),
    );
    await fixture.whenStable();
    expect(el.textContent).toContain('Invited');
    expect(el.textContent).toContain('Withdraw invite');
    http.verify();
  });

  it('shows the refusal next to the number', async () => {
    const { fixture, http, el } = setup();
    http.expectOne('/api/v1/me/family').flush(owner([]));
    await fixture.whenStable();
    const input = el.querySelector<HTMLInputElement>('#invite-mobile')!;
    input.value = '9876543210';
    input.dispatchEvent(new Event('input'));
    await fixture.whenStable();
    el.querySelector('form')!.dispatchEvent(new Event('submit'));
    const message = "We couldn't add that number.";
    http
      .expectOne('/api/v1/me/family/invites')
      .flush(
        { detail: message, fields: { mobile_no: message } },
        { status: 422, statusText: 'Unprocessable' },
      );
    await fixture.whenStable();
    expect(el.textContent).toContain(message);
    http.verify();
  });

  it('lets an invited customer accept', async () => {
    const { fixture, http, el } = setup();
    http.expectOne('/api/v1/me/family').flush({
      role: 'invited',
      owner_name: 'Kavya Iyer',
      plan_name: 'Family 999',
      pack_active: true,
      slots: 0,
      members: [],
    });
    await fixture.whenStable();
    expect(el.textContent).toContain('Kavya Iyer invited you');
    el.querySelector<HTMLButtonElement>('.actions .btn')!.click();
    const req = http.expectOne('/api/v1/me/family/answer');
    expect(req.request.body).toEqual({ accept: true });
    req.flush({ ...owner([]), role: 'member', slots: 0, members: [] });
    await fixture.whenStable();
    expect(el.textContent).toContain("You share Kavya Iyer's Family 999");
    expect(el.textContent).toContain('Leave family');
    http.verify();
  });
});
