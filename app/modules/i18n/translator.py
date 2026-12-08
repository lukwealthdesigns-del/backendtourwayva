"""
Pure helpers for translating the interface text: flattening, batching, prompt, parsing and validating model output.
Stdlib only, so every rule (especially "never lose a {{placeholder}}") is unit-tested without a model or a database.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from typing import Any, Iterable

_PLACEHOLDER = re.compile(r"\{\{\s*[\w.\-]+\s*\}\}")
_PLURAL_ALIASES = ("_zero", "_two", "_few", "_many")
BRAND_TERMS = ("TourWayva", "Tour-Wayva", "Wayva", "GIF", "GIPHY", "Moments", "AI", "PDF", "Paystack")


def flatten(d: dict, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(flatten(v, key + "."))
        elif isinstance(v, str):
            out[key] = v
    return out


def unflatten(flat: dict[str, str]) -> dict:
    root: dict[str, Any] = {}
    for key, value in flat.items():
        node = root
        parts = key.split(".")
        for p in parts[:-1]:
            node = node.setdefault(p, {})
            if not isinstance(node, dict):
                break
        else:
            node[parts[-1]] = value
    return root


def text_hash(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:10]


def bundle_hash(bundle: dict) -> str:
    return hashlib.sha256(json.dumps(bundle, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def placeholders(s: str) -> Counter:
    return Counter(re.sub(r"\s+", "", m) for m in _PLACEHOLDER.findall(s))


def needs_translation(flat_source: dict[str, str], done_src: dict[str, str]) -> dict[str, str]:
    """Keys that are new, or whose English text changed since they were translated."""
    return {k: v for k, v in flat_source.items() if done_src.get(k) != text_hash(v)}


def batches(items: dict[str, str], max_keys: int = 60, max_chars: int = 7000) -> Iterable[dict[str, str]]:
    cur: dict[str, str] = {}
    size = 0
    for k, v in items.items():
        if cur and (len(cur) >= max_keys or size + len(v) > max_chars):
            yield cur
            cur, size = {}, 0
        cur[k] = v
        size += len(v)
    if cur:
        yield cur


def system_prompt(language_name: str, code: str) -> str:
    return (
        f"You translate the user interface of a travel-planning app from English into {language_name} (language code '{code}'). "
        "You receive a JSON object mapping keys to English strings. Reply with ONLY a JSON object with the SAME keys and the translated strings.\n"
        "Rules: keep every {{placeholder}} exactly as written (same names, same count); keep HTML-free plain text; keep these names untranslated: "
        + ", ".join(BRAND_TERMS) + "; use natural, friendly, concise wording suited to a mobile app and the way people in that language actually "
        "speak; keep punctuation style natural for the language; keep emoji and symbols; do not add explanations or extra keys; "
        "if a string is a single proper noun or code, return it unchanged."
    )


def parse_model_json(text: str) -> dict[str, str]:
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S)
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in model output")
    data = json.loads(t[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("model output is not an object")
    return {str(k): v for k, v in data.items() if isinstance(v, str)}


def valid_translation(source: str, translated: str) -> bool:
    """Accept only a translation that keeps every placeholder, is not empty and is not absurdly long or short."""
    if not translated or not translated.strip():
        return False
    if placeholders(source) != placeholders(translated):
        return False
    if len(translated) > max(40, len(source) * 6):
        return False
    return not ("\x00" in translated)


def accept(batch: dict[str, str], model_out: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """(accepted translations, keys that were missing or invalid and will stay English for now)."""
    ok: dict[str, str] = {}
    bad: list[str] = []
    for k, src in batch.items():
        t = model_out.get(k)
        if t is not None and valid_translation(src, t):
            ok[k] = t.strip()
        else:
            bad.append(k)
    return ok, bad


def with_plural_aliases(flat: dict[str, str]) -> dict[str, str]:
    """A language may need plural categories (few, many, two, zero) that the source does not spell out: reuse the `_other` text for them so a
    count never falls through to English."""
    out = dict(flat)
    for k, v in flat.items():
        if k.endswith("_other"):
            base = k[: -len("_other")]
            for suffix in _PLURAL_ALIASES:
                out.setdefault(base + suffix, v)
    return out


def final_bundle(translated: dict[str, str], overrides: dict[str, str]) -> dict:
    flat = with_plural_aliases({**translated, **overrides})          # an editor's correction always wins
    return unflatten(flat)
