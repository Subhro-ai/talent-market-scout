import re

TITLE_NOISE = {"senior", "sr", "junior", "jr", "lead", "principal", "staff", "i", "ii", "iii", "iv", "the", "and", "of", "for", "remote"}


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9+#]+", text.lower()) if t not in TITLE_NOISE]


def title_matches(title: str, variants: list[str]) -> bool:
    """True if every meaningful word of some search variant appears in the posting title."""
    # Adzuna's `what` matches the whole description, so a "data analyst" search
    # also returns sales roles that mention data. Comparing on 5-char prefixes
    # lets "analyst" match "analytics" and "engineer" match "engineering".
    words = {t[:5] for t in _tokens(title)}
    for v in variants:
        needed = {t[:5] for t in _tokens(v)}
        if needed and needed <= words:
            return True
    return False
