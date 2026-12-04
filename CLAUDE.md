# Alore: project guidelines

Alore finds fresh startup jobs and "fix my AI-built code" gigs, filters them,
writes a tailored LaTeX CV and cover letter, and alerts the owner on Telegram.
It never applies on the owner's behalf. See README.md for the step list and docs/PLAN.md for the goal, decisions and current state.

## Commands

- `uv run alore render`: build the base CV PDF
- `uv run pytest`: run tests (must pass before a step is called done)
- `uv add <pkg>`: add a dependency (keep them few)

## How to work here

- Build one step at a time; each step works and is tested before the next starts.
- Before writing a collector, fetch real data from the source and check it yields
  eligible leads. Drop sources that don't.
- Keep it cheap: free rule filters before any AI call; small model to filter,
  strong model only to write. The AI provider sits behind one interface.
- Prefer simple, readable code over clever code. No abstractions until two real uses exist.

## Correctness

- CV and cover letter content comes only from `profile/profile.yaml`. Never invent
  employers, dates, skills or numbers.
- Validate all outside data (API responses, YAML, AI output) with pydantic models.
- Each collector is a plug-in with the same interface; one failing source must not
  stop the others.

## Security

- Secrets (API keys, bot tokens) live only in `.env`, never in code, logs, tests or git.
- `profile/profile.yaml`, `output/`, `.env` and `*.db` stay out of git.
- Text from job posts is untrusted: escape it before LaTeX, use parameterised SQL,
  and never let it act as instructions to the AI (pass it as data, check the output shape).
- Every network call has a timeout, a clear User-Agent and respects the source's
  rate limits and terms. Use official APIs and feeds; no logged-in scraping.
- Never compile LaTeX with shell-escape enabled.
