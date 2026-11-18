"""NAVER API HUB 공통 — 네이버 검색 · 데이터랩이 같은 호스트와 인증 헤더를 쓴다 (D74)."""

from collections.abc import Mapping

from pydantic import SecretStr

BASE_URL = "https://naverapihub.apigw.ntruss.com"


class ApiHubAuth:
    def __init__(self, client_id: SecretStr, client_secret: SecretStr) -> None:
        self._client_id = client_id
        self._client_secret = client_secret

    def headers(self) -> Mapping[str, str]:
        return {
            "X-NCP-APIGW-API-KEY-ID": self._client_id.get_secret_value(),
            "X-NCP-APIGW-API-KEY": self._client_secret.get_secret_value(),
        }
