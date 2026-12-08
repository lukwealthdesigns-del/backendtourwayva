"""Moments rules that need no database or network: safety decisions, ranking, upload signing, cursors, hashtags, GIF host check."""
import random
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.modules.moments import media as md
from app.modules.moments import ranking as rk
from app.modules.moments import safety_policy as sp
from app.modules.moments.service import decode_cursor, encode_cursor, extract_hashtags
from app.core.exceptions import ValidationAppError
from app.providers.gif.giphy_provider import is_giphy_url

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------- safety policy
def test_pornography_and_sexual_content_is_blocked():
    v = sp.judge_scores({"sexual": 0.93})
    assert v.action == sp.BLOCK and "sexual" in v.labels
    assert sp.post_state(v) == ("removed", "blocked")


def test_anything_sexual_involving_minors_is_blocked_and_escalated_even_at_a_low_score():
    v = sp.judge_scores({"sexual/minors": 0.06})
    assert v.action == sp.BLOCK and v.escalate and "minors" in v.labels


def test_borderline_sexual_content_waits_for_a_human_not_published():
    v = sp.judge_scores({"sexual": 0.25})
    assert v.action == sp.REVIEW and sp.post_state(v) == ("held", "none")


def test_beach_and_ordinary_photos_pass():
    assert sp.judge_scores({"sexual": 0.04, "violence": 0.02}).action == sp.ALLOW
    assert sp.post_state(sp.judge_scores({})) == ("published", "none")


def test_accidents_and_injuries_are_published_but_hidden_behind_a_warning():
    v = sp.judge_scores({"violence/graphic": 0.55, "violence": 0.8})
    assert v.action == sp.SENSITIVE and sp.post_state(v) == ("published", "sensitive")


def test_extreme_gore_is_blocked_outright():
    assert sp.judge_scores({"violence/graphic": 0.97}).action == sp.BLOCK


def test_self_harm_threats_and_hate_are_held_for_review():
    assert sp.judge_scores({"self-harm": 0.7}).action == sp.REVIEW
    assert sp.judge_scores({"hate/threatening": 0.6}).action == sp.REVIEW
    assert sp.judge_scores({"hate": 0.8}).action == sp.REVIEW


def test_the_worst_frame_decides_for_a_video():
    frames = [sp.judge_scores({}), sp.judge_scores({"violence/graphic": 0.5}), sp.judge_scores({"sexual": 0.9})]
    v = sp.combine(frames)
    assert v.action == sp.BLOCK and {"graphic", "sexual"} <= set(v.labels)


def test_missing_scores_never_crash_and_default_to_allow():
    assert sp.judge_scores({"sexual": None}).action == sp.ALLOW


# ---------------------------------------------------------------- ranking
def _cand(i, *, author="a", age_h=1, tags=(), likes=0, views=100, dest=None):
    return rk.Candidate(id=str(i), author_id=author, published_at=NOW - timedelta(hours=age_h), hashtags=tags, destination=dest, likes=likes, views=views)


def test_interest_fades_with_a_14_day_half_life():
    assert rk.decayed(8.0, NOW - timedelta(days=14), NOW) == pytest.approx(4.0)
    assert rk.decayed(8.0, NOW, NOW) == 8.0


def test_actions_move_taste_and_weights_are_capped():
    assert rk.bump(0, "like") > 0 > rk.bump(0, "unlike")
    assert rk.bump(rk.MAX_INTEREST, "share") == rk.MAX_INTEREST


def test_a_post_matching_what_you_engage_with_outranks_an_unrelated_one():
    profile = rk.Profile(tags={"beach": 6.0})
    liked = _cand(1, author="x", tags=("beach",), age_h=10)
    other = _cand(2, author="y", tags=("food",), age_h=10)
    assert rk.score(liked, profile, NOW) > rk.score(other, profile, NOW)


def test_followed_authors_get_a_boost_and_newer_beats_older():
    p = rk.Profile(following=frozenset({"f"}))
    assert rk.score(_cand(1, author="f"), p, NOW) > rk.score(_cand(2, author="z"), p, NOW)
    assert rk.score(_cand(1, age_h=1), p, NOW) > rk.score(_cand(2, age_h=200), p, NOW)


def test_one_like_on_one_view_is_not_a_hit():
    assert rk.quality(_cand(1, likes=1, views=1)) < rk.quality(_cand(2, likes=60, views=300))


def test_no_author_fills_more_than_two_slots_in_a_row_while_other_authors_remain():
    cands = [_cand(i, author="a", age_h=i) for i in range(6)] + [_cand(10 + i, author="b", age_h=20 + i) for i in range(4)]
    out = rk.rank(cands, rk.Profile(), NOW, limit=10, rng=random.Random(3))
    authors = {c.id: c.author_id for c in cands}
    longest = run = 0
    prev = None
    for i in out:
        run = run + 1 if authors[i] == prev else 1
        prev = authors[i]
        longest = max(longest, run)
    assert len(out) == 10 and longest <= 2


def test_fresh_low_view_posts_are_given_slots():
    old = [_cand(i, age_h=30 + i, likes=40, views=500, author=f"o{i}") for i in range(20)]
    fresh = [_cand(100 + i, age_h=1, views=2, author=f"n{i}") for i in range(5)]
    out = rk.rank(old + fresh, rk.Profile(), NOW, limit=10, rng=random.Random(1))
    assert any(i.startswith("10") for i in out)


# ---------------------------------------------------------------- upload signing
def test_signed_upload_is_scoped_to_the_user_and_cannot_be_forged():
    uid = uuid.uuid4()
    s = md.sign_upload(kind="video", user_id=uid, folder="tourwayva/moments", cloud_name="demo", api_key="k", api_secret="secret", now=1_700_000_000)
    assert s["upload_url"].endswith("/demo/video/upload") and s["public_id"].startswith(f"tourwayva/moments/{uid}/")
    assert md.owns_public_id(s["public_id"], "tourwayva/moments", uid)
    assert not md.owns_public_id(s["public_id"], "tourwayva/moments", uuid.uuid4())      # someone else's asset
    assert not md.owns_public_id(f"tourwayva/moments/{uid}/../other", "tourwayva/moments", uid)
    again = md.sign_upload(kind="video", user_id=uid, folder="tourwayva/moments", cloud_name="demo", api_key="k", api_secret="other", now=1_700_000_000)
    assert again["signature"] != s["signature"]


def test_audio_uploads_use_cloudinarys_video_resource_type():
    s = md.sign_upload(kind="audio", user_id=uuid.uuid4(), folder="f", cloud_name="c", api_key="k", api_secret="s")
    assert s["resource_type"] == "video"


def test_upload_response_signature_is_verified():
    import hashlib
    sig = hashlib.sha1(b"public_id=a/b&version=12secret").hexdigest()
    assert md.verify_upload_response(public_id="a/b", version=12, signature=sig, api_secret="secret")
    assert not md.verify_upload_response(public_id="a/c", version=12, signature=sig, api_secret="secret")
    assert not md.verify_upload_response(public_id="a/b", version=12, signature="", api_secret="secret")


def test_sensitive_media_urls_are_blurred_and_video_frames_are_spread_out():
    assert "e_blur" in md.image_url("c", "p", blur=True) and "e_blur" not in md.image_url("c", "p")
    assert md.frame_offsets(30, 5) == [5.0, 10.0, 15.0, 20.0, 25.0]
    assert md.frame_offsets(None, 5) == [0.5]
    assert len(md.frame_urls_for_check("c", "p", 60, 5)) == 5


# ---------------------------------------------------------------- service helpers
def test_hashtags_are_extracted_lowercased_and_deduplicated():
    assert extract_hashtags("Lagos #Beach #beach #Food2026 #a") == ["beach", "food2026"]
    assert extract_hashtags(None) == []


def test_cursor_round_trips_and_garbage_is_rejected():
    uid = uuid.uuid4()
    assert decode_cursor(encode_cursor(NOW, uid)) == (NOW, uid)
    assert decode_cursor(None) is None
    with pytest.raises(ValidationAppError):
        decode_cursor("not-a-cursor")


def test_only_giphys_own_hosts_are_accepted_for_gif_comments():
    assert is_giphy_url("https://media2.giphy.com/media/abc/giphy.gif")
    assert not is_giphy_url("http://media.giphy.com/x.gif")
    assert not is_giphy_url("https://evil.com/giphy.com/x.gif")
    assert not is_giphy_url("https://giphy.com.evil.com/x.gif")


# ---------------------------------------------------------------- non-destructive edits
def test_edits_keep_only_valid_values():
    assert md.clean_edits("video", {"filter": "nope", "trim": [5, 2]}, 30) is None
    e = md.clean_edits("video", {"filter": "sepia", "trim": [2, 12], "mute": True, "cover_s": 5}, 30)
    assert e == {"filter": "sepia", "trim": [2.0, 12.0], "mute": True, "cover_s": 5.0}
    assert "cover_s" not in md.clean_edits("video", {"filter": "mono", "trim": [2, 12], "cover_s": 20}, 30)   # cover must be inside the trim
    assert md.clean_edits("image", {"filter": "vivid", "trim": [1, 3], "mute": True}, None) == {"filter": "vivid"}  # images only take filters
    assert md.clean_edits("video", {"trim": [0, 30]}, 30) is None                                              # trimming nothing is not an edit


def test_edits_change_delivery_urls_but_never_the_original():
    e = {"filter": "noir", "trim": [2.0, 12.0], "mute": True, "cover_s": 5.0}
    mp4 = md.video_mp4_url("c", "p", edits=e)
    assert "so_2.0,eo_12.0,ac_none" in mp4 and "e_grayscale" in mp4 and mp4.index("so_2.0") < mp4.index("w_720")
    assert "so_5.0" in md.video_poster_url("c", "p", edits=e) and "eo_" not in md.video_poster_url("c", "p", edits=e)
    assert md.edited_duration(30, e) == 10.0 and md.edited_duration(30, None) == 30
    assert md.image_url("c", "p") == md.image_url("c", "p", edits=None)
