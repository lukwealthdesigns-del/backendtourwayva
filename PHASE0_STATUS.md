# Phase 0 status: code complete

Done: tests green; vulnerable packages upgraded; hotel replacement crash; rate limits and lockout; request size
limit; malware scanning required in production; admin two-factor sign-in (optional for users); enforced content
security policy; refresh token cookie (opt-in); row-level security fixed (opt-in); batched request log; verified
backups; CI; cleanup; smaller main bundle; splash, forms, weather search, trip steps, dark mode, back button.

Needs you (accounts or a staging server): Cloudflare, Upstash, Turnstile keys, Sentry, staging, scheduled backups,
checking Google sign-in and maps under the enforced security policy, and switching on the cookie and row security
options. See the backend docs/OPERATIONS.md.

Remaining advisories with no safe change yet: python-jose (1), ecdsa (1), Pillow (1).

# Phase 1 status: built, needs staging checks

Done: group expenses; reorder and shorten route; map export and full-screen map; stop details; prices and photo
fallback; checklists; building a trip by hand; add-to-plan types; custom sections; Explore by category; traveller
details and further cities (passed to the AI planner); budget alerts; shared trips refresh every 15 seconds;
shared-link page with day navigation. Also fixed: editing a trip saved but returned an error.

Deploy: `alembic upgrade head` (0039 to 0043), then the API, then the web app.

Check on staging with real keys: Explore (needs GOOGLE_MAPS_API_KEY), AI plans that use children, accessibility
and further cities (hotel and activity search still centres on the main destination).

Not done: downloadable Explore lists (Google's terms restrict exporting its data), shared saved places, and the
new plan prices (set them in Admin with matching Paystack plans).
