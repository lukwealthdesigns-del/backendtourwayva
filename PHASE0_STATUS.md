# Phase 0 status

## Done
- Backend tests pass (1,251 unit, 1 database test). Frontend tests pass (201), project checks and build pass.
- Packages upgraded. Frontend production audit: no known vulnerabilities.
- Hotel replacement crash, rate limiting, lockout, request size limit.
- Charts library no longer loads for every visitor; duplicate and copy files removed; check-icons fixed.
- Legal translations completed for the Location section (have a native speaker or lawyer review them).
- Dark mode round buttons, splash animation, splash after 30 minutes away, smaller auth fields with
  floating labels (text and password fields), weather search suggestions, trip step scrolling,
  emoji pills, back button on the locked-feature page.

## Not done yet
- Login tokens are still in localStorage; content security policy is still report-only.
- Row-level security, mandatory malware scanning and admin multifactor login.
- Per-request database logging is unchanged (analytics counts depend on it; set API_USAGE_SAMPLE_RATE to reduce).
- Main JavaScript bundle size; wider API and integration tests; staging, backups, monitoring.
- Floating labels on phone, dropdown, money and location fields.
- Cloudflare and Upstash setup (needs your accounts).

## Deployment notes
- Set TRUSTED_PROXY_HOPS correctly behind a proxy, or all users share one network address.
- Frontend needs Node 20 or newer. Backend was tested on Python 3.12.
- Upgraded packages include major versions (FastAPI/Starlette, React Router 7, Zod 4, i18next 26): test on staging first.
- One advisory each remains for Pillow and ecdsa (pulled in by python-jose).

# Phase 1 status (started)

Done: group expenses. Each cost can record who paid and who shares it; the trip shows who owes whom per currency.
Deploy: run `alembic upgrade head` (adds two columns to trip_costs), then the backend, then the frontend.
Older cost entries are treated as not shared.

Not done: route optimisation, drag to reorder on the map, multi-city, checklists, live group editing,
export to Google Maps, new plan prices, and the rest of the Phase 1 list.
