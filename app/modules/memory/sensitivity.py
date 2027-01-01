"""
Details that are never learned from conversation on the Companion's own initiative. People can still
type them into their memory list themselves. Travel needs (diet, accessibility) are allowed.
"""
from __future__ import annotations

import re

_SENSITIVE = re.compile(
    r"\b(diagnos\w*|disease|illness|cancer|hiv|diabet\w*|depress\w*|anxiety|therapy|medication|pregnan\w*|miscarr\w*|"
    r"christian|muslim|jewish|hindu|buddhist|atheist|religio\w*|church|mosque|"
    r"gay|lesbian|bisexual|transgender|sexual\w*|"
    r"politic\w*|election|votes? for|"
    r"ethnic\w*|race is|tribe|"
    r"salary|income|debt|loan|bankrupt\w*|bank account|"
    r"immigra\w*|asylum|deport\w*|visa refus\w*|"
    r"arrest\w*|convict\w*|criminal|passport number)\b", re.I)


def is_sensitive(text: str) -> bool:
    return bool(_SENSITIVE.search(text or ""))
