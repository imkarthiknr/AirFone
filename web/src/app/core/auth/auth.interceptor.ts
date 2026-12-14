import { HttpErrorResponse, HttpInterceptorFn, HttpRequest } from '@angular/common/http';
import { inject } from '@angular/core';
import { catchError, switchMap, throwError } from 'rxjs';
import { API_URL } from '../api';
import { AuthService } from './auth.service';

/** Calls that sign in or out themselves; a 401 from these is an answer, not an expired token. */
const SIGN_IN_PATHS = [
  '/auth/login',
  '/auth/admin/login',
  '/auth/refresh',
  '/auth/logout',
  '/auth/register',
  '/auth/forgot-password',
  '/auth/reset-password',
];
/** Calls that use the refresh cookie and so need the anti-forgery header. */
const COOKIE_PATHS = ['/auth/refresh', '/auth/logout'];

const withToken = (req: HttpRequest<unknown>, token: string | null) =>
  token ? req.clone({ setHeaders: { Authorization: `Bearer ${token}` } }) : req;

/**
 * Adds the bearer token to API calls. When one comes back 401 (the 15-minute access token
 * ran out), it refreshes the token once and retries; if that fails too, it signs out.
 */
export const authInterceptor: HttpInterceptorFn = (req, next) => {
  const auth = inject(AuthService);
  const api = inject(API_URL);
  if (!req.url.startsWith(api)) return next(req);

  const path = req.url.slice(api.length);
  if (COOKIE_PATHS.some((p) => path.startsWith(p))) {
    req = req.clone({ withCredentials: true, setHeaders: { 'X-Requested-With': 'airfone' } });
  }
  const isSignIn = SIGN_IN_PATHS.some((p) => path.startsWith(p));
  const token = auth.token();

  return next(withToken(req, token)).pipe(
    catchError((err: unknown) => {
      if (!(err instanceof HttpErrorResponse) || err.status !== 401 || !token || isSignIn) {
        return throwError(() => err);
      }
      return auth.refresh().pipe(
        switchMap((fresh) => {
          if (!fresh) {
            auth.logout();
            return throwError(() => err);
          }
          return next(withToken(req, fresh.access_token));
        }),
      );
    }),
  );
};
