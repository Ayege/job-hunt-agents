"""output/applications.html: the tracker as a page with Apply buttons (no Excel needed)."""
from __future__ import annotations

from datetime import date
from html import escape
from pathlib import Path

from ..documents.ats import ats_score
from ..documents.folder import application_files
from ..domain.rules import safe_url
from ..infra.config import Settings
from ..infra.paths import app_dir
from .tracker import VISA_LABELS, tracked_rows

# The pages show text from untrusted job feeds and agents. Everything is escaped; this policy is the
# backstop: no script, plugin, frame or remote resource can load even if an escape is ever missed.
CSP_META = ('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            'style-src \'unsafe-inline\'; img-src \'self\' data:; base-uri \'none\'; form-action \'none\'">')
_BASE_CSS = """body{font-family:Arial,Helvetica,sans-serif;margin:24px;color:#1b1b1b;background:#fafafa}
table{border-collapse:collapse;width:100%;background:#fff}
th{background:#1f3a5f;color:#fff;text-align:left;padding:8px;font-size:13px}
td{border-bottom:1px solid #e3e3e3;padding:8px;vertical-align:top;font-size:14px}
.muted{color:#666;font-size:12px}"""


def write_page(path: Path, title: str, body: str, css: str = "") -> Path:
    """A self-contained report page with the shared look and the CSP backstop. `body` must already be
    escaped; `css` adds or overrides rules for this page only."""
    path.write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{escape(title)}</title>
{CSP_META}
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
{_BASE_CSS}
{css}
</style></head><body>
{body}
</body></html>""")
    return path


def write_html(settings: Settings) -> Path:
    """Same rows as the Excel tracker, as a page with big Apply buttons. Read-only: change a
    status with `jobhunt mark <id> applied` (or in the Excel file, if you have Excel/Numbers)."""
    rows = tracked_rows(settings)
    label = {"drafted": "Ready to apply", "shortlisted": "Shortlisted", "applied": "Applied",
             "interview": "Interview", "offer": "Offer", "rejected": "Rejected", "triaged": "Worth a look"}
    trs = []
    for r in rows:
        folder = app_dir(settings.output_dir, r)
        af = application_files(folder)
        files = " ".join(f'<a href="{af[k].resolve().as_uri()}">{t}</a>'
                         for k, t in (("cv_pdf", "CV"), ("cv_docx", "Word"), ("letter_pdf", "Letter"),
                                      ("review", "Review"), ("ats", "ATS"), ("evaluation", "Evaluation"),
                                      ("guardrails", "Guardrails")) if k in af)
        if "guardrails" in af and "⚠" in af["guardrails"].read_text():
            files += " <span style='color:#b42318;font-weight:bold'>⚠ check claims</span>"
        if r["security_flags"]:
            flags = escape(r["security_flags"])
            files += f" <span style='color:#b42318' title='{flags}'>⚠ suspicious posting</span>"
        score = ats_score(folder)
        files += f" <span class='muted'>ATS {score}%</span>" if score is not None else ""
        if r["eval_score"] is not None:
            colour = {"send": "#0b6b2e", "fix_first": "#9a6700", "dont_send": "#b42318"}.get(r["eval_verdict"], "#555")
            files += (f" <span style='color:{colour};font-weight:bold'>Eval {escape(str(r['eval_score']))}/100 · "
                      f"{escape((r['eval_verdict'] or '').replace('_', ' '))}</span>")
        apply_url = safe_url(r["apply_url"]) if r["link_status"] == "open" else None
        btn = (f'<a class="apply" href="{escape(apply_url)}" target="_blank" rel="noopener noreferrer">Apply</a>'
               if apply_url else '<span class="muted">link not verified</span>')
        status = escape(r["status"] or "")
        trs.append(f"<tr class='{status}'><td>{escape(label.get(r['status'], r['status'] or ''))}</td>"
                   f"<td>{escape(str(r['fit_score'] or ''))}</td><td>{VISA_LABELS.get(r['visa_status'], '')}</td>"
                   f"<td><b>{escape(r['title'] or '')}</b><br><span class='muted'>{escape(r['company'] or '')}"
                   f" · {escape(r['location'] or '')}</span></td><td>{btn}</td><td>{files}</td>"
                   f"<td class='muted'><code>{escape(r['id'])}</code></td></tr>")
    body = f"""<h1>Job applications</h1>
<p class="note">Written {date.today().isoformat()}. Every Apply link was checked when this page was written.
"Ready to apply" rows have a tailored CV and letter. After you apply, run
<code>jobhunt mark &lt;id&gt; applied</code>. See <a href="blockers.html">the blockers you can improve</a>.</p>
<table><tr><th>Status</th><th>Fit</th><th>Visa</th><th>Role</th><th></th><th>Files</th><th>ID</th></tr>
{''.join(trs)}</table>
{_gaps_html(settings)}"""
    css = """h1{margin:0 0 4px} p.note{color:#555;margin:0 0 16px;font-size:14px}
tr.drafted td:first-child{color:#0b6b2e;font-weight:bold}
a.apply{display:inline-block;background:#0563c1;color:#fff;padding:6px 14px;border-radius:4px;text-decoration:none;font-weight:bold}
td a{margin-right:8px}"""
    return write_page(settings.output_dir / "applications.html", "Job applications", body, css)


def _gaps_html(settings: Settings) -> str:
    from ..services import gaps
    rep = gaps.analyse(settings)
    skill_rows = "".join(f"<tr><td>{escape(g.name)}</td><td>{g.jobs}</td><td>{g.share:.0%}</td>"
                         f"<td>{escape(g.how)}</td></tr>" for g in rep.skills[:15])
    cert_rows = "".join(f"<tr><td>{escape(g.name)}</td><td>{g.jobs}</td><td>{g.share:.0%}</td></tr>"
                        for g in rep.certs[:12]) or "<tr><td colspan=3>None named in matched postings.</td></tr>"
    logi = " · ".join(f"{escape(g.name)}: {g.jobs}" for g in rep.logistics)
    return (f"<h2 style='margin-top:32px'>What you're missing most often</h2>"
            f"<p class='note'>Across {rep.roles} roles where you scored fit &ge; {rep.min_fit}; each gap counts once per role.</p>"
            f"<table><tr><th>Skill gap</th><th>Roles</th><th>Share</th><th>How to close it</th></tr>{skill_rows}</table>"
            f"<h3>Certifications postings ask for that you don't hold</h3>"
            f"<table><tr><th>Certification</th><th>Roles</th><th>Share</th></tr>{cert_rows}</table>"
            f"<p class='note' style='margin-top:12px'>Not skills, but blockers: {logi}</p>")
