"""Vendor-neutral tools: one definition per tool (name, description, JSON Schema, plain-Python
handler). Every backend exposes these same tools: the Claude Agent SDK backend wraps them as an
in-process MCP server, the OpenAI-compatible backend sends them as function definitions and runs
the handlers itself.

Safety is enforced here, not in prompts:
  * file tools only see the application's own folder (no path escapes); write_file only writes the
    drafts agents own (WRITABLE), never the candidate's research or the code-written reports
  * fetch_url only reaches public http(s) hosts, on every redirect hop and on the address actually
    connected to (infra/netguard.py: no localhost, LAN or cloud metadata: SSRF); fetched text is
    fenced as untrusted with tag look-alikes removed, and capped in size
  * save tools validate every value against the schema the model was shown (enums, ranges, list
    sizes), only write the job the agent was given, and the evaluation tool makes any fabrication a
    hard "dont_send"

"web_search" has no local handler: only backends with a built-in search (Claude) offer it.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..domain.models import html_to_text
from ..domain.rules import normalize_url, strip_remote_content, strip_untrusted_tags
from ..infra import db, netguard


@dataclass
class ToolContext:
    db_path: Path
    cwd: Path | None = None          # folder the file tools are confined to
    job_id: str | None = None        # when set, save tools may only write this job
    fetch_allow: frozenset[str] | None = None   # when set, fetch_url may only fetch these exact URLs


@dataclass
class ToolDef:
    name: str
    description: str
    schema: dict
    handler: Callable[[dict, ToolContext], str] | None   # None: provided by the backend itself


class ToolError(Exception):
    """Returned to the model as an error result; never crashes the run."""


# ---------------------------------------------------------------- tracker tools

def _job_exists(ctx: ToolContext, job_id: object) -> Any:
    job_id = str(job_id)
    if ctx.job_id is not None and job_id != ctx.job_id:     # a posting can't steer writes to another job
        raise ToolError(f"This agent can only save results for job {ctx.job_id}")
    conn = db.connect(ctx.db_path)
    if not db.get(conn, job_id):
        raise ToolError(f"No job with id {job_id}")
    return conn


# Schemas are advice to the model, not a guarantee (OpenAI-compatible backends don't enforce them),
# so every value is checked again here before it reaches the tracker and the reports.
VISA_STATUSES = ("yes", "likely", "unclear", "no")
VERDICTS = ("send", "fix_first", "dont_send")
_ITEM_CHARS = 500


def _choice(value: object, allowed: tuple[str, ...], field: str) -> str:
    if value not in allowed:
        raise ToolError(f"{field} must be one of: {', '.join(allowed)}")
    return str(value)


def _bounded_int(value: object, lo: int, hi: int) -> int:
    if isinstance(value, bool):
        raise TypeError("expected an integer")
    return max(lo, min(hi, int(value)))   # type: ignore[call-overload]


def _str_list(value: object, max_items: int) -> list[str]:
    items = [value] if isinstance(value, str) else list(value or [])   # type: ignore[call-overload]
    return [str(x)[:_ITEM_CHARS] for x in items[:max_items]]


def _save_visa(args: dict, ctx: ToolContext) -> str:
    conn = _job_exists(ctx, args["job_id"])
    db.save_visa(conn, str(args["job_id"]), _choice(args["visa_status"], VISA_STATUSES, "visa_status"),
                 str(args.get("evidence", ""))[:400])
    return "Saved visa assessment."


def _save_fit(args: dict, ctx: ToolContext) -> str:
    conn = _job_exists(ctx, args["job_id"])
    db.save_fit(conn, str(args["job_id"]), _bounded_int(args["score"], 0, 100),
                _str_list(args.get("reasons"), 5), _str_list(args.get("gaps"), 5))
    return "Saved fit assessment."


RUBRIC = {"role_fit": 30, "evidence_impact": 20, "ats_readiness": 15, "letter_quality": 15,
          "honesty": 10, "clarity": 10}


def _save_evaluation(args: dict, ctx: ToolContext) -> str:
    conn = _job_exists(ctx, args["job_id"])
    marks = {k: _bounded_int(args[k], 0, mx) for k, mx in RUBRIC.items()}
    score = sum(marks.values())
    fabrications = _str_list(args.get("fabrications"), 20)
    verdict = "dont_send" if fabrications else _choice(args["verdict"], VERDICTS, "verdict")  # honesty is a hard gate
    details = {**marks, "verdict": verdict, "strengths": _str_list(args.get("strengths"), 3),
               "fixes": _str_list(args.get("fixes"), 3), "fabrications": fabrications,
               "one_line": str(args.get("one_line", ""))[:_ITEM_CHARS]}
    db.save_evaluation(conn, str(args["job_id"]), score, verdict, details)
    return f"Saved evaluation: {score}/100, {verdict}."


# ---------------------------------------------------------------- file and web tools

def _inside(ctx: ToolContext, path: str) -> Path:
    if ctx.cwd is None:
        raise ToolError("No working folder for file tools")
    base = ctx.cwd.resolve()
    target = (base / path).resolve()
    if base != target and base not in target.parents:
        raise ToolError(f"Access outside the application folder is not allowed: {path}")
    return target


def _read_file(args: dict, ctx: ToolContext) -> str:
    target = _inside(ctx, args["path"])
    if not target.is_file():
        raise ToolError(f"File not found: {args['path']}")
    return target.read_text(errors="replace")[:200_000]


# The drafts agents produce. Everything else in the folder is written by code (ats.md, guardrails.md,
# evaluation.md, quality.md...) or by the candidate (company.md, injected into prompts as verified
# employer research), so an agent steered by a posting must not be able to overwrite it.
WRITABLE = frozenset({"match.md", "cv.md", "cover_letter.md", "review.md"})


def _write_file(args: dict, ctx: ToolContext) -> str:
    target = _inside(ctx, args["path"])
    if target.suffix.lower() != ".md":
        raise ToolError("Only Markdown (.md) files can be written")
    if target.parent != ctx.cwd.resolve() or target.name not in WRITABLE:   # type: ignore[union-attr]
        raise ToolError(f"Only these files can be written: {', '.join(sorted(WRITABLE))}")
    content = strip_remote_content(str(args["content"]))   # no image a previewer would fetch (exfiltration)
    target.write_text(content)
    return f"Wrote {target.name} ({len(content)} chars)."


FETCH_MAX_BYTES = 2_000_000      # enough for any job page; stops a huge or endless response
FETCH_MAX_CHARS = 20_000         # what the model sees


def _fetch_url(args: dict, ctx: ToolContext) -> str:
    import httpx
    url = str(args["url"])
    if ctx.fetch_allow is not None and normalize_url(url) not in ctx.fetch_allow:
        # An agent that holds the CV must not choose the URL: a query string it builds is a way out.
        allowed = ", ".join(sorted(ctx.fetch_allow)) or "none"
        raise ToolError(f"This agent can only fetch these URLs: {allowed}")
    try:
        netguard.check_url(url)                       # fail fast with a clear message
        with httpx.Client(follow_redirects=True, max_redirects=5, timeout=20,
                          headers={"User-Agent": "Mozilla/5.0 (job-hunt-agents)"},
                          event_hooks=netguard.event_hooks()) as client, client.stream("GET", url) as r:
            body = bytearray()
            for chunk in r.iter_bytes():
                body += chunk
                if len(body) >= FETCH_MAX_BYTES:
                    break
            raw = bytes(body[:FETCH_MAX_BYTES]).decode(r.encoding or "utf-8", errors="replace")
            status, final_url, ctype = r.status_code, r.url, r.headers.get("content-type", "")
    except netguard.BlockedURL as exc:
        raise ToolError(f"Only public http(s) URLs can be fetched ({exc})") from None
    except httpx.InvalidURL:
        raise ToolError("Invalid URL") from None
    except httpx.HTTPError as exc:
        raise ToolError(f"Fetch failed: {type(exc).__name__}") from None
    text = strip_untrusted_tags(html_to_text(raw) if "html" in ctype else raw)   # no early fence close
    return f"HTTP {status} {final_url}\n<untrusted_posting>\n{text[:FETCH_MAX_CHARS]}\n</untrusted_posting>"


# ---------------------------------------------------------------- the catalog

_STR = {"type": "string"}
TOOLS: dict[str, ToolDef] = {t.name: t for t in [
    ToolDef("save_visa_assessment",
            "Record whether this employer will sponsor a work visa for a non-EU candidate.",
            {"type": "object", "properties": {
                "job_id": _STR,
                "visa_status": {"type": "string", "enum": ["yes", "likely", "unclear", "no"]},
                "evidence": {"type": "string", "description": "Quote or source supporting the status, max 400 chars"}},
             "required": ["job_id", "visa_status", "evidence"]}, _save_visa),
    ToolDef("save_fit_assessment",
            "Record how well the candidate fits this job (0-100) with reasons and honest gaps.",
            {"type": "object", "properties": {
                "job_id": _STR, "score": {"type": "integer", "minimum": 0, "maximum": 100},
                "reasons": {"type": "array", "items": _STR, "maxItems": 5},
                "gaps": {"type": "array", "items": _STR, "maxItems": 5}},
             "required": ["job_id", "score", "reasons", "gaps"]}, _save_fit),
    ToolDef("save_evaluation",
            "Record an independent evaluation of one finished application (CV + cover letter).",
            {"type": "object", "properties": {
                "job_id": _STR,
                **{k: {"type": "integer", "minimum": 0, "maximum": mx} for k, mx in RUBRIC.items()},
                "verdict": {"type": "string", "enum": ["send", "fix_first", "dont_send"]},
                "strengths": {"type": "array", "items": _STR, "maxItems": 3},
                "fixes": {"type": "array", "items": _STR, "maxItems": 3,
                          "description": "Most important concrete changes, each quoting what to change"},
                "fabrications": {"type": "array", "items": _STR,
                                 "description": "Claims not supported by the master CV (empty if none)"},
                "one_line": {"type": "string", "description": "Hiring-manager verdict in one sentence"}},
             "required": ["job_id", *RUBRIC, "verdict", "strengths", "fixes", "fabrications", "one_line"]},
            _save_evaluation),
    ToolDef("read_file", "Read a file from the application folder.",
            {"type": "object", "properties": {"path": {"type": "string", "description": "e.g. cv.md"}},
             "required": ["path"]}, _read_file),
    ToolDef("write_file", "Write (overwrite) a Markdown file in the application folder.",
            {"type": "object", "properties": {"path": {"type": "string", "description": "e.g. cover_letter.md"},
                                              "content": _STR},
             "required": ["path", "content"]}, _write_file),
    ToolDef("fetch_url", "Fetch a public web page (e.g. the job posting or the company's careers page).",
            {"type": "object", "properties": {"url": _STR}, "required": ["url"]}, _fetch_url),
    ToolDef("web_search", "Search the web (only on backends that provide it).",
            {"type": "object", "properties": {"query": _STR}, "required": ["query"]}, None),
]}


def call(name: str, args: dict, ctx: ToolContext) -> tuple[str, bool]:
    """Run a local tool. Returns (result text, is_error)."""
    tool = TOOLS.get(name)
    if tool is None or tool.handler is None:
        return f"Unknown or unavailable tool: {name}", True
    try:
        return tool.handler(args, ctx), False
    except ToolError as exc:
        return str(exc), True
    except (KeyError, ValueError, TypeError) as exc:
        return f"Invalid arguments for {name}: {exc}", True


def parse_args(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
