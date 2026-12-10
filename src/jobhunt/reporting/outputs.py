"""Write every user-facing output in one call, so commands don't repeat the list."""
from __future__ import annotations

from pathlib import Path

from ..infra.config import Settings
from ..services import gaps
from . import blockers, digest, excel, html


def refresh_trackers(settings: Settings) -> tuple[Path, Path]:
    """applications.xlsx and applications.html (after any status, score or file change)."""
    return excel.write_excel(settings), html.write_html(settings)


def full_report(settings: Settings) -> dict[str, object]:
    """Read your Excel edits back, then write the digest, both trackers, the gap report and the
    blocker reports. Returns what was written."""
    settings.output_dir.mkdir(parents=True, exist_ok=True)
    edits = excel.sync_from_excel(settings)        # your Status/Notes edits win
    digest_path = settings.output_dir / "digest.md"
    digest_path.write_text(digest.build(settings))
    xlsx, page = refresh_trackers(settings)
    gaps_path, _ = gaps.write(settings)
    return {"edits": edits, "digest": digest_path, "excel": xlsx, "html": page,
            "gaps": gaps_path, "blockers": blockers.write_blocker_reports(settings)}
