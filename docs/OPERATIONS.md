# Running TourWayva safely

## Before the first deploy of this version
1. Back up the database (below), then run `alembic upgrade head` (0039 expenses, 0040 two-factor, 0041 row security).
2. Deploy the API, then the web app.
3. In production, admins must turn on two-factor sign-in (Admin, Security) before admin tools work.
4. In production, uploads are refused unless a malware scanner is configured. To accept unscanned
   uploads anyway, set `REQUIRE_MALWARE_SCAN=false` explicitly.
5. Set `TRUSTED_PROXY_HOPS` to the number of proxies in front of the API (usually 1; with Cloudflare in
   front of a hosting proxy, 2). Wrong values make all users share one address, or let addresses be faked.

## Backups
    BACKUP_DATABASE_URL=postgresql://... RESTORE_CHECK_URL=postgresql://.../empty_scratch ./scripts/backup_db.sh
Run daily from a scheduler, copy the file to separate storage, and do the restore check at least weekly.

## Upstash (managed Redis)
Set `REDIS_URL` to the `rediss://` address. The workers use TLS automatically. Celery polls Redis
constantly, so check per-command pricing, or use a fixed-price plan, before pointing workers at it.

## Cloudflare
1. Add the domain and point the API record through the proxy; SSL mode "Full (strict)".
2. Turn on the managed firewall rules and bot fight mode.
3. Add a rate limiting rule for `/api/v1/auth/*`.
4. Turnstile: create a widget, set `TURNSTILE_SECRET_KEY` (API) and `VITE_TURNSTILE_SITE_KEY` (web).
   Native app builds need their own handling before the key is set for them.
5. Recount `TRUSTED_PROXY_HOPS`.

## Refresh token in a cookie
Set `AUTH_COOKIE_ENABLED=true` (API) and `VITE_AUTH_COOKIE=true` (web). The web app and API must be on the
same site (app.example.com and api.example.com), with the web origin listed in BACKEND_CORS_ORIGINS.
Test sign-in on an iPhone before switching it on in production.

## Row-level security (`RLS_ENFORCE`)
Off by default. It only works when the API connects as a role that is not a superuser and has no
BYPASSRLS (on Supabase the default `postgres` role bypasses it). Tested: isolation between accounts,
invitations and trip costs. Not yet tested with it on: moments, guest upgrade, sharing while signed in,
admin screens. Switch on in staging and exercise those first.

## Error monitoring
`pip install -r requirements-optional.txt` and set `SENTRY_DSN`.
