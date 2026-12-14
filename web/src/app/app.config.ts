import { provideHttpClient, withFetch, withInterceptors } from '@angular/common/http';
import {
  ApplicationConfig,
  ErrorHandler,
  inject,
  provideAppInitializer,
  provideBrowserGlobalErrorListeners,
} from '@angular/core';
import { provideRouter, withComponentInputBinding, withInMemoryScrolling } from '@angular/router';

import { routes } from './app.routes';
import { authInterceptor } from './core/auth/auth.interceptor';
import { AuthService } from './core/auth/auth.service';
import { Monitoring, MonitoringErrorHandler } from './core/monitoring';

export const appConfig: ApplicationConfig = {
  providers: [
    provideBrowserGlobalErrorListeners(),
    provideRouter(
      routes,
      withComponentInputBinding(),
      withInMemoryScrolling({ scrollPositionRestoration: 'top' }),
    ),
    provideHttpClient(withFetch(), withInterceptors([authInterceptor])),
    { provide: ErrorHandler, useClass: MonitoringErrorHandler },
    // Created at start-up so error tracking switches on as soon as /meta arrives.
    provideAppInitializer(() => void inject(Monitoring)),
    // Pick a signed-in session back up (from the refresh cookie) before the first route runs,
    // so guards see it. Only waits when this browser was signed in before.
    provideAppInitializer(() => inject(AuthService).restore()),
  ],
};
