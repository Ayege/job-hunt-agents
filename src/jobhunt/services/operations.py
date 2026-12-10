"""Operations: usage statistics from the audit log, retention, privacy export/erasure, and an
evaluation harness that measures the fit scorer against hand-labelled jobs."""
from __future__ import annotations

import csv
import json
import os
import shutil
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..infra import audit, db
from ..infra.config import ROOT, Settings, profile_path

# ---------------------------------------------------------------- usage statistics

def stats(days: int = 30) -> dict:
    """Cost, runs and failures by agent/model/backend, plus guardrail hits, over the last N days."""
    path = audit.audit_path()
    since = datetime.now(timezone.utc) - timedelta(days=days)
    by: dict[str, dict] = defaultdict(lambda: {"runs": 0, "failed": 0, "cost_usd": 0.0})
    guardrails: dict[str, int] = defaultdict(int)
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                e = json.loads(line)
                if datetime.fromisoformat(e["ts"]) < since:
                    continue
            except (ValueError, KeyError):
                continue
            if e.get("event") == "agent_run":
                key = f"{e.get('agent')} | {e.get('model')} | {e.get('backend', 'claude-agent-sdk')}"
                by[key]["runs"] += 1
                by[key]["failed"] += 0 if e.get("ok") else 1
                by[key]["cost_usd"] += float(e.get("cost_usd") or 0)
            elif e.get("event") == "guardrail":
                guardrails[e.get("check", "?")] += 1
    total = sum(v["cost_usd"] for v in by.values())
    return {"days": days, "total_cost_usd": round(total, 2),
            "by_agent_model_backend": {k: {**v, "cost_usd": round(v["cost_usd"], 3)}
                                       for k, v in sorted(by.items(), key=lambda kv: -kv[1]["cost_usd"])},
            "guardrail_hits": dict(guardrails)}


# ---------------------------------------------------------------- retention

def purge(settings: Settings) -> dict:
    """Apply hunt.retention: drop old closed/filtered jobs and trim the audit log."""
    r = settings.hunt["retention"]
    conn = db.connect(settings.db_path)
    removed = db.purge(conn, r["closed_jobs_days"], r["filtered_jobs_days"])
    path = audit.audit_path()
    kept = trimmed = 0
    if path.exists():
        cutoff = datetime.now(timezone.utc) - timedelta(days=int(r["audit_days"]))
        lines = []
        for line in path.read_text().splitlines():
            try:
                keep = datetime.fromisoformat(json.loads(line)["ts"]) >= cutoff
            except (ValueError, KeyError):
                keep = True
            if keep:
                lines.append(line)
                kept += 1
            else:
                trimmed += 1
        path.write_text("\n".join(lines) + ("\n" if lines else ""))
    return {"jobs_removed": removed, "audit_kept": kept, "audit_trimmed": trimmed}


# ---------------------------------------------------------------- privacy (GDPR-style)

def personal_paths(settings: Settings) -> list[Path]:
    """Every file or folder that holds the candidate's personal data."""
    cv = ROOT / (settings.candidate.get("cv_file") or "data/cv.md")
    gap = ROOT / (settings.hunt.get("gap_plans_file") or "config/gap_plans.yaml")
    candidates = [profile_path(), cv, gap, settings.db_path, audit.audit_path(), ROOT / "data/stories",
                  settings.output_dir]
    return [p for p in candidates if p.exists()]


EXPORT_GLOB = "privacy-export-*.zip"


def personal_copies(settings: Settings) -> list[Path]:
    """Copies of personal data other commands leave behind: SQLite's write-ahead files (they hold the
    latest tracker rows), tracker backups, and earlier privacy exports (older versions wrote those to
    the repo root)."""
    db_path = settings.db_path
    found = [db_path.with_name(db_path.name + s) for s in ("-wal", "-shm", "-journal")]
    found += [*db_path.parent.glob("jobs-backup-*.db"), *(ROOT / "data").glob(EXPORT_GLOB), *ROOT.glob(EXPORT_GLOB)]
    return sorted({p for p in found if p.exists()})


def export(settings: Settings, target: Path | None = None) -> Path:
    """Zip everything personal (data portability). The tracker is included both raw and as JSON.
    Written to data/ (git- and docker-ignored, unlike the repo root) and readable only by you."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = target or (ROOT / "data" / f"privacy-export-{stamp}.zip")
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = db.connect(settings.db_path)
    rows = [dict(r) for r in conn.execute("SELECT * FROM jobs")]
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    if hasattr(os, "fchmod"):                     # an existing file would otherwise keep its old mode
        os.fchmod(fd, 0o600)
    with os.fdopen(fd, "wb") as fh, zipfile.ZipFile(fh, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("tracker.json", json.dumps(rows, ensure_ascii=False, indent=1, default=str))
        for p in personal_paths(settings):
            files = [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file()]
            for f in files:
                if f.resolve() == target.resolve():   # never zip the archive into itself
                    continue
                zf.write(f, f.relative_to(ROOT) if f.is_relative_to(ROOT) else f.name)
    return target


def delete(settings: Settings, confirm: str) -> list[str]:
    """Erase all personal data (right to erasure), copies included. Requires confirm == 'DELETE'."""
    if confirm != "DELETE":
        raise SystemExit("Refusing to delete: pass --confirm DELETE (this cannot be undone; export first).")
    removed = []
    for p in personal_paths(settings) + personal_copies(settings):
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():                 # may already be gone with a folder removed above
            p.unlink()
        else:
            continue
        removed.append(str(p))
    return removed


# ---------------------------------------------------------------- evaluation harness

def eval_fit(settings: Settings, labels_csv: Path) -> dict:
    """Compare stored fit scores with your own labels.

    CSV columns: job_id, label  (label = 0-100 score, or yes/no for 'would I apply?').
    Reports mean absolute error for numeric labels and shortlist precision/recall for yes/no.
    """
    conn = db.connect(settings.db_path)
    bar = settings.shortlist_min
    errors, tp, fp, fn, tn, missing = [], 0, 0, 0, 0, []
    with labels_csv.open() as fh:
        for rec in csv.DictReader(fh):
            row = db.get(conn, rec["job_id"].strip())
            if not row or row["fit_score"] is None:
                missing.append(rec["job_id"])
                continue
            label = rec["label"].strip().lower()
            predicted = row["fit_score"] >= bar
            if label in ("yes", "no", "y", "n", "1", "0", "true", "false"):
                wanted = label in ("yes", "y", "1", "true")
                tp += predicted and wanted
                fp += predicted and not wanted
                fn += (not predicted) and wanted
                tn += (not predicted) and (not wanted)
            else:
                errors.append(abs(float(label) - row["fit_score"]))
    out: dict = {"labelled": len(errors) + tp + fp + fn + tn, "missing_or_unscored": missing}
    if errors:
        out["mean_abs_error"] = round(sum(errors) / len(errors), 1)
    if tp + fp + fn + tn:
        out["shortlist_precision"] = round(tp / (tp + fp), 2) if tp + fp else None
        out["shortlist_recall"] = round(tp / (tp + fn), 2) if tp + fn else None
        out["confusion"] = {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "bar": bar}
    return out
