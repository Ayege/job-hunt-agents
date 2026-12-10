"""Job Bank (Government of Canada, jobbank.gc.ca): saved searches by occupation (NOC 2021 codes).

Configure one or more search URLs exactly as you build them on Job Bank, e.g. with filters for
occupations (fn21=...) and "Canadians and international candidates" (fglo=1), in
hunt.source_options.jobbank_searches. fglo=1 means the employer accepts applicants with or without
a Canadian work permit, so those jobs are flagged as visa-friendly.

Polite by design: robots.txt asks for a 5-second crawl delay, which infra/http.py enforces for this
host (search pages, detail pages and link checks alike). Results come from the server-rendered
search pages (25 per page); the Atom feed only carries the newest few, so it isn't used.
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import httpx

from ..domain.models import Job, html_to_text

HOST = "https://www.jobbank.gc.ca"
_ARTICLE = re.compile(r"<article[^>]*>(.*?)</article>", re.S)


def _text(pattern: str, html: str) -> str:
    m = re.search(pattern, html, re.S)
    return re.sub(r"\s+", " ", html_to_text(m.group(1))).strip() if m else ""


def _date(text: str) -> str:
    try:
        return datetime.strptime(text.strip(), "%B %d, %Y").date().isoformat()
    except ValueError:
        return ""


def parse_search(html: str, international: bool = False) -> list[Job]:
    """Jobs from one Job Bank search-results page."""
    jobs = []
    for art in _ARTICLE.findall(html):
        m = re.search(r"/jobsearch/jobposting/(\d+)", art)
        if not m:
            continue
        posting_id = m.group(1)
        title = _text(r'<span class="noctitle">(.*?)</span>', art)
        location = _text(r'<li class="location">(.*?)</li>', art).replace("Location", "").strip()
        salary = _text(r'<li class="salary">(.*?)</li>', art).replace("Salary", "").strip()
        flags = [_text(rf'<span class="{c}">(.*?)</span>', art) for c in ("telework", "appmethod")]
        jobs.append(Job(
            source="jobbank",
            source_id=posting_id,
            title=title[:1].upper() + title[1:],
            company=_text(r'<li class="business">(.*?)</li>', art),
            location=f"{location}, Canada" if location else "Canada",
            url=f"{HOST}/jobsearch/jobposting/{posting_id}",
            remote="remote" in " ".join(flags).lower(),
            posted_at=_date(_text(r'<li class="date">(.*?)</li>', art)),
            tags=[t for t in (salary, *flags) if t],
            visa_hint=True if international else None,
        ))
    return jobs


def parse_detail(html: str) -> str:
    """The posting's text, from 'Job details' onward (tasks, requirements, who can apply)."""
    m = re.search(r"<main[^>]*>(.*?)</main>", html, re.S)
    body = re.sub(r"<(script|style|nav|header|footer)[^>]*>.*?</\1>", " ", m.group(1) if m else html, flags=re.S)
    text = re.sub(r"\n\s*\n+", "\n", html_to_text(body))
    start = text.find("Job details")
    return text[start:].strip() if start >= 0 else text.strip()


def _page_url(search_url: str, page: int) -> str:
    parts = urlparse(search_url)
    query = parse_qs(parts.query, keep_blank_values=True)
    query["page"] = [str(page)]
    return urlunparse(parts._replace(query=urlencode(query, doseq=True)))


def fetch(client: httpx.Client, search_url: str, max_pages: int = 3, max_details: int = 40) -> list[Job]:
    """All jobs for one saved search, with full descriptions for the first `max_details`.
    The per-host crawl delay is applied by the client (infra/http.py)."""
    international = "fglo=1" in search_url
    jobs: list[Job] = []
    seen: set[str] = set()
    for page in range(1, max_pages + 1):
        r = client.get(_page_url(search_url, page))
        r.raise_for_status()
        found = [j for j in parse_search(r.text, international) if j.source_id not in seen]
        if not found:
            break
        seen.update(j.source_id for j in found)
        jobs.extend(found)
    for job in jobs[:max_details]:
        d = client.get(job.url)
        if d.status_code == 200:
            job.description = parse_detail(d.text)
    return jobs
