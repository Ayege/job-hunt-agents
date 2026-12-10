"""Deterministic pre-filter. Lesson #1 of agent design: don't pay a model to do what an `if` can do.

Runs before any agent sees a job, so obvious misses (US roles, internships, wrong country)
cost nothing. Only jobs that pass reach the agents.
"""
from __future__ import annotations

import re

from ..domain.models import Job
from ..domain.rules import is_excluded, title_excluded

REMOTE_EU = re.compile(r"\b(remote|emea|europe|eu)\b", re.I)


def check(job: Job, profile: dict) -> tuple[bool, str]:
    """Returns (keep, reason)."""
    search = profile.get("search", {})
    title = job.title.lower()
    location = job.location.lower()

    names = search.get("exclude_companies") or []
    if is_excluded(job.company, job.url, names):
        hit = next(n for n in names if n.lower() in f"{job.company} {job.url}".lower())
        return False, f"excluded company '{hit}'"

    word = title_excluded(job.title, search.get("exclude_title_words"))
    if word:
        return False, f"title contains '{word}'"

    for country in search.get("exclude_countries", []):
        if re.search(rf"\b{re.escape(country.lower())}\b", location):
            return False, f"location in excluded country '{country}'"

    targets = [c.lower() for c in search.get("target_countries", [])]
    if targets and location:
        in_target = any(c in location for c in targets)
        if not in_target and not (job.remote and REMOTE_EU.search(location + " remote")):
            # Many boards write only the city ("Berlin"). Keep unknowns for the agents
            # unless the source is a German-only board, where every job is in Germany.
            if job.source != "bundesagentur" and _looks_foreign(location):
                return False, f"location '{job.location}' not in target countries"

    keywords = [k.lower() for k in search.get("keywords", [])]
    haystack = f"{title} {' '.join(job.tags).lower()}"
    occupation_filtered = job.source == "jobbank"   # your saved search already picked the occupations
    if keywords and not occupation_filtered and not any(_loose_match(k, haystack) for k in keywords):
        return False, "title does not match any search keyword"

    return True, "passed"


# Places that are clearly not a target country (only consulted when the location matched none of
# your target_countries, so adding e.g. France to the targets still works). Extend as needed.
_FOREIGN_HINTS = (
    # outside Europe
    "india", "united states", "usa", "canada", "brazil", "mexico", "singapore", "australia",
    "philippines", "pakistan", "nigeria", "china", "japan", "tokyo", "israel", "tel aviv", "dubai",
    "new york", "san francisco", "california", "texas", "boston", "seattle", "chicago", "austin",
    "atlanta", "toronto", "vancouver", "bangalore", "bengaluru", "hyderabad", "buenos aires",
    # Europe, often outside the EU-visa targets
    "united kingdom", "england", "scotland", "wales", "london", "manchester", "edinburgh", "cardiff",
    "switzerland", "zurich", "zürich", "geneva", "basel", "france", "paris", "lyon", "italy", "milan",
    "poland", "warsaw", "krakow", "romania", "bucharest", "czech", "prague", "cyprus", "limassol",
    "serbia", "belgrade", "turkey", "istanbul", "ukraine", "kyiv",
)


def _looks_foreign(location: str) -> bool:
    return any(h in location for h in _FOREIGN_HINTS)


_GENERIC = {"engineer", "architect", "specialist", "senior", "lead", "manager", "developer"}


def _loose_match(keyword: str, haystack: str) -> bool:
    """'cloud security engineer' matches when at least half of its specific words
    ('cloud', 'security') appear in the title. Generic words like 'engineer' don't count,
    so 'Mechanical Engineer' never matches."""
    words = [w for w in keyword.split() if w not in _GENERIC]
    if not words:
        return False
    hits = sum(1 for w in words if re.search(rf"\b{re.escape(w)}\b", haystack))
    return hits >= (len(words) + 1) // 2
