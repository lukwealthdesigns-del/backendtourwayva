# Performance

How TourWayva stays fast, what each of the 30 checklist items maps to, and how to measure it. "Existing" means it was already in the code;
"Added" means this round; "Infra" means it is a hosting decision, not a code change.

| # | Item | Status |
|---|---|---|
| 1 | Skeleton loading screens | Existing (`Skeleton`, used by every list and page); added for Home tabs and admin pages |
| 2 | WebP / AVIF images | Existing: moment photos use Cloudinary `f_auto` (AVIF/WebP per browser). Added: Unsplash destination photos are requested as WebP; the intro photos are WebP (about 40% smaller) |
| 3 | No duplicate API calls | Existing: TanStack Query shares one request per query key |
| 4 | Debounced search and autocomplete | Existing (`useDebounced`, place and location pickers) |
| 5 | Paginated results | Existing: cursor/offset paging on feeds, comments, trips, admin lists |
| 6 | Static files through a CDN | Existing: Vercel edge network for the app, Cloudinary for media. Infra: put Cloudflare (or similar) in front of the API for cacheable GETs if traffic grows |
| 7 | Slow work in a background queue | Existing: Celery (planning, emails, translations, moderation, notifications) |
| 8 | Fix N+1 queries | Added: itinerary loading (was one query per day) and Companion knowledge search (one per result) now use one batched query each |
| 9 | Brotli / gzip | Existing for the app files (Vercel). Added for the API: gzip, or Brotli when `requirements-optional.txt` is installed; streams are never compressed |
| 10 | Redis cache | Existing: weather, currency, geocoding, discover |
| 11 | Remove unused dependencies | Added: `date-fns` and `@testing-library/user-event` removed |
| 12 | Timeouts on external calls | Existing: every provider call has a timeout (3 to 25 s; the LLM 120 s) |
| 13 | Stream AI token by token | Existing: chat and voice both stream |
| 14 | Update the UI before the server answers | Existing for like, follow and save. Added: sending and deleting a comment is instant and rolls back on failure |
| 15 | Lazy-load images below the screen | Existing (`loading="lazy"` and in-view loading) |
| 16 | Parallel independent requests | Existing: independent queries on a page start together; Added: the Moments feed and Me stats warm up after sign-in |
| 17 | Database indexes | Added: migration `0037_performance_indexes` (chat history, conversation list, notifications, unread, trips) |
| 18 | OpenTelemetry tracing | Added: switched on by `OTEL_EXPORTER_OTLP_ENDPOINT` (see `requirements-optional.txt`); also logs every request slower than `SLOW_REQUEST_MS` |
| 19 | Servers close to the database | Infra: see below |
| 20 | Server render / build-time render | Partly: `index.html` carries plain-HTML content and structured data for crawlers. Full pre-rendering of public pages needs a build plugin (for example `vite-ssg`) and is not added |
| 21 | Third-party scripts after the page | Existing: Google sign-in loads when its button mounts; maps load only after consent |
| 22 | Split JavaScript by page | Existing: every route is lazy-loaded; `npm run perf:size` guards the budget |
| 23 | Virtualise long lists | Added: `content-visibility: auto` on trip cards and comment rows (offscreen rows are skipped). The Moments feed renders one screen at a time by design |
| 24 | Select only needed columns | Not changed: list queries still load whole rows. Next candidates: moments feed, notifications |
| 25 | Connection pooling | Added: pool size, overflow, timeout and recycle are settings (`DB_POOL_*`) |
| 26 | Prevent needless re-renders | Added `memo` to `TripCard`, `ActivityTile`, `MomentPostCard`. The Moments card is left alone because its callbacks change every render |
| 27 | Browser caching for static files | Existing: `/assets/*` is `immutable`, one year |
| 28 | Load balancing | Infra: the API is stateless (tokens plus Redis), so run several instances behind a load balancer |
| 29 | Real-user speed monitoring | Added: the app reports Core Web Vitals anonymously; admins read them at `GET /admin/analytics/web-vitals` |
| 30 | Test on slow phones and networks | Added: `lighthouserc.json` (mobile, 4x CPU slowdown, slow 4G) and the bundle budget |

## Hosting decisions (items 19 and 28)
- Run the API in the same region as PostgreSQL, and Redis in that region too. Every request makes several database round trips, so 80 ms between
  them costs 80 ms several times over. Check with `SELECT 1` timing from the API host; it should be a few milliseconds.
- `(DB_POOL_SIZE + DB_MAX_OVERFLOW) x workers x instances` must stay under the database's connection limit (or its pooler's).
- The API keeps no state in memory when Redis is configured, so instances can be added freely. Without Redis, planning jobs live in one
  process's memory and cannot be shared.
- Choose the load balancer's idle timeout above 120 s (long AI requests) and disable response buffering for `/stream` routes.

## Measuring
- Real users: `GET /admin/analytics/web-vitals?by=route` (or `by=connection`). Good means LCP up to 2.5 s, INP up to 200 ms, CLS up to 0.1 at the 75th percentile.
- Before shipping: `npm run build && npm run perf:size`, then `npm run perf:lighthouse` (needs `@lhci/cli`; it throttles to a slow Android phone).
- By hand: Chrome DevTools, Performance tab, CPU 4x slowdown and "Slow 4G"; or a real mid-range Android over mobile data.
- Slow API calls: search the logs for `slow_request`; with tracing on, open the trace and read the span list.
