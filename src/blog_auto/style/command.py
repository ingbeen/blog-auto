"""`blog style` 명령 한 번 — 브라우저를 쓰는 extract · stickers 는 실행 기록 · 실행 폴더를 엮는다 (DESIGN §7.7)."""

import json
import random
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from blog_auto.clock import iso, now_kst
from blog_auto.config import Settings
from blog_auto.db.connection import connect
from blog_auto.db.runs import Trigger, finish_run, start_run
from blog_auto.fileio import write_text_atomic
from blog_auto.masking import mask_secrets
from blog_auto.runlog import RunLog, new_run_key
from blog_auto.style.analyze import KiwiMorphology, Morphology, analyze, sticker_contexts
from blog_auto.style.extract import (
    ExtractReport,
    ExtractStop,
    PostReader,
    PostRef,
    chrome_reader,
    extract_posts,
    parse_rss,
    read_url_file,
)
from blog_auto.style.sample import load_samples, pack_dir, samples_dir
from blog_auto.style.stickers import PanelFactory, PanelReport, chrome_panel
from blog_auto.style_packs import load_sticker_map

COMMAND_STYLE_EXTRACT = "STYLE_EXTRACT"
COMMAND_STYLE_STICKERS = "STYLE_STICKERS"
PROFILE_NAME = "profile.json"  # 커밋된다 — 숫자 · 식별자만
CONTEXTS_NAME = "sticker_contexts.json"  # 원문 — samples/ 안(git 제외)

ReaderFactory = Callable[[Settings], AbstractContextManager[PostReader]]


@dataclass(frozen=True)
class ExtractRequest:
    name: str  # 팩 이름 — style_packs/<name>/samples/
    blog_id: str | None  # RSS 의 최근 count 편
    count: int
    urls_file: Path | None  # 또는 주소 파일의 글


@dataclass(frozen=True)
class ExtractOutcome:
    exit_code: int
    report: ExtractReport | None
    samples_dir: Path | None
    run_dir: Path | None
    error: str | None  # 브라우저를 띄우기 전에 걸린 까닭 · 도중 오류


def run_extract(
    settings: Settings,
    request: ExtractRequest,
    *,
    packs_dir: Path,
    screenshot: bool,
    trigger_type: Trigger,
    reader_factory: ReaderFactory = chrome_reader,
    now: Callable[[], datetime] = now_kst,
    rng: random.Random | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> ExtractOutcome:
    try:
        directory = samples_dir(packs_dir, request.name)
        refs = None if request.urls_file is None else read_url_file(request.urls_file)
    except ValueError as exc:
        return ExtractOutcome(exit_code=1, report=None, samples_dir=None, run_dir=None, error=str(exc))
    directory.mkdir(parents=True, exist_ok=True)
    picker = rng or random.Random()
    style = settings.style

    def wait() -> None:
        sleep(picker.uniform(style.extract_wait_seconds_min, style.extract_wait_seconds_max))

    connection = connect(settings.paths.db_file)
    try:
        started = now()
        run_key = new_run_key(started)
        run_log = RunLog(settings.paths.runs_dir, run_key, known_secrets=settings.secret_values(), now=now)
        run_id = start_run(
            connection,
            run_key=run_key,
            command=COMMAND_STYLE_EXTRACT,
            trigger_type=trigger_type,
            started_at=iso(started),
        )
        run_log.event("extract", "start", name=request.name, blog_id=request.blog_id, count=request.count)
        report = ExtractReport()
        error: str | None = None
        try:
            with reader_factory(settings) as reader:
                if refs is None:
                    refs = _latest(reader, request)
                    run_log.event("extract", "rss", found=len(refs))
                report = extract_posts(
                    reader,
                    refs,
                    directory,
                    run_log=run_log,
                    wait=wait,
                    screenshot=screenshot,
                    extracted_at=lambda: iso(now()),
                )
        except ExtractStop as exc:
            report.stopped = str(exc)
        except Exception as exc:
            # 브라우저 오류 · 시간 초과 — 남은 글을 읽지 않는다. 이미 쓴 샘플은 남고 다시 돌리면 건너뛴다
            error = mask_secrets(f"{type(exc).__name__}: {exc}", settings.secret_values())
            run_log.event("extract", "crashed", error=error)
        exit_code = 0 if report.stopped is None and error is None else 1
        finish_run(
            connection,
            run_id,
            finished_at=iso(now()),
            exit_code=exit_code,
            summary={
                "name": request.name,
                "saved": len(report.saved),
                "existing": len(report.existing),
                "skipped": report.skipped,
                "stopped": report.stopped,
                "error": error,
            },
        )
        run_log.event("extract", "finish", exit_code=exit_code)
        return ExtractOutcome(
            exit_code=exit_code, report=report, samples_dir=directory, run_dir=run_log.run_dir, error=error
        )
    finally:
        connection.close()


def _latest(reader: PostReader, request: ExtractRequest) -> list[PostRef]:
    if request.blog_id is None:
        raise RuntimeError("내부 불변조건 위반: 주소 파일도 블로그 ID 도 없음")
    try:
        refs = parse_rss(reader.rss(request.blog_id), request.blog_id)
    except ValueError as exc:
        raise ExtractStop(f"RSS 를 읽지 못했습니다 — {exc}") from exc
    return refs[: request.count]


@dataclass(frozen=True)
class AnalyzeOutcome:
    profile_path: Path
    contexts_path: Path
    profile: dict[str, Any]


def run_analyze(
    name: str,
    *,
    packs_dir: Path,
    morphology: Morphology | None = None,
    now: Callable[[], datetime] = now_kst,
) -> AnalyzeOutcome:
    """samples/ 의 샘플 → <팩>/profile.json(숫자만) · samples/sticker_contexts.json(원문). 샘플이 없으면 ValueError."""
    directory = samples_dir(packs_dir, name)
    samples = load_samples(directory) if directory.is_dir() else []
    profile = analyze(samples, morphology or KiwiMorphology(), pack=name, generated_at=iso(now()))
    profile_path = pack_dir(packs_dir, name) / PROFILE_NAME
    contexts_path = directory / CONTEXTS_NAME
    write_text_atomic(profile_path, json.dumps(profile, ensure_ascii=False, indent=2) + "\n")
    write_text_atomic(contexts_path, json.dumps(sticker_contexts(samples), ensure_ascii=False, indent=2) + "\n")
    return AnalyzeOutcome(profile_path=profile_path, contexts_path=contexts_path, profile=profile)


@dataclass(frozen=True)
class StickerCheckOutcome:
    exit_code: int
    mapped: tuple[str, ...]  # sticker_map.json 의 스티커 (중복 없이)
    report: PanelReport | None
    run_dir: Path | None
    error: str | None


def run_sticker_check(
    settings: Settings,
    name: str,
    *,
    packs_dir: Path,
    trigger_type: Trigger,
    panel_factory: PanelFactory = chrome_panel,
    now: Callable[[], datetime] = now_kst,
) -> StickerCheckOutcome:
    """매핑한 스티커가 내 패널에 있는지 · 내 팩 목록. 하나라도 없거나 글쓰기 화면이 아니면 종료 코드 1."""
    try:
        pack_dir(packs_dir, name)
        sticker_map = load_sticker_map(name)
    except ValueError as exc:
        return StickerCheckOutcome(exit_code=1, mapped=(), report=None, run_dir=None, error=str(exc))
    choices = list({choice.item: choice for options in sticker_map.choices.values() for choice in options}.values())
    mapped = tuple(choice.item for choice in choices)
    connection = connect(settings.paths.db_file)
    try:
        started = now()
        run_key = new_run_key(started)
        run_log = RunLog(settings.paths.runs_dir, run_key, known_secrets=settings.secret_values(), now=now)
        run_id = start_run(
            connection,
            run_key=run_key,
            command=COMMAND_STYLE_STICKERS,
            trigger_type=trigger_type,
            started_at=iso(started),
        )
        run_log.event("stickers", "start", name=name, mapped=list(mapped))
        report: PanelReport | None = None
        error: str | None = None
        try:
            with panel_factory(settings) as panel:
                report = panel.inspect(choices, run_log.run_dir)
        except Exception as exc:
            # 브라우저 오류 · 가드 — 무엇을 눌렀는지는 run.jsonl · 화면으로 본다
            error = mask_secrets(f"{type(exc).__name__}: {exc}", settings.secret_values())
            run_log.event("stickers", "crashed", error=error)
        ok = error is None and report is not None and report.entry == "ready" and not report.missing
        exit_code = 0 if ok else 1
        summary: dict[str, Any] = {"name": name, "mapped": list(mapped), "error": error}
        if report is not None:
            summary |= {"entry": report.entry, "missing": report.missing, "packs": report.packs}
        write_text_atomic(run_log.run_dir / "stickers.json", json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
        finish_run(connection, run_id, finished_at=iso(now()), exit_code=exit_code, summary=summary)
        run_log.event("stickers", "finish", exit_code=exit_code)
        return StickerCheckOutcome(
            exit_code=exit_code, mapped=mapped, report=report, run_dir=run_log.run_dir, error=error
        )
    finally:
        connection.close()
