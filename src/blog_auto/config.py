import re
import tomllib
from datetime import date, time
from pathlib import Path
from typing import Annotated, Any, Literal, Self, get_args
from urllib.parse import urlsplit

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
LOCAL_CONFIG_NAME = "local.toml"
DEFAULT_LOCAL_FILE = DEFAULT_CONFIG_FILE.with_name(LOCAL_CONFIG_NAME)
LOCAL_KEYS: dict[str, frozenset[str]] = {"blog": frozenset({"blog_id", "name"}), "agent": frozenset({"accounts"})}
DEFAULT_ENV_FILE = REPO_ROOT / ".env"

Topic = Literal["policy", "economy", "finance", "realestate", "holiday", "festival", "release", "seasonal"]
NAVER_THEMES: frozenset[str] = frozenset(
    {
        "문학·책",
        "영화",
        "미술·디자인",
        "공연·전시",
        "음악",
        "드라마",
        "스타·연예인",
        "만화·애니",
        "방송",
        "일상·생각",
        "육아·결혼",
        "반려동물",
        "좋은글·이미지",
        "패션·미용",
        "인테리어·DIY",
        "요리·레시피",
        "상품리뷰",
        "원예·재배",
        "게임",
        "스포츠",
        "사진",
        "자동차",
        "취미",
        "국내여행",
        "세계여행",
        "맛집",
        "IT·컴퓨터",
        "사회·정치",
        "건강·의학",
        "비즈니스·경제",
        "어학·외국어",
        "교육·학문",
    }
)
ACCOUNT_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
PALETTE_COLORS_MIN = 5
BODY_BACKGROUND = "#FFFFFF"
CONTRAST_MIN = 4.5
BUDDY_MESSAGE_NAVER_MAX = 400
Effort = Literal["low", "medium", "high", "xhigh", "max"]
UnitInterval = Annotated[float, Field(ge=0.0, le=1.0)]
HexColor = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]
Port = Annotated[int, Field(ge=1, le=65535)]
Weekday = Annotated[int, Field(ge=1, le=7)]
NonEmptyStr = Annotated[str, Field(min_length=1)]
BlogName = Annotated[str, Field(min_length=1, max_length=25)]
SearchDisplay = Annotated[int, Field(ge=1, le=100)]
EcosCycle = Literal["A", "Q", "M", "D"]


def as_topic(value: str) -> Topic:
    for topic in get_args(Topic):
        if topic == value.lower():
            return topic
    raise RuntimeError(f"내부 불변조건 위반: 형식이 아닌 값 ({value!r})")


def _resolve_repo_path(path: Path) -> Path:
    expanded = path.expanduser()
    return expanded if expanded.is_absolute() else REPO_ROOT / expanded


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
    name: BlogName
    categories: dict[Topic, NonEmptyStr]
    category_numbers: dict[Topic, PositiveInt]
    themes: dict[Topic, tuple[str, ...]]

    @field_validator("categories", "category_numbers", "themes")
    @classmethod
    def _require_every_topic(cls, value: dict[Topic, Any], info: ValidationInfo) -> dict[Topic, Any]:
        missing = [topic for topic in get_args(Topic) if topic not in value]
        if missing:
            raise ValueError(f"값이 없는 형식: {', '.join(missing)} — [blog.{info.field_name}] 에 적으세요")
        return value

    @field_validator("themes")
    @classmethod
    def _require_naver_themes(cls, value: dict[Topic, tuple[str, ...]]) -> dict[Topic, tuple[str, ...]]:
        for topic, themes in value.items():
            unknown = [theme for theme in themes if theme not in NAVER_THEMES]
            if unknown:
                raise ValueError(
                    f"{topic}: 네이버 글 주제가 아닌 이름 {' '.join(f'「{theme}」' for theme in unknown)}"
                    " — 발행 창 「주제 설정」의 글자 그대로(가운데점은 붙여 씀) 적으세요"
                )
            repeated = sorted({theme for theme in themes if themes.count(theme) > 1})
            if repeated:
                raise ValueError(
                    f"{topic}: 같은 글 주제를 두 번 적었습니다 {' '.join(f'「{theme}」' for theme in repeated)}"
                )
        return value


class FormatConfig(_Section):
    name: NonEmptyStr
    description: NonEmptyStr
    official_source: bool
    disclaimer: bool


class RunConfig(_Section):
    daily_posts: NonNegativeInt
    post_schedule_time: time
    comment_schedule_time: time
    comment_end_time: time
    post_schedule_wait_minutes: NonNegativeInt
    backup_weekday: Weekday

    @model_validator(mode="after")
    def _check_comment_window(self) -> Self:
        if self.comment_end_time == self.comment_schedule_time:
            raise ValueError(
                f"comment_end_time({self.comment_end_time:%H:%M}) 이 comment_schedule_time 과 같습니다"
                " — 댓글 예약이 돌 시간이 없습니다 → 다른 시각을 두세요 (예약 시각보다 이르면 다음 날 그 시각)"
            )
        return self


class StepConfig(_Section):
    model: str
    effort: Effort
    tools: tuple[str, ...]
    budget_usd: PositiveFloat
    max_turns: PositiveInt

    @field_validator("model")
    @classmethod
    def _reject_alias(cls, value: str) -> str:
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
    photo_check: StepConfig
    news_keywords: StepConfig
    keyword_review: StepConfig
    scrape_keywords: StepConfig
    comment: StepConfig
    season_schedule: StepConfig
    season_annual: StepConfig
    season_money: StepConfig
    season_terms: StepConfig


class AgentConfig(_Section):
    claude_bin: str
    config_dir: RepoPath
    token_file: RepoPath
    accounts: tuple[str, ...]
    post_start_five_hour_max: UnitInterval
    start_seven_day_max: UnitInterval
    comment_start_five_hour_max: UnitInterval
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
    datago_per_day: NonNegativeInt
    screen_per_day: NonNegativeInt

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
    chart_style: Literal["line", "step"]


class CollectorConfig(_Section):
    topics: tuple[Topic, ...]
    datalab_top_n: PositiveInt
    news_display: SearchDisplay
    news_phrase_pool: PositiveInt
    news_phrase_top_n: PositiveInt
    review_top_n: PositiveInt
    review_valid_days: PositiveInt
    trend_recent_days: PositiveInt
    trend_base_days: PositiveInt
    trend_multiple_cap: Annotated[float, Field(ge=1.0, allow_inf_nan=False)]
    rising_increase_min: NonNegativeFloat
    rising_growth_min: NonNegativeFloat
    request_timeout_seconds: PositiveFloat
    exclude_terms: tuple[str, ...]
    seeds: dict[Topic, tuple[str, ...]]
    news_queries: dict[Topic, tuple[str, ...]]
    holiday_news_queries: dict[Topic, dict[NonEmptyStr, tuple[NonEmptyStr, ...]]]
    gov24: bool
    gov24_views_min: PositiveInt
    limits: CollectorLimitsConfig
    ecos_series: tuple[EcosSeriesConfig, ...]

    @model_validator(mode="after")
    def _check_gov24_topic(self) -> Self:
        if self.gov24 and "policy" not in self.topics:
            raise ValueError(
                "gov24 = true 인데 수집 주제(topics)에 policy 가 없습니다 — 정부24 서비스는 policy 후보로 들어갑니다"
                " → [collector] topics 에 policy 를 넣거나 gov24 = false 로 두세요"
            )
        return self

    @model_validator(mode="after")
    def _check_holiday_topics(self) -> Self:
        outside = [topic for topic in self.holiday_news_queries if topic not in self.topics]
        if outside:
            raise ValueError(
                f"holiday_news_queries 의 주제 {', '.join(outside)} 가 수집 주제(topics) 밖입니다"
                " — 수집 주제만 뉴스를 찾습니다 → [collector] topics 에 넣거나 그 주제의 표를 지우세요"
            )
        return self

    @model_validator(mode="after")
    def _check_news_pool(self) -> Self:
        _require_not_greater(self.news_phrase_top_n, self.news_phrase_pool, "news_phrase_top_n", "news_phrase_pool")
        return self

    @model_validator(mode="after")
    def _check_rising_reachable(self) -> Self:
        _require_not_greater(
            1 + self.rising_growth_min, self.trend_multiple_cap, "1 + rising_growth_min", "trend_multiple_cap"
        )
        return self

    @field_validator("ecos_series")
    @classmethod
    def _require_unique_series_ids(cls, value: tuple[EcosSeriesConfig, ...]) -> tuple[EcosSeriesConfig, ...]:
        ids = [series.id for series in value]
        duplicates = sorted({series_id for series_id in ids if ids.count(series_id) > 1})
        if duplicates:
            raise ValueError(f"id 가 겹칩니다: {', '.join(duplicates)}")
        return value


ROBOTS_ABSENT = "absent"
ScreenId = Annotated[str, Field(pattern=r"^[a-z0-9_]+$")]
RobotsShape = Annotated[str, Field(pattern=rf"^(?:{ROBOTS_ABSENT}|[0-9a-f]{{64}})$")]


class ScrapeScreenConfig(_Section):
    id: ScreenId
    url: str
    robots: RobotsShape

    @field_validator("url")
    @classmethod
    def _require_https(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme != "https" or not parts.hostname:
            raise ValueError(f"https 로 시작하는 화면 주소여야 합니다: {value}")
        return value

    @property
    def host(self) -> str:
        host = urlsplit(self.url).hostname
        if host is None:
            raise RuntimeError(f"내부 불변조건 위반: 검증을 지난 화면 주소에 호스트가 없음 ({self.url})")
        return host


class ScrapeConfig(_Section):
    schedule_time: time
    last_day: date
    collect: bool
    line_chars_min: PositiveInt
    screens: tuple[ScrapeScreenConfig, ...]

    @field_validator("screens")
    @classmethod
    def _check_screens(cls, value: tuple[ScrapeScreenConfig, ...]) -> tuple[ScrapeScreenConfig, ...]:
        if not value:
            raise ValueError("받을 화면이 없습니다 — [[scrape.screens]] 를 하나 이상 적으세요")
        ids = [screen.id for screen in value]
        duplicates = sorted({screen_id for screen_id in ids if ids.count(screen_id) > 1})
        if duplicates:
            raise ValueError(f"id 가 겹칩니다: {', '.join(duplicates)}")
        shapes: dict[str, set[str]] = {}
        for screen in value:
            shapes.setdefault(screen.host, set()).add(screen.robots)
        mixed = sorted(host for host, found in shapes.items() if len(found) > 1)
        if mixed:
            raise ValueError(
                f"같은 호스트의 robots 모양이 다릅니다: {', '.join(mixed)}"
                " — robots.txt 는 호스트마다 하나라 같게 적으세요"
            )
        return value


class SeasonConfig(_Section):
    horizon_days: PositiveInt
    publish_lead_days_max: PositiveInt
    publish_lead_days_min: NonNegativeInt
    news_display: SearchDisplay
    news_queries: tuple[NonEmptyStr, ...]
    news_month_words: tuple[NonEmptyStr, ...]
    long_holiday_days_min: Annotated[int, Field(ge=3)]
    urgent_days: NonNegativeInt
    special_every_days: PositiveInt
    festival_every_days: PositiveInt
    news_every_days: PositiveInt
    volume_min: PositiveInt
    measure_every_days: PositiveInt
    measure_strip_words: tuple[NonEmptyStr, ...]
    rise_peak_ratio: Annotated[float, Field(gt=0.0, le=1.0)]
    publish_before_rise_days: NonNegativeInt

    @model_validator(mode="after")
    def _check_lead_range(self) -> Self:
        _require_not_greater(
            self.publish_lead_days_min, self.publish_lead_days_max, "publish_lead_days_min", "publish_lead_days_max"
        )
        _require_not_greater(
            self.publish_before_rise_days + 2, self.horizon_days, "publish_before_rise_days + 2", "horizon_days"
        )
        return self

    @property
    def rise_lookback_days(self) -> int:
        return self.horizon_days - 1 - self.publish_before_rise_days


class WriterConfig(_Section):
    length_min: PositiveInt
    length_max: PositiveInt
    keyword_count_min: PositiveInt
    keyword_count_max: PositiveInt
    illustration_max: NonNegativeInt
    photo_min: NonNegativeInt
    photo_max: NonNegativeInt
    photo_offset_max: UnitInterval
    line_chars_max: PositiveInt
    block_lines_max: PositiveInt
    thumbnail_line_chars_max: PositiveInt
    card_lines_min: PositiveInt
    card_lines_max: PositiveInt
    card_line_chars_max: PositiveInt
    emphasis_bold_max: NonNegativeInt
    emphasis_accent_max: NonNegativeInt
    emphasis_accent_chars_max: PositiveInt
    emphasis_accent_color: HexColor
    table_columns_max: PositiveInt
    table_cell_chars_max: PositiveInt
    official_domains: tuple[str, ...]
    select_candidate_days: PositiveInt
    select_recent_days: PositiveInt
    avoid_recent_count: NonNegativeInt
    max_rewrites: NonNegativeInt
    factcheck_samples: PositiveInt
    finalize_max_rounds: PositiveInt
    max_research_reruns: NonNegativeInt
    other_max_retries: NonNegativeInt
    candidate_multiplier: PositiveInt
    season_posts_max: NonNegativeInt
    money_posts_max: NonNegativeInt
    evergreen_topics: tuple[Topic, ...]
    evergreen_skip_terms: tuple[NonEmptyStr, ...]

    @model_validator(mode="after")
    def _check_length_range(self) -> Self:
        _require_not_greater(self.length_min, self.length_max, "length_min", "length_max")
        return self

    @model_validator(mode="after")
    def _check_keyword_count_range(self) -> Self:
        _require_not_greater(self.keyword_count_min, self.keyword_count_max, "keyword_count_min", "keyword_count_max")
        return self

    @model_validator(mode="after")
    def _check_card_lines_range(self) -> Self:
        _require_not_greater(self.card_lines_min, self.card_lines_max, "card_lines_min", "card_lines_max")
        return self

    @model_validator(mode="after")
    def _check_photo_range(self) -> Self:
        _require_not_greater(self.photo_min, self.photo_max, "photo_min", "photo_max")
        return self

    @field_validator("emphasis_accent_color")
    @classmethod
    def _check_accent_contrast(cls, value: str) -> str:
        _require_contrast(value, BODY_BACKGROUND, f"흰 바탕의 강조색 {value}")
        return value


class GatesConfig(_Section):
    min_queries: PositiveInt
    min_sources: PositiveInt
    min_official: NonNegativeInt
    similarity_max: UnitInterval
    similarity_recent_days: PositiveInt
    reference_overlap_min_chars: PositiveInt
    title_similarity_max: UnitInterval
    title_compare_count: SearchDisplay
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


class TitleCardPalette(_Section):
    background: HexColor
    accent: HexColor


def _relative_luminance(color: str) -> float:
    channels = [int(color[index : index + 2], 16) / 255 for index in (1, 3, 5)]
    red, green, blue = (value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4 for value in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _require_contrast(foreground: str, background: str, name: str) -> None:
    lighter, darker = sorted((_relative_luminance(foreground), _relative_luminance(background)), reverse=True)
    ratio = (lighter + 0.05) / (darker + 0.05)
    if ratio < CONTRAST_MIN:
        raise ValueError(
            f"{name} 대비가 {int(ratio * 100) / 100:.2f} 입니다 — {CONTRAST_MIN} 이상이 되게 색을 바꾸세요"
        )


class ImagesConfig(_Section):
    font_dir: RepoPath
    font_family: str
    width: PositiveInt
    height: PositiveInt
    palette: tuple[HexColor, ...]
    title_card_palettes: tuple[TitleCardPalette, ...]
    title_card_text_color: HexColor
    title_card_avoid_recent_count: NonNegativeInt
    photo_model: str
    photo_width: PositiveInt
    photo_height: PositiveInt
    photo_steps: PositiveInt
    photo_neurons_per_image: PositiveFloat
    photo_daily_neurons: PositiveFloat
    photo_regenerate_max: NonNegativeInt
    photo_timeout_seconds: PositiveInt
    photo_capacity_retries: NonNegativeInt
    photo_capacity_wait_seconds: PositiveInt

    @field_validator("palette")
    @classmethod
    def _require_palette_roles(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) < PALETTE_COLORS_MIN:
            raise ValueError(f"색이 {PALETTE_COLORS_MIN}개 이상 있어야 합니다 (지금 {len(value)}개)")
        return value

    @field_validator("title_card_palettes")
    @classmethod
    def _check_title_card_palettes(cls, value: tuple[TitleCardPalette, ...]) -> tuple[TitleCardPalette, ...]:
        backgrounds = [palette.background.upper() for palette in value]
        duplicates = sorted({background for background in backgrounds if backgrounds.count(background) > 1})
        if duplicates:
            raise ValueError(f"배경이 겹칩니다: {', '.join(duplicates)} — 쌍마다 배경을 다르게 하세요")
        for palette in value:
            _require_contrast(
                palette.accent, palette.background, f"{palette.background} 배경의 강조색 {palette.accent}"
            )
        return value

    @model_validator(mode="after")
    def _check_photo_neurons(self) -> Self:
        _require_not_greater(
            self.photo_neurons_per_image, self.photo_daily_neurons, "photo_neurons_per_image", "photo_daily_neurons"
        )
        return self

    @model_validator(mode="after")
    def _require_readable_title_card_text(self) -> Self:
        for palette in self.title_card_palettes:
            _require_contrast(
                self.title_card_text_color,
                palette.background,
                f"{palette.background} 배경의 글자 {self.title_card_text_color}",
            )
        return self

    @model_validator(mode="after")
    def _require_a_title_card_palette_left(self) -> Self:
        count, avoid = len(self.title_card_palettes), self.title_card_avoid_recent_count
        if count <= avoid:
            raise ValueError(
                f"title_card_palettes 가 {count}쌍이라 최근 {avoid}편의 배경을 빼면 고를 색이 없습니다"
                " — title_card_avoid_recent_count 보다 많이 두세요"
            )
        return self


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


class CommentConfig(_Section):
    reply_visit_days: NonNegativeInt
    theme_pages_max: NonNegativeInt
    buddy_daily_limit: NonNegativeInt
    daily_limit: NonNegativeInt
    visits_extra_min: NonNegativeInt
    visits_extra_ratio: UnitInterval
    existing_comments_below: PositiveInt
    body_chars_min: PositiveInt
    body_chars_max: PositiveInt
    body_tail_chars: NonNegativeInt
    chars_min: PositiveInt
    chars_max: PositiveInt
    buddy_chars_min: PositiveInt
    buddy_chars_max: PositiveInt
    read_chars_per_minute: PositiveInt
    read_seconds_min: NonNegativeFloat
    read_seconds_max: NonNegativeFloat
    typing_ms_min: NonNegativeInt
    typing_ms_max: NonNegativeInt
    gap_seconds_min: NonNegativeFloat
    gap_seconds_max: NonNegativeFloat
    recent_count: NonNegativeInt

    @model_validator(mode="after")
    def _check_ranges(self) -> Self:
        _require_not_greater(self.body_chars_min, self.body_chars_max, "body_chars_min", "body_chars_max")
        _require_not_greater(self.body_tail_chars, self.body_chars_max, "body_tail_chars", "body_chars_max")
        _require_not_greater(self.chars_min, self.chars_max, "chars_min", "chars_max")
        _require_not_greater(self.buddy_chars_min, self.buddy_chars_max, "buddy_chars_min", "buddy_chars_max")
        _require_not_greater(
            self.buddy_chars_max, BUDDY_MESSAGE_NAVER_MAX, "buddy_chars_max", "네이버 서로이웃 메시지 상한"
        )
        _require_not_greater(self.read_seconds_min, self.read_seconds_max, "read_seconds_min", "read_seconds_max")
        _require_not_greater(self.typing_ms_min, self.typing_ms_max, "typing_ms_min", "typing_ms_max")
        _require_not_greater(self.gap_seconds_min, self.gap_seconds_max, "gap_seconds_min", "gap_seconds_max")
        return self


class NotifyConfig(_Section):
    enabled: bool
    weekday_quiet: tuple[time, time]
    weekend_quiet: tuple[time, time]
    holidays_country: str

    @field_validator("weekday_quiet", "weekend_quiet")
    @classmethod
    def _check_quiet(cls, value: tuple[time, time]) -> tuple[time, time]:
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
    formats: dict[Topic, FormatConfig]
    run: RunConfig
    agent: AgentConfig
    collector: CollectorConfig
    scrape: ScrapeConfig
    season: SeasonConfig
    writer: WriterConfig
    gates: GatesConfig
    style: StyleConfig
    images: ImagesConfig
    browser: BrowserConfig
    publisher: PublisherConfig
    comment: CommentConfig
    notify: NotifyConfig

    naver_client_id: SecretStr | None = None
    naver_client_secret: SecretStr | None = None
    naver_ad_customer_id: SecretStr | None = None
    naver_ad_api_key: SecretStr | None = None
    naver_ad_secret_key: SecretStr | None = None
    ecos_api_key: SecretStr | None = None
    data_go_kr_service_key: SecretStr | None = None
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
        return (init_settings, dotenv_settings)

    @field_validator("formats")
    @classmethod
    def _require_every_format(cls, value: dict[Topic, FormatConfig]) -> dict[Topic, FormatConfig]:
        missing = [topic for topic in get_args(Topic) if topic not in value]
        if missing:
            raise ValueError(
                f"속성 표가 없는 형식: {', '.join(missing)} — "
                + " · ".join(f"[formats.{topic}]" for topic in missing)
                + " 표를 적으세요"
            )
        return value

    @model_validator(mode="after")
    def _check_evergreen_topics(self) -> Self:
        outside = [topic for topic in self.writer.evergreen_topics if topic not in self.collector.topics]
        if outside:
            raise ValueError(
                f"[writer] evergreen_topics 의 주제 {', '.join(outside)} 가 수집 주제([collector] topics) 밖입니다"
                " — 그 주제는 수집 결과가 없습니다 → [collector] topics 에 넣거나 evergreen_topics 에서 빼세요"
            )
        return self

    def secret_values(self) -> tuple[str, ...]:
        values = (getattr(self, name) for name in type(self).model_fields)
        return tuple(value.get_secret_value() for value in values if isinstance(value, SecretStr))


class ConfigError(Exception):
    pass


def load_settings(config_file: Path = DEFAULT_CONFIG_FILE, env_file: Path = DEFAULT_ENV_FILE) -> Settings:
    if not config_file.is_file():
        raise ConfigError(
            f"설정 파일이 없습니다: {config_file}\n"
            "→ 설정은 저장소에 들어 있습니다 — git restore config/config.toml 로 되살리세요"
        )
    data = _read_toml(config_file)
    local_file = config_file.with_name(LOCAL_CONFIG_NAME)
    if local_file.is_file():
        _merge_local(data, _read_toml(local_file), local_file)
    try:
        return Settings(_env_file=env_file, **data)  # pyright: ignore[reportCallIssue]
    except ValidationError as exc:
        raise ConfigError(_describe_validation_error(exc)) from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f".env 를 읽지 못했습니다: {env_file}\n→ {exc}") from exc


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"설정 파일을 읽지 못했습니다: {path}\n→ {exc}") from exc


def _merge_local(data: dict[str, Any], local: dict[str, Any], local_file: Path) -> None:
    allowed = " · ".join(f"[{section}] {key}" for section, keys in LOCAL_KEYS.items() for key in sorted(keys))
    for section, values in local.items():
        keys = LOCAL_KEYS.get(section)
        if keys is None or not isinstance(values, dict):
            raise ConfigError(f"{local_file} 에 둘 수 없는 항목입니다: {section}\n→ 이 파일에는 {allowed} 만 둡니다")
        target = data.setdefault(section, {})
        if not isinstance(target, dict):
            raise ConfigError(f"config.toml 의 {section} 이 [{section}] 표가 아닙니다 → [{section}] 로 적으세요")
        for key, value in values.items():
            if key not in keys:
                raise ConfigError(
                    f"{local_file} 에 둘 수 없는 키입니다: {section}.{key}\n"
                    f"→ 이 파일에는 {allowed} 만 둡니다 — 다른 설정은 config/config.toml 에"
                )
            if key in target:
                raise ConfigError(
                    f"{section}.{key} 가 config.toml 과 {LOCAL_CONFIG_NAME} 에 다 있습니다\n"
                    f"→ config.toml 에서 지우고 {LOCAL_CONFIG_NAME} 에만 두세요 (docs/SETUP.md §5)"
                )
            target[key] = value


_PROBLEMS = {
    "missing": "값이 없습니다",
    "extra_forbidden": "알 수 없는 키입니다 — 오타이거나, .env 에 둘 수 없는 키입니다",
}
_LOCAL_MISSING = f"값이 없습니다 — config/{LOCAL_CONFIG_NAME} 에 적으세요 (docs/SETUP.md §5)"


def _describe_validation_error(exc: ValidationError) -> str:
    errors = exc.errors(include_url=False, include_input=False)
    lines = [f"설정 값 {len(errors)}건이 올바르지 않습니다 (config/config.toml · config/{LOCAL_CONFIG_NAME} · .env)"]
    lines += [f"- {_describe_location(error)}: {_describe_problem(error)}" for error in errors]
    lines.append("→ 위 위치를 고치세요 (config.toml 에서 바꾼 곳은 git diff config/config.toml 로 볼 수 있습니다)")
    return "\n".join(lines)


def _describe_location(error: ErrorDetails) -> str:
    return ".".join(str(part) for part in error["loc"]) or "설정 전체"


def _describe_problem(error: ErrorDetails) -> str:
    if error["type"] == "missing" and _is_local_key(error["loc"]):
        return _LOCAL_MISSING
    return _PROBLEMS.get(error["type"], f"값이 올바르지 않습니다 — {error['msg']}")


def _is_local_key(location: tuple[int | str, ...]) -> bool:
    return len(location) == 2 and str(location[1]) in LOCAL_KEYS.get(str(location[0]), frozenset())
