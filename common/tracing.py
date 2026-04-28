"""
Pipeline observability: trace IDs + structured event logging.

Every piece of work that flows through the pipeline (a Reddit unit, a sub-pain,
a theme, an angle, a storyboard, a video, a TRIBE profile) carries a `trace_id`.
The same trace_id appears in every log event tied to that object across layers,
so debugging "why did angle X score low?" walks back to the original Reddit text.

Usage in a layer:

    from common.tracing import new_trace_id, log_event, timed

    trace_id = new_trace_id()  # at top-level entry; reuse across child operations

    with timed("layer1.extract_concern", trace_id=trace_id, input_chars=len(text)) as ev:
        result = gemini_call(...)
        ev.set(success=True, output_chars=len(result))

Logs land in data/logs/pipeline.jsonl as one JSON object per line. Run
common.metrics to aggregate.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import socket
import time
import traceback
import uuid
from pathlib import Path
from typing import Any

LOG_PATH = Path(os.environ.get(
    "PIPELINE_LOG_PATH",
    str(Path(__file__).parent.parent / "data" / "logs" / "pipeline.jsonl"),
))


def new_trace_id(prefix: str = "tr") -> str:
    """Return a short, URL-safe trace ID. Use at pipeline entry points."""
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def hash_input(text: str) -> str:
    """8-char content hash for input dedup / replay traceability."""
    return hashlib.sha1(text.encode("utf-8", errors="ignore")).hexdigest()[:8]


_HOSTNAME = socket.gethostname()


def log_event(
    layer: str,
    operation: str,
    trace_id: str | None = None,
    **fields: Any,
) -> None:
    """Append one structured JSON line to the pipeline log."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "ts": time.time(),
        "host": _HOSTNAME,
        "layer": layer,
        "operation": operation,
        "trace_id": trace_id,
        **fields,
    }
    try:
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    except Exception:
        # Logging failures must never break the pipeline.
        pass


class _TimedEvent:
    def __init__(self, layer: str, operation: str, trace_id: str | None, fields: dict):
        self.layer = layer
        self.operation = operation
        self.trace_id = trace_id
        self.fields = dict(fields)
        self._start = 0.0

    def set(self, **kw: Any) -> None:
        self.fields.update(kw)


@contextlib.contextmanager
def timed(layer_dot_operation: str, trace_id: str | None = None, **fields: Any):
    """Context manager that times a block and emits one log line on exit.

    If the block raises, the log line includes error_type + traceback head.
    """
    layer, _, operation = layer_dot_operation.partition(".")
    ev = _TimedEvent(layer, operation or "(unknown)", trace_id, fields)
    ev._start = time.perf_counter()
    error_type = None
    error_msg = None
    try:
        yield ev
    except Exception as e:
        error_type = type(e).__name__
        error_msg = str(e)[:300]
        raise
    finally:
        duration_ms = (time.perf_counter() - ev._start) * 1000.0
        log_event(
            layer=ev.layer,
            operation=ev.operation,
            trace_id=ev.trace_id,
            duration_ms=round(duration_ms, 2),
            error_type=error_type,
            error_msg=error_msg,
            **ev.fields,
        )
