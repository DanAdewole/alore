# Job sources: tested with real data

Probe run on 2026-12-04. "Eligible" here means remote and open to someone in Nigeria,
judged by a rough keyword or field check (the real filter comes in step 3).

| Source | Volume | Eligible signal | Pay listed | Verdict |
|---|---|---|---|---|
| Himalayas search (`country=Nigeria`) | 433 Python jobs; 79 unique sampled | Country list always includes Nigeria (41/41) | 28/79 | **Build now** |
| HN "Who is hiring" (monthly) | 167-233 posts/month | 5-7 clearly worldwide + Python/AI; ~55 "remote" with no region | ~40% | **Build now** |
| Remotive (software-dev) | 16 jobs | 7 "Worldwide" | 12/16 | Later: cheap, but tiny and 24h delayed |
| RemoteOK | 100 jobs | 5 "Worldwide", 60 "US Only" | 25/100 | Later: few tech roles open to Nigeria |
| We Work Remotely (RSS) | 35 back-end jobs | Region field unreliable | 0 | **Dropped** |
| Company boards (Ashby, Greenhouse, Lever) | 1,518 jobs at 43 companies | ~10 remote + worldwide/EMEA | Ashby often | Step 7 (watchlist) |

## Notes

- **Himalayas** is the only source that answers "can someone in Nigeria take it?" with
  structured data. Fresh: 36 of 79 jobs posted in the last 7 days. The mix includes big
  companies (Canonical), AI-training marketplaces (Mercor, micro1, Invisible) and staffing
  agencies, so ranking matters. Search returns 20 per page (`?page=N`).
- **HN** posts follow `Company | Role | Location | Pay` on the first line. Most "remote"
  posts don't name a region, so the AI check will have to read them. About 20-30% of
  HN posts link to an Ashby, Greenhouse or Lever board: a free way to discover startups.
- **We Work Remotely** marks every job "Anywhere in the World", even ones whose text says
  "US based applicants only". Listings are mostly large companies. Not worth it.
- **Company boards** are mostly big companies with US/EU-only roles. Their value is
  watching specific startups (newly funded, or found on HN), which is step 7.

## Terms we must respect

- **Remotive:** at most ~4 calls a day; link back to the Remotive URL and name Remotive.
- **RemoteOK:** link back to the Remote OK URL and name Remote OK as the source.
- **Himalayas:** public API; we keep requests few and spaced out, and link to its job page.
- **HN:** official Algolia API; generous limits.

Alore's alerts always include the source name and the original job link.
