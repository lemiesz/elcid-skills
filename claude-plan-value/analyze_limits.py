#!/usr/bin/env python3
"""Reconstruct Claude plan limit-window usage from local Claude Code transcripts.

Anthropic meters consumer plans with (a) a rolling 5-hour session window and
(b) weekly caps (overall + Opus-tier). This script rebuilds those windows from
~/.claude/projects/**/*.jsonl:

  - 5-hour blocks (block starts at first activity, floored to the hour)
  - rolling 7-day API-equivalent cost (peak + series)
  - active hours per week (distinct 10-min slices with assistant activity),
    split into Opus-tier (opus/fable/mythos) vs other models
  - count of REAL limit events (populated rateLimits fields / limit messages)

Usage: python3 analyze_limits.py [--days 60]
"""

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

PRICING = {
    "claude-fable-5": (10.0, 50.0),
    "claude-mythos": (10.0, 50.0),
    "claude-opus": (5.0, 25.0),
    "claude-sonnet": (3.0, 15.0),
    "claude-haiku": (1.0, 5.0),
}
DEFAULT_RATE = (5.0, 25.0)
OPUS_TIER_PREFIXES = ("claude-opus", "claude-fable", "claude-mythos")

LIMIT_MARKERS = (
    '"rateLimits":{"',            # populated (null would be "rateLimits":null)
    "usage limit reached",
    "You've reached your",
    "approaching your usage limit",
    "weekly limit",
)


def rates_for(model):
    for prefix, r in PRICING.items():
        if model.startswith(prefix):
            return r
    return DEFAULT_RATE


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

    events = []          # (ts, cost, is_opus_tier)
    seen = set()
    limit_events = []

    for f in projects_dir.rglob("*.jsonl"):
        try:
            if datetime.fromtimestamp(f.stat().st_mtime, timezone.utc) < cutoff:
                continue
        except OSError:
            continue
        try:
            fh = open(f, "r", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                if len(line) < 200_000:
                    for m in LIMIT_MARKERS:
                        if m in line:
                            # Only count machine-emitted limit signals: populated
                            # rateLimits fields or system-type entries. User/assistant
                            # text merely *talking about* limits is a false positive.
                            try:
                                entry = json.loads(line)
                            except Exception:
                                entry = {}
                            if m == '"rateLimits":{"' or entry.get("type") == "system":
                                limit_events.append(
                                    {"marker": m, "timestamp": entry.get("timestamp"), "file": f.name}
                                )
                            break
                if '"usage"' not in line or '"assistant"' not in line:
                    continue
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if e.get("type") != "assistant":
                    continue
                msg = e.get("message") or {}
                usage = msg.get("usage")
                ts = e.get("timestamp")
                if not usage or not ts:
                    continue
                try:
                    when = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                except ValueError:
                    continue
                if when < cutoff:
                    continue
                key = e.get("requestId") or msg.get("id")
                if key:
                    if key in seen:
                        continue
                    seen.add(key)
                model = msg.get("model", "unknown")
                if model == "<synthetic>":
                    continue
                r_in, r_out = rates_for(model)
                cc = usage.get("cache_creation") or {}
                cw1 = cc.get("ephemeral_1h_input_tokens", 0) or 0
                cw5 = cc.get("ephemeral_5m_input_tokens", 0) or 0
                if not cc:
                    cw5 = usage.get("cache_creation_input_tokens", 0) or 0
                cost = (
                    (usage.get("input_tokens", 0) or 0) * r_in
                    + (usage.get("output_tokens", 0) or 0) * r_out
                    + cw5 * r_in * 1.25 + cw1 * r_in * 2.0
                    + (usage.get("cache_read_input_tokens", 0) or 0) * r_in * 0.10
                ) / 1_000_000
                events.append((when, cost, model.startswith(OPUS_TIER_PREFIXES)))

    events.sort(key=lambda t: t[0])
    if not events:
        print(json.dumps({"error": "no usage events found in window"}))
        sys.exit(0)

    # ---- 5-hour session blocks (start floored to the hour, like Anthropic) ----
    blocks = []
    for when, cost, opus in events:
        if blocks and when < blocks[-1]["end_dt"]:
            b = blocks[-1]
        else:
            start = when.replace(minute=0, second=0, microsecond=0)
            b = {"start_dt": start, "end_dt": start + timedelta(hours=5),
                 "cost": 0.0, "msgs": 0, "slices": set(), "opus_cost": 0.0}
            blocks.append(b)
        b["cost"] += cost
        b["opus_cost"] += cost if opus else 0.0
        b["msgs"] += 1
        b["slices"].add(int(when.timestamp() // 600))

    block_rows = [
        {
            "start": b["start_dt"].astimezone().strftime("%Y-%m-%d %H:%M"),
            "cost_usd": round(b["cost"], 2),
            "active_hours": round(len(b["slices"]) / 6, 2),
            "messages": b["msgs"],
        }
        for b in blocks
    ]

    # ---- rolling 7-day windows ----
    daily_cost = defaultdict(float)
    daily_slices_opus = defaultdict(set)
    daily_slices_other = defaultdict(set)
    for when, cost, opus in events:
        local = when.astimezone()
        day = local.strftime("%Y-%m-%d")
        daily_cost[day] += cost
        (daily_slices_opus if opus else daily_slices_other)[day].add(int(when.timestamp() // 600))

    all_days = sorted(daily_cost)
    first = datetime.strptime(all_days[0], "%Y-%m-%d")
    last = datetime.strptime(all_days[-1], "%Y-%m-%d")
    span = [(first + timedelta(days=i)).strftime("%Y-%m-%d")
            for i in range((last - first).days + 1)]

    rolling = []
    for i, day in enumerate(span):
        win = span[max(0, i - 6): i + 1]
        cost7 = sum(daily_cost.get(d, 0.0) for d in win)
        opus_h = sum(len(daily_slices_opus.get(d, ())) for d in win) / 6
        other_h = sum(len(daily_slices_other.get(d, ())) for d in win) / 6
        rolling.append({
            "date": day,
            "cost_7d_usd": round(cost7, 2),
            "opus_tier_hours_7d": round(opus_h, 1),
            "other_hours_7d": round(other_h, 1),
        })

    peak = max(rolling, key=lambda r: r["cost_7d_usd"])
    peak_opus = max(rolling, key=lambda r: r["opus_tier_hours_7d"])

    result = {
        "window_days": args.days,
        "generated_at": datetime.now().astimezone().isoformat(),
        "limit_events_found": limit_events,
        "limit_event_count": len(limit_events),
        "five_hour_blocks": {
            "count": len(block_rows),
            "max_cost_usd": max(r["cost_usd"] for r in block_rows),
            "max_active_hours": max(r["active_hours"] for r in block_rows),
            "blocks": sorted(block_rows, key=lambda r: -r["cost_usd"])[:10],
        },
        "rolling_7d": {
            "peak_cost_usd": peak["cost_7d_usd"],
            "peak_cost_week_ending": peak["date"],
            "peak_opus_tier_hours": peak_opus["opus_tier_hours_7d"],
            "peak_opus_week_ending": peak_opus["date"],
            "series": rolling,
        },
        "totals": {
            "messages": len(events),
            "total_cost_usd": round(sum(c for _, c, _ in events), 2),
            "opus_tier_share": round(
                sum(c for _, c, o in events if o) / max(1e-9, sum(c for _, c, _ in events)), 3),
        },
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
