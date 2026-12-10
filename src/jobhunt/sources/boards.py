"""Company career boards on seven applicant-tracking systems.

Each publishes an official, keyless feed (the same one the company's careers page reads):
  Greenhouse       https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true
  Lever            https://api.lever.co/v0/postings/{token}?mode=json   (lever_eu: api.eu.lever.co)
  (greenhouse_eu: same API, for boards whose pages live on job-boards.eu.greenhouse.io)
  Ashby            https://api.ashbyhq.com/posting-api/job-board/{token}
  SmartRecruiters  https://api.smartrecruiters.com/v1/companies/{token}/postings
  Personio         https://{token}.jobs.personio.de/xml   (or .jobs.personio.com)
  Workable         https://apply.workable.com/api/v1/widget/accounts/{token}?details=true
  Recruitee        https://{token}.recruitee.com/api/offers/
"""
from __future__ import annotations

import httpx
from defusedxml import ElementTree as ET  # untrusted XML: no entity expansion / XXE

from ..domain.models import Job, epoch_day, html_to_text, iso_day, place
from ..domain.rules import ROLE_PATTERN


def parse_greenhouse(token: str, company: str, payload: dict) -> list[Job]:
    return [
        Job(
            source=f"greenhouse:{token}",
            source_id=str(j.get("id")),
            title=j.get("title", ""),
            company=company,
            location=(j.get("location") or {}).get("name", ""),
            url=j.get("absolute_url", ""),
            description=html_to_text(j.get("content")),
            posted_at=iso_day(j.get("updated_at")),
        )
        for j in payload.get("jobs", [])
    ]


def parse_lever(token: str, company: str, payload: list) -> list[Job]:
    jobs = []
    for j in payload:
        cats = j.get("categories") or {}
        jobs.append(Job(
            source=f"lever:{token}",
            source_id=str(j.get("id")),
            title=j.get("text", ""),
            company=company,
            location=cats.get("location", "") or "",
            url=j.get("hostedUrl", ""),
            description=j.get("descriptionPlain") or html_to_text(j.get("description")),
            remote=(j.get("workplaceType") == "remote"),
            posted_at=epoch_day(j.get("createdAt"), millis=True),
            tags=[t for t in (cats.get("team"), cats.get("commitment")) if t],
        ))
    return jobs


def parse_ashby(token: str, company: str, payload: dict) -> list[Job]:
    return [
        Job(
            source=f"ashby:{token}",
            source_id=str(j.get("id")),
            title=j.get("title", ""),
            company=company,
            location=j.get("location", "") or "",
            url=j.get("jobUrl", ""),
            description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
            remote=bool(j.get("isRemote")),
            posted_at=iso_day(j.get("publishedAt")),
        )
        for j in payload.get("jobs", [])
    ]


def parse_smartrecruiters(token: str, company: str, postings: list[dict]) -> list[Job]:
    jobs = []
    for j in postings:
        loc = j.get("location") or {}
        sections = ((j.get("jobAd") or {}).get("sections") or {})
        desc = "\n\n".join(html_to_text((sections.get(k) or {}).get("text"))
                            for k in ("companyDescription", "jobDescription", "qualifications",
                                      "additionalInformation") if sections.get(k))
        jobs.append(Job(
            source=f"smartrecruiters:{token}",
            source_id=str(j.get("id")),
            title=j.get("name", ""),
            company=company or (j.get("company") or {}).get("name", ""),
            location=loc.get("fullLocation") or place(loc.get("city"), (loc.get("country") or "").upper()),
            url=j.get("postingUrl") or f"https://jobs.smartrecruiters.com/{token}/{j.get('id')}",
            description=desc,
            remote=bool(loc.get("remote")),
            posted_at=iso_day(j.get("releasedDate")),
        ))
    return jobs


def parse_personio(token: str, company: str, xml_text: str, host: str = "jobs.personio.de") -> list[Job]:
    root = ET.fromstring(xml_text)
    jobs = []
    for pos in root.iter("position"):
        def get(tag: str, node=pos) -> str:
            return (node.findtext(tag) or "").strip()
        desc = "\n\n".join(f"{(d.findtext('name') or '').strip()}\n{html_to_text(d.findtext('value'))}"
                            for d in pos.iter("jobDescription"))
        jid = get("id")
        offices = [get("office")] + [o.text.strip() for o in pos.iter("additionalOffice") if o.text]
        jobs.append(Job(
            source=f"personio:{token}",
            source_id=jid,
            title=get("name"),
            company=company,
            location=", ".join(dict.fromkeys(o for o in offices if o)),
            url=f"https://{token}.{host}/job/{jid}",
            description=desc,
            posted_at=iso_day(get("createdAt")),
        ))
    return jobs


def parse_workable(token: str, company: str, payload: dict) -> list[Job]:
    jobs = []
    for j in payload.get("jobs", []):
        locs = j.get("locations") or [{"city": j.get("city"), "country": j.get("country")}]
        where = "; ".join(place(loc.get("city"), loc.get("country")) for loc in locs)
        jobs.append(Job(
            source=f"workable:{token}",
            source_id=str(j.get("shortcode") or j.get("id")),
            title=j.get("title", ""),
            company=company or payload.get("name", ""),
            location=where,
            url=j.get("application_url") or j.get("url") or j.get("shortlink", ""),
            description=html_to_text(j.get("description")),
            remote=bool(j.get("telecommuting")),
            posted_at=iso_day(j.get("published_on") or j.get("created_at")),
        ))
    return jobs


def parse_recruitee(token: str, company: str, payload: dict) -> list[Job]:
    jobs = []
    for j in payload.get("offers", []):
        where = j.get("location") or place(j.get("city"), j.get("country"))
        jobs.append(Job(
            source=f"recruitee:{token}",
            source_id=str(j.get("id")),
            title=j.get("title", ""),
            company=company or j.get("company_name", ""),
            location=where,
            url=j.get("careers_apply_url") or j.get("careers_url", ""),
            description=html_to_text((j.get("description") or "") + (j.get("requirements") or "")),
            remote=bool(j.get("remote")),
            posted_at=iso_day(j.get("published_at") or j.get("created_at")),
        ))
    return jobs


# EU-hosted boards (job-boards.eu.greenhouse.io) are served by the same public API host;
# boards-api.eu.greenhouse.io does not exist (no DNS, checked 2026-12-01). Only the apply page differs.
GREENHOUSE_HOSTS = {"greenhouse": "boards-api.greenhouse.io", "greenhouse_eu": "boards-api.greenhouse.io"}
LEVER_HOSTS = {"lever": "api.lever.co", "lever_eu": "api.eu.lever.co"}


def fetch_board(client: httpx.Client, ats: str, token: str, company: str, role_pattern=None) -> list[Job]:
    if ats in GREENHOUSE_HOSTS:
        payload = _get_json(client, f"https://{GREENHOUSE_HOSTS[ats]}/v1/boards/{token}/jobs", {"content": "true"})
        return [_retag(j, ats) for j in parse_greenhouse(token, company, payload)]
    if ats in LEVER_HOSTS:
        payload = _get_json(client, f"https://{LEVER_HOSTS[ats]}/v0/postings/{token}", {"mode": "json"})
        return [_retag(j, ats) for j in parse_lever(token, company, payload)]
    if ats == "ashby":
        return parse_ashby(token, company, _get_json(client, f"https://api.ashbyhq.com/posting-api/job-board/{token}"))
    if ats == "smartrecruiters":
        return parse_smartrecruiters(token, company, _smartrecruiters_postings(client, token, role_pattern))
    if ats == "personio":
        return _fetch_personio(client, token, company)
    if ats == "workable":
        payload = _get_json(client, f"https://apply.workable.com/api/v1/widget/accounts/{token}", {"details": "true"})
        return parse_workable(token, company, payload)
    if ats == "recruitee":
        return parse_recruitee(token, company, _get_json(client, f"https://{token}.recruitee.com/api/offers/"))
    raise ValueError(f"Unknown ATS: {ats}")


def _get_json(client: httpx.Client, url: str, params: dict | None = None):
    r = client.get(url, params=params)
    r.raise_for_status()
    return r.json()


def _smartrecruiters_postings(client: httpx.Client, token: str, role_pattern=None) -> list[dict]:
    """Every posting's detail record, newest first. Big boards (Bosch has 5,000+ postings) are narrowed
    to likely roles before fetching details, which is where the descriptions live."""
    base = f"https://api.smartrecruiters.com/v1/companies/{token}/postings"
    listing: list[dict] = []
    for offset in range(0, 2000, 100):
        page = _get_json(client, base, {"limit": 100, "offset": offset}).get("content") or []
        listing += page
        if len(page) < 100:
            break
    wanted = [p for p in listing if (role_pattern or ROLE_PATTERN).search(p.get("name", ""))][:150]
    details = []
    for p in wanted:
        d = client.get(f"{base}/{p['id']}")
        details.append(d.json() if d.status_code == 200 else p)
    return details


def _fetch_personio(client: httpx.Client, token: str, company: str) -> list[Job]:
    """Personio serves the XML feed from .de or .com depending on the account."""
    for host in ("jobs.personio.de", "jobs.personio.com"):
        r = client.get(f"https://{token}.{host}/xml", params={"language": "en"})
        if r.status_code == 200 and "<workzag-jobs" in r.text:
            return parse_personio(token, company, r.text, host)
    raise ValueError(f"No Personio feed for {token}")


SUPPORTED = ("greenhouse", "greenhouse_eu", "lever", "lever_eu", "ashby", "smartrecruiters", "personio",
             "workable", "recruitee")


def _retag(job: Job, ats: str) -> Job:
    job.source = f"{ats}:{job.source.split(':', 1)[1]}"
    return job
