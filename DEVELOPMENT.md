# Development Guide

How to run, test and extend AirFone. For an overview, see the [README](README.md).

- [Prerequisites](#prerequisites)
- [Setup](#setup)
- [Configuration](#configuration)
- [Database, migrations and seed data](#database-migrations-and-seed-data)
- [API design](#api-design)
- [Web app design](#web-app-design)
- [Security model](#security-model)
- [Testing](#testing)
- [Code style](#code-style)
- [Continuous integration](#continuous-integration)
- [Common tasks](#common-tasks)
- [Troubleshooting](#troubleshooting)
- [Roadmap](#roadmap)

## Prerequisites

| Tool | Version |
| --- | --- |
| Node.js | `^20.19.0`, `^22.12.0` or `>=24` (`.nvmrc` pins 22) |
| Python | 3.11+ (`api/.python-version` pins 3.13) |
| [uv](https://docs.astral.sh/uv/) | 0.5+ (Windows: `powershell -c "irm https://astral.sh/uv/install.ps1 \| iex"`) |
| Docker + Compose v2 | Optional, for MySQL and the full stack |

## Setup

```bash
npm install        # root: concurrently
npm run setup      # api: uv sync, migrate SQLite, seed demo data · web: npm ci
npm run dev        # api :8000 (reload) + web :4200
```

| URL | What |
| --- | --- |
| http://localhost:4200 | Web app (proxies `/api` → :8000, see `web/proxy.conf.json`) |
| http://localhost:8000/docs | Swagger UI for the API |
| http://localhost:4200/admin/login | Admin console (`admin` / `admin12345`) |

To run each part separately:

```bash
cd api && uv run uvicorn app.main:app --reload --port 8000
cd web && npm start
```

To use MySQL locally, run `docker compose up -d db`, publish port 3306 on the `db` service, and set `DATABASE_URL=mysql+pymysql://airfone:airfone@localhost:3306/airfone` in `api/.env`.

## Configuration

The API reads its settings from environment variables or `api/.env` (see `api/.env.example` and `app/core/config.py`):

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./airfone.db` | Database URL: `mysql+pymysql://…` for MySQL, or a Postgres URL as Neon or Render give it (`postgresql://…`, the psycopg 3 driver is picked for you) |
| `SECRET_KEY` | dev placeholder | JWT signing. **Set in every shared environment** |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | Access token lifetime. The web app renews it with the refresh cookie |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `14` | How long a customer stays signed in without signing in again |
| `ADMIN_SESSION_HOURS` | `12` | The same for admins |
| `COOKIE_SECURE` | `true` | Sends the refresh cookie over HTTPS only. Browsers also accept it on `http://localhost`; set `false` only to run over plain HTTP on another host |
| `LOCKOUT_THRESHOLD` / `LOCKOUT_MINUTES` | `5` / `15` | Wrong passwords before an account is locked, and for how long |
| `LOGIN_FAILURES_PER_IP`, `REGISTRATIONS_PER_IP`, `RESET_REQUESTS_PER_IP` | `20`, `10`, `5` | Per-IP limits within `RATE_LIMIT_WINDOW_MINUTES` (`15`). Kept in memory, per instance |
| `AUDIT_RETENTION_DAYS` | `90` | How long security log entries and ended sessions are kept |
| `PASSWORD_RESET_EXPIRE_MINUTES` | `30` | Reset link lifetime |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | `admin` / `admin12345` | First admin, created by the seed when no admin exists |
| `WEB_BASE_URL` | `http://localhost:4200` | Used to build reset links |
| `CORS_ORIGINS` | `["http://localhost:4200"]` | JSON list. Only needed when the web app calls the API cross-origin |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` | empty | Optional real e-mail delivery |
| `SEED_DEMO_DATA` | `false` | `python -m app.seed` adds demo customers when `true` (Compose sets it) |
| `DEMO_MODE` | `false` | Public-demo behaviour: `/meta` lists the demo logins for one-tap sign-in, customers can add simulated usage, and the demo accounts' passwords and the admin profile can't be changed or deleted |
| `STATIC_DIR` | empty | Folder of the built web app. When set, the API also serves the SPA from the same origin (the root `Dockerfile` sets it) |
| `JOBS_INTERVAL_MINUTES` | `60` | How often the in-process loop runs renewals, reminders and e-mail retries while the app is awake, starting at start-up. `0` turns it off (tests do this) |
| `JOBS_TOKEN` | empty | Shared secret for `POST /api/v1/jobs/run`, called by the scheduled-jobs workflow. Empty turns the endpoint off |
| `NOTIFICATION_MAX_ATTEMPTS` | `5` | Delivery attempts for an e-mail, with exponential backoff between them |
| `REMINDER_DAYS` | `[3,1,0]` | Days before a pack ends when a reminder is sent |
| `LOG_FORMAT` | `text` | `json` writes one JSON object per log line, with the request ID and trace ID (Render sets it) |
| `LOG_LEVEL` | `INFO` | Root log level. Health checks are logged at `DEBUG` |
| `ENVIRONMENT` | `development` | Deployment name reported to Sentry and Grafana |
| `SENTRY_DSN` | empty | Sentry error tracking for the API. Empty turns it off |
| `SENTRY_DSN_WEB` | empty | Sentry DSN for the browser app, sent to it through `/meta` (DSNs are public by design). Empty turns it off |
| `SENTRY_TRACES_SAMPLE_RATE` | `0.1` | Share of API requests traced in Sentry. Errors are always reported |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | empty | Sends OpenTelemetry traces and metrics over OTLP/HTTP, e.g. to Grafana Cloud. Empty turns it off |
| `OTEL_EXPORTER_OTLP_HEADERS` | empty | Auth for that endpoint, e.g. `Authorization=Basic%20…`. Read by the exporter itself |
| `RENDER_EXTERNAL_URL` | set by Render | Used as `WEB_BASE_URL` when that isn't set, so reset links point at the hosted app |

The web app has no build-time configuration. It calls `/api/v1`, which is proxied by the Angular dev server locally and by nginx in Docker Compose, and is the same origin when the API serves the app (`STATIC_DIR`). It reads `GET /api/v1/meta` once to learn whether it is the public demo.

## Database, migrations and seed data

```bash
cd api
uv run alembic upgrade head                            # apply migrations
uv run alembic revision --autogenerate -m "message"    # after changing app/models.py
uv run alembic check                                   # fails if models ≠ migrations
uv run python -m app.seed [--demo]                     # idempotent
```

**Tables:** `customers`, `admins`, `plans`, `payments`, `bills`, `tickets`, `feedback`, `notifications`, `usage_events`, `addon_packs`, `addon_purchases`, `family_members`, `usage_alerts`, `auth_sessions`, `audit_events`.

- Enums are stored as short strings, which keeps them portable across SQLite, MySQL and Postgres.
- `bills` snapshots the plan name, benefits and price, so later plan edits never rewrite history.
- The plan catalogue in `app/seed.py` is the original 2020 one, cleaned up.
- Demo customers `9000000001`–`9000000006` are fictional, with password `airfone123`. `9000000005` owns a Family 999 pack that `9000000006` shares. If only some demo accounts exist (an older database), the seed resets the demo data so they all match.
- `plans.family_members` is how many other numbers can share a pack (0 for ordinary plans). A family member's usage is stored with their own `customer_id` against the owner's bill, so the owner sees data use per person.
- Add-on data counts only beyond the pack's own allowance, and add-on alerts are sent once per purchase.

`tests/test_migrations_and_seed.py` upgrades a fresh database, runs `alembic check`, downgrades, and verifies the seed is idempotent.

## API design

```
app/
├── main.py              create_app(): CORS, error handler, /api/v1 routers, /health
├── api/
│   ├── deps.py          DbSession, CurrentPrincipal, OptionalCustomer, CurrentCustomer, CurrentAdmin, ClientInfo
│   ├── errors.py        ApiError → {"detail": "...", "fields": {...}}
│   └── routes/          auth · plans · me · feedback · admin
├── services/            business logic; no FastAPI imports
├── core/                config, security, validators, totp, ratelimit
├── models.py · schemas.py · seed.py
```

| Area | Endpoints |
| --- | --- |
| Auth | `POST /auth/register`, `/auth/login`, `/auth/admin/login`, `/auth/refresh`, `/auth/logout`, `/auth/logout-others`, `/auth/forgot-password`, `/auth/reset-password`, `GET /auth/sessions`, `DELETE /auth/sessions/{id}` |
| Meta | `GET /meta` (version and, in demo mode, the demo logins) |
| Plans | `GET /plans?category=` (each plan includes `cost_per_day`, `data_gb_per_day` and `data_gb_total`), `GET /plans/recommend?category=&data_gb_per_day=&calls_min_per_day=&sms_per_day=`, `GET /plans/{id}` |
| My account | `GET /me` (summary, including a queued pack), `PUT /me/profile`, `POST /me/password`, `GET /me/bills[/{id}]`, `POST /me/recharges` (with `auto_renew`), `PUT /me/auto-renew`, `GET /me/usage`, `POST /me/usage` (demo mode only), `GET /me/recommendation`, `GET /me/usage/history?days=7..90`, `GET/POST /me/addons`, `GET/DELETE /me/family`, `POST /me/family/invites`, `POST /me/family/answer`, `DELETE /me/family/members/{id}`, `GET/POST /me/tickets`, `GET /me/notifications` |
| Feedback | `POST /feedback` (signed in or anonymous) |
| Admin | `GET/PUT /admin/me`, `GET /admin/stats`, `GET /admin/customers`, `GET/PUT/DELETE /admin/customers/{id}`, `GET /admin/customers/{id}/bills`, `POST /admin/customers/{id}/password-reset`, `GET /admin/tickets[/{id}]`, `POST /admin/tickets/{id}/respond`, `GET /admin/billing-report[.csv]`, `GET /admin/feedback`, `GET /admin/notifications`, `POST /admin/jobs/run`, `POST /admin/me/two-step/{setup,confirm,disable}`, `GET /admin/audit-events[/actions]` |

All paths are under `/api/v1`. The full schema is at `/docs` while the API is running.

Key rules:

- **Registration** allocates a random, unused 10-digit number starting with 6–9, as the original did.
- **Recharge:** the plan category must equal the customer's connection type (`409` otherwise). The card goes through `services/payments.py`, and a failed payment rolls back so no bill or payment row is created. Each recharge sends an e-mail and an SMS to the outbox.
- **Queued packs:** an auto-renewal starts the day after the current pack ends, and the dashboard shows it as "Next". A manual recharge still starts at once, as before.
- **Usage and alerts:** `usage_events` holds data (MB), call minutes and SMS against a bill. Allowances are read from the bill's benefits text, so daily ones ("2GB/day") reset at midnight and the rest count over the pack. Crossing 80% and 100% sends one SMS and e-mail per threshold (`usage_alerts` has a unique key, so an alert is never sent twice).
- **Best plan:** `services/recommend.py` picks the cheapest plan per day that covers the need with 20% data headroom, and calls and SMS. For a customer the need is their average over the last 30 days of usage.
- **Auto-renew and reminders:** `services/lifecycle.py` runs every `JOBS_INTERVAL_MINUTES`. Packs with auto-renew on are renewed the day before they end, with the card kept from the last recharge (brand and last four digits only, mock gateway). If the plan was retired, auto-renew is turned off and the customer is told. Reminders go out at each of `REMINDER_DAYS`, once each.
- **Tickets** go to the agent with the fewest open tickets (the original picked one at random). An admin reply resolves the ticket and e-mails the customer.
- **Errors:** validation returns FastAPI's `422` list. Domain errors return `{"detail", "fields"?}`, and the web app maps `fields` onto form controls.

## Web app design

```
web/src/app/
├── core/       models.ts, api.ts (API_URL), http-error.ts, auth/, services/
├── layout/     PublicLayoutComponent (header/footer), AdminLayoutComponent (sidebar)
├── shared/     plan-card, card-fields, field-error, logo, validators (Verhoeff, Luhn, expiry, age)
└── pages/      public/ customer/ admin/  (one lazy-loaded route each)
```

- **Standalone, zoneless, signals** for view state. RxJS handles request streams such as search with `debounceTime` and `switchMap`.
- **Auth:** `AuthService` keeps `{token, role, label}` in a signal, in memory only. `localStorage` holds just a signed-in hint, and an app initializer restores the session from the refresh cookie. `authInterceptor` attaches the bearer token to `/api` calls, sends `X-Requested-With` and the cookie to `/auth/refresh` and `/auth/logout`, and on a `401` refreshes once and retries before signing out. `customerGuard`, `adminGuard` and `guestGuard` protect routes and preserve `returnUrl`, with local paths only.
- **Forms** are reactive forms with shared validators. `<app-field-error>` renders messages, and `applyServerErrors()` puts API field errors on the right inputs.
- **Route params and query params** bind to component inputs (`withComponentInputBinding`).
- **New components use OnPush.** The existing ones keep `ChangeDetectionStrategy.Eager`, which the Angular 22 migration added to preserve their behaviour.
- **Accessibility:** labelled controls, `aria-invalid`, live regions for alerts and toasts, a skip link, visible focus, and reduced-motion support.

The route map from the 2020 app is documented at the top of `web/src/app/app.routes.ts`.

## Security model

| Concern | How it's handled |
| --- | --- |
| Passwords | bcrypt. Over-long (>72 bytes) passwords rejected. Login timing equalised for unknown users |
| Sessions | 15-minute HS256 JWTs carrying `sub`, `role` and `sid`, the server-side session. Admin and customer tokens are not interchangeable (`403` and `401`). Ending a session stops its access token at once |
| Refresh tokens | Opaque, stored as SHA-256 hashes, sent in an `httpOnly`, `Secure`, `SameSite=Strict` cookie scoped to `/api/v1/auth`, and rotated on every use. Reusing an old one ends the session, with 30 seconds of grace for two tabs refreshing together. The cookie endpoints also require `X-Requested-With`, which a cross-site form can't send |
| Brute force | 5 wrong passwords lock the account for 15 minutes. Failed logins, sign-ups and reset requests are limited per IP. Demo accounts are exempt in demo mode |
| Two-step sign-in | TOTP for admins, with ±30 s drift, no code used twice, and 8 hashed single-use recovery codes. Turning it off needs the password and a code |
| Security log | `audit_events` records security events with IP and device, kept for `AUDIT_RETENTION_DAYS` |
| Password reset | Signed token with a fingerprint of the current hash, so it is single-use and expires. `forgot-password` always returns `202`, so accounts can't be probed |
| Payments | Card number and CVV are validated, never stored. Only brand and last four digits are kept |
| Aadhaar | Verhoeff-validated. Only the last four digits are stored and shown masked |
| SQL | ORM with bound parameters only. `LIKE` wildcards are escaped in search |
| Secrets | Environment variables only. `.env` is gitignored |
| Web | Single origin via proxy. The API sets `Content-Security-Policy` (scripts from the app's own origin plus the hash of the build's one inline script), `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Cross-Origin-Opener-Policy`, `Permissions-Policy`, and HSTS on HTTPS. CI audits Python and npm dependencies |

## Testing

```bash
cd api && uv run pytest                    # 130 tests on SQLite
TEST_DATABASE_URL=mysql+pymysql://airfone:airfone@127.0.0.1:3306/airfone_test uv run pytest
TEST_DATABASE_URL=postgresql://airfone:airfone@127.0.0.1:5432/airfone_test uv run pytest
cd web && npm test                         # 44 Vitest tests
cd web && npx playwright install chromium && npm run e2e   # 4 end-to-end journeys
```

| Suite | Covers |
| --- | --- |
| `api/tests/test_auth.py` | Registration rules, masked Aadhaar, duplicate e-mail, login, role separation, reset flow (single use), profile and password |
| `api/tests/test_recharge.py` | Catalogue, recharge success, card never stored, connection-type rule, Luhn/expiry/CVV, decline creates nothing, bill privacy |
| `api/tests/test_support.py` | Ticket assignment balancing, feedback (anonymous and linked), customer inbox |
| `api/tests/test_admin.py` | Customer search, filter, update, deactivate, delete; reset link; ticket response; billing report and CSV; stats; outbox; admin profile |
| `api/tests/test_validators.py`, `test_migrations_and_seed.py` | Verhoeff/Luhn/brand; migrations match models; seed idempotent |
| `api/tests/test_observability.py` | Request IDs (kept, replaced, exposed to the browser), JSON logs, the access log's route and level, 500s that carry the request ID, readiness, business counters, Sentry scrubbing |
| `api/tests/test_jobs_and_storage.py` | Provider database URLs, the jobs endpoint and its token, nightly demo reset that keeps real sign-ups, reserved demo e-mails, the jobs lock (also across connections on Postgres and MySQL), e-mail retries with backoff |
| `api/tests/test_security.py` | Refresh cookie flags, rotation, reuse detection and the two-tab grace, CSRF header, sign-out, the devices list, password change and reset ending sessions, lockout, per-IP limits, admin two-step and recovery codes, the security log and its purge, security headers |
| `web/**/*.spec.ts` | Validators, error mapping, auth (interceptor, guards, 401 logout, safe redirects), register, recharge, plans, admin tickets |
| `web/e2e/journeys.spec.ts` | Register → login → recharge (decline, then success) → bills; complaint raised → admin reply → customer sees it; admin search, update and billing CSV; guards and 404 |

Playwright starts the API itself (`web/e2e/start-api.sh`: a fresh SQLite database with demo data) and `ng serve`. Set `CHROMIUM_PATH` to use an existing browser.

## Code style

- **API:** Ruff for lint and format (`uv run ruff check --fix . && uv run ruff format .`, 100-column lines).
- **Web:** Prettier (`npm run format --prefix web`).
- `.editorconfig` and `.gitattributes` keep LF line endings in the repository, so Windows checkouts don't show whole-file diffs.
- Commits follow [Conventional Commits](https://www.conventionalcommits.org/).

## Continuous integration

`.github/workflows/ci.yml`:

| Job | Checks |
| --- | --- |
| API · lint | `ruff check`, `ruff format --check` |
| API · SQLite | pytest on Python 3.11 and 3.13 |
| API · MySQL 8.4 | Migrate, `alembic check`, seed, then the full pytest suite on MySQL |
| API · Postgres 17 | The same on Postgres, from a plain `postgresql://` URL, seeding twice to prove it is idempotent |
| Web | Prettier, e2e type-check, Vitest, production build |
| Dependency audit | `pip-audit` on the locked Python dependencies, `npm audit` on the web app's production dependencies |
| End-to-end | Playwright against the real API and web app |
| Docker | `docker compose up --build --wait` (MySQL + API + nginx). Smoke tests cover the SPA, plans, customer login, a recharge, admin stats and a restart |
| Render image | Builds the root `Dockerfile` and runs it as Render does (`PORT=10000`, demo mode). Smoke tests cover the SPA and a deep link, `/meta`, usage and alerts, the best plan and the demo password lock, readiness, request IDs and the JSON access log, then security headers, the refresh cookie, rotation and sign-out |

## Hosting on Render

`render.yaml` is a Render Blueprint for one free Docker web service built from the root `Dockerfile`: FastAPI serves both the API and the built web app. On start the entrypoint runs migrations and seeds what is missing (plans, the first admin and, in demo mode, the demo accounts).

- Free services sleep after 15 minutes without traffic and take about a minute to wake. Their disk isn't kept between deploys, restarts or sleeps.
- `SECRET_KEY` and `JOBS_TOKEN` are generated by Render. `DEMO_MODE` and `SEED_DEMO_DATA` are on. The admin password is published on the login page in demo mode, which is why demo mode locks the admin profile.
- Pushes to `master` redeploy (`autoDeployTrigger: commit`).

### Lasting data on Neon Postgres (free)

Without `DATABASE_URL` the app uses SQLite on the throwaway disk, so everything resets when the service sleeps. To keep data:

1. Create a free project at [neon.com](https://neon.com) (region close to the Render service, e.g. US West for Oregon). The free plan has 1 GB of storage and scales to zero when idle, with no expiry date.
2. Copy the **direct** connection string (the host without `-pooler`), e.g. `postgresql://user:password@ep-xxx.us-west-2.aws.neon.tech/neondb?sslmode=require`. The scheduled jobs take a Postgres advisory lock, which needs a direct connection rather than a transaction pooler.
3. In the Render dashboard, open the service → **Environment** and set `DATABASE_URL` to it. Render redeploys; the entrypoint creates the tables and seeds the demo accounts once.

`postgres://` and `postgresql://` URLs are accepted as given; the app picks the psycopg 3 driver itself. Render's own free Postgres works too, but it is deleted 30 days after creation.

With a lasting database, sign-ups made by visitors are kept, and only the five shared demo accounts are reset (each night, below). Their e-mail addresses are reserved in demo mode so a sign-up can't take one.

### Scheduled jobs

Renewals, expiry reminders and e-mail retries run in three ways, and a lock (a Postgres advisory lock, a MySQL named lock, or an in-process lock for SQLite) makes sure two runs never overlap:

| Trigger | When |
| --- | --- |
| In-process loop | Every `JOBS_INTERVAL_MINUTES` (60) while the app is awake, and at start-up |
| Admin console | **Run now** on the admin dashboard |
| `.github/workflows/scheduled-jobs.yml` | Every hour, and at 03:07 IST with `reset_demo=true` |

The workflow calls `POST /api/v1/jobs/run` with `Authorization: Bearer <JOBS_TOKEN>`, which also wakes a sleeping instance. To turn it on, copy the `JOBS_TOKEN` value from the Render dashboard into a repository secret named `AIRFONE_JOBS_TOKEN` (Settings → Secrets and variables → Actions). For a copy hosted elsewhere, also set the repository variable `AIRFONE_URL`. Without the secret the workflow does nothing. You can run it by hand from the Actions tab, with an option to reset the demo accounts.

```bash
curl -X POST -H "Authorization: Bearer $JOBS_TOKEN" "https://airfone.onrender.com/api/v1/jobs/run?reset_demo=false"
```

When `SMTP_HOST` is set, an e-mail that fails to send stays in the outbox and is retried after 2, 4, 8 and 16 minutes, up to `NOTIFICATION_MAX_ATTEMPTS` (5) attempts in all.

## Observability

Everything here is off until configured, so local development and tests send nothing anywhere. The code is in `api/app/core/observability.py` and `web/src/app/core/monitoring.ts`.

**Request IDs.** Every response carries `X-Request-ID`: the caller's, if it is well formed (so an ID from a proxy carries through), or a new one. Every log line written while handling the request includes it, an unhandled error returns it in the JSON body, and the web app shows it on "something went wrong" messages as a reference a user can quote to support.

**Logs.** One access log line per request with the route template, status and duration, in place of uvicorn's. Health checks are logged at `DEBUG`, so Render's probe every few seconds stays out of the log. With `LOG_FORMAT=json` (set in `render.yaml`) each line is a JSON object with `request_id`, and `trace_id` when tracing is on, which makes Render's log search useful: search for a request ID to see everything that request did.

**Health.** `/health` is liveness (the process answers) and is what Render probes. `/health/ready` also runs `SELECT 1`, and returns 503 when the database is unreachable.

**Error tracking (Sentry, free Developer plan).** Create a project for Python (FastAPI) and one for Browser JavaScript, then set `SENTRY_DSN` and `SENTRY_DSN_WEB` in the Render dashboard. API errors carry the request ID as a tag and the release `airfone@<version>`. Neither side sends stack-frame variables, request bodies, cookies, auth headers or user details. The browser SDK is a separate chunk that loads only when `/meta` gives a DSN, so deployments without Sentry don't download it.

**Traces and metrics (Grafana Cloud, free plan).** In the Grafana Cloud portal, open your stack's OpenTelemetry (OTLP) settings, create a token, and copy the endpoint and the `Authorization=Basic …` header into `OTEL_EXPORTER_OTLP_ENDPOINT` and `OTEL_EXPORTER_OTLP_HEADERS` in Render. Then:

- FastAPI's built-in OpenTelemetry records a span per request (plus dependencies, endpoint and serialization) and the `http.server.request.duration` histogram by route and status. AirFone adds a child span per SQL statement (statements use bound parameters, so no customer data is recorded).
- Business counters: `airfone.signups`, `airfone.recharges`, `airfone.recharge.revenue` (rupees), `airfone.payment.failures`, `airfone.renewals` and `airfone.emails`, with attributes such as plan category and outcome.
- Import `ops/grafana/airfone-dashboard.json` (**Dashboards → New → Import**) and pick the stack's Prometheus data source. It shows traffic, errors and p95 latency by route, the business counters, and the two SLOs below. Metric names follow Grafana Cloud's usual OTLP-to-Prometheus naming (`http_server_request_duration_seconds_bucket`, `airfone_recharges_total`); if a panel is empty, check the name in **Explore**.

**Service level objectives** (30-day window, on the dashboard):

| SLO | Target | Measured as |
| --- | --- | --- |
| Availability | 99.5% | Requests that don't end in a 5xx, over all requests |
| Latency | 95% of API requests under 500 ms | `/api/*` requests in the `le="0.5"` histogram bucket, over all `/api/*` requests |

The free Render instance sleeps, and the first request after a sleep takes about a minute. Those requests count against the latency SLO, which is the honest measure of what a visitor sees.

## Common tasks

**Add a plan:** add it to `PLANS` in `api/app/seed.py` for new databases. For existing ones, add a data migration or an admin endpoint (see roadmap).

**Add an API field:** change `app/models.py`, run `alembic revision --autogenerate`, then update `app/schemas.py`, `web/src/app/core/models.ts`, the form or page, and the tests.

**Send real e-mail:** set the `SMTP_*` variables. The outbox will mark messages as delivered.

**Create another admin:**

```bash
cd api && uv run python -c "from app.db.session import SessionLocal; from app.services.admin import create_admin; create_admin(SessionLocal(), 'ops', 'a-strong-pass1')"
```

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| Web shows "Cannot reach AirFone right now" | Start the API (`npm run dev`, or `uv run uvicorn …` on :8000) |
| `no such table: customers` | `cd api && uv run alembic upgrade head` |
| Can't log in as admin | The seed only creates the first admin when none exists. Check `ADMIN_USERNAME` and `ADMIN_PASSWORD`, or reset the database |
| Reset link points to the wrong host | Set `WEB_BASE_URL` |
| Playwright: port 8000 or 4200 already in use | Stop your dev servers first. Playwright starts its own |
| `npm install` fails with `reading 'edgesOut'` | Use `npm ci` (lockfiles are committed) or `npx npm@11 install` |

## Roadmap

- [ ] Plan management in the admin console (create, edit, retire plans)
- [x] Expiry reminders, from the original non-functional requirements
- [ ] Recharge stacking for manual recharges (auto-renewals already queue after the current pack)
- [x] Usage meters with 80% and 100% alerts, a best-plan recommendation, plan comparison and auto-renew
- [x] Hosting: one-container image and a Render Blueprint for a public demo
- [ ] A real payment gateway (e.g. Razorpay test mode) behind the `payments` service
- [x] Data add-ons, family plans that share one pack, and a daily usage history chart
- [ ] SMS provider integration behind `notifications._deliver_sms`
- [x] Lasting data on Postgres (Neon) and scheduled jobs that run while the host sleeps
- [ ] Daily sales report e-mail for admins
- [ ] Rate limiting on auth endpoints and an account lockout policy
- [x] Observability: request IDs, JSON logs, readiness, OpenTelemetry traces and metrics, Sentry, a Grafana dashboard and SLOs
