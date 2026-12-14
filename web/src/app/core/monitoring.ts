import { ErrorHandler, Injectable, effect, inject } from '@angular/core';
import { Meta } from './models';
import { MetaService } from './services/meta.service';

type SentryBrowser = typeof import('@sentry/browser');

/**
 * Browser error tracking with Sentry, switched on by the server: when /meta carries a DSN, the
 * SDK is loaded as a separate chunk, so visitors of a deployment without Sentry never download
 * it. Errors thrown before it loads are kept and sent once it is ready.
 */
@Injectable({ providedIn: 'root' })
export class Monitoring {
  private sentry: SentryBrowser | null = null;
  private pending: unknown[] = [];
  private started = false;

  constructor() {
    const meta = inject(MetaService).meta;
    effect(() => {
      const m = meta();
      if (m) void this.start(m);
    });
  }

  capture(error: unknown): void {
    if (this.sentry) this.sentry.captureException(error);
    else if (!this.started && this.pending.length < 20) this.pending.push(error);
  }

  private async start(meta: Meta): Promise<void> {
    if (this.started) return;
    this.started = true;
    if (!meta.sentry_dsn) {
      this.pending = [];
      return;
    }
    const sentry = await import('@sentry/browser');
    sentry.init({
      dsn: meta.sentry_dsn,
      environment: meta.environment,
      release: `airfone-web@${meta.version}`,
      dataCollection: { userInfo: false, urlQueryParams: false, httpBodies: [] },
      // Errors only: no performance tracing or session replay, to stay within the free plan.
      tracesSampleRate: 0,
      // Angular's ErrorHandler below reports errors; skip the SDK's own global handlers.
      integrations: (defaults) =>
        defaults.filter((i) => !['GlobalHandlers', 'Breadcrumbs'].includes(i.name)),
      beforeSend: scrub,
    });
    this.sentry = sentry;
    for (const error of this.pending.splice(0)) sentry.captureException(error);
  }
}

/** Remove query strings (they can hold reset tokens) and request bodies before sending. */
export function scrub<T extends { request?: { url?: string; data?: unknown } }>(event: T): T {
  if (event.request) {
    if (event.request.url) event.request.url = event.request.url.split('?')[0];
    delete event.request.data;
  }
  return event;
}

/** Angular's error handler: logs as before and reports to Sentry when it is configured. */
@Injectable()
export class MonitoringErrorHandler extends ErrorHandler {
  private readonly monitoring = inject(Monitoring);

  override handleError(error: unknown): void {
    super.handleError(error);
    this.monitoring.capture(error);
  }
}
