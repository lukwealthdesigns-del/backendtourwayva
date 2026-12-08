# Interface translations beyond the bundled languages (Phase 6)

13 languages ship with the app. Another 106 (`app/modules/i18n/languages.py`, a hard allowlist) are served by this backend:
1. CI or an admin pushes the English text: `npm run i18n:push` in the frontend (needs `API_URL` and an admin token with `content:manage`).
2. The first person to pick, say, Swahili calls `GET /i18n/sw`. No translation yet: the server starts one (at most `I18N_MAX_GENERATIONS_PER_DAY`, default 30,
   new languages per day) and answers 202; the app shows English meanwhile and polls every 6 seconds.
3. The translation runs as the Celery task `i18n.translate` (or in-process in development): only new or changed English strings, in batches of
   `I18N_BATCH_KEYS`; every string must keep its `{{placeholders}}` or it stays English; below 70% coverage the result is not served.
4. Editors correct strings with `PUT /admin/i18n/{language}/overrides` (corrections always win and can mark the language reviewed); `POST .../regenerate` redoes it.
5. The app caches by hash (ETag), so later opens are instant and an updated English text only re-translates what changed.
Machine translation has mistakes. The picker marks these languages "AI", the app says so when one is chosen, and the Hausa, Yoruba and Igbo bundles shipped with
the app are first-pass machine translations that need a native speaker too. Plural forms beyond one/other reuse the "other" text until an editor corrects them.
