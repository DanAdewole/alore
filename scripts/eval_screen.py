"""Score AI models on real job posts whose answers were checked by hand.

Usage:  uv run python scripts/eval_screen.py gemini:gemini-3.8-flash openrouter:<model> ...

Reads the jobs from the local alore.db (run `alore collect` first). Each model run
costs one request per 10 jobs. A wrong "no" is the costly mistake: it hides a good job.
"""

import sys
import time

from alore.config import ROOT, load_env
from alore.llm import make_provider
from alore.profile import load_profile
from alore.screen import screen
from alore.store import Store

HN = "hn:"
HIM = "himalayas:https://himalayas.app/companies/"
# Expected "open to someone in Nigeria?" answers, judged by hand from each posting (2026-12-04).
EXPECTED = {
    HN + "50716636": "yes",      # We The Flywheel: REMOTE (worldwide)
    HN + "50716993": "unclear",  # Grist Labs: NYC OR REMOTE
    HN + "50717107": "yes",      # PlantingSpace: Remote (EU time zone)
    HN + "50717119": "yes",      # Mastra: REMOTE (AMER or EMEA time zones)
    HN + "50717623": "yes",      # FUTO: REMOTE(Worldwide) or ONSITE
    HN + "50717885": "yes",      # Checkly: remote, UTC-3 to UTC+3
    HN + "50720459": "yes",      # PostHog: hiring GMT-8 to GMT+2
    HN + "50727692": "unclear",  # Sustaind: Bielefeld | Remote
    HN + "50728350": "unclear",  # Common Prefix: Athens, Greece / REMOTE
    HN + "50730705": "yes",      # Proofline: REMOTE worldwide
    HN + "50759755": "yes",      # Enveritas: Remote (Global)
    HIM + "honeycomb/jobs/forward-deploy-engineer-emea": "yes",
    HIM + "spotter-labs/jobs/remote-backend-django-engineer-ai-algorithmic-systems-6993091807": "unclear",  # posting says only "Remote", no country list
    HIM + "hugging-face/jobs/senior-software-engineer-bot-detection-client-side-signals-emea-remote": "yes",
}
# Sanity checks on the match score.
MATCH_AT_LEAST = {HIM + "spotter-labs/jobs/remote-backend-django-engineer-ai-algorithmic-systems-6993091807": 7}
MATCH_AT_MOST = {HN + "50730705": 5}  # Founding Staff / Principal Engineer: too senior


def evaluate(spec: str, jobs, profile) -> None:
    provider = make_provider(spec)
    start = time.time()
    try:
        results = {job.key: v for job, v in screen(provider, profile, jobs)}
    except Exception as exc:
        print(f"{spec:55} FAILED: {type(exc).__name__}: {str(exc)[:150]}")
        return
    finally:
        provider.close()
    right = sum(results[k].nigeria_ok == want for k, want in EXPECTED.items() if k in results)
    wrong_no = [k for k, want in EXPECTED.items() if k in results and results[k].nigeria_ok == "no" and want != "no"]
    match_ok = sum(results[k].match >= n for k, n in MATCH_AT_LEAST.items() if k in results) + \
        sum(results[k].match <= n for k, n in MATCH_AT_MOST.items() if k in results)
    print(f"{spec:55} answered {len(results):2}/{len(jobs)} | Nigeria right {right:2}/{len(jobs)} | "
          f"wrong 'no' {len(wrong_no)} | match checks {match_ok}/2 | {time.time() - start:5.0f}s")
    for k, want in EXPECTED.items():
        if k in results and results[k].nigeria_ok != want:
            company = next(j.company for j in jobs if j.key == k)
            print(f"      {company}: expected {want}, got {results[k].nigeria_ok}: {results[k].nigeria_reason[:90]}")


def main() -> None:
    load_env()
    store = Store(ROOT / "alore.db")
    jobs = [j for j in store.all_jobs() if j.key in EXPECTED]
    store.close()
    profile = load_profile(ROOT / "profile" / "profile.yaml")
    print(f"{len(jobs)} labelled jobs\n")
    for spec in sys.argv[1:]:
        evaluate(spec, jobs, profile)


if __name__ == "__main__":
    main()
