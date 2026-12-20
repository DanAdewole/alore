# Alore: plan and decisions

Handoff notes from the planning session (2026-12-04). Read with README.md and CLAUDE.md.

## Goal

The owner is a backend developer (strongest in Python) moving into AI and looking for work.
LinkedIn jobs are often fake, stale or seen too late. Alore should:

1. Find fresh, real roles at little-known startups (newly funded, lean teams) that are
   open to someone living in Nigeria and pay in USD/GBP. Pay is shown, never used to reject
   a job: the owner decides (decided 2026-12-04).
   Any country outside Africa is fine (US, UK, Canada, EU, Israel, Singapore, Turkey...).
2. Find "fix / rescue / rewrite my AI-built code" gigs, on Reddit and any other platform
   that proves to have them.
3. For each good lead, write a tailored LaTeX CV, plus a cover letter if the posting wants one.
4. Send an alert (Telegram) with the job, where to apply, and the files. The owner applies
   personally; Alore never applies.

## Decisions made

- **Name:** alore (Yoruba: watchman). **Language:** Python with uv.
- **Budget:** as close to zero as possible. SQLite, Telegram bot (free), Tectonic (free),
  run on the laptop first, then a free scheduler (e.g. GitHub Actions) before any paid server.
- **AI step is swappable:** one interface, provider chosen by config. Start on a free tier
  or a local model; check current free-tier limits before choosing. Rules filter first,
  small model to filter, strong model only to write for the top few leads a day.
- **Watch the source, not LinkedIn:** no LinkedIn scraping.
- **Every source is a plug-in** with the same interface, so adding a platform is one file.
- **Prove each source with real data** before building its collector.

## Sources to test (step 2 and 6)

Jobs:
- Hiring-system public feeds: Greenhouse, Lever, Ashby, Workable (per-company JSON)
- Hacker News "Who is Hiring" monthly thread (free API)
- YC Work at a Startup, Remotive, RemoteOK, We Work Remotely, Himalayas (API or RSS)
- Funding news feeds (TechCrunch, EU-Startups, Tech.eu) to build a company watchlist (step 7)
- Nigerian company boards (step 7): Nigerian tech companies' public hiring-system feeds
  (Greenhouse, Lever, Ashby, Workable). Local job boards only if they offer an official
  feed and their terms allow it.

AI-code rescue gigs:
- Free and automatable: Reddit (official API; r/forhire, r/hiring, r/vibecoding, r/cursor,
  r/lovable, r/startups, r/SaaS), Hacker News (incl. "Freelancer? Seeking freelancer?"),
  Bluesky (open API)
- Hard or paid, test before investing: Upwork (API approval, paid bids; check current terms),
  X (paid API), Discord communities (manual only)
- Inbound rather than scanned: a service listing on Codementor, Contra or Fiverr

## AI check on each posting (step 3)

1. Can someone in Nigeria take it? (many "remote" roles are US-only; most important check)
2. What does it pay? (reported for the owner to judge; never a reason to reject)
3. Is it legitimate? (red flags: pay-for-training, Telegram-only contact, vague company)
4. How well does it match the profile?

## State

- Step 1 done: `uv run alore render` builds output/cv.pdf from the profile.
- Step 2 done: `uv run alore collect` fetches HN "Who is hiring" and Himalayas
  (Nigeria-eligible search) into one `Job` shape; one failing source never stops the
  others. Source test results and reasons are in docs/sources.md. Remotive and RemoteOK
  are deferred; company boards (Ashby/Greenhouse/Lever) wait for step 7.
- Step 3a done: free rule filters (src/alore/rules.py) and SQLite storage (alore.db,
  git-ignored). `collect` stores only new jobs, so nothing is shown twice. On 265 live jobs,
  52 passed. Rules reject only clear mismatches; unclear posts go on to the AI check.
- **Decided (2026-12-04):** AI-training gig marketplaces (Mercor, micro1, Turing, Rise Data
  Labs...) are kept but flagged as their own category, listed separately.
- Profile: `profile/profile.yaml` written from the owner's five CV versions (git-ignored).
  Awards and activities were added to the schema.
- Email drafts (2026-12-16): when a posting asks for applications by email, the tailoring
  call also drafts the email (same AI call, no extra cost). Checked: the address must be in
  the posting; same number and "N years" checks as cover letters; [ADD: ...] gaps for things
  the profile lacks. Greeting and signature are added by code (no contact details sent to
  the AI). Free models change: ERNIE's free tier was withdrawn on 2026-12-16 and removed
  from AI_MODELS; GLM 5.3 (free, OpenRouter) is a candidate to evaluate.
- Hosting (2026-12-16): GitHub Actions, private repo, twice a day (08:17 and 17:17 UTC;
  moved off the hour, and the morning run after Gemini's 08:00 UTC quota reset).
  Secrets in repo secrets; profile as PROFILE_YAML_B64; the database is a file on the
  private pre-release "alore-state" (outside git; restore step has no fallback, so a lost
  database fails the run instead of re-sending every alert). Tectonic 0.17.0 pinned by
  SHA-256; actions pinned by commit. Laptop launchd schedule removed (one runner only).
  Free private-repo quota is 2,000 minutes a month; a run with 10 CVs on free models takes
  about 20-25 minutes, so two runs a day is close to the limit: lower ALERT_MAX if needed.
- Step 7 done (2026-12-16):
  - 7a: `boards` collector reads Greenhouse, Lever and Ashby boards listed in
    config/watchlist.yaml (Moniepoint, LemFi, Andela so far). Only boards confirmed by hand:
    name guesses hit lookalikes ("grey" = GREY ad agency, "sabi" = a US hardware startup).
    New rule: when a source states the workplace, on-site is out and hybrid only in Lagos.
    Nigerian fintech boards are mostly field/sales roles; engineering roles are rare.
  - 7b: funding watch (`src/alore/funding.py`) reads TechCabal, Disrupt Africa and
    TechCrunch venture RSS; one small-model call picks real company rounds (not VC funds);
    possible boards are looked up on Greenhouse/Lever/Ashby and sent as a Telegram digest
    with the `alore watch add` command. The owner confirms; nothing is added automatically.
  - Workable boards added later the same day (Renmoney, FairMoney, Kuda; account names
    checked). Workable sends null for missing text and only flags remote jobs (no hybrid
    field). A malformed posting is skipped, never the whole board. Never guess names on
    Workable: unknown names get the client throttled.
- Scheduler (laptop) done (2026-12-16): `scripts/schedule_mac.sh install` runs
  `alore collect` at 08:00 and 18:00 via launchd; a run where every source fails is
  reported on Telegram. GitHub Actions comes later (needs the profile and the database
  kept somewhere private between runs).
- **Decided (2026-12-16): step 6 skipped.** No free, allowed source yields "fix my
  AI-built code" gigs (details in docs/sources.md). Next: the scheduler, then step 7.
- **Decided (2026-12-16):** Nigeria-based jobs count too: remote, or hybrid in Lagos.
  Fully on-site roles stay out. Nigerian company boards are added to step 7.
- Step 5 done (2026-12-16): each alert gets a tailored CV, and a cover letter when the
  posting asks for one, as replies under it (`src/alore/tailor.py`). The AI answers only
  with ids (which bullets per role, which projects, skill-group order), so CV text is
  always the profile's own; skill groups are reordered, never dropped. The CV is trimmed
  until it fits 2 pages. Letters are checked (every number must be in the profile or
  posting; no "N years" claims) and dropped if they fail. Free models take about 90s per
  CV; a model that fails is skipped for the rest of a run.
- Step 4 done (2026-12-16): Telegram alerts via the official Bot API (@alore_watch_bot).
  `collect` ends by sending the best unsent matches (match >= ALERT_MIN_MATCH, default 6;
  at most ALERT_MAX, default 10, per run; never jobs marked "no" for Nigeria). A job is
  marked sent only after Telegram accepts it, so nothing is sent twice.
- Duplicate filter (2026-12-16): the same role re-posted (a new HN month, a reworded
  title, one post per region) is alerted once. Jobs match on company plus the set of role
  words in the title (location, emoji and work-type words ignored). Repeats are recorded in
  the `duplicates` table and never wait in the queue. On the 338 stored jobs it found 5
  repeat groups and no wrong merges (Rise Data Labs' different Python roles stay apart).
  Corrected 2026-12-20: title and company alone hid a different micro1 "Backend Engineer"
  job, so at least half of the text (three-word phrases) must now match too. Real repeats
  share 68-100%, that micro1 pair 11%. Trade-off: a fully rewritten re-post (Odoo, 14%)
  is alerted again, which is better than hiding a real job.
- Step 3 done (2026-12-16). On the 53 stored jobs that passed the rules, the AI check
  dropped 1 (US citizenship and clearance required) and ranked the rest: 39 jobs and
  13 AI-training gigs. Gemini answered 23, then ran out and Nemotron (free, OpenRouter)
  answered the other 30, so the fallback chain works. `uv run alore shortlist` lists them.
- Step 3b: the AI check (`src/alore/screen.py`) sends jobs in batches of 10 to a
  chain of providers set by `AI_MODELS` in .env (`gemini:<model>`, `openrouter:<model>`);
  if one fails or runs out of quota, the next is tried. `scripts/eval_screen.py` scores
  models on 14 hand-labelled jobs.
- Model order (2026-12-17): Gemini 3.8 Flash, then GLM 5.3, then Nemotron 3.5 Super.
  Eval rerun: Gemini 14/14 (429s), GLM 5.3 14/14 (233s), Nemotron 13/14 (104s; said
  "yes" for a job remote-or-Athens with no stated location, labelled "unclear"). No model
  gave a wrong "no". All OpenRouter free models share one 50/day quota.
- Scheduled runs (2026-12-17): GitHub started none of the first scheduled runs (16 Dec
  17:00 UTC, 17 Dec 08:17 UTC) though nothing was misconfigured. The workflow was
  disabled and re-enabled to re-register the schedule. Every run now ends with a one-line
  Telegram summary (collected, new, passed rules, AI-checked, alerts sent, anything
  waiting or failed), so a missed run shows up as a missing message.
- Outside timer (2026-12-18): GitHub's schedule does fire, but hours late (the 17:17 UTC run
  on 17 Dec started at 21:16 UTC; the 08:17 UTC run on 18 Dec had not started by 14:18 UTC).
  cron-job.org now starts runs through the workflow_dispatch API, with a token limited to
  Actions on this repo. GitHub's schedule stays as a backup and skips itself when a run
  already succeeded in the last 8 hours. Known trade-off: cron-job.org says it does not check
  TLS certificates, which is one more reason to keep the token this narrow.
- **AI providers checked (2026-12-05):** Gemini (owner's key) and OpenRouter free models
  (20 requests/min, 50/day) are usable. OpenCode Zen has free models, but its docs say they
  only work inside the OpenCode tool (other clients get HTTP 403), so they are not used.
  Z.ai's GLM Coding Plan is limited to supported coding tools, so not used either.
