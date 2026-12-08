# Moments (Phase 2 backend)

Short videos and photos about trips, with likes, comments (text, voice, GIF), follows, views and a "For you" feed.
Migration: `0031_moments`. Feature flag: `MOMENTS` (free tier and every existing plan; an admin can kill it globally).

## How a post travels
1. `POST /moments/uploads/sign` returns a signed Cloudinary upload (the server picks the `public_id`, under `<folder>/<user_id>/`).
2. The browser uploads the file straight to Cloudinary (`uploadToCloudinary` in the frontend): the API never handles media bytes.
3. `POST /moments` registers the finished upload. The server re-reads size, duration and format **from Cloudinary** (never from the
   client), rejects anything outside the caller's own prefix, and stores the post as `pending`.
4. The safety check runs (Celery task `moments.moderate`, or inline when `TASKS_EXECUTION` is not `background`): a photo is one image,
   a video is `MOMENTS_FRAME_SAMPLES` frames cut by Cloudinary, plus the caption. The worst frame decides.
5. Result: `published` | `published + sensitive` (blurred behind a warning) | `held` (waits for a moderator) | `removed` (blocked).
   If the checker is down the post **stays pending** and is retried (backoff, plus a sweeper every 2 minutes): unchecked media is never shown.

| Content | Decision |
|---|---|
| Sexual content at or above `MOMENTS_SEXUAL_BLOCK_AT` (0.35), anything sexual involving minors (>= 0.05) | blocked, never shown (minors: also escalated) |
| Borderline sexual (>= 0.20), self-harm, threats, hate | held for a moderator |
| Accidents, injuries, graphic scenes (>= `MOMENTS_GRAPHIC_SENSITIVE_AT`, 0.30) | published, shown blurred with a warning; `POST /moments/{id}/reveal` returns the real media |
| Extreme gore (>= `MOMENTS_GRAPHIC_BLOCK_AT`, 0.92) | blocked |
| 3 different people report a published post | auto-held until a moderator looks |

Text comments are checked while the person waits and are allowed if the checker is unreachable (they can still be reported).
Moderators use `GET /admin/moderation/moments` and `POST /admin/moderation/moments/{id}/resolve` (`approve` | `remove`), audit-logged.

## Feed
* **Following:** newest first from people you follow (cursor paging).
* **For you:** recent public posts scored by taste (hashtags, destination, author, with a 14-day half-life), quality (engagement per view, smoothed),
  recency and follows, plus a share of slots reserved for fresh low-view posts and no more than two in a row from one author. Taste comes from
  likes, comments, shares, follows and watch time (`POST /moments/{id}/view`). Posts seen in the last 3 days are skipped.

## Setup checklist
* `alembic upgrade head`.
* Cloudinary (already configured for destinations): video uploads must be allowed on the plan (the free plan caps video files at 100 MB, so
  lower `MOMENTS_MAX_VIDEO_MB`), and **Strict transformations must be OFF** (the safety frames and blurred previews are on-the-fly transformations).
* `OPENAI_API_KEY` is used for the safety check (`MOMENTS_SAFETY_PROVIDER=openai`, model `omni-moderation-latest`). Setting the provider to `off`
  keeps everything pending: there is deliberately no mode that publishes unchecked media.
* `GIPHY_API_KEY` enables GIF search in comments (leave empty to disable GIFs). Only `*.giphy.com` links are accepted on a comment.
* Celery worker **and beat** must run when `TASKS_EXECUTION=background` (tasks `moments.moderate`, `moments.sweep_pending`).

## Settings
`CLOUDINARY_MOMENTS_FOLDER`, `MOMENTS_MAX_VIDEO_SECONDS` (90), `MOMENTS_MAX_VIDEO_MB` (120), `MOMENTS_MAX_IMAGE_MB` (15), `MOMENTS_MAX_MEDIA_PER_POST` (10),
`MOMENTS_MAX_VOICE_COMMENT_SECONDS` (60), `MOMENTS_FRAME_SAMPLES` (5), `MOMENTS_SAFETY_PROVIDER`, `MOMENTS_SAFETY_MODEL`, the three safety thresholds above,
`MOMENTS_FEED_CANDIDATES` (300), `MOMENTS_FEED_WINDOW_DAYS` (21), `GIPHY_API_KEY`.

## Before a public launch (not done in this phase)
* An automated classifier is not enough on its own. Add hash-matching for known child-abuse imagery (for example PhotoDNA / the IWF or NCMEC
  programmes), a legal process for reporting it, a published appeals route, and staffed review of `held` posts.
* Notifications for likes, comments and follows; an admin screen for the held queue (the API exists); search by hashtag and place.
* Using people's posts to train the Companion needs explicit, revocable opt-in consent and a legal basis; it is not wired in and should not be
  enabled until that exists (the cookie-consent system is for cookies, not for this).
* Row-Level Security does not cover the Moments tables (public content with its own visibility rules in the service).

## Added after the first drop
* Non-destructive edits: each media item can carry `edits` (`filter`, `trim`, `mute`, `cover_s`); they are applied by Cloudinary when the media is delivered, so
  the original upload is never changed (migration `0032`).
* Notifications: likes (grouped into one unread notification), comments and replies, new followers, and moderation outcomes (held, removed, approved).
* The Companion can quote real traveller posts (`find_traveler_moments`); see `docs/COMPANION_VOICE.md`.
