"""Logging for the whole app: one run id per process, human-readable or JSON lines.

  jobhunt.progress   per-job progress lines (always shown; plain text by default)
  jobhunt.*          everything else (WARNING by default, INFO with -v)
"""
from __future__ import annotations

import json
import logging
import sys
import uuid
from datetime import datetime, timezone

RUN_ID = uuid.uuid4().hex[:12]          # correlates log lines and audit records of one command
progress = logging.getLogger("jobhunt.progress")


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "level": record.levelname,
                 "logger": record.name, "run_id": RUN_ID, "msg": record.getMessage()}
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def setup(verbose: bool = False, json_logs: bool = False) -> None:
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    handler = logging.StreamHandler(sys.stderr if json_logs else sys.stdout)
    handler.setFormatter(_JsonFormatter() if json_logs else logging.Formatter("%(levelname)s %(message)s"))
    root.addHandler(handler)
    root.setLevel(logging.INFO if verbose else logging.WARNING)
    # Progress lines: always visible; plain text unless JSON logging is on.
    progress.setLevel(logging.INFO)
    progress.propagate = json_logs
    if not json_logs:
        plain = logging.StreamHandler(sys.stdout)
        plain.setFormatter(logging.Formatter("%(message)s"))
        progress.handlers = [plain]
    else:
        progress.handlers = []
