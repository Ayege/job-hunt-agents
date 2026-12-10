"""Arbeitnow: a Berlin job board focused on English-speaking and visa-sponsored roles.

Free public API, no key: https://www.arbeitnow.com/api/job-board-api
`visa_sponsorship=true` limits results to employers that flag sponsorship.
"""
from __future__ import annotations

import httpx

from ..domain.models import Job, epoch_day, html_to_text

API = "https://www.arbeitnow.com/api/job-board-api"


def parse(payload: dict) -> list[Job]:
    jobs = []
    for item in payload.get("data", []):
        jobs.append(Job(
            source="arbeitnow",
            source_id=str(item.get("slug", "")),
            title=item.get("title", ""),
            company=item.get("company_name", ""),
            location=item.get("location", ""),
            url=item.get("url", ""),
            description=html_to_text(item.get("description")),
            remote=bool(item.get("remote")),
            posted_at=epoch_day(item.get("created_at")),
            tags=list(item.get("tags") or []),
            visa_hint=True,  # we only ask the API for sponsoring employers
        ))
    return jobs


def fetch(client: httpx.Client, max_pages: int = 3) -> list[Job]:
    jobs: list[Job] = []
    url: str | None = API
    params: dict | None = {"visa_sponsorship": "true"}
    for _ in range(max_pages):
        if not url:
            break
        resp = client.get(url, params=params)
        resp.raise_for_status()
        payload = resp.json()
        jobs.extend(parse(payload))
        url = (payload.get("links") or {}).get("next")
        params = None  # the "next" link already carries the query string
    return jobs
