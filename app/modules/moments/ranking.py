"""
"For you" ranking and the interest profile behind it. Pure (stdlib only).

A post's score blends four things:
  affinity  how much this person's past behaviour (likes, comments, shares, watch time, follows) points at the post's
            hashtags, destination and author, with older behaviour fading (half-life 14 days)
  quality   how much people engage with it relative to how often it is seen (smoothed, so 1 like on 1 view is not a hit)
  recency   newer posts first, fading over days
  social    a boost for accounts the person follows
plus a little randomness, a share of slots reserved for fresh posts with few views (so new creators get seen), and a
rule that the same author never fills more than two slots in a row.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable, Mapping, Optional, Sequence

HALF_LIFE_DAYS = 14.0
# How much each action says about taste.
ACTION_WEIGHTS = {
    "view_complete": 0.5, "view_partial": 0.1, "skip": -0.3, "like": 1.0, "unlike": -1.0,
    "comment": 1.5, "share": 2.0, "follow": 2.0, "unfollow": -2.0,
}
MAX_INTEREST = 20.0


def decayed(weight: float, updated_at: datetime, now: datetime) -> float:
    age_days = max(0.0, (now - updated_at).total_seconds() / 86400.0)
    return weight * (0.5 ** (age_days / HALF_LIFE_DAYS))


def bump(current_decayed: float, action: str) -> float:
    """New stored weight after `action`, starting from the already-decayed current weight."""
    return max(-MAX_INTEREST, min(MAX_INTEREST, current_decayed + ACTION_WEIGHTS.get(action, 0.0)))


@dataclass
class Profile:
    """Decayed weights by kind: tags, destinations, authors (keys lower-cased)."""
    tags: dict[str, float] = field(default_factory=dict)
    destinations: dict[str, float] = field(default_factory=dict)
    authors: dict[str, float] = field(default_factory=dict)
    following: frozenset = frozenset()

    @property
    def is_cold(self) -> bool:
        return not (self.tags or self.destinations or self.authors)


@dataclass
class Candidate:
    id: str
    author_id: str
    published_at: datetime
    hashtags: Sequence[str] = ()
    destination: Optional[str] = None
    likes: int = 0
    comments: int = 0
    shares: int = 0
    views: int = 0


def _squash(x: float) -> float:
    """Map any real number to (0,1) smoothly, so one strong signal cannot swamp the rest."""
    return 1.0 / (1.0 + math.exp(-x / 3.0))


def affinity(c: Candidate, p: Profile) -> float:
    total = sum(p.tags.get(t.lower(), 0.0) for t in c.hashtags[:10])
    if c.destination:
        total += 1.5 * p.destinations.get(c.destination.lower(), 0.0)
    total += 1.2 * p.authors.get(c.author_id, 0.0)
    return _squash(total)


def quality(c: Candidate) -> float:
    # Smoothed engagement per view (a prior of 20 views at a 5% rate keeps tiny samples honest).
    weighted = c.likes + 3 * c.comments + 4 * c.shares
    rate = (weighted + 1.0) / (c.views + 20.0)
    return min(1.0, rate * 4.0)


def recency(c: Candidate, now: datetime) -> float:
    age_h = max(0.0, (now - c.published_at).total_seconds() / 3600.0)
    return 1.0 / (1.0 + age_h / 36.0)


def score(c: Candidate, p: Profile, now: datetime, rng: Optional[random.Random] = None) -> float:
    social = 1.0 if c.author_id in p.following else 0.0
    wa = 0.20 if p.is_cold else 0.40           # a brand-new account has no history: lean on quality and recency
    s = wa * affinity(c, p) + 0.28 * quality(c) + 0.22 * recency(c, now) + 0.12 * social
    if rng is not None:
        s += rng.uniform(0.0, 0.04)
    return s


def rank(candidates: Iterable[Candidate], profile: Profile, now: Optional[datetime] = None, *, limit: int = 20,
         fresh_share: float = 0.15, rng: Optional[random.Random] = None, max_run_per_author: int = 2) -> list[str]:
    """Ids in display order: best-first with author diversity, with a share of slots kept for fresh low-view posts."""
    now = now or datetime.now(timezone.utc)
    rng = rng or random.Random()
    scored = sorted(((score(c, profile, now, rng), c) for c in candidates), key=lambda x: x[0], reverse=True)
    n_fresh = int(round(limit * fresh_share))
    fresh_pool = [c for _, c in scored if c.views < 30]
    rng.shuffle(fresh_pool)
    fresh_ids = {c.id for c in fresh_pool[:n_fresh]}

    ordered: list[Candidate] = [c for _, c in scored if c.id not in fresh_ids]
    fresh = [c for c in fresh_pool if c.id in fresh_ids]
    # Interleave: a fresh post roughly every 1/fresh_share slots.
    step = max(2, int(round(1 / fresh_share))) if fresh_share > 0 else 10 ** 9
    merged: list[Candidate] = []
    fi = 0
    for i, c in enumerate(ordered):
        merged.append(c)
        if fresh and (i + 1) % step == 0 and fi < len(fresh):
            merged.append(fresh[fi]); fi += 1
    merged.extend(fresh[fi:])

    out: list[Candidate] = []
    deferred: list[Candidate] = []

    def run_len(author: str) -> int:
        n = 0
        for prev in reversed(out):
            if prev.author_id != author:
                break
            n += 1
        return n

    def flush() -> None:                       # a held-back post goes in as soon as it no longer makes a run
        moved = True
        while moved and len(out) < limit:
            moved = False
            for held in deferred:
                if run_len(held.author_id) < max_run_per_author:
                    out.append(held); deferred.remove(held); moved = True
                    break

    for c in merged:
        if len(out) >= limit:
            break
        if run_len(c.author_id) >= max_run_per_author:
            deferred.append(c)
        else:
            out.append(c)
            flush()
    for c in deferred:                          # not enough variety left: fill the remaining slots anyway
        if len(out) >= limit:
            break
        out.append(c)
    return [c.id for c in out[:limit]]
