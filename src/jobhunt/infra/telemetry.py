"""Optional OpenTelemetry tracing. Install the extra (`pip install job-hunt-agents[observability]`)
and configure an exporter with the standard OTEL_* environment variables; every agent run then
becomes a span (agent, backend, model, prompt version, cost, ok). Without the extra this is a no-op."""
from __future__ import annotations

import contextlib
from collections.abc import Iterator
from typing import Any

try:  # pragma: no cover - exercised only when the extra is installed
    from opentelemetry import trace as _trace
    _tracer: Any = _trace.get_tracer("jobhunt")
except ImportError:  # pragma: no cover
    _tracer = None


@contextlib.contextmanager
def span(name: str, **attributes: Any) -> Iterator[Any]:
    """A tracing span when OpenTelemetry is installed; otherwise nothing."""
    if _tracer is None:
        yield None
        return
    with _tracer.start_as_current_span(name) as sp:  # pragma: no cover
        for k, v in attributes.items():
            if v is not None:
                sp.set_attribute(f"jobhunt.{k}", v if isinstance(v, (str, int, float, bool)) else str(v))
        yield sp
