"""visajobs daily list (github.com/Lamiiine/Awesome-daily-list-of-visa-sponsored-jobs).

A community list refreshed daily, published as a public JSON file in the repo. Every entry quotes
the posting's sponsorship or relocation wording and links straight to the employer's application
page, which makes it small but high-signal. We pass the quote to the visa analyst.
"""
from __future__ import annotations

import time

import httpx

from ..domain.models import Job, html_to_text, iso_day

FEED = "https://raw.githubusercontent.com/Lamiiine/Awesome-daily-list-of-visa-sponsored-jobs/main/jobList.json"


def parse(items: list[dict], today: str | None = None) -> list[Job]:
    today = today or time.strftime("%Y-%m-%d")
    jobs = []
    for it in items:
        url = it.get("apply_url") or ""
        if not url.startswith("http"):
            continue
        if (it.get("valid_through") or "9999") < today:      # deadline passed
            continue
        evidence = " ".join(x for x in (it.get("visa"), it.get("sponsorship_quote"),
                                        it.get("reloc"), it.get("relocation_quote")) if x)
        body = html_to_text(it.get("body") or it.get("summary") or it.get("excerpt") or "")
        jobs.append(Job(
            source="visajobs",
            source_id=url,
            title=it.get("position", ""),
            company=it.get("company", ""),
            location=it.get("location") or it.get("country", ""),
            url=url,
            description=(f"[Sponsorship evidence from visajobs list: {evidence}]\n\n" if evidence else "") + body,
            remote=(it.get("jobLocationType") == "TELECOMMUTE"),
            posted_at=iso_day(it.get("post_date")),
            visa_hint=(it.get("sponsorship_evidence") == "confirmed") or None,
        ))
    return jobs


def fetch(client: httpx.Client) -> list[Job]:
    r = client.get(FEED)
    r.raise_for_status()
    return parse(r.json())
