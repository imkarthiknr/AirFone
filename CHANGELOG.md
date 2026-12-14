# Changelog

All notable changes to this project are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project follows [Semantic Versioning](https://semver.org/).

## 2.5.0 - Unreleased

Telecom features: data add-ons, family plans and usage history.

### Added

- Data add-ons (`GET/POST /me/addons`): 1, 6, 12 and 50 GB top-ups for the pack in use, paid through the same card gateway, with an invoice, a receipt by e-mail and SMS, and a revenue metric. Add-on data is used only once the pack's own data runs out, has its own meter and alerts, and lasts until the pack ends. Unlimited packs can't take one.
- Family plans: Family 699 (105 GB, 2 more numbers) and Family 999 (190 GB, 3 more numbers). The owner invites other active postpaid numbers (`POST /me/family/invites`); they accept or decline (`POST /me/family/answer`) and can leave (`DELETE /me/family`). Members use the owner's pack, see who shares it with them, and don't recharge or auto-renew while they share. The owner sees each person's data use and can remove anyone (`DELETE /me/family/members/{id}`). Deactivating a customer or moving them off postpaid ends their family links.
- Usage history (`GET /me/usage/history?days=`): daily data, calls and SMS for 7 to 90 days, zero-filled, shown as a bar chart with totals, the daily average, the busiest day and a table view.
- Web: Add-ons, Family and Usage pages, links from the dashboard and the usage meters, and a shared card form used by recharges and add-ons.
- Demo: a family plan owner (`9000000005`) and member (`9000000006`), 30 days of usage for every demo account, and an add-on on `9000000001`.

## 2.4.0 - Unreleased

Stronger sign-in: short sessions with rotating refresh tokens, a devices list, lockout and rate limits, two-step sign-in for admins, a security log and a content security policy.

### Added

- Sessions: 15-minute access tokens tied to a server-side session, renewed through a rotating refresh token in an `httpOnly`, `SameSite=Strict` cookie scoped to `/api/v1/auth`. Reusing an old refresh token ends that session. Customers stay signed in for 14 days, admins for 12 hours.
- "Where you're signed in" on the customer and admin profiles, with the device, last activity and a button to sign out one session or all the others. Changing or resetting a password signs out the other devices.
- Lockout after 5 wrong passwords for 15 minutes (`429` with `Retry-After`), and per-IP limits on failed logins, sign-ups and reset requests. Demo accounts are exempt in demo mode.
- Two-step sign-in for admins with any authenticator app (TOTP, RFC 6238), a QR code, replay protection and 8 single-use recovery codes. Turning it on signs out the admin's other sessions.
- A security log for admins (`GET /admin/audit-events`): sign-ins, failures, lockouts, rate limits, sign-outs, password changes and resets, two-step changes and refresh-token reuse, with IP and device. Entries and expired sessions are purged after `AUDIT_RETENTION_DAYS` by the scheduled jobs.
- `Content-Security-Policy` (the build's one inline script allowed by its hash), `Cross-Origin-Opener-Policy`, `Permissions-Policy`, and `Strict-Transport-Security` on HTTPS.
- CI: a dependency audit (`pip-audit` and `npm audit`), and security checks on the Render image for the headers, the cookie, rotation and sign-out.

### Changed

- The web app keeps the access token in memory only and restores the session from the refresh cookie on load. On a `401` it refreshes once and retries before signing out.
- `ACCESS_TOKEN_EXPIRE_MINUTES` now defaults to 15 (was 120).

## 2.3.0 - Unreleased

Observability: request IDs, structured logs, traces, metrics, error tracking and SLOs.

### Added

- `X-Request-ID` on every response (a well-formed incoming ID is kept), on every log line, in the JSON body of unhandled errors, and shown in the web app as a support reference on server errors.
- One access log line per request with the route template, status and duration, replacing uvicorn's. Health checks log at `DEBUG`. `LOG_FORMAT=json` for one JSON object per line with request and trace IDs; Render uses it.
- `/health/ready`, which also checks the database and returns 503 when it is down.
- OpenTelemetry over OTLP/HTTP when `OTEL_EXPORTER_OTLP_ENDPOINT` is set (e.g. Grafana Cloud): FastAPI's built-in request spans and duration histogram, SQL spans, and business counters for sign-ups, recharges, revenue, declined payments, renewals and e-mails.
- Sentry error tracking for the API (`SENTRY_DSN`) and the browser (`SENTRY_DSN_WEB`, loaded as a separate chunk only when set), with request bodies, auth headers, cookies, frame variables and user details left out.
- A Grafana dashboard (`ops/grafana/airfone-dashboard.json`) with traffic, errors, p95 latency, business metrics and two SLOs: 99.5% availability and 95% of API requests under 500 ms.

### Changed

- Unhandled errors return `{"detail": ..., "request_id": ...}` as JSON instead of a plain-text 500.
- Alembic no longer switches off the app's loggers when migrations run in the same process.

## 2.2.0 - Unreleased

Lasting data and scheduled jobs that run while the host sleeps.

### Added

- Postgres support (psycopg 3) for lasting data on a free Neon project. Provider URLs (`postgres://`, `postgresql://`) work as given. CI runs migrations, the seed and the full test suite on Postgres 17 as well as SQLite and MySQL.
- `POST /api/v1/jobs/run`, authorised by a `JOBS_TOKEN` bearer secret, and a GitHub Actions workflow that calls it every hour and resets the demo accounts nightly, so renewals and reminders run even when the free instance is asleep.
- A jobs lock (Postgres advisory lock, MySQL named lock, or in-process for SQLite) so the in-process loop, the admin's "Run now" and the scheduler never overlap.
- E-mail retries with exponential backoff (2, 4, 8, 16 minutes) up to `NOTIFICATION_MAX_ATTEMPTS`, tracked per message in the outbox.
- `/meta` reports `persistent_storage`, and the demo banner says what resets.

### Changed

- The demo seed is keyed on the demo numbers, so it runs alongside real sign-ups. The nightly reset restores only the demo accounts. In demo mode their e-mail addresses are reserved, and new numbers never collide with them.
- SQLite connections enforce foreign keys (so cascades work) in every environment, not just tests.
- The admin dashboard's "Run now" also retries failed e-mails and says when a run is already in progress.

## 2.1.0 - 2026-12-13

Hosting and four customer features.

### Added

- Hosting: a root `Dockerfile` that runs the API and the built web app in one container with SQLite, and a `render.yaml` Blueprint with a Deploy to Render button. CI builds and smoke-tests this image.
- Demo mode (`DEMO_MODE`): one-tap demo logins for three customers and the admin, a banner explaining that data resets and payments are simulated, and protection for the demo accounts (no password changes, deletion or deactivation, and a locked admin profile).
- Usage meters for data, calls and SMS on the dashboard, with SMS and e-mail alerts at 80% and 100% of each allowance. In demo mode, customers can add simulated usage.
- Plan advice: "Best plan for you" on the dashboard from the last 30 days of usage, a "Find my plan" finder on the plans page, and side-by-side comparison of up to three plans. Plans now include cost per day and data per day.
- Auto-renew with the card from the last recharge (brand and last four digits only), queued to start when the current pack ends, and expiry reminders 3 days and 1 day before and on the day. Both run hourly, and admins can run them on demand.

### Changed

- Angular 21 → 22, TypeScript 6.
- `active_bill` only counts packs that have started, so a queued renewal shows as "Next".
- Reset links use Render's external URL when `WEB_BASE_URL` isn't set.

## [2.0.0] - 2026-10-06

A complete rebuild of the 2020 Team-4 project, with feature parity and a modern, secure, tested stack.

### Added

- `api/`: a FastAPI service replacing the two Flask apps. It has customer and admin JWT roles, Alembic migrations, a seed for plans, the first admin and fictional demo data, and a `/health` endpoint.
- Notifications outbox for every e-mail and SMS the system sends, with optional SMTP delivery via environment variables. Customers get an inbox and admins get an outbox view.
- Mock card gateway with Luhn, expiry and CVV checks and test cards for approve and decline.
- Password reset by one-time, expiring link.
- Customer profile page (previously an empty stub), a dashboard with the current pack and days left, printable invoices, and ticket tracking with admin replies.
- Admin dashboard statistics, customer search and filters, CSV export of the billing report, and a feedback list.
- Tests: 41 pytest (run on SQLite and MySQL), 20 Vitest, and 4 Playwright end-to-end journeys.
- Docker Compose with MySQL 8.4, the API and nginx. GitHub Actions CI including a Compose smoke test.
- README, DEVELOPMENT guide, CONTRIBUTING, MIT license and screenshots.

### Changed

- Restructured from `UI/air-fone`, `API/` and `DB/` into `web/`, `api/` and `docs/`. The original `Documents/` folder moved, unchanged, to `docs/project/`.
- Angular 10 (NgModules, Zone.js, Karma, Protractor, TSLint) → Angular 21 (standalone, signals, zoneless, Vitest, Playwright, Prettier).
- Hand-written SQL scripts → SQLAlchemy 2 models and Alembic migrations. Customer IDs are now separate from mobile numbers.
- Tickets are assigned to the least-busy agent instead of a random name.
- Routes are lowercase, such as `/plans/prepaid` and `/admin/tickets`. The mapping from the old routes is in `web/src/app/app.routes.ts`.

### Removed

- `DB/*.sql` seed scripts containing real people's personal data, and API files with hard-coded credentials.
- Storage of plain-text passwords, full card numbers, CVVs and full Aadhaar numbers.

### Security

- Fixed SQL injection throughout the original APIs (queries were built by string concatenation).
- Fixed an unauthenticated endpoint that returned every admin's username and password.
- Fixed "forgot password" e-mailing the plain-text password.
- **Commits before 2.0.0 still contain e-mail account passwords, an SMS API key and personal data in their history.** Treat those credentials as compromised.

## [1.0.0] - 2020-08-19

Final Team-4 submission: an Angular 10 customer portal and admin console, Flask customer and admin APIs, MySQL scripts, and project documentation (BRS, module list, test cases, demo video).

[2.0.0]: https://github.com/imkarthiknr/AirFone/compare/9ef4fa8...master
[1.0.0]: https://github.com/imkarthiknr/AirFone/commit/9ef4fa8
