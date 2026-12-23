> ⚠️ **This feature has now moved to my [Mission Control fork](https://github.com/joeflack4/mission-control-center).**

# Skill costs

See roughly what each of your [Claude Code](https://code.claude.com) skills costs, across all your computers.

![The dashboard with made-up data: a total, one bar split by skill, and a list of skills with cost per computer](docs/images/dashboard.jpg)

*Made-up data.*

## What it does

- **One total per skill.** The same skill on several computers is added together. Open a skill to see each computer.
- **Whole scheduled runs.** A scheduled run counts toward the skill it exists to run, including the cost of starting up. Switch to "Skill label only" to see just the skill's own requests.
- **No double counting.** Every reply counts once, even if two computers report it.
- **Nearly live.** Each computer checks for new usage every 10 minutes. That uses no Claude tokens.

Costs are estimates at Anthropic's API list prices. **On a Claude subscription, they aren't your bill.**

## Setup

Anyone can run their own copy. Your dashboard, database and password are yours alone; nothing is sent to this repo's owner.

**The [setup guide](docs/SETUP.md) has every command.** In short:

1. **[Host the dashboard](docs/SETUP.md#host-the-dashboard)** (once, about 45 minutes)
   1. Fork this repo and clone your fork.
   2. Create a free Postgres database, for example on Neon.
   3. Run Terraform to prepare your Google Cloud project.
   4. Run `scripts/set_secrets.py`, which makes your dashboard password.
   5. Start the GitHub workflow, which tests and deploys it.
2. **[Add each computer](docs/SETUP.md#add-a-computer)** (about 5 minutes each): macOS, Windows or Linux.

Just curious? [Run it locally with made-up data](#develop). That needs no accounts.

## How it works

A small Python script on each computer reads Claude Code's local transcripts and sends numbers to the dashboard. The dashboard is one container on Google Cloud Run with a Postgres database. Both usually fit in free allowances.

## What leaves your computer

| Sent | Never sent |
|---|---|
| Token counts, model, time | Prompts, replies, commands |
| Skill names and scheduled task names | File names and folders |
| Session, message and sub-agent IDs | Your account or email address |
| Session titles that match your approved list (by default `*-orchestrator*`) | Any other session title |

Run `python3 collector/skill_costs.py run --dry-run` to see exactly what would be sent. The dashboard shows nothing without its password.

## Where the numbers can be off

- The request in which Claude *decides* to use a skill belongs to "No skill", except in scheduled runs.
- A label lasts until the end of that turn. Later chat about the skill's work counts as "No skill".
- If a sub-agent loads a skill, the rest of that instruction's work counts toward it, or toward the next skill it loads.
- A skill used late in a long conversation looks dearer, because each request re-reads the conversation.
- Claude Code makes small background requests that aren't in transcripts. In one comparison, totals were 0 to 9% lower for this reason.
- The transcript format is internal to Claude Code and can change.

## Develop

Needs Python 3.11 or newer, Node 22 or newer, and a throwaway Postgres database with `test` in its name. **The tests erase that database.**

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
npm ci && npm run build
TEST_DATABASE_URL=postgresql://localhost/skill_costs_test .venv/bin/pytest
```

To try it with made-up data, run `scripts/demo_data.py` against another empty local database, then:

```bash
export DATABASE_URL=postgresql://localhost/skill_costs_demo INSECURE_COOKIES=1
export SESSION_KEY=any-text-of-at-least-32-characters-here
export DASHBOARD_PASSWORD_HASH="$(echo demo | .venv/bin/python -m app.auth)"
.venv/bin/uvicorn app.main:create_app --factory --port 8765
```

Open http://localhost:8765 and log in with `demo`.

[MIT license](LICENSE)
