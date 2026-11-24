from collections.abc import Mapping

API_KEY_ENV_VAR = "ANTHROPIC_API_KEY"


class BillingGuardError(Exception):
    pass


def ensure_no_api_key(environ: Mapping[str, str]) -> None:
    if API_KEY_ENV_VAR in environ:
        raise BillingGuardError(
            f"{API_KEY_ENV_VAR} 가 환경에 있습니다 (값이 비어 있어도 거부합니다). "
            "구독 대신 API 로 과금될 수 있어 시작하지 않습니다 "
            "→ 셸 프로필 · launchd plist 등에서 지운 뒤 다시 실행하세요"
        )
