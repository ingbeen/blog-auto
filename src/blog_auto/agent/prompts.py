"""프롬프트 파일(`agent/prompts/*.md`)을 jinja2 로 채운다 (DESIGN §7.2). 파일 머리에 변수 목록을 둔다."""

from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from blog_auto.config import REPO_ROOT

PROMPTS_DIR = REPO_ROOT / "agent" / "prompts"
TOPIC_POLICY_FILE = REPO_ROOT / "agent" / "rules" / "topic_policy.md"
# 변수 하나라도 빠지면 빈칸으로 넘어가지 않고 멈추게 (StrictUndefined)
_environment = Environment(
    loader=FileSystemLoader(PROMPTS_DIR), undefined=StrictUndefined, keep_trailing_newline=True, autoescape=False
)


def render_prompt(name: str, **variables: Any) -> str:
    return _environment.get_template(name).render(**variables)


def topic_policy() -> str:
    return TOPIC_POLICY_FILE.read_text(encoding="utf-8")
