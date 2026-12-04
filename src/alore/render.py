"""Turn a profile into LaTeX, and LaTeX into a PDF."""

import shutil
import subprocess
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from alore.profile import Profile

TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "templates"

_LATEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def latex_escape(value: object) -> str:
    """Make plain text safe to place inside a LaTeX document."""
    return "".join(_LATEX_ESCAPES.get(ch, ch) for ch in str(value))


def _environment() -> Environment:
    # LaTeX is full of { } and %, so the usual Jinja markers would clash.
    # These LaTeX-friendly markers are the common convention instead.
    env = Environment(
        loader=FileSystemLoader(TEMPLATES_DIR),
        block_start_string=r"\BLOCK{",
        block_end_string="}",
        variable_start_string=r"\VAR{",
        variable_end_string="}",
        comment_start_string=r"\#{",
        comment_end_string="}",
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=False,
        undefined=StrictUndefined,
    )
    env.filters["tex"] = latex_escape
    return env


def render_cv_tex(profile: Profile, template: str = "cv.tex.j2") -> str:
    return _environment().get_template(template).render(p=profile)


def compile_pdf(tex: str, out_dir: Path, name: str) -> Path:
    """Write `name.tex` into out_dir and compile it to `name.pdf`."""
    if shutil.which("tectonic") is None:
        raise RuntimeError("tectonic is not installed. Run: brew install tectonic")
    out_dir.mkdir(parents=True, exist_ok=True)
    tex_path = out_dir / f"{name}.tex"
    tex_path.write_text(tex, encoding="utf-8")
    result = subprocess.run(
        ["tectonic", "--outdir", str(out_dir), str(tex_path)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"LaTeX failed to compile {tex_path}:\n{result.stderr}")
    return out_dir / f"{name}.pdf"
