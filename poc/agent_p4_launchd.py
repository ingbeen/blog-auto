"""P4 — launchd 1회성 시험 (docs/POC.md P4). plist 를 만들고, 등록 → 결과 대기 → bootout → plist 삭제.

plist 는 poc/out/ 에 둔다 (~/Library/LaunchAgents 에 두지 않음 — 정리가 실패해도 다음 로그인 때 되살아나지 않게).

실행:
  uv run python poc/agent_p4_launchd.py write        # plist 만 만들고 내용을 보여 준다 (등록하지 않음)
  uv run python poc/agent_p4_launchd.py run <label>  # 등록해서 한 번 돌리고 정리한다
"""

import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path

from blog_auto.config import REPO_ROOT, load_settings

OUT_DIR = REPO_ROOT / "poc" / "out"
LABEL_PREFIX = "local.blog-auto.poc-p4"
WAIT_SECONDS = 300
# claude 를 PATH 에서 찾는 데 무엇이 필요한지 — 시스템 경로만 / claude 설치 폴더 추가
PATHS = {
    "minimal-path": "/usr/bin:/bin",
    "with-local-bin": f"{Path.home() / '.local' / 'bin'}:/usr/bin:/bin",
}


def _plist_path(label: str) -> Path:
    return OUT_DIR / f"p4-{label}.plist"


def _service(label: str) -> str:
    return f"gui/{os.getuid()}/{LABEL_PREFIX}-{label}"


def write() -> None:
    log_dir = load_settings().paths.log_dir
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for label, path_value in PATHS.items():
        plist = {
            "Label": f"{LABEL_PREFIX}-{label}",
            "ProgramArguments": [
                str(REPO_ROOT / ".venv" / "bin" / "python"),
                str(REPO_ROOT / "poc" / "agent_p4_job.py"),
                label,
            ],
            "RunAtLoad": True,
            # 토큰은 넣지 않음 — 작업이 키 파일에서 읽음 (DESIGN §7.9)
            "EnvironmentVariables": {"PATH": path_value, "LANG": "ko_KR.UTF-8", "TZ": "Asia/Seoul"},
            "StandardOutPath": str(log_dir / f"poc-p4-{label}.out.log"),
            "StandardErrorPath": str(log_dir / f"poc-p4-{label}.err.log"),
        }
        path = _plist_path(label)
        path.write_bytes(plistlib.dumps(plist))
        print(f"===== {path}\n{path.read_text(encoding='utf-8')}")


def run(label: str) -> None:
    plist = _plist_path(label)
    result_file = OUT_DIR / f"p4-{label}-result.json"
    result_file.unlink(missing_ok=True)
    try:
        subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist)], check=True)
        deadline = time.monotonic() + WAIT_SECONDS
        while not result_file.exists() and time.monotonic() < deadline:
            time.sleep(2)
        # 작업이 끝날 때까지 — 결과 파일을 쓴 직후 종료하므로 잠깐 더 둠
        time.sleep(2)
        state = subprocess.run(["launchctl", "print", _service(label)], capture_output=True, text=True)
        print("\n".join(line for line in state.stdout.splitlines() if "state =" in line or "last exit" in line))
    finally:
        subprocess.run(["launchctl", "bootout", _service(label)], check=False)
        plist.unlink(missing_ok=True)
    gone = subprocess.run(["launchctl", "print", _service(label)], capture_output=True, text=True)
    print(f"bootout 뒤 launchctl print 종료 코드: {gone.returncode} (0 이 아니면 서비스가 없음)")
    print(f"plist 남아 있음: {plist.exists()}")
    print(
        result_file.read_text(encoding="utf-8")
        if result_file.exists()
        else f"[결과 없음] {WAIT_SECONDS}초 안에 결과 파일이 생기지 않음"
    )


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "write":
        write()
    elif command == "run" and len(sys.argv) == 3 and sys.argv[2] in PATHS:
        run(sys.argv[2])
    else:
        sys.exit(f"사용: write | run <{' | '.join(PATHS)}>")


if __name__ == "__main__":
    main()
