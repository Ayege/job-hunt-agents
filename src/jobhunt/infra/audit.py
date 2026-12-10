"""Append-only audit log of every agent run and guardrail hit (data/audit.jsonl).

Why: accountability and traceability for an AI system acting on a real person's behalf
(NIST AI RMF GOVERN 1.4 / MANAGE 4.1, ISO/IEC 42001 A.6.2.8 event logs, OWASP Agentic T8
repudiation). One JSON object per line; never contains API keys or the CV text itself.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

_LOCK = threading.Lock()


def audit_path() -> Path:
    from .config import ROOT
    return Path(os.environ.get("JOBHUNT_AUDIT_LOG", ROOT / "data/audit.jsonl"))


def record(event: str, **fields) -> None:
    """Append one event. Never raises: auditing must not break the pipeline."""
    from .logging_setup import RUN_ID
    entry = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "run_id": RUN_ID, "event": event}
    entry.update({k: v for k, v in fields.items() if v is not None})
    try:
        path = audit_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass
