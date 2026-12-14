import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { authInterceptor } from './auth.interceptor';
import { AuthService } from './auth.service';
import { adminGuard, customerGuard, guestGuard, safeReturnUrl } from './guards';

describe('auth', () => {
  let auth: AuthService;
  let http: HttpTestingController;

  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    auth = TestBed.inject(AuthService);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  const loginCustomer = () => {
    auth.login('9000000001', 'pw').subscribe();
    http.expectOne('/api/v1/auth/login').flush({ access_token: 'tok', role: 'customer' });
  };

  it('keeps the token in memory only and attaches it to API calls only', () => {
    loginCustomer();
    expect(auth.isCustomer()).toBe(true);
    expect(auth.label()).toBe('9000000001');
    // Storage only says "signed in before"; the token itself is never written there.
    expect(localStorage.getItem('airfone.signedIn')).toBe('customer');
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain('tok');

    const client = TestBed.inject(HttpClient);
    client.get('/api/v1/me').subscribe();
    expect(http.expectOne('/api/v1/me').request.headers.get('Authorization')).toBe('Bearer tok');
    client.get('https://example.com/x').subscribe();
    expect(http.expectOne('https://example.com/x').request.headers.has('Authorization')).toBe(
      false,
    );
  });

  it('refreshes an expired access token once and retries the call', () => {
    loginCustomer();
    let body: unknown;
    TestBed.inject(HttpClient)
      .get('/api/v1/me')
      .subscribe((b) => (body = b));
    http.expectOne('/api/v1/me').flush(null, { status: 401, statusText: 'Unauthorized' });

    const refresh = http.expectOne('/api/v1/auth/refresh');
    expect(refresh.request.withCredentials).toBe(true);
    expect(refresh.request.headers.get('X-Requested-With')).toBe('airfone');
    refresh.flush({ access_token: 'tok2', role: 'customer', label: '9000000001' });

    const retry = http.expectOne('/api/v1/me');
    expect(retry.request.headers.get('Authorization')).toBe('Bearer tok2');
    retry.flush({ ok: true });
    expect(body).toEqual({ ok: true });
    expect(auth.token()).toBe('tok2');
  });

  it('signs out when the session has ended on the server', () => {
    loginCustomer();
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    TestBed.inject(HttpClient)
      .get('/api/v1/me')
      .subscribe({ error: () => undefined });
    http.expectOne('/api/v1/me').flush(null, { status: 401, statusText: 'Unauthorized' });
    http.expectOne('/api/v1/auth/refresh').flush(null, { status: 401, statusText: 'Unauthorized' });
    expect(auth.role()).toBeNull();
    expect(localStorage.getItem('airfone.signedIn')).toBeNull();
    expect(navigate).toHaveBeenCalledWith('/login');
  });

  it('shares one refresh between calls that need it at the same time', () => {
    auth.refresh().subscribe();
    auth.refresh().subscribe();
    http
      .expectOne('/api/v1/auth/refresh')
      .flush({ access_token: 't', role: 'admin', label: 'root' });
    expect(auth.isAdmin()).toBe(true);
    expect(auth.label()).toBe('root');
  });

  it('only tries to restore a session when this browser signed in before', async () => {
    await auth.restore();
    http.expectNone('/api/v1/auth/refresh');

    localStorage.setItem('airfone.signedIn', 'customer');
    const done = auth.restore();
    http
      .expectOne('/api/v1/auth/refresh')
      .flush({ access_token: 't', role: 'customer', label: '9000000002' });
    await done;
    expect(auth.label()).toBe('9000000002');
  });

  it('ends the session on the server when signing out', () => {
    loginCustomer();
    vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    auth.logout();
    const req = http.expectOne('/api/v1/auth/logout');
    expect(req.request.headers.get('X-Requested-With')).toBe('airfone');
    req.flush(null, { status: 204, statusText: 'No Content' });
    expect(auth.token()).toBeNull();
  });

  it('guards route by role', () => {
    const run = (guard: typeof customerGuard) =>
      TestBed.runInInjectionContext(() => guard({} as never, { url: '/history' } as never));
    expect(String(run(customerGuard))).toBe('/login?returnUrl=%2Fhistory');
    expect(String(run(adminGuard))).toBe('/admin/login?returnUrl=%2Fhistory');
    expect(run(guestGuard)).toBe(true);

    auth.adminLogin('admin', 'pw').subscribe();
    http.expectOne('/api/v1/auth/admin/login').flush({ access_token: 't', role: 'admin' });
    expect(run(adminGuard)).toBe(true);
    expect(String(run(customerGuard))).toContain('/login');
    expect(String(run(guestGuard))).toBe('/admin');
  });

  it('only follows local return URLs', () => {
    expect(safeReturnUrl('/history', '/')).toBe('/history');
    expect(safeReturnUrl('//evil.example', '/')).toBe('/');
    expect(safeReturnUrl('https://evil.example', '/')).toBe('/');
    expect(safeReturnUrl(undefined, '/dashboard')).toBe('/dashboard');
  });
});
