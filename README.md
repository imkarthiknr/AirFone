# AirFone: Telecom Self-Service Portal

[![CI](https://github.com/imkarthiknr/AirFone/actions/workflows/ci.yml/badge.svg)](https://github.com/imkarthiknr/AirFone/actions/workflows/ci.yml)
![Angular](https://img.shields.io/badge/Angular-22-dd0031?logo=angular&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.142-009688?logo=fastapi&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-8.4-4479a1?logo=mysql&logoColor=white)
![Tested](https://img.shields.io/badge/tests-pytest%20·%20Vitest%20·%20Playwright-6e9f18)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)

AirFone is a fictional mobile network operator. This repository is its **customer portal and admin console**. Customers get a mobile number, recharge prepaid, postpaid or broadband plans, see their bills and raise complaints. Admins manage customers, answer complaints and generate billing reports.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/imkarthiknr/AirFone)

**Live demo:** [airfone.onrender.com](https://airfone.onrender.com). It runs on Render's free plan, which sleeps after 15 minutes without visits, so the first page after a quiet spell can take about a minute to load. The button above hosts your own copy the same way. One-tap demo logins are on the login page and payments are simulated. Data lives in a free Neon Postgres database, so your own sign-ups are kept, while the shared demo accounts reset every night.

It began as our **Team-4 final project in August 2020** (Angular 10, two Flask services, MySQL). In 2026 it was rebuilt to feature parity with a modern, secure and tested stack. See [What changed from 2020](#what-changed-from-2020) and the [CHANGELOG](CHANGELOG.md).

| Home | Dashboard | Recharge |
| --- | --- | --- |
| ![Home](docs/screenshots/home.png) | ![Customer dashboard](docs/screenshots/dashboard.png) | ![Recharge and payment](docs/screenshots/payment.png) |
| **Admin dashboard** | **Complaint response** | **Bill generation** |
| ![Admin dashboard](docs/screenshots/admin-dashboard.png) | ![Responding to a complaint](docs/screenshots/admin-responded.png) | ![Billing report](docs/screenshots/admin-billing.png) |

More screenshots are in [docs/screenshots](docs/screenshots).

## Features

**Customers**
- **Plans:** 29 prepaid, postpaid (including two family plans) and broadband plans, browsable by category.
- **New connection:** registration with validation (including the Aadhaar checksum and an 18+ age check). A unique 10-digit mobile number is allocated and e-mailed.
- **Login** by mobile number. **Forgot password** sends a one-time reset link that expires after 30 minutes.
- **Signed-in devices:** see where you're signed in and sign out any of them. Changing your password signs out the others.
- **Recharge** through a mock card gateway (Luhn check, expiry and CVV rules, test cards for approve and decline). Plans must match the connection type.
- **Dashboard** with the current pack, days left, total spent and open complaints. **Bill history** has printable invoices.
- **Usage meters** for data, calls and SMS against the current pack, with an SMS and e-mail at 80% and 100% of each allowance.
- **Usage history:** a chart of daily data, calls and SMS for the last 7 or 30 days, with totals, the daily average, the busiest day and a table view.
- **Data add-ons:** 1, 6, 12 and 50 GB top-ups for the pack in use. Add-on data is used only once the pack's own data runs out, and lasts until the pack ends.
- **Family plans:** the owner of a Family 699 or Family 999 postpaid pack can invite up to 2 or 3 other postpaid numbers to share its data. Members accept or decline, see whose pack they use, and can leave; the owner sees each person's data use and can remove them.
- **Best plan for you:** the cheapest plan that covers your last 30 days of usage, and what it would save. **Find my plan** answers the same question for anyone from a few sliders, and up to three plans can be **compared** side by side.
- **Auto-renew** with the card from your last recharge (only its brand and last four digits are kept), plus **expiry reminders** 3 days and 1 day before a pack ends, and on the day.
- **Support:** raise complaints, see the assigned agent and read admin replies. **Feedback** with a satisfaction rating.
- **Profile:** edit details, change password, and read the inbox of e-mails and SMS sent to you.

**Admins**
- **Dashboard:** customers by type, open complaints, monthly revenue and recharges, feedback breakdown.
- **Customers:** search and filter, update name, connection type and active status, send a reset link, delete.
- **Complaints:** filter open or resolved, reply by e-mail and resolve in one step.
- **Bill generation:** bills by date range and type, with totals and CSV export.
- **Feedback** list, **outbox** of every e-mail and SMS sent, and an **admin profile** page with **two-step sign-in** (any authenticator app, with recovery codes).
- **Security log** of sign-ins, failures, lockouts, password changes and other security events, with IP and device.
- **Renewals and reminders** run every hour, and an admin can run them on demand.

**Public demo mode** (`DEMO_MODE=true`) adds one-tap demo logins, a "simulate usage" panel to watch the meters and alerts move, and a banner explaining what resets. The demo accounts can't be locked out or deleted, and a nightly job puts them back to their starting state.

**Observable in production:** every request has an ID that follows it through JSON logs, traces and error reports, and is shown to users as a support reference. OpenTelemetry traces and metrics (requests, SQL, sign-ups, recharges, revenue, renewals) go to Grafana Cloud, errors from the API and the browser go to Sentry, and a ready-made Grafana dashboard tracks two SLOs. All of it is optional and off by default; see [Observability](DEVELOPMENT.md#observability).

**Secure sign-in:** short-lived access tokens kept in memory, renewed by a rotating refresh token in an `httpOnly` cookie, with reuse detection. Accounts lock after repeated wrong passwords, sign-ups and resets are rate-limited, and a content security policy and other security headers are set. CI audits dependencies and checks the headers and cookie on the deployed image. See [Security model](DEVELOPMENT.md#security-model).

**Runs while the host sleeps:** renewals, expiry reminders and e-mail retries (with exponential backoff) run hourly from a GitHub Actions schedule that calls a token-protected jobs endpoint, as well as in-process while the app is awake. A database lock (Postgres advisory lock or MySQL named lock) keeps runs from overlapping.

## Architecture

```
 Browser ──▶ web (nginx) ── /api/* ──▶ api (FastAPI) ──▶ MySQL 8
             Angular 22 SPA            routes → services → SQLAlchemy 2
                                       │
                                       └─▶ notifications outbox ──(optional SMTP)──▶ e-mail
```

For hosting, the root `Dockerfile` builds one container where FastAPI also serves the built web app. `render.yaml` deploys it to Render's free plan with data in a free Neon Postgres database, and a GitHub Actions schedule runs the jobs; see [Hosting on Render](DEVELOPMENT.md#hosting-on-render).

| Layer | Tech | Notes |
| --- | --- | --- |
| **web/** | Angular 22 (standalone, signals, zoneless), RxJS, reactive forms | Lazy routes, JWT interceptor, customer/admin route guards, accessible forms |
| **api/** | FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, bcrypt, PyJWT, OpenTelemetry, Sentry | One service with separate customer and admin roles. It replaces the original two Flask apps on ports 4003 and 4004 |
| **db** | Postgres (Neon, hosted), MySQL 8.4 (Docker), SQLite (local dev and tests) | Schema managed by migrations and tested on all three in CI. Plans seeded from the original 2020 catalogue |

## Quick start

### Docker (MySQL + API + web)

```bash
git clone https://github.com/imkarthiknr/AirFone.git
cd AirFone
docker compose up --build
```

Open <http://localhost:8080>.

| Role | Login | Password |
| --- | --- | --- |
| Customer (prepaid) | `9000000001` | `airfone123` |
| Customer (postpaid / broadband) | `9000000002` / `9000000003` | `airfone123` |
| Family plan owner / member | `9000000005` / `9000000006` | `airfone123` |
| Admin | `admin` at `/admin/login` | `admin12345` |

**Test cards:** `4242 4242 4242 4242` is approved and `4000 0000 0000 0002` is declined. Use any future expiry date and any CVV. All demo people and data are fictional.

### Local development

You need Node 20.19+/22.12+/24, Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
npm install          # root tooling
npm run setup        # API deps + SQLite schema + demo data, web deps
npm run dev          # API on :8000, web on :4200 (proxied)
```

## Project structure

```
AirFone/
├── api/                     FastAPI service
│   ├── app/
│   │   ├── api/routes/      auth, meta, plans, me (customer), feedback, admin
│   │   ├── services/        customers, billing, payments (mock), usage, recommend, lifecycle, support, admin, notifications
│   │   ├── core/            settings, security (bcrypt/JWT), validators (Verhoeff, Luhn)
│   │   ├── models.py        SQLAlchemy models
│   │   ├── schemas.py       Pydantic request/response models
│   │   └── seed.py          plan catalogue, first admin, demo data
│   ├── migrations/          Alembic
│   └── tests/               pytest (SQLite + MySQL)
├── web/                     Angular app
│   ├── src/app/
│   │   ├── core/            models, auth (service, interceptor, guards), API services
│   │   ├── layout/          public and admin shells
│   │   ├── shared/          plan card, field errors, validators, logo
│   │   └── pages/           public/, customer/, admin/
│   └── e2e/                 Playwright journeys
├── docs/
│   ├── project/             original 2020 documentation, slides, test cases, demo video
│   └── screenshots/
├── Dockerfile               one-container image for hosting (API + web, SQLite)
├── render.yaml              Render Blueprint
├── docker-compose.yml
└── DEVELOPMENT.md
```

## Testing

| Suite | Command | Count |
| --- | --- | --- |
| API (pytest, SQLite; also run on MySQL and Postgres in CI) | `cd api && uv run pytest` | 130 |
| Web unit (Vitest) | `cd web && npm test` | 44 |
| End-to-end (Playwright, real API + web) | `cd web && npm run e2e` | 7 journeys |

CI also checks migrations against MySQL, builds the Docker Compose stack and smoke-tests it through nginx, and builds and smoke-tests the one-container image that Render runs.

## What changed from 2020

| 2020 | 2026 |
| --- | --- |
| Angular 10, NgModules, `alert()` popups, hard-coded `127.0.0.1:4003/4004` URLs | Angular 22 standalone and signals, inline validation, relative `/api` behind a proxy |
| Two Flask apps, SQL built by string concatenation (SQL injection) | One FastAPI service, ORM with parameterised queries |
| Plain-text passwords. "Forgot password" e-mailed the password | bcrypt hashes. One-time, expiring reset links |
| An unauthenticated endpoint returned every admin's username and password. No route or API access control | JWT auth on every customer and admin endpoint, separate roles, and route guards in the UI |
| Full card number and CVV stored in `paymenthistory` | Mock gateway. Only brand and last four digits are stored |
| Full Aadhaar number stored | Checksum-validated, only the last four digits kept |
| Gmail passwords and an SMS API key in the source code | No secrets in code. Messages go to an outbox, with optional SMTP via environment variables |
| Real people's details in the SQL seed | Fictional demo data only |
| No tests, no build automation | pytest, Vitest, Playwright, Docker, GitHub Actions |

> **Note:** commits made before the 2026 rebuild still contain credentials and personal data in their history. Those credentials should be treated as compromised and rotated. The current tree contains none of it.

## The original team (2020)

AirFone was designed and built by **Team-4**: **Karthik N R**, **Roshan Sharma**, **Rupika G**, **Hayath Masthan** and **Jeethendra Kumar C**. The original documentation, BRS slides, module breakdown, test cases and demo video are kept in [`docs/project/`](docs/project). Hayath's admin-module work is still on the [`hayath`](https://github.com/imkarthiknr/AirFone/tree/hayath) branch.

## License

The code in this repository is [MIT](LICENSE) licensed. The materials in `docs/project/` are the original Team-4 project documents and are included for reference.
