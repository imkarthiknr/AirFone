import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter, withComponentInputBinding } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { AdminLoginComponent } from './admin-login.component';

describe('AdminLoginComponent two-step sign-in', () => {
  it('asks for the authenticator code after a correct password', async () => {
    localStorage.clear();
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(
          [
            { path: 'admin/login', component: AdminLoginComponent },
            { path: 'admin', children: [] },
          ],
          withComponentInputBinding(),
        ),
      ],
    });
    const http = TestBed.inject(HttpTestingController);
    const harness = await RouterTestingHarness.create();
    await harness.navigateByUrl('/admin/login', AdminLoginComponent);
    http.match('/api/v1/meta').forEach((r) => r.flush({ version: '2.4.0', demo_mode: false }));
    const root = harness.routeNativeElement!;
    const type = (id: string, value: string) => {
      const input = root.querySelector<HTMLInputElement>(`#${id}`)!;
      input.value = value;
      input.dispatchEvent(new Event('input'));
    };
    const submit = () => root.querySelector<HTMLButtonElement>('button[type=submit]')!.click();

    type('username', 'admin');
    type('password', 'right-pass1');
    expect(root.querySelector('#code')).toBeNull();
    submit();
    const first = http.expectOne('/api/v1/auth/admin/login');
    expect(first.request.body).toEqual({ username: 'admin', password: 'right-pass1' });
    first.flush(
      {
        detail: 'Enter the 6-digit code from your authenticator app.',
        fields: { code: 'required' },
      },
      { status: 401, statusText: 'Unauthorized' },
    );
    harness.detectChanges();
    expect(root.querySelector('#code')).not.toBeNull();
    expect(root.querySelector('[role=alert]')).toBeNull();

    type('code', '123 456');
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigateByUrl');
    submit();
    const second = http.expectOne('/api/v1/auth/admin/login');
    expect(second.request.body).toEqual({
      username: 'admin',
      password: 'right-pass1',
      code: '123 456',
    });
    second.flush({ access_token: 't', role: 'admin', label: 'admin' });
    expect(navigate).toHaveBeenCalledWith('/admin');
  });
});
