import shutil
import tomllib
from collections.abc import Callable
from datetime import date, time
from pathlib import Path
from typing import get_args

import pytest
from pydantic import ValidationError

from blog_auto.config import (
    DEFAULT_CONFIG_FILE,
    LOCAL_CONFIG_NAME,
    LOCAL_KEYS,
    REPO_ROOT,
    ConfigError,
    ScrapeConfig,
    Settings,
    Topic,
    as_topic,
    load_settings,
)

WriteConfig = Callable[[dict[str, str]], Path]
LOCAL_VALUES = '[blog]\nblog_id = "my_blog"\nname = "내 블로그"\n\n[agent]\naccounts = ["main", "sub1"]\n'
WITHOUT_LOCAL_KEYS = {'blog_id = ""': "", 'name = "시험 블로그"': "", "accounts = []": ""}
FINANCE_FORMAT_TABLE = """[formats.finance]
name = "재테크"
description = "재테크 제도 · 상품 유형 — 고르고 비교하는 기준이 핵심 (고지문 필수)"
official_source = false
disclaimer = true
"""


def test_tracked_config_loads_with_a_local_file(tmp_path: Path) -> None:
    config_file = Path(shutil.copy(DEFAULT_CONFIG_FILE, tmp_path / "config.toml"))
    (tmp_path / LOCAL_CONFIG_NAME).write_text(LOCAL_VALUES, encoding="utf-8")

    settings = load_settings(config_file, tmp_path / ".env")

    assert set(settings.blog.categories) == set(get_args(Topic))


def _load_tracked_config(tmp_path: Path) -> Settings:
    config_file = Path(shutil.copy(DEFAULT_CONFIG_FILE, tmp_path / "config.toml"))
    (tmp_path / LOCAL_CONFIG_NAME).write_text(LOCAL_VALUES, encoding="utf-8")
    return load_settings(config_file, tmp_path / ".env")


def test_tracked_config_keeps_the_disclaimer_on_finance_and_realestate(tmp_path: Path) -> None:
    settings = _load_tracked_config(tmp_path)

    assert {topic for topic, fmt in settings.formats.items() if fmt.disclaimer} >= {"finance", "realestate"}


def test_tracked_config_keeps_official_sources_on_policy_and_realestate(tmp_path: Path) -> None:
    settings = _load_tracked_config(tmp_path)

    assert {topic for topic, fmt in settings.formats.items() if fmt.official_source} >= {"policy", "realestate"}


def test_tracked_config_skips_official_sources_only_for_release_among_season_formats(tmp_path: Path) -> None:
    settings = _load_tracked_config(tmp_path)

    season = {"holiday", "festival", "release", "seasonal"}
    assert {topic for topic in season if not settings.formats[as_topic(topic)].official_source} == {"release"}


def test_every_format_needs_a_format_table(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({FINANCE_FORMAT_TABLE: ""})

    with pytest.raises(ConfigError, match=r"- formats: .*finance"):
        load_settings(config_file, tmp_path / ".env")


def test_format_table_keys_are_the_formats(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({"[formats.finance]": "[formats.stocks]"})

    with pytest.raises(ConfigError, match=r"formats\.stocks"):
        load_settings(config_file, tmp_path / ".env")


def test_evergreen_topics_must_be_collected_topics(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({'evergreen_topics = ["policy"]': 'evergreen_topics = ["policy", "holiday"]'})

    with pytest.raises(ConfigError, match=r"evergreen_topics 의 주제 holiday 가 수집 주제\(\[collector\] topics\) 밖"):
        load_settings(config_file, tmp_path / ".env")


def test_tracked_config_leaves_blog_and_account_values_to_the_local_file() -> None:
    data = tomllib.loads(DEFAULT_CONFIG_FILE.read_text(encoding="utf-8"))

    assert {section: keys & set(data.get(section, {})) for section, keys in LOCAL_KEYS.items()} == {
        "blog": set(),
        "agent": set(),
    }


def test_local_file_values_are_merged_into_their_sections(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config(WITHOUT_LOCAL_KEYS)
    (tmp_path / LOCAL_CONFIG_NAME).write_text(LOCAL_VALUES, encoding="utf-8")

    settings = load_settings(config_file, tmp_path / ".env")

    assert (settings.blog.blog_id, settings.agent.accounts) == ("my_blog", ("main", "sub1"))
    assert settings.agent.steps.research.model == "claude-opus-5-5"


def test_a_key_in_both_files_is_rejected(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({"accounts = []": ""})
    (tmp_path / LOCAL_CONFIG_NAME).write_text(LOCAL_VALUES, encoding="utf-8")

    with pytest.raises(ConfigError, match=r"blog\.blog_id 가 config\.toml 과 local\.toml 에 다 있습니다"):
        load_settings(config_file, tmp_path / ".env")


@pytest.mark.parametrize("local", ["[run]\ndaily_posts = 1\n", '[blog]\nfont = "x"\n', 'blog_id = "my_blog"\n'])
def test_local_file_refuses_anything_but_its_keys(write_config: WriteConfig, tmp_path: Path, local: str) -> None:
    config_file = write_config({})
    (tmp_path / LOCAL_CONFIG_NAME).write_text(local, encoding="utf-8")

    with pytest.raises(ConfigError, match="둘 수 없는"):
        load_settings(config_file, tmp_path / ".env")


def test_missing_local_values_point_to_the_local_file(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config(WITHOUT_LOCAL_KEYS)

    with pytest.raises(ConfigError) as excinfo:
        load_settings(config_file, tmp_path / ".env")

    message = str(excinfo.value)
    assert "- blog.blog_id: 값이 없습니다 — config/local.toml 에 적으세요" in message
    assert "- blog.name: 값이 없습니다 — config/local.toml 에 적으세요" in message
    assert "- agent.accounts: 값이 없습니다 — config/local.toml 에 적으세요" in message


def test_test_config_loads_with_typed_values(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({})

    settings = load_settings(config_file, tmp_path / ".env")

    assert settings.run.post_schedule_time == time(0, 30)
    assert settings.notify.weekend_quiet == (time(0, 0), time(10, 0))
    assert settings.agent.steps.research.tools == ("WebSearch", "WebFetch")
    assert settings.collector.rising_growth_min == pytest.approx(0.10)


def test_a_comment_end_time_equal_to_its_schedule_time_is_rejected(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({'comment_end_time = "04:45"': 'comment_end_time = "02:00"'})

    with pytest.raises(ConfigError, match=r"comment_end_time\(02:00\) 이 comment_schedule_time 과 같습니다"):
        load_settings(config_file, tmp_path / ".env")


def test_test_config_never_points_at_real_chrome_profile(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({})

    settings = load_settings(config_file, tmp_path / ".env")

    assert settings.browser.profile_dir == tmp_path / "chrome-profile"


def test_relative_paths_resolve_from_repo_root(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({})

    settings = load_settings(config_file, tmp_path / ".env")

    assert settings.paths.data_dir == REPO_ROOT / "data"
    assert settings.agent.cwd == REPO_ROOT / "agent"


def test_tilde_expands_to_home(write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    config_file = write_config({})

    settings = load_settings(config_file, tmp_path / ".env")

    assert settings.agent.config_dir == home / ".blog-auto" / "claude-home"


def test_missing_config_file_tells_how_to_restore(tmp_path: Path) -> None:
    missing = tmp_path / "config.toml"

    with pytest.raises(ConfigError, match="git restore config/config.toml"):
        load_settings(missing, tmp_path / ".env")


def test_toml_syntax_error_is_reported(tmp_path: Path) -> None:
    config_file = tmp_path / "config.toml"
    config_file.write_text("[paths\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="설정 파일을 읽지 못했습니다"):
        load_settings(config_file, tmp_path / ".env")


def test_missing_key_is_reported_with_location(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({'[agent.steps.research]\nmodel = "claude-opus-5-5"\n': "[agent.steps.research]\n"})

    with pytest.raises(ConfigError, match=r"agent\.steps\.research\.model: 값이 없습니다"):
        load_settings(config_file, tmp_path / ".env")


def test_unknown_key_is_rejected(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({"debug_port = 9222": "debug_port = 9222\ndebug_prot = 1"})

    with pytest.raises(ConfigError, match=r"browser\.debug_prot: 알 수 없는 키"):
        load_settings(config_file, tmp_path / ".env")


def test_every_format_needs_a_category_name(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({'finance = "재테크"\n': ""})

    with pytest.raises(ConfigError, match=r"blog\.categories: .*finance"):
        load_settings(config_file, tmp_path / ".env")


def test_every_format_needs_a_category_number(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({"finance = 10\n": ""})

    with pytest.raises(ConfigError, match=r"blog\.category_numbers: .*finance"):
        load_settings(config_file, tmp_path / ".env")


def test_every_format_needs_a_theme_list(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({"finance = []\n": ""})

    with pytest.raises(ConfigError, match=r"blog\.themes: .*finance"):
        load_settings(config_file, tmp_path / ".env")


@pytest.mark.parametrize(
    ("festival", "message"),
    [
        ('["국내여행", "공연 · 전시"]', r"blog\.themes: .*아닌 이름.*「공연 · 전시」"),
        ('["국내여행", "축제"]', r"blog\.themes: .*아닌 이름.*「축제」"),
        ('["국내여행", "국내여행"]', r"blog\.themes: .*두 번.*「국내여행」"),
    ],
    ids=["spaced_middle_dot", "not_a_naver_theme", "duplicate"],
)
def test_themes_must_be_distinct_naver_theme_labels(
    write_config: WriteConfig, tmp_path: Path, festival: str, message: str
) -> None:
    config_file = write_config({'festival = ["국내여행", "공연·전시", "음악"]': f"festival = {festival}"})

    with pytest.raises(ConfigError, match=message):
        load_settings(config_file, tmp_path / ".env")


@pytest.mark.parametrize(
    ("old", "new", "location"),
    [
        ('economy = "경제 지표"', 'economy = ""', "blog.categories.economy"),
        ("backup_weekday = 7", "backup_weekday = 8", "run.backup_weekday"),
        (
            '[agent.steps.research]\nmodel = "claude-opus-5-5"',
            '[agent.steps.research]\nmodel = "opus"',
            "agent.steps.research.model",
        ),
        ('forbidden_click_pattern = "발행|공개|게시|등록|삭제"', 'forbidden_click_pattern = "발행("', "publisher"),
        ("similarity_max = 0.30", "similarity_max = 1.5", "gates.similarity_max"),
        ("length_min = 1500", "length_min = 4000", "writer"),
        ("keyword_count_min = 3", "keyword_count_min = 6", "writer"),
        ('emphasis_accent_color = "#1B6B50"', 'emphasis_accent_color = "1B6B50"', "writer.emphasis_accent_color"),
        ("title_similarity_max = 0.40", "title_similarity_max = 1.5", "gates.title_similarity_max"),
        ("title_compare_count = 30", "title_compare_count = 101", "gates.title_compare_count"),
        ("delay_ms_min = 400", "delay_ms_min = 2000", "browser"),
        ("extract_wait_seconds_min = 10", "extract_wait_seconds_min = 40", "style"),
        ("search_per_day = 800", "search_per_day = 20000", "collector.limits"),
        ("news_display = 100", "news_display = 101", "collector.news_display"),
        ('stat_code = "722Y001"', 'stat_code = ""', "collector.ecos_series.0.stat_code"),
        ('id = "cpi"', 'id = "usd_krw"', "collector.ecos_series"),
        ("news_phrase_top_n = 20", "news_phrase_top_n = 50", "collector"),
        ("rising_growth_min = 0.10", "rising_growth_min = 4.5", "collector"),
        ("trend_multiple_cap = 5.0", "trend_multiple_cap = inf", "collector.trend_multiple_cap"),
        ("[collector.holiday_news_queries.policy]", "[collector.holiday_news_queries.holiday]", "collector"),
        ('weekday_quiet = ["00:00", "08:00"]', 'weekday_quiet = ["22:00", "08:00"]', "notify.weekday_quiet"),
        ('weekend_quiet = ["00:00", "10:00"]', 'weekend_quiet = ["10:00", "10:00"]', "notify.weekend_quiet"),
        ("accounts = []", 'accounts = ["sub3", "../keys"]', "agent.accounts"),
        ("accounts = []", 'accounts = ["sub3", "sub3"]', "agent.accounts"),
        ('name = "시험 블로그"', f'name = "{"가" * 26}"', "blog.name"),
        ("post_start_five_hour_max = 0.5", "post_start_five_hour_max = 50", "agent.post_start_five_hour_max"),
        ("body_chars_min = 200", "body_chars_min = 0", "comment.body_chars_min"),
        ("reply_visit_days = 7", "reply_visit_days = -1", "comment.reply_visit_days"),
        ("body_tail_chars = 600", "body_tail_chars = 2001", "comment"),
        ("buddy_chars_max = 80", "buddy_chars_max = 401", "comment"),
        ("buddy_chars_min = 20", "buddy_chars_min = 81", "comment"),
        (
            'palette = ["#1F3A5F", "#4A90C2", "#F2C14E", "#E8E8E8", "#333333"]',
            'palette = ["#1F3A5F", "#4A90C2", "#F2C14E", "#E8E8E8"]',
            "images.palette",
        ),
        (
            '{ background = "#F3EACB", accent = "#1B6B50" }',
            '{ background = "#ddefe3", accent = "#1B6B50" }',
            "images.title_card_palettes",
        ),
        (
            '{ background = "#DDEFE3", accent = "#1B6B50" }',
            '{ background = "#DDEFE3", accent = "#7FB89C" }',
            "images.title_card_palettes",
        ),
        ("card_lines_min = 2", "card_lines_min = 5", "writer"),
        ("title_card_avoid_recent_count = 3", "title_card_avoid_recent_count = 8", "images"),
        ("publish_before_rise_days = 3", "publish_before_rise_days = 41", "season"),
        ("rise_peak_ratio = 0.25", "rise_peak_ratio = 0.0", "season.rise_peak_ratio"),
        ('url = "https://news.daum.net/"', 'url = "http://news.daum.net/"', "scrape.screens.0.url"),
        ('id = "google_business"', 'id = "google_top"', "scrape.screens"),
        ('url = "https://news.daum.net/"', 'url = "https://news.google.com/home"', "scrape.screens"),
        ('robots = "absent"', 'robots = "missing"', "scrape.screens.0.robots"),
        ('id = "daum_home"', 'id = "Daum Home"', "scrape.screens.0.id"),
    ],
)
def test_invalid_value_is_rejected_with_location(
    write_config: WriteConfig, tmp_path: Path, old: str, new: str, location: str
) -> None:
    config_file = write_config({old: new})

    with pytest.raises(ConfigError) as excinfo:
        load_settings(config_file, tmp_path / ".env")

    assert f"- {location}" in str(excinfo.value)


def test_scrape_needs_at_least_one_screen() -> None:
    with pytest.raises(ValidationError, match="받을 화면이 없습니다"):
        ScrapeConfig(
            schedule_time=time(22, 30), last_day=date(2026, 12, 31), collect=True, line_chars_min=12, screens=()
        )


FIRST_TITLE_CARD_PALETTE = '{ background = "#DDEFE3", accent = "#1B6B50" }'


def test_title_card_background_reaching_text_color_contrast_4_5_is_accepted(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    config_file = write_config({FIRST_TITLE_CARD_PALETTE: '{ background = "#8E8E8E", accent = "#000000" }'})

    settings = load_settings(config_file, tmp_path / ".env")

    assert settings.images.title_card_palettes[0].background == "#8E8E8E"


def test_title_card_background_below_text_color_contrast_4_5_is_refused(
    write_config: WriteConfig, tmp_path: Path
) -> None:
    config_file = write_config({FIRST_TITLE_CARD_PALETTE: '{ background = "#8D8D8D", accent = "#000000" }'})

    with pytest.raises(ConfigError, match="#8D8D8D 배경의 글자 #1E2A24 대비가 4.48"):
        load_settings(config_file, tmp_path / ".env")


def test_blog_name_up_to_the_naver_limit_of_25_chars_is_accepted(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({'name = "시험 블로그"': f'name = "{"가" * 25}"'})

    settings = load_settings(config_file, tmp_path / ".env")

    assert len(settings.blog.name) == 25


ACCENT_COLOR = 'emphasis_accent_color = "#1B6B50"'


def test_accent_color_reaching_contrast_4_5_on_white_is_accepted(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({ACCENT_COLOR: 'emphasis_accent_color = "#767676"'})

    settings = load_settings(config_file, tmp_path / ".env")

    assert settings.writer.emphasis_accent_color == "#767676"


def test_accent_color_below_contrast_4_5_on_white_is_refused(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config({ACCENT_COLOR: 'emphasis_accent_color = "#777777"'})

    with pytest.raises(ConfigError, match="흰 바탕의 강조색 #777777 대비가 4.47"):
        load_settings(config_file, tmp_path / ".env")


def test_as_topic_ignores_case_and_refuses_other_values() -> None:
    assert (as_topic("POLICY"), as_topic("finance")) == ("policy", "finance")

    with pytest.raises(RuntimeError, match="내부 불변조건 위반"):
        as_topic("health")


def test_env_file_values_are_loaded(write_config: WriteConfig, tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("NAVER_CLIENT_SECRET=abcdefgh1234\n", encoding="utf-8")

    settings = load_settings(write_config({}), env_file)

    assert settings.naver_client_secret is not None
    assert settings.naver_client_secret.get_secret_value() == "abcdefgh1234"


def test_secret_value_is_hidden_in_repr(write_config: WriteConfig, tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("NAVER_CLIENT_SECRET=abcdefgh1234\n", encoding="utf-8")

    settings = load_settings(write_config({}), env_file)

    assert "abcdefgh1234" not in repr(settings)


def test_empty_env_value_is_none(write_config: WriteConfig, tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("TELEGRAM_BOT_TOKEN=\n", encoding="utf-8")

    settings = load_settings(write_config({}), env_file)

    assert settings.telegram_bot_token is None


def test_process_environment_is_not_read(
    write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NAVER_CLIENT_SECRET", "from-process-env")

    settings = load_settings(write_config({}), tmp_path / ".env")

    assert settings.naver_client_secret is None


def test_unknown_env_key_is_rejected_without_echoing_value(write_config: WriteConfig, tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("ANTHROPIC_API_KEY=sk-ant-api03-secret-value\n", encoding="utf-8")

    with pytest.raises(ConfigError) as excinfo:
        load_settings(write_config({}), env_file)

    message = str(excinfo.value)
    assert "anthropic_api_key" in message.lower()
    assert "secret-value" not in message


def test_secret_values_lists_env_values(write_config: WriteConfig, tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "ECOS_API_KEY=ecos-value-1234\nTELEGRAM_CHAT_ID=987654321\nDATA_GO_KR_SERVICE_KEY=data-go-kr-5678\n",
        encoding="utf-8",
    )

    settings = load_settings(write_config({}), env_file)

    assert set(settings.secret_values()) == {"ecos-value-1234", "987654321", "data-go-kr-5678"}


def test_gov24_on_needs_policy_among_the_collect_topics(write_config: WriteConfig, tmp_path: Path) -> None:
    config_file = write_config(
        {
            "gov24 = false": "gov24 = true",
            'topics = ["policy", "economy", "finance", "realestate"]': 'topics = ["economy", "finance", "realestate"]',
            "[collector.holiday_news_queries.policy]": "[collector.holiday_news_queries.economy]",
        }
    )

    with pytest.raises(ConfigError, match=r"gov24 = true .*policy"):
        load_settings(config_file, tmp_path / ".env")
