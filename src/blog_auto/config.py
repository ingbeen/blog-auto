"""설정 — `config/config.toml` 과 `.env` 를 한 모델로 읽어 검증한다 (DESIGN §5)."""

import re
import tomllib
from datetime import time
from pathlib import Path
from typing import Annotated, Any, Literal, Self, get_args

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    SecretStr,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_core import ErrorDetails
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_FILE = REPO_ROOT / "config" / "config.toml"
DEFAULT_ENV_FILE = REPO_ROOT / ".env"

Topic = Literal["policy", "economy", "finance"]
# Claude 계정 이름 — 토큰 파일 이름이 되므로 ASCII 만
ACCOUNT_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
# images.render.palette_roles 가 쓰는 색 수
PALETTE_COLORS_MIN = 5
# `claude --help` (2.1.280) 의 --effort 선택지
Effort = Literal["low", "medium", "high", "xhigh", "max"]
UnitInterval = Annotated[float, Field(ge=0.0, le=1.0)]
HexColor = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]
Port = Annotated[int, Field(ge=1, le=65535)]
Weekday = Annotated[int, Field(ge=1, le=7)]
NonEmptyStr = Annotated[str, Field(min_length=1)]
# 네이버 검색 API 의 display 허용 범위
NewsDisplay = Annotated[int, Field(ge=1, le=100)]
# ECOS 주기 중 lookback 으로 시작 시점을 계산할 수 있는 것 (년 · 분기 · 월 · 일)
EcosCycle = Literal["A", "Q", "M", "D"]


def as_topic(value: str) -> Topic:
    """대소문자를 가리지 않는다. 형식이 아니면 RuntimeError — 이미 거른 값에만 쓴다."""
    for topic in get_args(Topic):
        if topic == value.lower():
            return topic
    raise RuntimeError(f"내부 불변조건 위반: 형식이 아닌 값 ({value!r})")


def _resolve_repo_path(path: Path) -> Path:
    expanded = path.expanduser()
    return expanded if expanded.is_absolute() else REPO_ROOT / expanded


# 상대 경로는 실행 위치가 아니라 저장소 루트 기준 — launchd · 수동 실행이 같은 폴더를 쓰게
RepoPath = Annotated[Path, AfterValidator(_resolve_repo_path)]


def _require_not_greater(low: float, high: float, low_name: str, high_name: str) -> None:
    if low > high:
        raise ValueError(f"{low_name}({low}) 값이 {high_name}({high}) 보다 큽니다")


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PathsConfig(_Section):
    data_dir: RepoPath
    db_file: RepoPath
    runs_dir: RepoPath
    home_dir: RepoPath
    log_dir: RepoPath


class BlogConfig(_Section):
    blog_id: str
    # 형식마다 카테고리 이름 — 알림에 표시 (D116), 임시저장 전 발행 창에서 대조 (D137)
    categories: dict[Topic, NonEmptyStr]
    # 형식마다 글쓰기 주소의 카테고리 번호(postwrite?categoryNo=) — 임시저장에 남는다 (P19)
    category_numbers: dict[Topic, PositiveInt]

    @field_validator("categories", "category_numbers")
    @classmethod
    def _require_every_topic(cls, value: dict[Topic, Any], info: ValidationInfo) -> dict[Topic, Any]:
        missing = [topic for topic in get_args(Topic) if topic not in value]
        if missing:
            raise ValueError(f"값이 없는 형식: {', '.join(missing)} — [blog.{info.field_name}] 에 적으세요")
        return value


class RunConfig(_Section):
    daily_drafts: NonNegativeInt
    schedule_time: time
    max_rewrites: NonNegativeInt
    factcheck_samples: PositiveInt
    finalize_max_rounds: PositiveInt
    max_research_reruns: NonNegativeInt
    other_max_retries: NonNegativeInt
    backup_weekday: Weekday
    candidate_multiplier: PositiveInt


class StepConfig(_Section):
    model: str
    effort: Effort
    tools: tuple[str, ...]
    budget_usd: PositiveFloat
    max_turns: PositiveInt

    @field_validator("model")
    @classmethod
    def _reject_alias(cls, value: str) -> str:
        # 별칭은 가리키는 모델이 바뀜 (D25)
        if not value.startswith("claude-"):
            raise ValueError("모델은 별칭이 아니라 전체 ID 로 적습니다 (예: claude-opus-5-5)")
        return value


class AgentStepsConfig(_Section):
    select: StepConfig
    research: StepConfig
    write: StepConfig
    rewrite: StepConfig
    factcheck: StepConfig
    finalize: StepConfig
    illustration: StepConfig
    news_keywords: StepConfig
    keyword_review: StepConfig


class AgentConfig(_Section):
    claude_bin: str
    config_dir: RepoPath
    token_file: RepoPath
    # 실행이 고르는 계정의 우선순위 — 비면 키 파일 계정 하나로만 (D140)
    accounts: tuple[str, ...]
    start_five_hour_max: UnitInterval
    start_seven_day_max: UnitInterval
    cwd: RepoPath
    system_prompt_file: RepoPath
    timeout_seconds: PositiveInt
    steps: AgentStepsConfig

    @field_validator("accounts")
    @classmethod
    def _check_accounts(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        wrong = [name for name in value if not ACCOUNT_NAME.fullmatch(name)]
        if wrong:
            raise ValueError(f"계정 이름은 영문 소문자 · 숫자 · - 로 32자까지입니다: {', '.join(wrong)}")
        repeated = sorted({name for name in value if value.count(name) > 1})
        if repeated:
            raise ValueError(f"같은 계정이 두 번 있습니다: {', '.join(repeated)}")
        return value


class CollectorLimitsConfig(_Section):
    search_per_day: NonNegativeInt
    search_per_month: NonNegativeInt
    datalab_per_day: NonNegativeInt
    datalab_per_month: NonNegativeInt
    searchad_per_day: NonNegativeInt
    searchad_interval_seconds: NonNegativeFloat
    searchad_retry_wait_seconds: NonNegativeFloat
    ecos_per_day: NonNegativeInt

    @model_validator(mode="after")
    def _check_day_within_month(self) -> Self:
        _require_not_greater(self.search_per_day, self.search_per_month, "search_per_day", "search_per_month")
        _require_not_greater(self.datalab_per_day, self.datalab_per_month, "datalab_per_day", "datalab_per_month")
        return self


class EcosSeriesConfig(_Section):
    id: NonEmptyStr
    name: NonEmptyStr
    stat_code: NonEmptyStr
    item_code: NonEmptyStr
    cycle: EcosCycle
    lookback: PositiveInt
    # 차트 모양 — 정해진 날에만 바뀌는 값(기준금리)은 계단, 매일 움직이는 값은 선
    chart_style: Literal["line", "step"]


class CollectorConfig(_Section):
    topics: tuple[Topic, ...]
    volume_per_doc_cap: PositiveFloat
    datalab_top_n: PositiveInt
    doc_count_top_n: PositiveInt
    news_display: NewsDisplay
    news_phrase_pool: PositiveInt
    news_phrase_top_n: PositiveInt
    review_top_n: PositiveInt
    review_valid_days: PositiveInt
    trend_recent_days: PositiveInt
    trend_base_days: PositiveInt
    trend_multiple_cap: Annotated[float, Field(ge=1.0)]
    request_timeout_seconds: PositiveFloat
    exclude_terms: tuple[str, ...]
    seeds: dict[Topic, tuple[str, ...]]
    news_queries: dict[Topic, tuple[str, ...]]
    limits: CollectorLimitsConfig
    ecos_series: tuple[EcosSeriesConfig, ...]

    @model_validator(mode="after")
    def _check_news_pool(self) -> Self:
        # AI 는 보여 준 후보(pool) 안팎에서 고르지만, 고를 수보다 적게 보여 주면 kiwi 결과만으로도 못 채움
        _require_not_greater(self.news_phrase_top_n, self.news_phrase_pool, "news_phrase_top_n", "news_phrase_pool")
        return self

    @field_validator("ecos_series")
    @classmethod
    def _require_unique_series_ids(cls, value: tuple[EcosSeriesConfig, ...]) -> tuple[EcosSeriesConfig, ...]:
        # id 가 indicators 테이블의 키 — 겹치면 두 지표가 한 칸을 덮어씀
        ids = [series.id for series in value]
        duplicates = sorted({series_id for series_id in ids if ids.count(series_id) > 1})
        if duplicates:
            raise ValueError(f"id 가 겹칩니다: {', '.join(duplicates)}")
        return value


class WriterConfig(_Section):
    length_min: PositiveInt
    length_max: PositiveInt
    illustration_max: NonNegativeInt
    line_chars_max: PositiveInt
    block_lines_max: PositiveInt
    thumbnail_line_chars_max: PositiveInt
    emphasis_bold_max: NonNegativeInt
    emphasis_accent_max: NonNegativeInt
    emphasis_accent_chars_max: PositiveInt
    table_columns_max: PositiveInt
    table_cell_chars_max: PositiveInt
    official_domains: tuple[str, ...]
    select_candidate_days: PositiveInt
    select_recent_days: PositiveInt
    avoid_recent_count: NonNegativeInt

    @model_validator(mode="after")
    def _check_length_range(self) -> Self:
        _require_not_greater(self.length_min, self.length_max, "length_min", "length_max")
        return self


class GatesConfig(_Section):
    min_queries: PositiveInt
    min_sources: PositiveInt
    policy_min_official: NonNegativeInt
    similarity_max: UnitInterval
    similarity_recent_days: PositiveInt
    reference_overlap_min_chars: PositiveInt
    url_timeout_seconds: PositiveFloat


class StyleConfig(_Section):
    tone: str
    format_pack: str
    extract_wait_seconds_min: NonNegativeFloat
    extract_wait_seconds_max: NonNegativeFloat

    @model_validator(mode="after")
    def _check_wait_range(self) -> Self:
        _require_not_greater(
            self.extract_wait_seconds_min,
            self.extract_wait_seconds_max,
            "extract_wait_seconds_min",
            "extract_wait_seconds_max",
        )
        return self


class ImagesConfig(_Section):
    font_dir: RepoPath
    font_family: str
    width: PositiveInt
    height: PositiveInt
    palette: tuple[HexColor, ...]

    @field_validator("palette")
    @classmethod
    def _require_palette_roles(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) < PALETTE_COLORS_MIN:
            raise ValueError(f"색이 {PALETTE_COLORS_MIN}개 이상 있어야 합니다 (지금 {len(value)}개)")
        return value


class BrowserConfig(_Section):
    chrome_path: RepoPath
    profile_dir: RepoPath
    debug_port: Port
    delay_ms_min: NonNegativeInt
    delay_ms_max: NonNegativeInt

    @model_validator(mode="after")
    def _check_delay_range(self) -> Self:
        _require_not_greater(self.delay_ms_min, self.delay_ms_max, "delay_ms_min", "delay_ms_max")
        return self


class PublisherConfig(_Section):
    daily_save_limit: NonNegativeInt
    forbidden_click_pattern: str
    allowed_click_texts: tuple[str, ...]

    @field_validator("forbidden_click_pattern")
    @classmethod
    def _require_valid_regex(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(f"정규식으로 읽을 수 없습니다 — {exc}") from exc
        return value


class NotifyConfig(_Section):
    enabled: bool
    weekday_quiet: tuple[time, time]
    weekend_quiet: tuple[time, time]
    holidays_country: str

    @field_validator("weekday_quiet", "weekend_quiet")
    @classmethod
    def _check_quiet(cls, value: tuple[time, time]) -> tuple[time, time]:
        # 자정을 넘는 구간(22:00 ~ 08:00)은 받지 않음 — 어느 날의 평일 · 주말 기준을 쓸지 정하지 않았다
        start, end = value
        if start >= end:
            raise ValueError(f"무음 구간은 시작({start:%H:%M})이 끝({end:%H:%M})보다 앞이어야 합니다")
        return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        extra="forbid",
        frozen=True,
        env_file_encoding="utf-8",
        env_ignore_empty=True,
    )

    paths: PathsConfig
    blog: BlogConfig
    run: RunConfig
    agent: AgentConfig
    collector: CollectorConfig
    writer: WriterConfig
    gates: GatesConfig
    style: StyleConfig
    images: ImagesConfig
    browser: BrowserConfig
    publisher: PublisherConfig
    notify: NotifyConfig

    # .env 의 비밀값 — 비어 있으면 None. 쓰는 단계가 그때 있는지 확인함
    naver_client_id: SecretStr | None = None
    naver_client_secret: SecretStr | None = None
    naver_ad_customer_id: SecretStr | None = None
    naver_ad_api_key: SecretStr | None = None
    naver_ad_secret_key: SecretStr | None = None
    ecos_api_key: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: SecretStr | None = None

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # config.toml(init 인자로 받음) > .env. 환경변수는 읽지 않음 — 같은 이름 변수가 설정을 조용히 덮지 않게 (D17)
        return (init_settings, dotenv_settings)

    def secret_values(self) -> tuple[str, ...]:
        values = (getattr(self, name) for name in type(self).model_fields)
        return tuple(value.get_secret_value() for value in values if isinstance(value, SecretStr))


class ConfigError(Exception):
    """설정을 읽지 못함 — 메시지를 사용자에게 그대로 보여 준다."""


def load_settings(config_file: Path = DEFAULT_CONFIG_FILE, env_file: Path = DEFAULT_ENV_FILE) -> Settings:
    if not config_file.is_file():
        raise ConfigError(
            f"설정 파일이 없습니다: {config_file}\n"
            "→ 설정은 저장소에 들어 있습니다 — git restore config/config.toml 로 되살리세요"
        )
    try:
        data = tomllib.loads(config_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"설정 파일을 읽지 못했습니다: {config_file}\n→ {exc}") from exc
    try:
        # _env_file 은 pydantic-settings 의 공식 인자 — pyright 는 모델 필드로 만든 __init__ 만 봄
        return Settings(_env_file=env_file, **data)  # pyright: ignore[reportCallIssue]
    except ValidationError as exc:
        raise ConfigError(_describe_validation_error(exc)) from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f".env 를 읽지 못했습니다: {env_file}\n→ {exc}") from exc


_PROBLEMS = {
    "missing": "값이 없습니다",
    "extra_forbidden": "알 수 없는 키입니다 — 오타이거나, .env 에 둘 수 없는 키입니다",
}


def _describe_validation_error(exc: ValidationError) -> str:
    # 입력값은 싣지 않음 — .env 의 비밀값이 메시지로 새지 않게
    errors = exc.errors(include_url=False, include_input=False)
    lines = [f"설정 값 {len(errors)}건이 올바르지 않습니다 (config/config.toml · .env)"]
    lines += [f"- {_describe_location(error)}: {_describe_problem(error)}" for error in errors]
    lines.append("→ 위 위치를 고치세요 (config.toml 에서 바꾼 곳은 git diff config/config.toml 로 볼 수 있습니다)")
    return "\n".join(lines)


def _describe_location(error: ErrorDetails) -> str:
    return ".".join(str(part) for part in error["loc"]) or "설정 전체"


def _describe_problem(error: ErrorDetails) -> str:
    return _PROBLEMS.get(error["type"], f"값이 올바르지 않습니다 — {error['msg']}")
