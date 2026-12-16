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
| 4 | Telegram alerts | |
| 5 | Tailored CV and cover letter per job | |
| 6 | "Fix my AI-built code" gig hunter (Reddit, HN, Bluesky) | |
| 7 | Funding watchlist | |

## Setup

```bash
brew install tectonic        # LaTeX to PDF, free
uv sync
cp profile/profile.example.yaml profile/profile.yaml   # then fill in your details
```

## Use

```bash
uv run alore render          # builds output/cv.pdf from profile/profile.yaml
uv run alore collect         # fetches new jobs, filters them, lists the ones that pass
uv run pytest
```

## Rules of the project

- **No made-up experience.** Every CV line comes from `profile/profile.yaml`.
- **Cheap first.** Free rule filters run before any AI call; the AI provider is swappable.
- **Prove a source before building on it.** Each source is tested for real, eligible leads.
- **Personal data stays local.** `profile/profile.yaml`, `output/` and `.env` are ignored by git.
