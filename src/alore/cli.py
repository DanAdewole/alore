"""Command line entry point: `uv run alore <command>`."""

import argparse
import sys
from pathlib import Path

from alore.profile import load_profile
from alore.render import compile_pdf, render_cv_tex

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


def main() -> int:
    parser = argparse.ArgumentParser(prog="alore", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    render = sub.add_parser("render", help="Build the base CV as a PDF")
    render.add_argument("--profile", help="Path to a profile YAML file")
    render.add_argument("--out", default=str(ROOT / "output"), help="Output folder")
    render.add_argument("--name", default="cv", help="Output file name, without extension")
    render.set_defaults(func=_render)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
