"""설정 로딩 — 실제 설정 · 테스트 설정이 모델을 통과하고, 잘못된 값은 위치와 함께 거부한다 (DESIGN §5)."""

from collections.abc import Callable
from datetime import time
from pathlib import Path

import pytest

from blog_auto.config import DEFAULT_CONFIG_FILE, REPO_ROOT, ConfigError, as_topic, load_settings

WriteConfig = Callable[[dict[str, str]], Path]


def test_tracked_config_loads(tmp_path: Path) -> None:
    """저장소의 실제 설정(config/config.toml)은 모델을 통과한다 — 고친 설정이 깨진 채 커밋되지 않게.

    Given: 저장소의 config/config.toml, 없는 .env
    When: 설정을 읽으면
    Then: 형식마다 카테고리 이름이 있는 설정이 된다
    """
    settings = load_settings(DEFAULT_CONFIG_FILE, tmp_path / ".env")

    assert set(settings.blog.categories) == {"policy", "economy", "finance"}


def test_test_config_loads_with_typed_values(write_config: WriteConfig, tmp_path: Path) -> None:
    """테스트 설정은 그대로 모델을 통과하고 값이 타입대로 읽힌다 — .env 가 없어도 된다.

    Given: 고치지 않은 테스트 설정, 없는 .env
    When: 설정을 읽으면
    Then: 시각 · 목록 · 실수 값이 모델 타입으로 읽힌다
    """
    config_file = write_config({})

    settings = load_settings(config_file, tmp_path / ".env")

    assert settings.run.schedule_time == time(0, 30)
    assert settings.notify.weekend_quiet == (time(0, 0), time(10, 0))
    assert settings.agent.steps.research.tools == ("WebSearch", "WebFetch")
    assert settings.collector.volume_per_doc_cap == pytest.approx(5.0)


def test_test_config_never_points_at_real_chrome_profile(write_config: WriteConfig, tmp_path: Path) -> None:
    """테스트 설정의 크롬 프로필은 늘 tmp_path 아래다 — 켜 둔 전용 크롬을 테스트가 끄거나 잠그지 않게 (D119).

    Given: 크롬 프로필 줄을 따로 바꾸지 않은 테스트 설정
    When: 설정을 읽으면
    Then: profile_dir 는 tmp_path/chrome-profile
    """
    config_file = write_config({})

    settings = load_settings(config_file, tmp_path / ".env")

    assert settings.browser.profile_dir == tmp_path / "chrome-profile"


def test_relative_paths_resolve_from_repo_root(write_config: WriteConfig, tmp_path: Path) -> None:
    """상대 경로는 실행 위치가 아니라 저장소 루트 기준이다.

    Given: data_dir = "data", cwd = "agent" 인 예시 설정
    When: 설정을 읽으면
    Then: 저장소 루트 아래 경로가 된다
    """
    config_file = write_config({})

    settings = load_settings(config_file, tmp_path / ".env")

    assert settings.paths.data_dir == REPO_ROOT / "data"
    assert settings.agent.cwd == REPO_ROOT / "agent"


def test_tilde_expands_to_home(write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`~` 는 홈 폴더로 펼친다.

    Given: HOME 을 tmp 폴더로 바꾼 환경, config_dir = "~/.blog-auto/claude-home"
    When: 설정을 읽으면
    Then: 그 홈 아래 경로가 된다
    """
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    config_file = write_config({})

    settings = load_settings(config_file, tmp_path / ".env")

    assert settings.agent.config_dir == home / ".blog-auto" / "claude-home"


def test_missing_config_file_tells_how_to_restore(tmp_path: Path) -> None:
    """설정 파일이 없으면 git 에서 되살리는 명령을 알려 준다 — 설정은 저장소에 들어 있다.

    Given: 없는 config.toml
    When: 설정을 읽으면
    Then: ConfigError 에 되살리는 명령이 들어 있다
    """
    missing = tmp_path / "config.toml"

    with pytest.raises(ConfigError, match="git restore config/config.toml"):
        load_settings(missing, tmp_path / ".env")


def test_toml_syntax_error_is_reported(tmp_path: Path) -> None:
    """TOML 문법이 깨지면 읽지 못했다고 알린다.

    Given: 닫히지 않은 표 머리
    When: 설정을 읽으면
    Then: ConfigError
    """
    config_file = tmp_path / "config.toml"
    config_file.write_text("[paths\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="설정 파일을 읽지 못했습니다"):
        load_settings(config_file, tmp_path / ".env")


def test_missing_key_is_reported_with_location(write_config: WriteConfig, tmp_path: Path) -> None:
    """필수 키가 빠지면 어느 키인지 알린다 — 설정 모델에는 기본값이 없다.

    Given: [agent.steps.research] 에서 model 을 뺀 설정
    When: 설정을 읽으면
    Then: 메시지에 `agent.steps.research.model: 값이 없습니다`
    """
    config_file = write_config({'[agent.steps.research]\nmodel = "claude-opus-5-5"\n': "[agent.steps.research]\n"})

    with pytest.raises(ConfigError, match=r"agent\.steps\.research\.model: 값이 없습니다"):
        load_settings(config_file, tmp_path / ".env")


def test_unknown_key_is_rejected(write_config: WriteConfig, tmp_path: Path) -> None:
    """모르는 키(오타)는 거부한다.

    Given: [browser] 에 debug_prot 오타 키를 더한 설정
    When: 설정을 읽으면
    Then: 메시지에 `browser.debug_prot: 알 수 없는 키`
    """
    config_file = write_config({"debug_port = 9222": "debug_port = 9222\ndebug_prot = 1"})

    with pytest.raises(ConfigError, match=r"browser\.debug_prot: 알 수 없는 키"):
        load_settings(config_file, tmp_path / ".env")


def test_every_format_needs_a_category_name(write_config: WriteConfig, tmp_path: Path) -> None:
    """형식마다 카테고리 이름이 있어야 한다 — 빠지면 알림이 그 글의 카테고리를 보일 수 없다 (D116).

    Given: [blog.categories] 에서 finance 를 뺀 설정
    When: 설정을 읽으면
    Then: 메시지에 위치 blog.categories 와 빠진 형식 finance
    """
    config_file = write_config({'finance = "재테크"\n': ""})

    with pytest.raises(ConfigError, match=r"blog\.categories: .*finance"):
        load_settings(config_file, tmp_path / ".env")


def test_every_format_needs_a_category_number(write_config: WriteConfig, tmp_path: Path) -> None:
    """형식마다 글쓰기 주소의 카테고리 번호가 있어야 한다 — 빠지면 그 형식의 글은 카테고리 없이 저장된다 (P19).

    Given: [blog.category_numbers] 에서 finance 를 뺀 설정
    When: 설정을 읽으면
    Then: 메시지에 위치 blog.category_numbers 와 빠진 형식 finance
    """
    config_file = write_config({"finance = 10\n": ""})

    with pytest.raises(ConfigError, match=r"blog\.category_numbers: .*finance"):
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
        ("delay_ms_min = 400", "delay_ms_min = 2000", "browser"),
        ("extract_wait_seconds_min = 10", "extract_wait_seconds_min = 40", "style"),
        ("search_per_day = 800", "search_per_day = 20000", "collector.limits"),
        ("news_display = 100", "news_display = 101", "collector.news_display"),
        ('stat_code = "722Y001"', 'stat_code = ""', "collector.ecos_series.0.stat_code"),
        ('id = "cpi"', 'id = "usd_krw"', "collector.ecos_series"),
        ("news_phrase_top_n = 20", "news_phrase_top_n = 50", "collector"),
        ('weekday_quiet = ["00:00", "08:00"]', 'weekday_quiet = ["22:00", "08:00"]', "notify.weekday_quiet"),
        ('weekend_quiet = ["00:00", "10:00"]', 'weekend_quiet = ["10:00", "10:00"]', "notify.weekend_quiet"),
        ("accounts = []", 'accounts = ["dbzoqltm3", "../keys"]', "agent.accounts"),
        ("accounts = []", 'accounts = ["dbzoqltm3", "dbzoqltm3"]', "agent.accounts"),
        ("start_five_hour_max = 0.5", "start_five_hour_max = 50", "agent.start_five_hour_max"),
        # 경계: 제목 카드 · 차트가 쓰는 색 수보다 하나 적음
        (
            'palette = ["#1F3A5F", "#4A90C2", "#F2C14E", "#E8E8E8", "#333333"]',
            'palette = ["#1F3A5F", "#4A90C2", "#F2C14E", "#E8E8E8"]',
            "images.palette",
        ),
    ],
)
def test_invalid_value_is_rejected_with_location(
    write_config: WriteConfig, tmp_path: Path, old: str, new: str, location: str
) -> None:
    """범위 · 선택지 · 별칭 모델 ID · 깨진 정규식 · 최소 > 최대는 거부하고 위치를 알린다.

    Given: 값 하나를 잘못 바꾼 설정
    When: 설정을 읽으면
    Then: ConfigError 메시지에 그 위치가 들어 있다
    """
    config_file = write_config({old: new})

    with pytest.raises(ConfigError) as excinfo:
        load_settings(config_file, tmp_path / ".env")

    assert f"- {location}" in str(excinfo.value)


def test_as_topic_ignores_case_and_refuses_other_values() -> None:
    """형식 글자는 대소문자를 가리지 않고 읽고, 형식이 아닌 값은 내부 불변조건 위반이다 — 다른 형식으로 바꾸지 않는다.

    Given: DB 의 대문자 「POLICY」, 응답의 소문자 「finance」, 형식이 아닌 「health」
    When: 형식으로 읽으면
    Then: policy · finance, 「health」는 RuntimeError
    """
    assert (as_topic("POLICY"), as_topic("finance")) == ("policy", "finance")

    with pytest.raises(RuntimeError, match="내부 불변조건 위반"):
        as_topic("health")


def test_env_file_values_are_loaded(write_config: WriteConfig, tmp_path: Path) -> None:
    """`.env` 의 값을 읽는다.

    Given: NAVER_CLIENT_SECRET 이 든 .env
    When: 설정을 읽으면
    Then: 그 값이 SecretStr 로 들어 있다
    """
    env_file = tmp_path / ".env"
    env_file.write_text("NAVER_CLIENT_SECRET=abcdefgh1234\n", encoding="utf-8")

    settings = load_settings(write_config({}), env_file)

    assert settings.naver_client_secret is not None
    assert settings.naver_client_secret.get_secret_value() == "abcdefgh1234"


def test_secret_value_is_hidden_in_repr(write_config: WriteConfig, tmp_path: Path) -> None:
    """비밀값은 repr 에 찍히지 않는다.

    Given: NAVER_CLIENT_SECRET 이 든 .env
    When: 설정 객체를 repr 하면
    Then: 값이 보이지 않는다
    """
    env_file = tmp_path / ".env"
    env_file.write_text("NAVER_CLIENT_SECRET=abcdefgh1234\n", encoding="utf-8")

    settings = load_settings(write_config({}), env_file)

    assert "abcdefgh1234" not in repr(settings)


def test_empty_env_value_is_none(write_config: WriteConfig, tmp_path: Path) -> None:
    """경계: `.env` 의 빈 값은 없는 것으로 본다.

    Given: TELEGRAM_BOT_TOKEN= 만 있는 .env
    When: 설정을 읽으면
    Then: None
    """
    env_file = tmp_path / ".env"
    env_file.write_text("TELEGRAM_BOT_TOKEN=\n", encoding="utf-8")

    settings = load_settings(write_config({}), env_file)

    assert settings.telegram_bot_token is None


def test_process_environment_is_not_read(
    write_config: WriteConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """환경변수는 읽지 않는다 — 같은 이름 변수가 설정을 조용히 덮지 않게 (D17).

    Given: 셸 환경에만 NAVER_CLIENT_SECRET 이 있고 .env 는 없음
    When: 설정을 읽으면
    Then: None
    """
    monkeypatch.setenv("NAVER_CLIENT_SECRET", "from-process-env")

    settings = load_settings(write_config({}), tmp_path / ".env")

    assert settings.naver_client_secret is None


def test_unknown_env_key_is_rejected_without_echoing_value(write_config: WriteConfig, tmp_path: Path) -> None:
    """`.env` 에 둘 수 없는 키(ANTHROPIC_API_KEY 등)는 거부하고, 메시지에 값을 싣지 않는다.

    Given: ANTHROPIC_API_KEY 가 든 .env
    When: 설정을 읽으면
    Then: 메시지에 키 이름은 있고 값은 없다
    """
    env_file = tmp_path / ".env"
    env_file.write_text("ANTHROPIC_API_KEY=sk-ant-api03-secret-value\n", encoding="utf-8")

    with pytest.raises(ConfigError) as excinfo:
        load_settings(write_config({}), env_file)

    message = str(excinfo.value)
    assert "anthropic_api_key" in message.lower()
    assert "secret-value" not in message


def test_secret_values_lists_env_values(write_config: WriteConfig, tmp_path: Path) -> None:
    """secret_values() 는 .env 에서 읽은 값을 모두 돌려준다 — 마스킹에 넘길 목록.

    Given: 비밀값 두 개가 든 .env
    When: secret_values() 를 부르면
    Then: 두 값이 모두 있다
    """
    env_file = tmp_path / ".env"
    env_file.write_text("ECOS_API_KEY=ecos-value-1234\nTELEGRAM_CHAT_ID=987654321\n", encoding="utf-8")

    settings = load_settings(write_config({}), env_file)

    assert set(settings.secret_values()) == {"ecos-value-1234", "987654321"}
