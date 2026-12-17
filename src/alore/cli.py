"""Command line entry point: `uv run alore <command>`."""

import argparse
import html
import os
import re
import time

import yaml
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from alore import rules
from alore import funding
from alore.collectors import COLLECTORS, collect_all
from alore.collectors.boards import WATCHLIST, load_watchlist
from alore.config import ROOT, load_env
from alore.http import make_client
from alore.jobs import Job, role_fingerprint
from alore.llm import make_providers
from alore.notify import (
    PAUSE_SECONDS,
    Telegram,
    TelegramError,
    format_alert,
    format_documents_header,
    format_email_draft,
    format_funding,
    format_run_summary,
    make_telegram,
)
from alore.profile import load_profile
from alore.render import compile_pdf, render_cv_tex
from alore.screen import Verdict, screen
from alore.store import Store
from alore.tailor import Documents, tailor

DEFAULT_PROFILE = ROOT / "profile" / "profile.yaml"
EXAMPLE_PROFILE = ROOT / "profile" / "profile.example.yaml"
DEFAULT_DB = ROOT / "alore.db"
OUTPUT_DIR = ROOT / "output"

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


# --- alerts --------------------------------------------------------------------


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


class _Writer:
    """What tailoring needs: the writing model chain and the profile (text too, for checks)."""

    def __init__(self):
        self.provider = make_providers("WRITE_MODELS")
        self.profile = load_profile(DEFAULT_PROFILE)
        self.profile_text = DEFAULT_PROFILE.read_text(encoding="utf-8")

    def write(self, job: Job) -> Documents:
        return tailor(self.provider, self.profile, self.profile_text, job, OUTPUT_DIR)

    def close(self) -> None:
        self.provider.close()


def _make_writer() -> _Writer | None:
    if os.environ.get("ATTACH_CV", "yes").lower() in ("no", "false", "0"):
        return None
    if not DEFAULT_PROFILE.exists():
        print("CVs skipped: no profile/profile.yaml yet.")
        return None
    try:
        return _Writer()
    except RuntimeError as exc:
        print(f"CVs skipped: {exc}")
        return None


def _send_documents(telegram: Telegram, docs: Documents, reply_to: int | None) -> None:
    telegram.send_document(docs.cv, "Tailored CV: check it before you apply.", reply_to)
    if docs.cover_letter:
        telegram.send_document(docs.cover_letter, "Cover letter (AI-written): read it before sending.", reply_to)
    if docs.email:
        telegram.send(format_email_draft(docs.email))
    if docs.note:
        telegram.send(html.escape(_safe(docs.note, 300), quote=False))


def _attach(telegram: Telegram, writer: _Writer, job: Job, reply_to: int | None) -> None:
    """Tailor the documents for one job and send them under its alert. Never stops the alerts."""
    try:
        docs = writer.write(job)
        print(f"  documents: {docs.cv.parent.name}")
        _send_documents(telegram, docs, reply_to)
    except Exception as exc:  # a failed CV must not stop the remaining alerts
        print(f"  documents failed for {_safe(job.company, 40)}: {type(exc).__name__}: {_safe(str(exc), 200)}")


def _notify_failure(reason: str) -> None:
    """Tell the owner on Telegram that a run failed, so a silent breakage gets noticed."""
    _telegram_note(f"⚠️ Alore run failed: {html.escape(_safe(reason, 500), quote=False)}")


def _telegram_note(text: str) -> None:
    """Send one short message (already formatted); never let Telegram trouble stop a run."""
    try:
        telegram = make_telegram()
    except RuntimeError:
        return
    try:
        if telegram.chat_id:
            telegram.send(text)
    except TelegramError as exc:
        print(f"Could not send the Telegram note: {_safe(str(exc), 200)}")
    finally:
        telegram.close()


def _send_alerts(store: Store) -> int:
    """Send the best unsent matches to Telegram. Returns how many were sent."""
    waiting = store.to_alert(_env_int("ALERT_MIN_MATCH", 6))
    if not waiting:
        print("\nAlerts: nothing new to send")
        return 0
    try:
        telegram = make_telegram()
    except RuntimeError as exc:
        print(f"\nAlerts skipped: {exc}")
        return 0
    if not telegram.chat_id:
        print("\nAlerts skipped: TELEGRAM_CHAT_ID is not set (run `uv run alore telegram-setup`)")
        telegram.close()
        return 0
    # Same role posted twice (re-post, reworded title, one per country): alert it once.
    seen = {role_fingerprint(j): j for j in store.alerted_jobs()}
    batch, duplicates = [], 0
    for job, category, verdict in waiting:
        fp = role_fingerprint(job)
        if fp in seen:
            store.mark_duplicate(job, seen[fp])
            duplicates += 1
        elif len(batch) < _env_int("ALERT_MAX", 10):
            seen[fp] = job
            batch.append((job, category, verdict))
    if duplicates:
        print(f"\nAlerts: {duplicates} skipped as repeats of a role already alerted")
    waiting = [x for x in waiting if not store.is_duplicate(x[0])]
    writer = _make_writer() if batch else None
    sent = 0
    try:
        for i, (job, category, verdict) in enumerate(batch):
            if i:
                time.sleep(PAUSE_SECONDS)
            message_id = telegram.send(format_alert(job, category, verdict))
            store.mark_alerted(job)  # only after Telegram accepted it
            sent += 1
            if writer:
                _attach(telegram, writer, job, message_id)
    except TelegramError as exc:
        print(f"Alerts stopped early ({_safe(str(exc), 200)})")
    finally:
        telegram.close()
        if writer:
            writer.close()
    print(f"\nAlerts: {sent} sent to Telegram, {len(waiting) - sent} waiting for the next run")
    return sent


# --- funding watch -----------------------------------------------------------------


def _funding_watch(store: Store) -> None:
    """Report newly funded companies (and possible hiring boards) found in the news."""
    with make_client() as client:
        articles, errors = funding.fetch_articles(client)
        for name, err in errors.items():
            print(f"Funding watch: feed {name} failed ({err})")
        unseen = store.unseen_urls([a.url for a in articles])
        new = [a for a in articles if a.url in unseen]
        candidates = funding.money_headlines(new)
        found: list[funding.Funded] = []
        if candidates:
            try:
                provider = make_providers()
            except RuntimeError as exc:
                print(f"Funding watch skipped: {exc}")
                return
            try:
                found = funding.pick_rounds(provider, candidates)[: funding.MAX_COMPANIES]
            except Exception as exc:  # AI down: try these headlines again next run
                print(f"Funding watch stopped ({type(exc).__name__}: {_safe(str(exc), 200)})")
                return
            finally:
                provider.close()
            for f in found:
                funding.find_boards(client, f)
    print(f"\nFunding watch: {len(new)} new articles, {len(candidates)} about money, {len(found)} company rounds")
    for f in found:
        print(f"  {_safe(f.company, 40)} {_safe(f.amount, 20)} | boards: {_safe(', '.join(f.boards) or 'none', 150)}")
    if found:
        try:
            telegram = make_telegram()
        except RuntimeError as exc:
            print(f"Funding digest not sent: {exc}")
            return
        try:
            for message in format_funding(found):
                telegram.send(message)
        except TelegramError as exc:  # not marked seen: the digest is retried next run
            print(f"Funding digest not sent ({_safe(str(exc), 200)})")
            return
        finally:
            telegram.close()
    store.mark_seen([a.url for a in new])


_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,80}")


def _watch_add(args: argparse.Namespace) -> int:
    """Add a confirmed hiring board to config/watchlist.yaml."""
    if args.ats not in ("greenhouse", "lever", "ashby", "workable") or not _SLUG.fullmatch(args.slug):
        print("Usage: alore watch add <greenhouse|lever|ashby|workable> <slug> <company name>")
        return 1
    if any(c.ats == args.ats and c.slug == args.slug for c in load_watchlist()):
        print("Already watched.")
        return 0
    entry = yaml.safe_dump(
        [{"company": args.company[:80], "ats": args.ats, "slug": args.slug,
          "why": f"added by owner {datetime.now():%Y-%m-%d}"}], allow_unicode=True, sort_keys=False)
    before = WATCHLIST.read_text(encoding="utf-8")
    WATCHLIST.write_text(before.rstrip("\n") + "\n" + "".join(f"  {line}\n" for line in entry.splitlines()),
                         encoding="utf-8")
    try:
        load_watchlist()
    except Exception as exc:  # never leave a broken watchlist behind
        WATCHLIST.write_text(before, encoding="utf-8")
        print(f"Not added: {exc}")
        return 1
    print(f"Watching {args.company} ({args.ats}/{args.slug}). It is checked on every `collect`.")
    return 0


def _funding(args: argparse.Namespace) -> int:
    store = Store(args.db)
    try:
        _funding_watch(store)
    finally:
        store.close()
    return 0


# --- commands ------------------------------------------------------------------


def _collect(args: argparse.Namespace) -> int:
    print(f"=== alore collect, {datetime.now().astimezone():%Y-%m-%d %H:%M %Z} ===")
    chosen = {n: c for n, c in COLLECTORS.items() if not args.source or n in args.source}
    with make_client() as client:
        jobs, errors = collect_all(client, chosen)
    counts = Counter(j.source for j in jobs)
    for name in chosen:
        status = f"FAILED ({errors[name]})" if name in errors else f"{counts[name]} jobs"
        print(f"{name:12} {status}")

    all_failed = bool(chosen) and len(errors) == len(chosen)
    store = Store(args.db)
    try:
        new = store.add_new(jobs)
        print(f"\n{len(new)} new")
        results = _check_and_save(store, new)
        _rules_summary(new, results)
        checked: set[str] = set()
        if not args.no_ai:
            checked = _ai_check(store)
            _print_shortlist([x for x in store.screened() if x[0].key in checked], args.show)
        sent = 0
        if not args.no_alert:
            sent = _send_alerts(store)
        if not args.no_funding:
            _funding_watch(store)
        if not args.no_alert and not all_failed:  # a failed run gets the failure note instead
            _telegram_note(format_run_summary(
                collected=len(jobs), new=len(new), passed=sum(r.passed for r in results.values()),
                checked=len(checked), sent=sent,
                ai_left=0 if args.no_ai else len(store.needs_ai_check()),
                waiting=len(store.to_alert(_env_int("ALERT_MIN_MATCH", 6))),
                failed_sources=sorted(errors),
            ))
    finally:
        store.close()
    if all_failed:
        _notify_failure("every source failed: " + "; ".join(f"{n}: {e}" for n, e in errors.items()))
        return 1
    return 0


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


def _alert(args: argparse.Namespace) -> int:
    """Send any matches not yet alerted."""
    store = Store(args.db)
    try:
        _send_alerts(store)
    finally:
        store.close()
    return 0


def _tailor(args: argparse.Namespace) -> int:
    """Write the tailored CV (and cover letter, if wanted) for one stored job."""
    store = Store(args.db)
    try:
        job = store.find(args.job)
    finally:
        store.close()
    if job is None:
        print(f"No stored job with key or URL {args.job!r}. `uv run alore shortlist` shows URLs.")
        return 1
    if not DEFAULT_PROFILE.exists():
        print("No profile/profile.yaml yet.")
        return 1
    writer = _Writer()
    try:
        docs = writer.write(job)
    finally:
        writer.close()
    print(f"CV: {docs.cv}")
    if docs.cover_letter:
        print(f"Cover letter: {docs.cover_letter}")
    if docs.email:
        print(f"\nApply by email\nTo: {docs.email.to}\nSubject: {docs.email.subject}\n\n{docs.email.body}\n")
    if docs.note:
        print(docs.note)
    if args.send:
        telegram = make_telegram()
        try:
            _send_documents(telegram, docs, telegram.send(format_documents_header(job)))
            print("Sent to Telegram.")
        except TelegramError as exc:
            print(f"Telegram error: {_safe(str(exc), 300)}")
            return 1
        finally:
            telegram.close()
    return 0


def _telegram_setup(args: argparse.Namespace) -> int:
    """Find your chat id, or, once it is set, send a test message."""
    try:
        telegram = make_telegram()
    except RuntimeError as exc:
        print(f"{exc}. Create a bot with @BotFather in Telegram and put its token there.")
        return 1
    try:
        if telegram.chat_id:
            telegram.send("Alore is connected. Job alerts will arrive here.")
            print("Test message sent. Check Telegram.")
            return 0
        chats = telegram.recent_chats()
        if not chats:
            print("No messages found. Open your bot in Telegram, send it any message, then run this again.")
            return 1
        print("Chats that messaged the bot (put yours in .env as TELEGRAM_CHAT_ID=<id>):")
        for chat_id, name in chats.items():
            print(f"  {chat_id}  {_safe(name, 40)}")
        return 0
    except TelegramError as exc:
        print(f"Telegram error: {_safe(str(exc), 300)}")
        return 1
    finally:
        telegram.close()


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
    collect.add_argument("--no-alert", action="store_true", help="Don't send Telegram alerts")
    collect.add_argument("--no-funding", action="store_true", help="Skip the funding watch")
    common(collect)
    collect.set_defaults(func=_collect)

    shortlist = sub.add_parser("shortlist", help="List every checked job, best match first")
    common(shortlist)
    shortlist.set_defaults(func=_shortlist)

    recheck = sub.add_parser("recheck", help="Re-apply the current rules to every stored job")
    common(recheck, ai=False)
    recheck.set_defaults(func=_recheck)

    alert = sub.add_parser("alert", help="Send matches not yet alerted to Telegram")
    alert.add_argument("--db", default=str(DEFAULT_DB), help="SQLite database file")
    alert.set_defaults(func=_alert)

    tailor_cmd = sub.add_parser("tailor", help="Write a tailored CV (and cover letter) for one job")
    tailor_cmd.add_argument("job", help="The job's key (e.g. hn:123) or posting URL")
    tailor_cmd.add_argument("--send", action="store_true", help="Also send the documents to Telegram")
    tailor_cmd.add_argument("--db", default=str(DEFAULT_DB), help="SQLite database file")
    tailor_cmd.set_defaults(func=_tailor)

    fund = sub.add_parser("funding", help="Check tech news for newly funded companies")
    fund.add_argument("--db", default=str(DEFAULT_DB), help="SQLite database file")
    fund.set_defaults(func=_funding)

    watch = sub.add_parser("watch", help="Manage the company watchlist")
    watch_sub = watch.add_subparsers(dest="watch_command", required=True)
    add = watch_sub.add_parser("add", help="Watch a company's hiring board")
    add.add_argument("ats", help="greenhouse, lever, ashby or workable")
    add.add_argument("slug", help="The board's name in its URL, e.g. moniepoint")
    add.add_argument("company", help="The company's name")
    add.set_defaults(func=_watch_add)

    setup = sub.add_parser("telegram-setup", help="Find your Telegram chat id, then send a test message")
    setup.set_defaults(func=_telegram_setup)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
