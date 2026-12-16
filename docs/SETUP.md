# Set up skill costs

- **Already have a dashboard?** Go to [Add a computer](#add-a-computer). It takes about 5 minutes.
- **Starting from nothing?** Do [Host the dashboard](#host-the-dashboard) first. Allow about 45 minutes.

## Add a computer

You need Python 3.9 or newer and git. Check with `python3 --version` (Windows: `py --version`).

**1. Get a token.** Open your dashboard, choose **Settings**, type a name for the computer and press **Add**. Copy the token. It's shown once.

**2. Run the commands for your system** in a terminal on that computer. Replace `https://YOUR-DASHBOARD` with your dashboard's address. `setup` asks for the token and keeps it hidden while you paste.

<details open><summary><b>Windows</b> (PowerShell)</summary>

```powershell
git clone https://github.com/joeflack4/skill-costs.git
cd skill-costs
py collector\skill_costs.py setup --url https://YOUR-DASHBOARD
py collector\skill_costs.py run --dry-run
py collector\skill_costs.py run
py collector\skill_costs.py install
```

The token is encrypted for your Windows user. Task Scheduler runs the job while you're logged in.
</details>

<details><summary><b>macOS</b></summary>

```bash
git clone https://github.com/joeflack4/skill-costs.git
cd skill-costs
python3 collector/skill_costs.py setup --url https://YOUR-DASHBOARD
python3 collector/skill_costs.py run --dry-run
python3 collector/skill_costs.py run
python3 collector/skill_costs.py install
```

The token is kept in Keychain. `launchd` runs the job while you're logged in, and catches up after sleep.
</details>

<details><summary><b>Linux</b></summary>

```bash
git clone https://github.com/joeflack4/skill-costs.git
cd skill-costs
python3 collector/skill_costs.py setup --url https://YOUR-DASHBOARD
python3 collector/skill_costs.py run --dry-run
python3 collector/skill_costs.py run
python3 collector/skill_costs.py install
```

The token is kept in `~/.skill-costs/token`, readable only by you. The job uses `cron`, which must be installed and running.
</details>

`run --dry-run` prints everything that would be sent and sends nothing. `run` sends your existing history. `install` repeats it every 10 minutes.

**3. Check it.** Reload the dashboard. The computer is in the list of computers, and opening a skill shows its share.

### Change or remove it

| To | Do this |
|---|---|
| See what's set up | `skill_costs.py status` |
| Choose which session titles may be sent | Run `setup` again with `--titles "*-orchestrator*" "my project*"`. `--titles` alone sends none |
| Update | `git pull`, then `install` again |
| Reinstall, keeping its history in one place | **Settings > New token** on the same computer's row, then `setup` |
| Remove | `skill_costs.py uninstall`, then **Settings > Remove access** |

If nothing arrives, read `~/.skill-costs/collector.log` (Windows: `%USERPROFILE%\.skill-costs\collector.log`).

**What was tested:** the whole process, on a real macOS computer. On Windows and Linux, automated tests run `setup`, `run`, `install` and `uninstall` on GitHub's computers with Python 3.13, and 3.9 on Windows. The repeating job wasn't watched over time there.

## Host the dashboard

You need a GitHub account, a [Google Cloud](https://console.cloud.google.com) project with billing on, a free [Neon](https://neon.com) account (or any Postgres with an address Cloud Run can reach), and [Terraform](https://developer.hashicorp.com/terraform/install), [gcloud](https://cloud.google.com/sdk/docs/install), the [GitHub CLI](https://cli.github.com) and Python 3.9 or newer. On Windows, use [WSL](https://learn.microsoft.com/windows/wsl/install) for this part.

**Cost:** usually nothing. The app runs one small container that sleeps when idle, and at most one at a time. Set a [budget alert](https://console.cloud.google.com/billing/budgets) anyway.

**1. Make the database.** In Neon, create a project and copy its connection string.

**2. Copy this repo** and sign in to Google:

```bash
gh repo fork joeflack4/skill-costs --clone && cd skill-costs
gh repo set-default YOUR_GITHUB_NAME/skill-costs   # so later commands use your copy, not the original
gcloud auth login --update-adc
gcloud auth application-default set-quota-project YOUR_PROJECT
gcloud services enable cloudresourcemanager.googleapis.com serviceusage.googleapis.com --project YOUR_PROJECT
```

The last line turns on two free Google services that Terraform needs.

On GitHub, open your copy's **Actions** tab and turn workflows on.

**3. Create the Google Cloud side.** Copy the example settings, fill them in, read the plan, then apply it:

```bash
cp terraform/example.tfvars terraform/skill-costs.tfvars
gh api repos/{owner}/{repo} --jq .id     # your repo's ID, for the settings file
terraform -chdir=terraform init
terraform -chdir=terraform plan -var-file=skill-costs.tfvars -out=setup.tfplan
terraform -chdir=terraform apply setup.tfplan
```

Terraform creates accounts, permissions and empty secrets, never the secrets' values. Keep `terraform.tfstate` private and backed up; git ignores it.

Does the project already deploy from GitHub without keys? Set `create_deployer = false` and give the existing accounts (see `terraform/variables.tf`).

**4. Add the secrets.** This asks for the connection string and makes a strong dashboard password:

```bash
python3 scripts/set_secrets.py --project YOUR_PROJECT
```

On a Mac the password goes into Keychain. To copy it: `security find-generic-password -s skill-costs-dashboard-password -w | pbcopy`. On other systems it's shown once.

**5. Deploy.** Give GitHub the settings, then start the workflow:

```bash
terraform -chdir=terraform output -json deploy_settings |
  python3 -c 'import json,sys; [print(f"{k}={v}") for k, v in json.load(sys.stdin).items()]' | gh secret set -f -
gh variable set DEPLOY --body true
gh workflow run ci.yml
```

The settings aren't passwords. They're stored as GitHub secrets because a public repo's logs are public. After this, every change merged to `main` is tested and deployed.

**6. Log in.** Find the address, open it and log in:

```bash
gcloud run services describe skill-costs --region us-central1 --project YOUR_PROJECT --format 'value(status.url)'
```

Then [add your first computer](#add-a-computer).

**What was tested:** steps 3 to 6 with `create_deployer = false`, on macOS. Creating a new deployer passed Terraform's validation but was never applied.

### Change things later

- **New password:** `python3 scripts/set_secrets.py --project YOUR_PROJECT --new-password`, then `gh workflow run ci.yml`. On a Mac it replaces the one in Keychain. Every browser is logged out.
- **Price change:** add a row to the `prices` table with a later `valid_from`. Older usage keeps its old price.
- **Remove everything:** delete the Cloud Run service, run `terraform destroy` with the same settings file, then delete the database.

## Cloud sessions (untested)

Claude Code in the cloud can export its own metrics. The dashboard accepts them at `/v1/metrics`, and automated tests cover that with made-up data. **Nobody has tried it with a real cloud session yet.**

1. In **Settings**, add an entry of the type **Cloud telemetry** and copy its token. It can only add numbers, never read them.
2. In your [cloud environment](https://code.claude.com/docs/en/cloud-environments), add the dashboard's host to **Allowed domains**, and add these environment variables:

```text
CLAUDE_CODE_ENABLE_TELEMETRY=1
OTEL_METRICS_EXPORTER=otlp
OTEL_EXPORTER_OTLP_PROTOCOL=http/json
OTEL_EXPORTER_OTLP_ENDPOINT=https://YOUR-DASHBOARD
OTEL_EXPORTER_OTLP_HEADERS=Authorization=Bearer YOUR-TELEMETRY-TOKEN
OTEL_LOG_TOOL_DETAILS=1
```

3. Start a new cloud session, use a skill, and look for it on the dashboard.

Anyone who can use that cloud environment can read the token. The worst they could do is add false numbers; **Remove access** stops that. Don't set `OTEL_LOGS_EXPORTER`: with tool details on, logs can contain commands.
