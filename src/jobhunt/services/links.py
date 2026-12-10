"""Link checking: no job reaches the AI agents or your digest unless its link is live and leads
straight to an application.

Plain Python and HTTP, no AI, free. Per source:

  greenhouse / lever / ashby   the job must still be on the company's live board (one API call per
                               company per run), and the direct application form must load:
                                 greenhouse  job-boards.greenhouse.io/<token>/jobs/<id>  (form on page)
                                 lever       <posting>/apply
                                 ashby       the board's applyUrl (<posting>/application)
  arbeitnow / bundesagentur    the page must load (status < 400), not bounce to a listing or home
    with an employer URL       page, and not say the job is closed.
  smartrecruiters              its API must still list the posting (pages are bot-protected)
  personio/workable/recruitee  the stored link is the application form; it must load
  bundesagentur, no employer   "indirect": you'd apply through an Arbeitsagentur account or by
    URL                        email, not one click, so it is skipped.

Statuses: open | closed | indirect | error (network trouble: retried next run, never shown as open).
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from ..infra import netguard

HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/130 Safari/537.36",
           "Accept-Language": "en,de;q=0.8"}

CLOSED_PHRASES = [
    "no longer accepting applications", "no longer available", "no longer open",
    "position has been filled", "this position is closed", "this job is closed",
    "job not found", "job has expired", "posting has expired", "this job has expired",
    "nicht mehr verfügbar", "stellenanzeige ist abgelaufen", "nicht mehr aktiv",
    "stelle wurde bereits besetzt", "oferta ya no está disponible", "plus disponible",
]
_LISTING_PATHS = {"", "/", "/jobs", "/careers", "/jobs/", "/careers/", "/en/careers", "/en/jobs"}


@dataclass
class LinkCheck:
    status: str          # open | closed | indirect | error
    apply_url: str
    reason: str


# ---------------------------------------------------------------- page checks

def page_looks_closed(start_url: str, final_url: str, status: int, text: str) -> str | None:
    """Returns why a fetched job page looks closed, or None if it looks live."""
    if status in (404, 410):
        return f"HTTP {status}"
    if status >= 400:
        return f"HTTP {status}"
    if "error=true" in final_url:                       # Greenhouse's closed-job redirect
        return "board redirected with error=true"
    start, final = urlparse(start_url), urlparse(final_url)
    moved = (start.path.rstrip("/"), start.query) != (final.path.rstrip("/"), final.query)
    if moved and start.path.rstrip("/") not in ("", "/") \
            and final.path.rstrip("/") in {p.rstrip("/") for p in _LISTING_PATHS}:
        return f"redirected to a listing page ({final_url})"
    low = text.lower()
    for phrase in CLOSED_PHRASES:
        if phrase in low:
            return f'page says "{phrase}"'
    return None


def fetch_page(client: httpx.Client, url: str) -> LinkCheck:
    try:
        r = client.get(url, follow_redirects=True, headers=HEADERS)
    except netguard.BlockedURL:
        # Feed links are untrusted: one pointing (or redirecting) at localhost, the LAN or a cloud
        # metadata address is never a job page, so it leaves the pipeline instead of being retried.
        return LinkCheck("closed", "", "link is not a public web address")
    except httpx.InvalidURL:
        return LinkCheck("closed", "", "malformed link")
    except httpx.HTTPError as exc:
        return LinkCheck("error", "", f"{type(exc).__name__}")
    if r.status_code in (401, 403, 429) or r.status_code >= 500:
        # Bot protection or a server hiccup says nothing about the job: unverified, retried later.
        return LinkCheck("error", "", f"HTTP {r.status_code} (site blocks automated checks)")
    closed = page_looks_closed(url, str(r.url), r.status_code, r.text[:400_000])
    if closed:
        return LinkCheck("closed", "", closed)
    return LinkCheck("open", str(r.url), "page loads")


# ---------------------------------------------------------------- ATS boards

BOARD_ATS = ("greenhouse", "greenhouse_eu", "lever", "lever_eu", "ashby")


class BoardCache:
    """One API call per company board per run; maps posting URL -> board entry."""

    def __init__(self, client: httpx.Client):
        self.client = client
        self._boards: dict[str, dict[str, dict] | None] = {}

    def entries(self, source: str) -> dict[str, dict] | None:
        if source not in self._boards:
            self._boards[source] = self._load(source)
        return self._boards[source]

    def _load(self, source: str) -> dict[str, dict] | None:
        ats, _, token = source.partition(":")
        try:
            if ats in ("greenhouse", "greenhouse_eu"):
                r = self.client.get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs", timeout=90)
                r.raise_for_status()
                return {j["absolute_url"]: {"id": str(j["id"]), "token": token}
                        for j in r.json().get("jobs", [])}
            if ats in ("lever", "lever_eu"):
                host = "api.eu.lever.co" if ats == "lever_eu" else "api.lever.co"
                r = self.client.get(f"https://{host}/v0/postings/{token}", params={"mode": "json"},
                                    timeout=90)   # big boards (Spotify) are ~1 MB
                r.raise_for_status()
                return {j["hostedUrl"]: {"apply": j.get("applyUrl") or j["hostedUrl"].rstrip("/") + "/apply"}
                        for j in r.json()}
            if ats == "ashby":
                r = self.client.get(f"https://api.ashbyhq.com/posting-api/job-board/{token}", timeout=90)
                r.raise_for_status()
                return {j["jobUrl"]: {"apply": j.get("applyUrl") or j["jobUrl"].rstrip("/") + "/application"}
                        for j in r.json().get("jobs", [])}
        except (httpx.HTTPError, ValueError, KeyError):
            return None
        return None


def check_ats(client: httpx.Client, boards: BoardCache, source: str, url: str) -> LinkCheck:
    entries = boards.entries(source)
    if entries is None:
        return LinkCheck("error", "", "company board unreachable")
    entry = entries.get(url)
    if entry is None:
        return LinkCheck("closed", "", "no longer on the company's job board")
    if source.startswith(("greenhouse:", "greenhouse_eu:")):
        eu = ".eu" if source.startswith("greenhouse_eu:") else ""
        apply = f"https://job-boards{eu}.greenhouse.io/{entry['token']}/jobs/{entry['id']}"
    else:
        apply = entry["apply"]
    page = fetch_page(client, apply)
    if page.status != "open":
        # Some companies wrap the form in their own careers site: fall back to the posting URL.
        posting = fetch_page(client, url)
        if posting.status == "open":
            return LinkCheck("open", posting.apply_url, "on the board; posting page loads")
        if page.status == "error" and posting.status == "error":
            # Listed on the company's own live board, but its site blocks bots: the board is
            # the authoritative signal that the job is open.
            return LinkCheck("open", url, "on the company's live board (site blocks automated page checks)")
        return page
    return LinkCheck("open", page.apply_url, "on the company's board; application form loads")


# ---------------------------------------------------------------- dispatch

def check_smartrecruiters(client: httpx.Client, source: str, url: str) -> LinkCheck:
    """SmartRecruiters pages sit behind bot protection, so ask its API whether the posting is live."""
    token = source.split(":", 1)[1]
    m = re.search(r"/(\d{6,})", url)
    if not m:
        return fetch_page(client, url)
    try:
        r = client.get(f"https://api.smartrecruiters.com/v1/companies/{token}/postings/{m.group(1)}")
    except httpx.HTTPError as exc:
        return LinkCheck("error", "", type(exc).__name__)
    if r.status_code == 404:
        return LinkCheck("closed", "", "removed from the company's SmartRecruiters board")
    if r.status_code != 200:
        return LinkCheck("error", "", f"HTTP {r.status_code}")
    if r.json().get("active") is False:
        return LinkCheck("closed", "", "posting marked inactive")
    return LinkCheck("open", url, "live on the company's SmartRecruiters board")


def check(client: httpx.Client, boards: BoardCache, source: str, url: str) -> LinkCheck:
    if source == "manual":                     # a posting you added yourself: your link or email is trusted
        return LinkCheck("open", url, "added by you") if url else LinkCheck("closed", "", "no link")
    if not url:
        return LinkCheck("closed", "", "no link")
    ats = source.split(":")[0]
    if ats in BOARD_ATS:
        return check_ats(client, boards, source, url)
    if ats == "smartrecruiters":
        return check_smartrecruiters(client, source, url)
    if source == "bundesagentur" and urlparse(url).netloc.endswith("arbeitsagentur.de"):
        return LinkCheck("indirect", "", "apply via Arbeitsagentur account or email, not a direct link")
    return fetch_page(client, url)


def check_many(rows, workers: int = 16, timeout: float = 15.0) -> dict[str, LinkCheck]:
    """rows: anything with ['id'], ['source'], ['url']. Returns {job_id: LinkCheck}."""
    rows = list(rows)
    from ..infra import http
    # Feed URLs are untrusted: every request and redirect hop must stay on the public internet (SSRF).
    with http.client(timeout=timeout, retries=2, headers={"User-Agent": HEADERS["User-Agent"]},
                     event_hooks=netguard.event_hooks()) as client:
        boards = BoardCache(client)
        # Warm the board cache serially so parallel workers don't fetch the same board twice.
        for src in {r["source"] for r in rows if r["source"].split(":")[0] in BOARD_ATS}:
            boards.entries(src)
        with ThreadPoolExecutor(workers) as pool:
            results = pool.map(lambda r: (r["id"], _check_safely(client, boards, r)), rows)
            return dict(results)


def _check_safely(client: httpx.Client, boards: BoardCache, row) -> LinkCheck:
    """One malformed feed entry or odd server reply must not abort the checks of every other job."""
    try:
        return check(client, boards, row["source"], row["url"])
    except Exception as exc:  # noqa: BLE001 - unverified and retried next run, never shown as open
        return LinkCheck("error", "", f"check failed: {type(exc).__name__}")



def verify_links(settings, rows) -> list:
    """Checks each job's link and records the result. Returns the rows whose link is open,
    re-read from the tracker so they carry apply_url. Closed or indirect jobs leave the pipeline."""
    from ..infra import db
    rows = list(rows)
    if not rows:
        return []
    conn = db.connect(settings.db_path)
    results = check_many(rows)
    live = []
    for r in rows:
        c = results[r["id"]]
        db.save_link(conn, r["id"], c.status, c.apply_url, c.reason)
        if c.status == "open":
            live.append(db.get(conn, r["id"]))
    return live
