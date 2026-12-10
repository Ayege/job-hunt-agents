"""EURES: the European Commission's job mobility portal, built for people moving to work in
another European country. It aggregates the public employment services of every EU/EEA country
(the Bundesagentur, Arbetsförmedlingen, UWV, SEPE, IEFP and others), so one search covers all of
your target countries.

Public JSON endpoints used by the portal itself (europa.eu/eures/portal/jv-se), no key:
  POST /eures/api/jv-searchengine/public/jv-search/search   search (title keywords, countries)
  GET  /eures/api/jv-searchengine/public/jv/id/<id>          one posting, incl. how to apply

We keep a posting only when its details name an employer application link (a web address in the
contact data or the application instructions) and its application deadline has not passed, so
every EURES job that reaches you can be applied to with one click.
"""
from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from ..domain.models import GUESSED_COMPANY, Job, html_to_text, place

log = logging.getLogger(__name__)

API = "https://europa.eu/eures/api/jv-searchengine/public"
PORTAL = "https://europa.eu/eures/portal/jv-se/jv-details/{id}?lang=en"

COUNTRY_CODES = {
    "Germany": "de", "Netherlands": "nl", "Spain": "es", "Portugal": "pt", "Ireland": "ie",
    "Belgium": "be", "Luxembourg": "lu", "Austria": "at", "Denmark": "dk", "Sweden": "se",
    "Finland": "fi", "Norway": "no", "France": "fr", "Italy": "it", "Poland": "pl",
    "Czechia": "cz", "Estonia": "ee", "Malta": "mt", "Switzerland": "ch",
}
COUNTRY_NAMES = {v: k for k, v in COUNTRY_CODES.items()}

_URL = re.compile(r"https?://[^\s<>\"'),;]+", re.I)


def search_body(keyword: str, countries: list[str], page: int = 1, per_page: int = 50,
                period: str = "LAST_WEEK") -> dict:
    return {
        "resultsPerPage": per_page, "page": page, "sortSearch": "BEST_MATCH",
        "keywords": [{"keyword": keyword, "specificSearchCode": "TITLE"}],
        "publicationPeriod": period, "occupationUris": [], "skillUris": [],
        "requiredExperienceCodes": [], "positionScheduleCodes": [], "sectorCodes": [],
        "educationAndQualificationLevelCodes": [], "positionOfferingCodes": [],
        "locationCodes": countries, "euresFlagCodes": [], "otherBenefitsCodes": [],
        "requiredLanguages": [], "minNumberPost": None, "sessionId": "jobhunt",
    }


def apply_url(profile: dict) -> str:
    """The employer's application link from a posting's details, or '' if there is none."""
    for contact in profile.get("personContacts") or []:
        for web in (contact.get("communications") or {}).get("webProfiles") or []:
            uri = (web.get("uri") or "").strip()
            if uri.startswith("http"):
                return uri
    for instruction in profile.get("applicationInstructions") or []:
        match = _URL.search(instruction or "")
        if match:
            return match.group(0).rstrip(".")
    return ""


def _company_from_url(url: str) -> str:
    """Many national feeds omit the employer name; the careers site's domain is the next best hint
    (werkenbijeneco.nl -> eneco.nl). Marked with '~' so it reads as a guess."""
    host = re.sub(r"^(www|jobs|careers|karriere|werkenbij|werken|vacatures)\.", "",
                  re.sub(r"^https?://", "", url).split("/")[0].lower())
    host = re.sub(r"^(werkenbij|werkenbijde|werkenbijhet|careersat|karriere-)", "", host)
    return f"{GUESSED_COMPANY}{host}" if host else ""


def parse_detail(detail: dict, now_ms: int | None = None) -> Job | None:
    """One posting's details -> Job, or None if it has no direct apply link or has expired."""
    profiles = detail.get("jvProfiles") or {}
    if not profiles:
        return None
    lang = "en" if "en" in profiles else (detail.get("preferredLanguage") or next(iter(profiles)))
    p = profiles.get(lang) or next(iter(profiles.values()))
    deadline = p.get("lastApplicationDate")
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    if deadline and int(deadline) < now_ms:
        return None
    url = apply_url(p)
    if not url:
        return None
    locs = p.get("locations") or []
    places = []
    for loc in locs[:3]:
        country = COUNTRY_NAMES.get((loc.get("countryCode") or "").lower(), (loc.get("countryCode") or "").upper())
        places.append(place((loc.get("cityName") or "").strip().title(), country))
    employer = (p.get("employer") or {}).get("name") or (detail.get("employer") or {}).get("name") \
        or _company_from_url(url)
    created = detail.get("creationDate")
    return Job(
        source="eures",
        source_id=str(detail.get("id", "")),
        title=p.get("title", ""),
        company=employer,
        location=" / ".join(dict.fromkeys(places)),
        url=url,
        description=html_to_text(p.get("description")),
        posted_at=time.strftime("%Y-%m-%d", time.gmtime(created / 1000)) if created else "",
        tags=[f"eures:{lang}", PORTAL.format(id=detail.get("id", ""))],
    )


def fetch(client: httpx.Client, keywords: list[str], countries: list[str],
          per_keyword: int = 50, period: str = "LAST_WEEK") -> list[Job]:
    codes = [COUNTRY_CODES[c] for c in countries if c in COUNTRY_CODES]
    ids: dict[str, None] = {}
    for kw in keywords:
        try:
            r = client.post(f"{API}/jv-search/search", json=search_body(kw, codes, per_page=per_keyword,
                                                                       period=period))
            r.raise_for_status()
            for jv in r.json().get("jvs") or []:
                ids.setdefault(jv["id"], None)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            log.warning("eures search %r failed: %s", kw, exc)

    def detail(jid: str) -> Job | None:
        try:
            r = client.get(f"{API}/jv/id/{jid}", params={"lang": "en"})
            r.raise_for_status()
            return parse_detail(r.json())
        except (httpx.HTTPError, ValueError) as exc:
            log.info("eures detail %s failed: %s", jid, exc)
            return None

    with ThreadPoolExecutor(8) as pool:
        return [j for j in pool.map(detail, ids) if j]
