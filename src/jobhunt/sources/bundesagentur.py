"""Bundesagentur für Arbeit Jobbörse: Germany's federal job board, the largest in the country.

Public API documented by the community bundesAPI project (github.com/bundesAPI/jobsuche-api).
It needs the public client id `jobboerse-jobsuche` in the X-API-Key header, no account.
German search terms work best ("Cloud Security", "DevOps", "Kubernetes" work as-is).
"""
from __future__ import annotations

import httpx

from ..domain.models import Job

# v4 now answers 403; v6 is live (checked 2026-12-01) and returns `ergebnisliste`.
API = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs"
HEADERS = {"X-API-Key": "jobboerse-jobsuche"}


def _parse_v6(s: dict) -> Job:
    raw = [(loc.get("adresse") or {}).get("ort") for loc in s.get("stellenlokationen") or []]
    places: list[str] = [str(p) for p in raw if p]
    location = ", ".join(places[:3]) + (" +more" if len(places) > 3 else "")
    refnr = s.get("referenznummer", "")
    return Job(
        source="bundesagentur",
        source_id=refnr,
        title=s.get("stellenangebotsTitel") or s.get("hauptberuf", ""),
        company=s.get("firma", ""),
        location=f"{location}, Germany" if location else "Germany",
        url=s.get("externeURL") or f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}",
        remote=bool(s.get("homeofficemoeglich")),
        posted_at=s.get("datumErsteVeroeffentlichung", ""),
    )


def _parse_v4(s: dict) -> Job:
    place = s.get("arbeitsort") or {}
    refnr = s.get("refnr", "")
    return Job(
        source="bundesagentur",
        source_id=refnr,
        title=s.get("titel") or s.get("beruf", ""),
        company=s.get("arbeitgeber", ""),
        location=", ".join(str(p) for p in (place.get("ort"), place.get("land")) if p),
        url=s.get("externeUrl") or f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}",
        posted_at=s.get("aktuelleVeroeffentlichungsdatum", ""),
    )


def parse(payload: dict) -> list[Job]:
    """Accepts both the current v6 shape (`ergebnisliste`) and the old v4 one (`stellenangebote`)."""
    return ([_parse_v6(s) for s in payload.get("ergebnisliste") or []]
            + [_parse_v4(s) for s in payload.get("stellenangebote") or []])


def fetch(client: httpx.Client, keyword: str, days: int = 7, size: int = 50) -> list[Job]:
    params: dict[str, str | int] = {
        "was": keyword,
        "angebotsart": 1,          # 1 = regular jobs
        "veroeffentlichtseit": days,
        "page": 1,
        "size": size,
    }
    r = client.get(API, params=params, headers=HEADERS)
    r.raise_for_status()
    return parse(r.json())
