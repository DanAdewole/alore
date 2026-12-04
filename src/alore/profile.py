"""The master profile: the single source of truth for every CV Alore writes.

Every tailored CV is a selection and rewording of what is in this file.
Nothing outside it may appear in a CV.
"""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict


class _Model(BaseModel):
    # A typo in the YAML should fail loudly, not be silently dropped.
    model_config = ConfigDict(extra="forbid")


class Link(_Model):
    label: str
    url: str


class Basics(_Model):
    name: str
    headline: str = ""
    email: str
    phone: str = ""
    location: str = ""
    links: list[Link] = []


class Bullet(_Model):
    text: str
    # Tags (e.g. "python", "llm", "devops") let the tailoring step pick
    # the bullets that matter for a given job.
    tags: list[str] = []


class Experience(_Model):
    company: str
    role: str
    location: str = ""
    start: str
    end: str = "Present"
    bullets: list[Bullet] = []


class Project(_Model):
    name: str
    url: str = ""
    summary: str = ""
    bullets: list[Bullet] = []


class Education(_Model):
    school: str
    degree: str
    start: str = ""
    end: str = ""
    notes: str = ""


class SkillGroup(_Model):
    category: str
    items: list[str]


class Profile(_Model):
    basics: Basics
    summary: str = ""
    skills: list[SkillGroup] = []
    experience: list[Experience] = []
    projects: list[Project] = []
    education: list[Education] = []
    certifications: list[str] = []
    awards: list[str] = []
    # Volunteering, memberships and similar one-liners.
    activities: list[str] = []


def load_profile(path: Path) -> Profile:
    with path.open(encoding="utf-8") as f:
        return Profile.model_validate(yaml.safe_load(f))
