"""blockers.html and output/gaps/*.md: one improvement plan per recurring gap."""
from __future__ import annotations

from html import escape
from pathlib import Path

from ..domain.rules import safe_url
from ..infra.config import Settings
from ..services.gaps import blocker_reports, report_md
from .html import write_page


def write_blocker_reports(settings: Settings) -> Path:
    reports = blocker_reports(settings)
    folder = settings.output_dir / "gaps"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.md"):
        old.unlink()
    for d in reports:
        (folder / f"{d['slug']}.md").write_text(report_md(d))

    def section(d):
        p = d["plan"]
        jobs = "".join(
            f"<tr><td>{j['fit']}</td><td>{escape(j['visa'] or '')}</td><td><b>{escape(j['title'] or '')}</b>"
            f"<br><span class='muted'>{escape(j['company'] or '')} · {escape(j['location'] or '')}</span>"
            f"<br><span class='muted'>{escape(j['gap'][:220])}</span></td>"
            + (f"<td><a href='{escape(url)}' target='_blank' rel='noopener noreferrer'>open</a></td></tr>"
               if (url := safe_url(j["url"])) else "<td></td></tr>")
            for j in d["jobs"])
        return (f"<section id='{d['slug']}'><h2>{escape(d['name'])}</h2>"
                f"<p><b>{d['roles']}</b> roles ({d['share']:.0%}) · <b>{d['near']}</b> near-misses (fit 55-69) · "
                f"time to close: {escape(p['time'])}</p>"
                f"<h3>What you already have</h3><ul>{''.join(f'<li>{escape(e)}</li>' for e in p['evidence'])}</ul>"
                f"<h3>Plan</h3><ol>{''.join(f'<li>{escape(s)}</li>' for s in p['steps'])}</ol>"
                f"<details><summary>Roles held back by this ({len(d['jobs'])} shown)</summary>"
                f"<table><tr><th>Fit</th><th>Visa</th><th>Role and the gap noted</th><th></th></tr>{jobs}</table>"
                f"</details></section>")

    toc = "".join(f"<tr><td><a href='#{d['slug']}'>{escape(d['name'])}</a></td><td>{d['roles']}</td>"
                  f"<td>{d['near']}</td><td>{'logistics' if d['logistics'] else 'skill'}</td>"
                  f"<td>{escape(d['plan']['time'])}</td></tr>" for d in reports)
    body = f"""<h1>Blockers you can improve</h1>
<p class="muted">Ordered by how many near-misses (fit 55-69) each one holds back. Built from the fit scorer's gap
notes on every role where you scored fit &ge; {settings.hunt['thresholds']['gap_min_fit']}. Plans list only evidence on your master CV.</p>
<table><tr><th>Blocker</th><th>Roles</th><th>Near-misses</th><th>Type</th><th>Time to close</th></tr>{toc}</table>
{''.join(section(d) for d in reports)}
<p class="muted">Back to <a href="applications.html">your applications</a>.</p>"""
    css = """body{max-width:1100px} table{margin:8px 0} th,td{padding:7px}
section{background:#fff;border:1px solid #e3e3e3;border-radius:6px;padding:4px 18px 14px;margin:18px 0}
summary{cursor:pointer;color:#0563c1;margin-top:8px}"""
    return write_page(settings.output_dir / "blockers.html", "Blocker reports", body, css)
