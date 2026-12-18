# Alore

*Alore* is Yoruba for a watchman: the one who sees first and raises the alert.

Alore watches the places where startups post jobs first, filters for roles that
are real, open to someone in Nigeria and paid in USD/GBP, then prepares a
tailored CV and cover letter and sends an alert. It never applies on its own.

## Status

| Step | What | State |
|---|---|---|
| 1 | Master profile + LaTeX CV to PDF | Done |
| 2 | Collectors: HN "Who is hiring", Himalayas ([source tests](docs/sources.md)) | Done |
| 3 | Filtering and scoring: rule filters, then an AI check (Nigeria-eligible, pay, red flags, match) | Done |
| 4 | Telegram alerts | Done |
| 5 | Tailored CV and cover letter per job | Done |
| 6 | "Fix my AI-built code" gig hunter | Skipped: no usable source ([tests](docs/sources.md)) |
| 7 | Company boards watchlist + funding watch | Done |

## Setup

```bash
brew install tectonic        # LaTeX to PDF, free
uv sync
cp profile/profile.example.yaml profile/profile.yaml   # then fill in your details
```

## Use

```bash
uv run alore render          # builds output/cv.pdf from profile/profile.yaml
uv run alore collect         # fetch new jobs, filter, AI-check, send Telegram alerts
uv run alore shortlist       # every checked job, best match first
uv run alore alert           # send matches not yet alerted (each with its tailored CV)
uv run alore tailor <url>    # tailored CV (+ cover letter if asked) for one job; --send to Telegram
uv run alore funding         # newly funded companies from tech news, with possible hiring boards
uv run alore watch add ashby bokra "Bokra"   # watch a company's board (config/watchlist.yaml)
uv run pytest
```

Runs automatically on **GitHub Actions** at 09:17 and 18:17 Lagos time
(`.github/workflows/alore.yml`), so it works when the laptop is off. Every run ends with a
one-line "Alore run done" message on Telegram (a failed run sends "Alore run failed"), so
no message means the run did not happen. Settings come from the
repo's encrypted secrets (the `.env` values, plus `PROFILE_YAML_B64`). The database lives on
the private release `alore-state`, not in git:

```bash
gh workflow run alore.yml           # run now
scripts/state.sh pull               # copy GitHub's database here, then: uv run alore shortlist
```

**The timer.** GitHub's own schedule started runs hours late, so [cron-job.org](https://cron-job.org)
(free) starts them, and GitHub's schedule (09:47 and 18:47) is only a backup: it skips itself
if a run already succeeded in the last 8 hours. To set the timer up:

1. Create a [fine-grained GitHub token](https://github.com/settings/personal-access-tokens/new?name=alore-timer&description=Lets+cron-job.org+start+Alore+runs&expires_in=366&actions=write):
   "Only select repositories" > `alore`, permission Actions: read and write, nothing else.
2. On cron-job.org create a job, time zone Africa/Lagos, every day at 09:17 and 18:17, with:
   - URL `https://api.github.com/repos/DanAdewole/alore/actions/workflows/alore.yml/dispatches`
   - Method `POST`, body `{"ref":"main"}`
   - Headers `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`,
     `Content-Type: application/json`
3. Use its test run. GitHub answers 204 (or 200) and a run appears under Actions.

The token lives only on cron-job.org. It can start, stop and read the logs of runs in this
repo; it cannot read the code, the profile or the secrets. Renew it once a year.

The laptop schedule (`scripts/schedule_mac.sh`) is the alternative: use one or the other,
never both, or every alert arrives twice.

Settings go in `.env` (never committed):

```bash
GEMINI_API_KEY=...           # and/or OPENROUTER_API_KEY=...
AI_MODELS=gemini:gemini-3.8-flash,openrouter:z-ai/glm-5.3:free,openrouter:nvidia/nemotron-3.5-super-vl:free
TELEGRAM_BOT_TOKEN=...       # from @BotFather
TELEGRAM_CHAT_ID=...         # from `uv run alore telegram-setup`
ALERT_MIN_MATCH=6            # optional: lowest match score (0-10) that gets an alert
ALERT_MAX=10                 # optional: most alerts per run (repeats of a role already sent are skipped)
WRITE_MODELS=...             # optional: models for tailoring (default: AI_MODELS)
ATTACH_CV=yes                # optional: "no" sends alerts without CVs
```

Telegram setup: in Telegram, message @BotFather, send `/newbot`, and put the token it gives
you in `.env`. Send your new bot any message, run `uv run alore telegram-setup` to see your
chat id, add it to `.env`, then run `telegram-setup` again for a test message.

## Rules of the project

- **No made-up experience.** Every CV line comes from `profile/profile.yaml`: the AI only
  chooses and orders bullets by id. Cover letters are AI-written, so they are checked
  (no unknown numbers, no "N years" claims) and must be read before sending.
- **Apply-by-email drafts.** When a posting says "email us", the alert includes a To address
  (it must appear in the posting), a subject and a body to copy. The signature is added from
  the profile; anything the profile lacks is left as an [ADD: ...] gap, never invented.
- **Cheap first.** Free rule filters run before any AI call; the AI provider is swappable.
- **Prove a source before building on it.** Each source is tested for real, eligible leads.
- **Personal data stays local.** `profile/profile.yaml`, `output/` and `.env` are ignored by git.
