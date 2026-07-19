---
name: claude-plan-value
description: Analyze the last 60 days of local Claude Code usage to measure how close the user consistently comes to their plan's usage limits (5-hour windows, weekly Opus-hour caps), plus API-equivalent value, and publish an artifact recommending keep/upgrade/downgrade. Use when the user asks "am I hitting my limits", "is my plan worth it", "should I upgrade to Max", or similar plan-fit questions.
---

# Claude Plan Value Analysis

Goal: tell the user — with real numbers from their own machine — whether their current Claude subscription tier fits their usage. The primary question is **limit proximity** (how close do they consistently come to the plan's caps); API-equivalent dollar value is the secondary lens.

## Step 1 — Collect usage data

Run both bundled analyzers (they live in this skill's directory):

```
python3 ~/.claude/skills/claude-plan-value/analyze_limits.py --days 60
python3 ~/.claude/skills/claude-plan-value/analyze_usage.py --days 60
```

`analyze_limits.py` is the primary tool. It reconstructs the windows Anthropic actually meters:
- **5-hour session blocks** (block starts at first activity, floored to the hour): cost, message count, active hours per block.
- **Rolling 7-day windows**: API-equivalent cost and **active hours** (distinct 10-minute slices with assistant activity), split Opus-tier (opus/fable/mythos) vs other models.
- **Real limit events**: populated `rateLimits` fields and system-type limit messages in transcripts. It ignores user/assistant text that merely *mentions* limits (including transcripts of this skill's own runs — only machine-emitted signals count).

`analyze_usage.py` provides the dollar-value view: totals, monthly run rate, daily series, per-model/per-project cost breakdowns.

Notes:
- "API-equivalent cost" = what this usage **would have cost** pay-as-you-go. It's a value benchmark, not a bill.
- Only Claude Code usage on this machine is captured. Claude.ai web/mobile chat shares the same plan limits but is invisible here — always state this caveat.
- If pricing looks stale (new model IDs falling through to the default rate), load the `claude-api` skill and update the PRICING table in both scripts.

## Step 1b — Live utilization (optional but the gold signal)

Claude Code's `/usage` screen reads real utilization percentages from an authenticated endpoint. Claude cannot read the OAuth token from the Keychain (permission-blocked — do not try to work around it). Instead, suggest the user run this themselves with the `!` prefix so the output lands in the conversation (it never prints the token):

```
! TOK=$(security find-generic-password -s "Claude Code-credentials" -w | python3 -c "import json,sys;print(json.load(sys.stdin)['claudeAiOauth']['accessToken'])"); curl -s https://api.anthropic.com/api/oauth/usage -H "Authorization: Bearer $TOK" -H "anthropic-beta: oauth-2025-04-20" | python3 -m json.tool
```

If provided, use the returned utilization/reset fields as the authoritative current-window numbers and to calibrate the historical reconstruction.

## Step 2 — Determine the current plan

If the user hasn't said which plan they're on, ask (AskUserQuestion) with the current consumer tiers as options. Verify current tier prices with a quick WebSearch ("Claude Pro Max plan pricing") if uncertain — plan lineup changes more often than API pricing. As of early 2026 the usual lineup:

| Plan | Price/mo | Rough positioning |
|---|---|---|
| Free | $0 | Light chat only, no meaningful Claude Code use |
| Pro | $20 | ~40-80 Claude Code hours/mo of Sonnet-class usage |
| Max 5x | $100 | ~5x Pro limits, Opus access in Claude Code |
| Max 20x | $200 | ~20x Pro limits, heavy daily agentic use |

## Step 3 — Analyze

**Primary: limit proximity.** WebSearch the current published limit bands first — they change (e.g. 5-hour caps were doubled in May 2026). As of mid-2026, weekly Opus-hour bands: Pro ≈ limited/none, Max 5x ≈ 15–35 h/week, Max 20x ≈ 24–40 h/week; 5-hour windows are prompt-metered (Max 20x ≈ 900 prompts/5h). Then compute:

1. **Limit events** — the count of real, machine-emitted limit signals in 60 days. Zero events + low window utilization = overprovisioned; recurring events = undersized.
2. **Weekly utilization** — peak and median rolling-7-day Opus-tier active hours vs the current tier's band AND the next tier down's band. If even the *peak* week fits inside the lower tier's band, downgrade is the data-backed call.
3. **5-hour window pressure** — peak block activity (messages, active hours) vs the prompt-per-window cap. This rarely binds before the weekly cap does for agentic users.
4. **Consistency** — how many of the rolling windows come within, say, 80% of any cap. "Consistently close" means several windows near the cap, not one outlier week.
5. **Value ratio (secondary)** — monthly API-equivalent run rate ÷ plan price, as supporting context.

Produce one clear verdict: **keep / upgrade to X / downgrade to Y**, with the numbers that justify it. If live `/usage` data was provided (Step 1b), lead with it.

## Step 4 — Publish the artifact

1. Load the `dataviz` skill before writing any chart code, then the `artifact-design` skill before writing the page.
2. Build a single self-contained HTML page (write it to the scratchpad dir) containing:
   - **Verdict banner** at the top: the recommendation and the one-line reason.
   - Stat tiles: limit events found, peak-week Opus-hours vs the tier band, median week, peak 5-hour block, API-equivalent value.
   - **Main chart**: rolling 7-day Opus-tier hours over the 60 days with the current tier's weekly band shaded and the adjacent tier's band marked (inline SVG/JS — no external libraries; CSP blocks all external requests).
   - Model-mix / value context as a secondary section.
   - A short "how to read this" note covering the estimate methodology, the API-equivalent caveat, and the missing claude.ai-web usage.
3. Publish with the Artifact tool (favicon suggestion: 💰). Keep the same file path on re-runs so the URL is stable.

## Caveats to always state in the artifact

- API-equivalent cost is a value benchmark, not what the user was charged.
- Local transcripts only cover Claude Code on this machine (and only sessions not yet cleaned up); claude.ai web/mobile usage is invisible here, so real value is understated.
- Subscription limits are measured by Anthropic in usage units, not dollars — the dollar comparison is a strong proxy, not the official limit math.
