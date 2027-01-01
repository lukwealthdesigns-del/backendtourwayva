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

Not done: downloadable Explore lists (Google's terms restrict exporting its data).
Shared group places are done. New naira plans: run `python scripts/set_test_prices.py` (preview), then with
PAYSTACK_SECRET_KEY set, `--apply` (test key first; `--retire premium` stops selling the old plan).

# Phase 2 status: built, needs staging checks

Done: business registration, admin verification, storefront pages (/b/<name>), listings, availability and closed dates,
booking requests with double-booking protection, statuses, messages, team roles, commission ledger, summary,
AI description drafts, /business and /business/login. Deploy: `alembic upgrade head` (0044, 0045), API, then web.

Admins need the new "business:review" permission (synced at startup) to verify businesses.

Before real use: terms, privacy, refund rules, tax and seller responsibility need a lawyer. No payments are taken
yet (Phase 3). "Mark confirmed" records commission for bookings settled outside the app. Business, storefront and
booking screens are in English only. Photos and documents are links, not uploads: verification documents should
move to private uploads before real businesses are onboarded.

# Phase 3 status: core built, needs Paystack test-mode checks

Done: marketplace search (/app/marketplace), Paystack checkout for accepted bookings, confirmation only from
Paystack, e-tickets, free-cancellation refunds, supplier call-off refunds, verified reviews with replies,
ledger of amounts owed and recorded payouts, admin list of refunds and disputes that need a person.
Deploy: `alembic upgrade head` (0046), API, then web. Set FRONTEND_URL so Paystack returns to the app.
Keep the Paystack webhook pointing at the existing payments webhook.

Check in Paystack test mode before real money: a payment, a webhook, a refund.

Not done: live hotel supply (Nuitee) and flights (Duffel), tour affiliate supply, automatic split settlement
(payouts are manual bank transfers you record), partial refunds, promotions, discount codes, sponsored
listings, natural-language search, map and amenity filters, Discover collections. Marketplace and booking
screens are in English only. Partly refunded or manually refunded payments need checking by hand.

# Phase 4 status: core built, needs staging checks

Done: trip tools panel (your bookings in the trip, private documents, booking import from pasted email or calendar
file, offline copy), /offline page with tickets, emergency number and checklist that syncs later, flight change and
rough weather alerts, budget warning with a Companion hand-off, quiet hours and marketing consent.

Deploy: `alembic upgrade head` (0047), API, web, and restart the Celery worker AND beat (new "trips.alerts" task).
Flight alerts need AVIATIONSTACK_API_KEY and a flight number in the item's title; email import needs the AI key.

Not done: forwarding email to a trip address (needs an inbound-mail provider; pasting works), sharing documents
with other members, offline maps and photos, native iOS and Android builds (needs Xcode, Android Studio and store
accounts; capacitor.config.json is in the web app), store billing review.

# Phase 5 status: bus pilot built, needs a real operator

Done: operator terminals, timetables, fares, seats, luggage rules, instant or request booking, daily passenger
list, journey search across operators with up to two changes, tight-connection and border warnings, departure
reminders. Tickets, payment, refunds and ratings use the same booking system as Phase 3.
Screens: Business -> Timetable (transport businesses), /app/journeys.

Deploy: `alembic upgrade head` (0048), API, web, restart Celery worker and beat.

Limits: times are each terminal's local time (crossing a time zone can skew totals); legs are booked and paid
separately with no missed-connection protection; departure times use the server clock for "already left"
(set the server's timezone to the pilot country's); no seat-number selection; price alerts, live disruption
feeds and map routing are not built. Airport transfers, car rental and private drivers can be sold as ordinary
transport listings. Screens are English only.

# Phase 6 status: core built, needs testing with the live AI

Done: the Companion can search the marketplace and journeys and prepare a booking card that is sent only when
the person approves it; learning switch, download and delete-all for memory; sensitive details are not learned
automatically; dates shown on memories. Deploy: `alembic upgrade head` (0049), API, web.

Test with the real AI model: that it searches before suggesting, passes listing ids exactly and never says a
booking is made before approval.

Not done: new voice or Nigerian-language work (existing voice and language support is unchanged), a dedicated
group-planning mode, translation and cultural guidance features, new safety monitoring.

# Phase 7 status: guides built; creator features not started

Done: Moments tabs Following / For you / Guides; guide composer (camera, gallery, summary, tips, food, places),
categories, search, popular sort, likes, views, follow, report, delete; safety check before publishing with retry
every 10 minutes; admin queue for held guides; "Post a guide" on the create screen; home carousel.
Deploy: `alembic upgrade head` (0050), API, web, restart Celery worker and beat.
Needs Cloudinary and the moderation key (without it guides stay "being checked").

Not done: choosing a bookable listing in the composer (the API accepts one), creator profiles, paid guides,
affiliate tracking and earnings, travel groups and communities, private profiles and follow requests, mute,
mentions, saves and reactions, stories, new feed ranking.
