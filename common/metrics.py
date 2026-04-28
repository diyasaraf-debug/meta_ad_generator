"""
Aggregate data/logs/pipeline.jsonl into a metrics summary:

- per-layer success rate (no error_type)
- per-operation latency (p50, p95, p99)
- fallback usage counts
- top error_types
- one-line dashboard suitable for Slack/CLI

Run:
  venv/bin/python3 common/metrics.py
  venv/bin/python3 common/metrics.py --trace tr-abcd1234   # follow one trace
  venv/bin/python3 common/metrics.py --since 1h            # last hour only
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

LOG_PATH = Path(__file__).parent.parent / "data" / "logs" / "pipeline.jsonl"


def parse_since(s: str) -> float:
    if s.endswith("h"):
        return time.time() - 3600 * float(s[:-1])
    if s.endswith("m"):
        return time.time() - 60 * float(s[:-1])
    if s.endswith("d"):
        return time.time() - 86400 * float(s[:-1])
    return float(s)


def load_events(since_ts: float | None = None, trace: str | None = None):
    if not LOG_PATH.exists():
        return []
    out = []
    with LOG_PATH.open(encoding="utf-8") as f:
        for line in f:
            try:
                e = json.loads(line)
            except Exception:
                continue
            if since_ts and e.get("ts", 0) < since_ts:
                continue
            if trace and e.get("trace_id") != trace:
                continue
            out.append(e)
    return out


def summarise(events: list[dict]) -> dict:
    by_op = defaultdict(list)        # (layer, op) → [event]
    error_counts = Counter()
    fallback_counts = Counter()
    layer_totals = Counter()
    layer_errors = Counter()

    for e in events:
        key = (e.get("layer"), e.get("operation"))
        by_op[key].append(e)
        layer_totals[e.get("layer")] += 1
        if e.get("error_type"):
            error_counts[e["error_type"]] += 1
            layer_errors[e.get("layer")] += 1
        if e.get("fallback_used"):
            fallback_counts[(e.get("layer"), e.get("fallback_used"))] += 1

    op_latency = {}
    for key, evs in by_op.items():
        durs = [e["duration_ms"] for e in evs if isinstance(e.get("duration_ms"), (int, float))]
        if not durs:
            continue
        durs.sort()
        op_latency[".".join(key)] = {
            "n": len(durs),
            "p50": round(statistics.median(durs), 1),
            "p95": round(durs[int(0.95 * (len(durs) - 1))], 1) if len(durs) > 1 else durs[0],
            "p99": round(durs[int(0.99 * (len(durs) - 1))], 1) if len(durs) > 1 else durs[0],
            "errs": sum(1 for e in evs if e.get("error_type")),
        }

    success_rate = {
        layer: round(1 - (layer_errors[layer] / layer_totals[layer]), 4)
        for layer in layer_totals
    }

    return {
        "total_events": len(events),
        "layer_success_rate": success_rate,
        "operation_latency_ms": op_latency,
        "top_errors": error_counts.most_common(10),
        "fallback_usage": [{"layer_op": ".".join(map(str, k)), "kind": v[1] if isinstance(v, tuple) else None, "count": c}
                           for (k, c) in fallback_counts.most_common(20)
                           for v in [k]],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", help="time window (e.g. '1h', '30m', '2d')", default=None)
    ap.add_argument("--trace", help="follow a single trace_id")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args()

    since_ts = parse_since(args.since) if args.since else None
    events = load_events(since_ts=since_ts, trace=args.trace)

    if args.trace:
        # Print events in time order — useful for debugging one pipeline run
        events.sort(key=lambda e: e.get("ts", 0))
        for e in events:
            ts = time.strftime("%H:%M:%S", time.localtime(e.get("ts", 0)))
            err = f" ERR={e['error_type']}" if e.get("error_type") else ""
            print(f"{ts} [{e.get('layer','?')}.{e.get('operation','?')}] "
                  f"{e.get('duration_ms','?')}ms{err}")
        return

    summary = summarise(events)
    if args.json:
        print(json.dumps(summary, indent=2))
        return

    # Human dashboard
    print(f"=== Pipeline metrics ({len(events)} events) ===")
    print("\nLayer success rate:")
    for layer, sr in sorted(summary["layer_success_rate"].items()):
        print(f"  {layer:12s}  {sr*100:6.2f}%")

    print("\nOperation latency (ms):")
    for op, stats in sorted(summary["operation_latency_ms"].items()):
        print(f"  {op:42s}  n={stats['n']:5d}  p50={stats['p50']:>7.1f}  "
              f"p95={stats['p95']:>7.1f}  errs={stats['errs']}")

    if summary["top_errors"]:
        print("\nTop errors:")
        for et, c in summary["top_errors"]:
            print(f"  {et:40s}  {c}")

    if summary["fallback_usage"]:
        print("\nFallback usage:")
        for fb in summary["fallback_usage"][:10]:
            print(f"  {fb['layer_op']:40s}  count={fb['count']}")


if __name__ == "__main__":
    main()
