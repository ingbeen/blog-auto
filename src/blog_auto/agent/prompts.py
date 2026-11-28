from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from blog_auto.config import REPO_ROOT

PROMPTS_DIR = REPO_ROOT / "agent" / "prompts"
TOPIC_POLICY_FILE = REPO_ROOT / "agent" / "rules" / "topic_policy.md"
_environment = Environment(
    loader=FileSystemLoader(PROMPTS_DIR), undefined=StrictUndefined, keep_trailing_newline=True, autoescape=False
)


def render_prompt(name: str, **variables: Any) -> str:
    return _environment.get_template(name).render(**variables)


def prompt_source(name: str) -> str:
    return (PROMPTS_DIR / name).read_text(encoding="utf-8")


def topic_policy() -> str:
    return TOPIC_POLICY_FILE.read_text(encoding="utf-8")
