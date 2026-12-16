import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from alore.profile import Profile, load_profile
from alore.render import compile_pdf, latex_escape, render_cv_tex

EXAMPLE = Path(__file__).resolve().parents[1] / "profile" / "profile.example.yaml"


def test_latex_escape_handles_special_characters():
    assert latex_escape("R&D 50% $5 #1 a_b") == r"R\&D 50\% \$5 \#1 a\_b"
    assert latex_escape("{x}~^\\") == (
        r"\{x\}\textasciitilde{}\textasciicircum{}\textbackslash{}"
    )


def test_example_profile_loads():
    profile = load_profile(EXAMPLE)
    assert profile.basics.name == "Ada Example"
    assert profile.experience[0].bullets[0].tags


def test_unknown_field_is_rejected():
    with pytest.raises(ValidationError):
        Profile.model_validate(
            {"basics": {"name": "A", "email": "a@b.c"}, "sumary": "typo"}
        )


def test_render_contains_profile_content_escaped():
    tex = render_cv_tex(load_profile(EXAMPLE))
    assert "Ada Example" in tex
    assert r"Redis caching \& query tuning" in tex
    assert r"\BLOCK" not in tex and r"\VAR" not in tex


def test_minimal_profile_renders_without_optional_sections():
    profile = Profile.model_validate({"basics": {"name": "A", "email": "a@b.c"}})
    tex = render_cv_tex(profile)
    assert r"\section{Experience}" not in tex


@pytest.mark.skipif(shutil.which("tectonic") is None, reason="tectonic not installed")
def test_compiles_to_pdf(tmp_path):
    pdf = compile_pdf(render_cv_tex(load_profile(EXAMPLE)), tmp_path, "cv")
    assert pdf.exists() and pdf.read_bytes().startswith(b"%PDF")


def test_awards_and_activities_render_escaped():
    profile = Profile.model_validate(
        {
            "basics": {"name": "A", "email": "a@b.c"},
            "awards": ["Top 1% award"],
            "activities": ["IEEE & GDSC member"],
        }
    )
    tex = render_cv_tex(profile)
    assert r"\section{Awards}" in tex and r"Top 1\% award" in tex
    assert r"\section{Activities}" in tex and r"IEEE \& GDSC member" in tex
