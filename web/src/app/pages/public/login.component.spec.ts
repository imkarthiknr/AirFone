import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withComponentInputBinding } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { LoginComponent } from './login.component';

describe('LoginComponent demo accounts', () => {
  const setup = async () => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(
          [
            { path: 'login', component: LoginComponent },
            { path: 'dashboard', children: [] },
          ],
          withComponentInputBinding(),
        ),
      ],
    });
    const http = TestBed.inject(HttpTestingController);
    const harness = await RouterTestingHarness.create();
    await harness.navigateByUrl('/login', LoginComponent);
    return { http, harness };
  };

  it('signs in with one tap on the demo server', async () => {
    const { http, harness } = await setup();
    http.expectOne('/api/v1/meta').flush({
      version: '2.1.0',
      demo_mode: true,
      demo_accounts: [
        {
          label: 'Prepaid customer',
          mobile_no: '9000000001',
          password: 'airfone123',
          connection_type: 'prepaid',
        },
      ],
      demo_admin: { username: 'admin', password: 'admin12345' },
    });
    harness.detectChanges();
    await harness.fixture.whenStable();
    const button = [...harness.routeNativeElement!.querySelectorAll('button')].find((b) =>
      b.textContent?.includes('Prepaid customer'),
    )!;
    button.click();
    const req = http.expectOne('/api/v1/auth/login');
    expect(req.request.body).toEqual({ mobile_no: '9000000001', password: 'airfone123' });
    req.flush({ access_token: 't', role: 'customer' });
    await harness.fixture.whenStable();
    expect(TestBed.inject(Router).url).toBe('/dashboard');
    http.verify();
  });

  it('shows no demo buttons elsewhere', async () => {
    const { http, harness } = await setup();
    http
      .expectOne('/api/v1/meta')
      .flush({ version: '2.1.0', demo_mode: false, demo_accounts: [], demo_admin: null });
    harness.detectChanges();
    await harness.fixture.whenStable();
    expect(harness.routeNativeElement!.textContent).not.toContain('Try a demo account');
    http.verify();
  });
});
