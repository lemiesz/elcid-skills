# elcid-skills

Personal [Claude Code](https://claude.com/claude-code) skills.

A skill is a folder containing a `SKILL.md` (instructions Claude follows) and any
supporting scripts. Claude Code discovers skills placed under `~/.claude/skills/`
and exposes each one as a slash command.

## Installing a skill

Copy the skill's folder into your personal skills directory:

```sh
git clone https://github.com/lemiesz/elcid-skills.git
cp -r elcid-skills/claude-plan-value ~/.claude/skills/
```

Then invoke it inside any Claude Code session by name, e.g. `/claude-plan-value`.
No restart needed — skills are picked up automatically.

## Skills

| Skill | What it does |
|---|---|
| [`claude-plan-value`](claude-plan-value/) | Analyzes your last 60 days of local Claude Code usage to measure how close you consistently come to your plan's usage limits (weekly Opus-hour caps, 5-hour session windows) plus API-equivalent dollar value, then publishes a report artifact with a keep / upgrade / downgrade verdict. |
