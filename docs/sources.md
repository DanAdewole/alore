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

## Step 6: "fix my AI-built code" gig sources (tested 2026-12-16)

| Source | What we found | Verdict |
|---|---|---|
| HN "Freelancer? Seeking freelancer?" | Last thread October 2025; whoishiring now posts only "Who is hiring" and "Who wants to be hired" | **Dropped** (gone) |
| Reddit (r/forhire, r/vibecoding) | `.json` returns 403 and RSS returns 404/429 without login. New Data API access needs Reddit's approval (Responsible Builder Policy, since Nov 2025); third-party reports say new requests closed on 31 Oct 2026 | **Blocked**: only if the owner gets approved API access |
| Bluesky search | Works (api.bsky.app; the documented route is an app-password session). 4 searches, 45 posts: 0 real gigs, only opinions on "vibe coding" and one agency ad | **Dropped** (no leads) |
| Our own job sources | 10 of 265 jobs mention Cursor, Lovable or vibe coding, all as tools the team uses; 0 rescue gigs | Nothing to add |

Conclusion: no free, allowed source yields rescue gigs to scan. This kind of work comes in
through a listing the owner posts (Contra, Upwork, Fiverr, Codementor) or the HN
"Who wants to be hired?" thread, not through scanning.

## Step 7: company boards and funding news (tested 2026-12-16)

| Source | What we found | Verdict |
|---|---|---|
| Moniepoint (Greenhouse) | 77 jobs, 57 in Nigeria; 0 engineering (branch, sales, admin) | Watched |
| LemFi (Ashby) | 30 jobs; engineering roles are London hybrid | Watched |
| Andela (Ashby) | 1 job | Watched |
| Renmoney, FairMoney, Kuda (Workable) | 107 / 44 / 2 jobs; Renmoney has Lagos Java dev and SRE roles | Pending: Workable throttled us |
| Name guesses | "grey" (Greenhouse) is GREY ad agency; "sabi" (Ashby) is a US hardware startup | Never auto-add a board |
| TechCabal RSS, Disrupt Africa RSS | 10 items each, African startup rounds | Used for the funding watch |
| TechCrunch venture RSS | 20 items; many are VC funds, filtered by the AI | Used for the funding watch |
| Techpoint Africa RSS | HTTP 403 | Dropped |

Workable: repeated requests for names that don't exist get the client throttled. Only
call Workable for confirmed account names.
