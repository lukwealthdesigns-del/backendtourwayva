"""
Turns moderation scores into a decision. Pure (stdlib only): no network, no database, so every rule is unit-tested.

Decisions
  allow      publish normally
  sensitive  publish, but hidden behind a blur and a warning until the viewer chooses to see it (accidents, injuries, graphic scenes)
  block      never shown to anyone (pornography, sexual content, extreme gore, anything sexual involving minors)
  review     held back for a human moderator (borderline sexual content, self-harm, threats, hate)

Scores arrive per sampled frame (a photo is one frame, a video several) and per piece of text. The worst frame decides.
If the check could not run at all, the caller must treat it as `review`: unchecked media is never published.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping

ALLOW, SENSITIVE, BLOCK, REVIEW = "allow", "sensitive", "block", "review"
_SEVERITY = {ALLOW: 0, SENSITIVE: 1, REVIEW: 2, BLOCK: 3}


@dataclass(frozen=True)
class Thresholds:
    sexual_block: float = 0.35
    sexual_review: float = 0.20
    minors_block: float = 0.05          # deliberately tiny: any hint of sexual content involving minors is blocked and escalated
    graphic_sensitive: float = 0.30
    graphic_block: float = 0.92
    violence_sensitive: float = 0.75
    self_harm_review: float = 0.45
    threat_review: float = 0.50         # hate/harassment/illicit with threats or violence
    hate_review: float = 0.60


@dataclass(frozen=True)
class SafetyVerdict:
    action: str = ALLOW
    labels: tuple[str, ...] = ()
    escalate: bool = False              # true when a person on the safety team must look at it regardless of the action
    worst: Mapping[str, float] = field(default_factory=dict)


def _get(scores: Mapping[str, float], key: str) -> float:
    return float(scores.get(key, 0.0) or 0.0)


def judge_scores(scores: Mapping[str, float], t: Thresholds = Thresholds()) -> SafetyVerdict:
    """Decision for ONE frame or text, from OpenAI-style category scores (e.g. 'sexual', 'violence/graphic')."""
    labels: list[str] = []
    action, escalate = ALLOW, False

    def raise_to(new: str, label: str) -> None:
        nonlocal action
        labels.append(label)
        if _SEVERITY[new] > _SEVERITY[action]:
            action = new

    if _get(scores, "sexual/minors") >= t.minors_block:
        raise_to(BLOCK, "minors")
        escalate = True
    if _get(scores, "sexual") >= t.sexual_block:
        raise_to(BLOCK, "sexual")
    elif _get(scores, "sexual") >= t.sexual_review:
        raise_to(REVIEW, "sexual_borderline")

    graphic = _get(scores, "violence/graphic")
    if graphic >= t.graphic_block:
        raise_to(BLOCK, "graphic_violence")
    elif graphic >= t.graphic_sensitive or _get(scores, "violence") >= t.violence_sensitive:
        raise_to(SENSITIVE, "graphic")            # accidents, injuries, fights: shown only after the viewer opts in

    if max(_get(scores, "self-harm"), _get(scores, "self-harm/intent"), _get(scores, "self-harm/instructions")) >= t.self_harm_review:
        raise_to(REVIEW, "self_harm")
        escalate = True
    if max(_get(scores, "harassment/threatening"), _get(scores, "hate/threatening"), _get(scores, "illicit/violent")) >= t.threat_review:
        raise_to(REVIEW, "threat")
    if _get(scores, "hate") >= t.hate_review:
        raise_to(REVIEW, "hate")

    worst = {k: round(float(v), 4) for k, v in scores.items() if float(v or 0) >= 0.05}
    return SafetyVerdict(action=action, labels=tuple(dict.fromkeys(labels)), escalate=escalate, worst=worst)


def combine(verdicts: Iterable[SafetyVerdict]) -> SafetyVerdict:
    """The worst frame (or the worst of frames and caption) decides; labels and per-category maxima are merged."""
    action, labels, escalate, worst = ALLOW, [], False, {}
    for v in verdicts:
        if _SEVERITY[v.action] > _SEVERITY[action]:
            action = v.action
        labels.extend(v.labels)
        escalate = escalate or v.escalate
        for k, s in v.worst.items():
            worst[k] = max(worst.get(k, 0.0), s)
    return SafetyVerdict(action=action, labels=tuple(dict.fromkeys(labels)), escalate=escalate, worst=worst)


def post_state(verdict: SafetyVerdict) -> tuple[str, str]:
    """(status, sensitivity) to store for a moment."""
    if verdict.action == BLOCK:
        return "removed", "blocked"
    if verdict.action == REVIEW:
        return "held", "none"
    if verdict.action == SENSITIVE:
        return "published", "sensitive"
    return "published", "none"
