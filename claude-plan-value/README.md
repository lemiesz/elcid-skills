# claude-plan-value

Answers two questions about your Claude subscription, using only data already on
your machine:

1. **How close do I consistently come to my plan's usage limits?** (the primary
   question — plans are metered in limit windows, not dollars)
2. **What would my usage have cost at pay-as-you-go API rates?** (the value
   benchmark)

It ends by publishing a private report artifact with a clear
**keep / upgrade / downgrade** verdict.

## Install

```sh
cp -r claude-plan-value ~/.claude/skills/
```

## Use

In any Claude Code session:

```
/claude-plan-value
```

Claude will:

1. Run `analyze_limits.py` — reconstructs the windows Anthropic actually meters
   from your local transcripts (`~/.claude/projects/**/*.jsonl`):
   - rolling 7-day Opus-tier active hours (vs. the published weekly bands per tier)
   - 5-hour session blocks (vs. the per-window prompt caps)
   - a count of *real* limit events (populated `rateLimits` fields / system limit
     messages — text merely mentioning limits is ignored)
2. Run `analyze_usage.py` — prices every message at current API rates, including
   cache write/read pricing, for the dollar-value view.
3. Ask which plan you're on, verify current tier limits/prices with a web search,
   and reason about limit proximity, consistency, and trend.
4. Publish a self-contained report artifact: verdict banner, stat tiles, a
   rolling-weekly-hours chart with your tier's band shaded, heaviest 5-hour
   blocks, and value context.

Both scripts can also be run standalone; they print JSON to stdout:

```sh
python3 ~/.claude/skills/claude-plan-value/analyze_limits.py --days 60
python3 ~/.claude/skills/claude-plan-value/analyze_usage.py --days 60
```

## Optional: live utilization

The historical reconstruction is an estimate. For the authoritative
current-window numbers (the same data as Claude Code's `/usage` screen), run
this yourself inside a session — the `!` prefix executes it locally and the
OAuth token is never printed:

```
! TOK=$(security find-generic-password -s "Claude Code-credentials" -w | python3 -c "import json,sys;print(json.load(sys.stdin)['claudeAiOauth']['accessToken'])"); curl -s https://api.anthropic.com/api/oauth/usage -H "Authorization: Bearer $TOK" -H "anthropic-beta: oauth-2025-04-20" | python3 -m json.tool
```

Paste nothing — the output lands in the conversation and Claude folds it into
the analysis.

## Caveats

- Only Claude Code usage **on this machine** is visible. Claude.ai web/mobile
  usage draws from the same plan limits but isn't in local transcripts, so real
  utilization is at least what's reported.
- "Active hours" is a reconstruction of Anthropic's hours-of-usage metric from
  transcript timestamps (10-minute activity slices) — a good proxy, not the
  official meter.
- API pricing and plan limit bands are hardcoded snapshots (mid-2026). The skill
  tells Claude to re-verify them at run time; update the `PRICING` tables in the
  scripts when new models ship.
