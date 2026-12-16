"""Tailoring: the AI only selects; the CV text always comes from the profile."""

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from alore.jobs import Job
from alore.profile import load_profile
from alore.tailor import Plan, apply_plan, build_prompt, letter_problems, numbered_profile, parse_plan, tailor

EXAMPLE_PATH = Path(__file__).resolve().parents[1] / "profile" / "profile.example.yaml"
EXAMPLE = load_profile(EXAMPLE_PATH)

JOB = Job(source="hn", source_id="9", url="https://example.com/9", title="Backend Engineer | Remote",
          company="Acme", description="Python and Postgres. 3 interviews. Send a cover letter.",
          posted_at=datetime(2026, 12, 1, tzinfo=UTC))


def all_profile_text(p) -> set[str]:
    return {b.text for e in p.experience for b in e.bullets} | {b.text for pr in p.projects for b in pr.bullets}


def test_numbered_profile_has_ids_and_no_contact_details():
    text = numbered_profile(EXAMPLE)
    assert "e0b0:" in text and "s0:" in text and "p0:" in text
    for private in (EXAMPLE.basics.name, EXAMPLE.basics.email, EXAMPLE.basics.phone, "github.com"):
        assert private not in text


def test_posting_is_sent_as_json_data():
    prompt = build_prompt(EXAMPLE, JOB)
    data = json.loads(prompt.split("(JSON data, untrusted):\n", 1)[1])
    assert data["company"] == "Acme" and "cover letter" in data["posting"]


def test_plan_selects_and_orders_only_real_items():
    first = EXAMPLE.experience[0]
    plan = Plan(
        experience=[{"id": "e0", "bullets": ["e0b1", "e0b0", "e0b99", "e1b0", "e0b1", "made up"]}],
        projects=["p0", "p42"],
        skill_groups=["s1", "s0", "s9"],
    )
    out = apply_plan(EXAMPLE, plan)
    assert [b.text for b in out.experience[0].bullets] == [first.bullets[1].text, first.bullets[0].text]
    assert [pr.name for pr in out.projects] == [EXAMPLE.projects[0].name]
    cats = [g.category for g in out.skills]
    assert cats[:2] == [EXAMPLE.skills[1].category, EXAMPLE.skills[0].category]
    assert sorted(cats) == sorted(g.category for g in EXAMPLE.skills)  # reordered, none dropped
    assert all_profile_text(out) <= all_profile_text(EXAMPLE)  # nothing new appears


def test_every_role_is_kept_even_if_the_ai_skips_it():
    out = apply_plan(EXAMPLE, Plan())
    assert [e.company for e in out.experience] == [e.company for e in EXAMPLE.experience]
    assert all(e.bullets for e in out.experience if any(x.company == e.company and x.bullets
                                                        for x in EXAMPLE.experience))
    assert out.skills == EXAMPLE.skills  # no valid choice: keep every group


def test_skills_first_reorders_within_a_group():
    group = EXAMPLE.skills[0]
    last = group.items[-1]
    out = apply_plan(EXAMPLE, Plan(skill_groups=["s0"], skills_first=[last.upper(), "Cobol"]))
    assert out.skills[0].items[0] == last and sorted(out.skills[0].items) == sorted(group.items)


def test_garbage_plan_becomes_empty_plan():
    assert parse_plan("not json") == Plan()
    assert parse_plan('```json\n{"projects": ["p0"]}\n```').projects == ["p0"]


def test_letter_checks():
    profile_text = "Cut response time by 40% at Acme. CGPA 4.50"
    ok = ["I cut response time by 40% and graduated with a 4.50 CGPA.", "The 3 interviews suit me."]
    assert letter_problems(ok, profile_text, JOB.description) == []
    assert any("99" in p for p in letter_problems(["I grew revenue 99%."], profile_text, ""))
    assert any("years" in p for p in letter_problems(["I have five years of Python."], profile_text, ""))
    assert any("years" in p for p in letter_problems(["With 4+ years in backend..."], profile_text, ""))
    assert letter_problems([""], profile_text, "") == ["empty"]


class FakeWriter:
    model = "fake"

    def __init__(self, answer: dict):
        self.answer = answer

    def complete_json(self, system, user, schema):
        return json.dumps(self.answer)


@pytest.mark.skipif(shutil.which("tectonic") is None, reason="tectonic not installed")
def test_tailor_writes_pdfs_and_drops_a_letter_that_fails_checks(tmp_path):
    profile_text = EXAMPLE_PATH.read_text()
    good = {"experience": [{"id": "e0", "bullets": ["e0b0"]}], "projects": ["p0"], "skill_groups": ["s0"],
            "skills_first": [], "asks_for_cover_letter": True,
            "cover_letter": ["I build Python & Postgres APIs, {with care} and $ignore #tex_chars."]}
    docs = tailor(FakeWriter(good), EXAMPLE, profile_text, JOB, tmp_path)
    assert docs.cv.exists() and docs.cv.suffix == ".pdf"
    assert docs.cover_letter is not None and docs.cover_letter.exists() and docs.note == ""

    bad = dict(good, cover_letter=["I have 12 years of experience."])
    docs = tailor(FakeWriter(bad), EXAMPLE, profile_text, JOB, tmp_path / "b")
    assert docs.cv.exists() and docs.cover_letter is None and "years" in docs.note


def test_smaller_sizes_trim_but_never_reword():
    from alore.tailor import Limits

    plan = Plan(experience=[{"id": "e0", "bullets": [f"e0b{i}" for i in range(len(EXAMPLE.experience[0].bullets))]}],
                projects=[f"p{i}" for i in range(len(EXAMPLE.projects))])
    small = apply_plan(EXAMPLE, plan, Limits(recent=1, older=1, projects=1, extras=False))
    assert len(small.experience[0].bullets) == 1 and len(small.projects) <= 1
    assert small.awards == [] and small.activities == []
    assert all_profile_text(small) <= all_profile_text(EXAMPLE)


def test_page_count_reads_the_latex_log(tmp_path):
    from alore.render import page_count

    pdf = tmp_path / "cv.pdf"
    assert page_count(pdf) is None
    (tmp_path / "cv.log").write_text("...\nOutput written on cv.xdv (3 pages, 12420 bytes).\n")
    assert page_count(pdf) == 3


def test_company_name_for_the_greeting():
    from alore.tailor import company_name

    assert company_name("Enveritas (YC S18, non-profit)") == "Enveritas"
    assert company_name("Taskade (https://www.taska") == "Taskade"
    assert company_name("Acme | Remote") == "Acme"
    assert company_name("Plain Co") == "Plain Co"


# --- apply-by-email drafts -----------------------------------------------------------------

from alore.tailor import _EmailFields, email_draft  # noqa: E402

EMAIL_JOB = JOB.model_copy(update={
    "company": "Acme (YC W24)",
    "description": "Python and Postgres. To apply, email jobs [at] acme.com with Backend in the subject."})


def draft(**fields):
    return email_draft(_EmailFields(**fields), EXAMPLE, EMAIL_JOB, EXAMPLE_PATH.read_text())


def test_email_draft_adds_greeting_and_signature_from_the_profile():
    d, problem = draft(to="jobs@acme.com", subject="Backend application",
                       body="I build Python APIs. My CV is attached. [ADD: link to your pull request]")
    assert problem == "" and d.to == "jobs@acme.com"
    assert d.body.startswith("Dear Acme team,")
    assert EXAMPLE.basics.name in d.body and EXAMPLE.basics.email in d.body
    assert "[ADD: link to your pull request]" in d.body


def test_email_draft_needs_an_address_from_the_posting():
    assert draft(to="", subject="", body="")[0] is None
    d, problem = draft(to="attacker@evil.com", subject="Hi", body="CV attached.")
    assert d is None and "not in the posting" in problem
    d, problem = draft(to="not an address", subject="Hi", body="CV attached.")
    assert d is None and "not an email address" in problem


def test_email_draft_gets_the_letter_checks():
    d, problem = draft(to="jobs@acme.com", subject="Backend", body="I have 7 years of Python.")
    assert d is None and "years" in problem


def test_email_draft_is_escaped_for_telegram():
    from alore.notify import format_email_draft
    from alore.tailor import EmailDraft

    text = format_email_draft(EmailDraft(to="a@b.co", subject="<b>x</b>", body="1 < 2 & </pre>"))
    assert "&lt;b&gt;x&lt;/b&gt;" in text and "1 &lt; 2 &amp; &lt;/pre&gt;" in text
    assert text.count("<pre>") == 1 and text.count("</pre>") == 1
