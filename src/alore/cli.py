"""Command line entry point: `uv run alore <command>`."""

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

from alore import rules
from alore.collectors import COLLECTORS, collect_all
from alore.config import ROOT, load_env
from alore.http import make_client
from alore.jobs import Job
from alore.llm import make_providers
from alore.profile import load_profile
from alore.render import compile_pdf, render_cv_tex
from alore.screen import Verdict, screen
from alore.store import Store

DEFAULT_PROFILE = ROOT / "profile" / "profile.yaml"
EXAMPLE_PROFILE = ROOT / "profile" / "profile.example.yaml"
DEFAULT_DB = ROOT / "alore.db"

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def _safe(text: str, width: int) -> str:
    """Job text is untrusted: strip terminal control characters before printing."""
    return _CONTROL_CHARS.sub("", text)[:width]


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


# --- rules ---------------------------------------------------------------------


def _check_and_save(store: Store, jobs: list[Job]) -> dict[str, rules.RuleResult]:
    results = {}
    for job in jobs:
        results[job.key] = rules.check(job)
        store.save_rule_result(job, results[job.key])
    return results


def _rules_summary(jobs: list[Job], results: dict[str, rules.RuleResult]) -> None:
    passed = sum(results[j.key].passed for j in jobs)
    rejected = Counter(results[j.key].reason.split(" (")[0] for j in jobs if not results[j.key].passed)
    print(f"Rules: {passed} passed, {len(jobs) - passed} rejected")
    for reason, n in rejected.most_common():
        print(f"  {n:4}  {reason}")


# --- AI check ------------------------------------------------------------------


def _ai_check(store: Store) -> set[str]:
    """Run the AI check on every job still waiting for one. Returns the keys checked."""
    pending = store.needs_ai_check()
    if not pending:
        return set()
    if not DEFAULT_PROFILE.exists():
        print("\nAI check skipped: no profile/profile.yaml yet.")
        return set()
    try:
        provider = make_providers()
    except RuntimeError as exc:
        print(f"\nAI check skipped: {exc}")
        return set()
    names = ", then ".join(p.model for p in provider.providers)
    print(f"\nAI check: {len(pending)} jobs with {names} (this can take a few minutes)...")
    done: set[str] = set()
    try:
        for job, verdict in screen(provider, load_profile(DEFAULT_PROFILE), pending):
            store.save_verdict(job, verdict, provider.model)
            done.add(job.key)
    except Exception as exc:  # provider down or out of quota: keep what was saved
        print(f"AI check stopped early ({type(exc).__name__}: {_safe(str(exc), 200)})")
    finally:
        provider.close()
    print(f"AI check: {len(done)} done, {len(pending) - len(done)} left for the next run")
    return done


def _print_shortlist(items: list[tuple[Job, str, Verdict]], show: int) -> None:
    keep = [x for x in items if x[2].nigeria_ok != "no"]
    for title, category in (("Jobs", "job"), ("AI-training gigs", "ai_training")):
        group = [x for x in keep if x[1] == category]
        group.sort(key=lambda x: (x[2].match, x[2].nigeria_ok == "yes"), reverse=True)
        print(f"\n{title} ({len(group)})")
        for job, _, v in group[:show]:
            print(f"  {v.match:2}/10  Nigeria: {v.nigeria_ok:7} | {_safe(job.company, 26)} | {_safe(job.title, 60)}")
            flags = f" | RED FLAGS: {_safe(', '.join(v.red_flags), 80)}" if v.red_flags else ""
            print(f"         pay: {_safe(v.pay, 50)}{flags}")
            print(f"         {_safe(v.match_reason, 150)}")
            print(f"         {_safe(job.url, 150)}")
    print(f"\n{len(items) - len(keep)} dropped by the AI check: not open to someone in Nigeria")


# --- commands ------------------------------------------------------------------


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
        print(f"\n{len(new)} new")
        _rules_summary(new, _check_and_save(store, new))
        if not args.no_ai:
            checked = _ai_check(store)
            _print_shortlist([x for x in store.screened() if x[0].key in checked], args.show)
    finally:
        store.close()
    return 1 if len(errors) == len(chosen) else 0


def _recheck(args: argparse.Namespace) -> int:
    """Re-apply the current rules to every stored job (after the rules change)."""
    store = Store(args.db)
    try:
        jobs = store.all_jobs()
        print(f"{len(jobs)} stored jobs rechecked")
        _rules_summary(jobs, _check_and_save(store, jobs))
    finally:
        store.close()
    return 0


def _shortlist(args: argparse.Namespace) -> int:
    """Every job checked so far, best match first."""
    store = Store(args.db)
    try:
        if not args.no_ai:
            _ai_check(store)  # finish any jobs left over from an earlier run
        _print_shortlist(store.screened(), args.show)
    finally:
        store.close()
    return 0


def main() -> int:
    load_env()
    parser = argparse.ArgumentParser(prog="alore", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    render = sub.add_parser("render", help="Build the base CV as a PDF")
    render.add_argument("--profile", help="Path to a profile YAML file")
    render.add_argument("--out", default=str(ROOT / "output"), help="Output folder")
    render.add_argument("--name", default="cv", help="Output file name, without extension")
    render.set_defaults(func=_render)

    def common(p: argparse.ArgumentParser, ai: bool = True) -> None:
        p.add_argument("--show", type=int, default=30, help="How many jobs to list per group")
        p.add_argument("--db", default=str(DEFAULT_DB), help="SQLite database file")
        if ai:
            p.add_argument("--no-ai", action="store_true", help="Skip the AI check")

    collect = sub.add_parser("collect", help="Fetch new jobs, filter them, and AI-check them")
    collect.add_argument("--source", action="append", help="Only this source (repeatable)")
    common(collect)
    collect.set_defaults(func=_collect)

    shortlist = sub.add_parser("shortlist", help="List every checked job, best match first")
    common(shortlist)
    shortlist.set_defaults(func=_shortlist)

    recheck = sub.add_parser("recheck", help="Re-apply the current rules to every stored job")
    common(recheck, ai=False)
    recheck.set_defaults(func=_recheck)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
