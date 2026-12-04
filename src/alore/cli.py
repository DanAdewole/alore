"""Command line entry point: `uv run alore <command>`."""

import argparse
import sys
from collections import Counter
from pathlib import Path

from alore import rules
from alore.collectors import COLLECTORS, collect_all
from alore.http import make_client
from alore.jobs import Job
from alore.profile import load_profile
from alore.render import compile_pdf, render_cv_tex
from alore.store import Store

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PROFILE = ROOT / "profile" / "profile.yaml"
EXAMPLE_PROFILE = ROOT / "profile" / "profile.example.yaml"


def _render(args: argparse.Namespace) -> int:
    profile_path = Path(args.profile) if args.profile else DEFAULT_PROFILE
    if not profile_path.exists():
        if args.profile:
            print(f"Profile not found: {profile_path}", file=sys.stderr)
            return 1
        print(f"No {DEFAULT_PROFILE.name} yet; using the example profile.")
        profile_path = EXAMPLE_PROFILE
    profile = load_profile(profile_path)
    pdf = compile_pdf(render_cv_tex(profile), Path(args.out), args.name)
    print(f"Wrote {pdf}")
    return 0


def _print_jobs(title: str, jobs: list[Job], limit: int) -> None:
    print(f"\n{title} ({len(jobs)})")
    for job in sorted(jobs, key=lambda j: j.posted_at, reverse=True)[:limit]:
        pay = f" | ~${job.monthly_usd:,.0f}/month" if job.monthly_usd else ""
        print(f"  {job.posted_at:%Y-%m-%d} [{job.source}] {job.company[:28]} | {job.title[:70]}{pay}")
        print(f"      {job.url}")


def _collect(args: argparse.Namespace) -> int:
    chosen = {n: c for n, c in COLLECTORS.items() if not args.source or n in args.source}
    with make_client() as client:
        jobs, errors = collect_all(client, chosen)
    counts = Counter(j.source for j in jobs)
    for name in chosen:
        status = f"FAILED ({errors[name]})" if name in errors else f"{counts[name]} jobs"
        print(f"{name:12} {status}")

    store = Store(args.db)
    try:
        new = store.add_new(jobs)
        results = _check_and_save(store, new)
    finally:
        store.close()

    print(f"\n{len(new)} new")
    _report(new, results, args.show)
    return 1 if len(errors) == len(chosen) else 0


def _check_and_save(store: Store, jobs: list[Job]) -> dict[str, rules.RuleResult]:
    results = {}
    for job in jobs:
        results[job.key] = rules.check(job)
        store.save_rule_result(job, results[job.key])
    return results


def _report(jobs: list[Job], results: dict[str, rules.RuleResult], show: int) -> None:
    passed = [j for j in jobs if results[j.key].passed]
    rejected = Counter(results[j.key].reason.split(" (")[0] for j in jobs if not results[j.key].passed)
    print(f"{len(passed)} passed the rules, {len(jobs) - len(passed)} rejected")
    for reason, n in rejected.most_common():
        print(f"  {n:4}  {reason}")
    _print_jobs("Jobs", [j for j in passed if results[j.key].category == "job"], show)
    _print_jobs("AI-training gigs", [j for j in passed if results[j.key].category == "ai_training"], show)


def _recheck(args: argparse.Namespace) -> int:
    """Re-apply the current rules to every stored job (after the rules change)."""
    store = Store(args.db)
    try:
        jobs = store.all_jobs()
        results = _check_and_save(store, jobs)
    finally:
        store.close()
    print(f"{len(jobs)} stored jobs rechecked")
    _report(jobs, results, args.show)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="alore", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    render = sub.add_parser("render", help="Build the base CV as a PDF")
    render.add_argument("--profile", help="Path to a profile YAML file")
    render.add_argument("--out", default=str(ROOT / "output"), help="Output folder")
    render.add_argument("--name", default="cv", help="Output file name, without extension")
    render.set_defaults(func=_render)

    collect = sub.add_parser("collect", help="Fetch fresh jobs from every source")
    collect.add_argument("--source", action="append", help="Only this source (repeatable)")
    collect.add_argument("--show", type=int, default=30, help="How many jobs to list per group")
    collect.add_argument("--db", default=str(ROOT / "alore.db"), help="SQLite database file")
    collect.set_defaults(func=_collect)

    recheck = sub.add_parser("recheck", help="Re-apply the current rules to every stored job")
    recheck.add_argument("--show", type=int, default=30, help="How many jobs to list per group")
    recheck.add_argument("--db", default=str(ROOT / "alore.db"), help="SQLite database file")
    recheck.set_defaults(func=_recheck)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
