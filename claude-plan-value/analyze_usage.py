#!/usr/bin/env python3
"""Analyze local Claude Code session usage and price it at API rates.

Scans ~/.claude/projects/**/*.jsonl transcripts, extracts per-message token
usage for the last N days (default 60), prices it using published Claude API
rates, and prints a JSON summary to stdout.

Usage:  python3 analyze_usage.py [--days 60] [--projects-dir ~/.claude/projects]
"""

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Per-MTok pricing: (input, output, cache_write_5m, cache_write_1h, cache_read)
# Cache multipliers: write 5m = 1.25x input, write 1h = 2x input, read = 0.1x input.
# Matched longest-prefix-first against the model id.
PRICING = {
    "claude-fable-5":  (10.0, 50.0),
    "claude-mythos":   (10.0, 50.0),
    "claude-opus":     (5.0, 25.0),
    "claude-sonnet":   (3.0, 15.0),
    "claude-haiku":    (1.0, 5.0),
}
DEFAULT_RATE = (5.0, 25.0)  # unknown models priced as Opus-tier


def rates_for(model: str):
    for prefix, (inp, out) in PRICING.items():
        if model.startswith(prefix):
            return inp, out
    return DEFAULT_RATE


def cost_usd(model, inp, out, cw5, cw1, cr):
    r_in, r_out = rates_for(model)
    return (
        inp * r_in
        + out * r_out
        + cw5 * r_in * 1.25
        + cw1 * r_in * 2.0
        + cr * r_in * 0.10
    ) / 1_000_000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--projects-dir", default=os.path.expanduser("~/.claude/projects"))
    args = ap.parse_args()

    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)
    projects_dir = Path(args.projects_dir)
    if not projects_dir.is_dir():
        print(json.dumps({"error": f"projects dir not found: {projects_dir}"}))
        sys.exit(1)

    daily = defaultdict(lambda: {"cost": 0.0, "in": 0, "out": 0, "cw": 0, "cr": 0, "msgs": 0})
    by_model = defaultdict(lambda: {"cost": 0.0, "in": 0, "out": 0, "cw": 0, "cr": 0, "msgs": 0})
    by_project = defaultdict(float)
    sessions = set()
    seen_ids = set()  # dedupe: same API message can be logged once per content block
    total_files = 0
    parse_errors = 0

    for f in projects_dir.rglob("*.jsonl"):
        # cheap skip: file untouched since before the window can't contain in-window entries
        try:
            if datetime.fromtimestamp(f.stat().st_mtime, timezone.utc) < cutoff:
                continue
        except OSError:
            continue
        total_files += 1
        project = f.parent.name
        try:
            fh = open(f, "r", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                if '"usage"' not in line or '"assistant"' not in line:
                    continue
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    parse_errors += 1
                    continue
                if e.get("type") != "assistant":
                    continue
                msg = e.get("message") or {}
                usage = msg.get("usage")
                if not usage:
                    continue
                ts = e.get("timestamp")
                if not ts:
                    continue
                try:
                    when = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                except ValueError:
                    continue
                if when < cutoff:
                    continue
                dedupe_key = e.get("requestId") or msg.get("id")
                if dedupe_key:
                    if dedupe_key in seen_ids:
                        continue
                    seen_ids.add(dedupe_key)

                model = msg.get("model", "unknown")
                if model == "<synthetic>":
                    continue
                inp = usage.get("input_tokens", 0) or 0
                out = usage.get("output_tokens", 0) or 0
                cr = usage.get("cache_read_input_tokens", 0) or 0
                cc = usage.get("cache_creation") or {}
                cw1 = cc.get("ephemeral_1h_input_tokens", 0) or 0
                cw5 = cc.get("ephemeral_5m_input_tokens", 0) or 0
                if not cc:
                    cw5 = usage.get("cache_creation_input_tokens", 0) or 0

                c = cost_usd(model, inp, out, cw5, cw1, cr)
                day = when.astimezone().strftime("%Y-%m-%d")
                for bucket in (daily[day], by_model[model]):
                    bucket["cost"] += c
                    bucket["in"] += inp
                    bucket["out"] += out
                    bucket["cw"] += cw5 + cw1
                    bucket["cr"] += cr
                    bucket["msgs"] += 1
                by_project[project] += c
                sid = e.get("sessionId")
                if sid:
                    sessions.add(sid)

    days_sorted = sorted(daily.items())
    total_cost = sum(d["cost"] for _, d in daily.items())
    active_days = len(daily)
    window_days = args.days
    costs = sorted(d["cost"] for _, d in daily.items())

    def pct(p):
        if not costs:
            return 0.0
        k = min(len(costs) - 1, max(0, int(round(p / 100 * (len(costs) - 1)))))
        return costs[k]

    top_projects = sorted(by_project.items(), key=lambda kv: -kv[1])[:10]

    result = {
        "window_days": window_days,
        "generated_at": datetime.now().astimezone().isoformat(),
        "totals": {
            "api_equivalent_cost_usd": round(total_cost, 2),
            "monthly_run_rate_usd": round(total_cost * 30 / window_days, 2),
            "active_days": active_days,
            "sessions": len(sessions),
            "messages": sum(d["msgs"] for _, d in daily.items()),
            "input_tokens": sum(d["in"] for _, d in daily.items()),
            "output_tokens": sum(d["out"] for _, d in daily.items()),
            "cache_write_tokens": sum(d["cw"] for _, d in daily.items()),
            "cache_read_tokens": sum(d["cr"] for _, d in daily.items()),
        },
        "daily_cost_stats": {
            "avg_active_day_usd": round(total_cost / active_days, 2) if active_days else 0,
            "median_usd": round(pct(50), 2),
            "p90_usd": round(pct(90), 2),
            "max_usd": round(max(costs), 2) if costs else 0,
        },
        "by_model": {
            m: {
                "cost_usd": round(v["cost"], 2),
                "messages": v["msgs"],
                "input_tokens": v["in"],
                "output_tokens": v["out"],
                "cache_read_tokens": v["cr"],
                "cache_write_tokens": v["cw"],
            }
            for m, v in sorted(by_model.items(), key=lambda kv: -kv[1]["cost"])
        },
        "top_projects_by_cost": [
            {"project": p, "cost_usd": round(c, 2)} for p, c in top_projects
        ],
        "daily": [
            {"date": day, "cost_usd": round(v["cost"], 2), "messages": v["msgs"]}
            for day, v in days_sorted
        ],
        "files_scanned": total_files,
        "parse_errors": parse_errors,
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
