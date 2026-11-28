import httpx


class KeitaroError(Exception):
    def __init__(self, message: str, status_code: int | None = None, body: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class KeitaroClient:
    """Тонкий клиент Admin API Keitaro. Ключ уходит только в заголовок Api-Key."""

    def __init__(
        self,
        api_base: str,
        api_key: str,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 20.0,
    ):
        self._http = httpx.Client(
            base_url=api_base, headers={"Api-Key": api_key}, transport=transport, timeout=timeout
        )

    def close(self) -> None:
        self._http.close()

    def _request(self, method: str, path: str, **kwargs):
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise KeitaroError(f"Keitaro недоступен: {exc}") from exc
        if response.status_code >= 400:
            raise KeitaroError(
                f"Keitaro ответил {response.status_code} на {method} {path}",
                response.status_code,
                response.text[:500],
            )
        return response.json() if response.content else None

    # кампании
    def list_campaigns(self, limit: int = 200) -> list[dict]:
        return self._request("GET", "/campaigns", params={"limit": limit})

    def get_campaign(self, campaign_id: int) -> dict:
        return self._request("GET", f"/campaigns/{campaign_id}")

    def create_campaign(self, payload: dict) -> dict:
        return self._request("POST", "/campaigns", json=payload)

    def delete_campaign(self, campaign_id: int) -> None:
        self._request("DELETE", f"/campaigns/{campaign_id}")

    # потоки
    def list_campaign_streams(self, campaign_id: int) -> list[dict]:
        return self._request("GET", f"/campaigns/{campaign_id}/streams")

    def get_stream(self, stream_id: int) -> dict:
        return self._request("GET", f"/streams/{stream_id}")

    def create_stream(self, payload: dict) -> dict:
        return self._request("POST", "/streams", json=payload)

    def update_stream(self, stream_id: int, payload: dict) -> dict:
        return self._request("PUT", f"/streams/{stream_id}", json=payload)

    # справочники (только чтение)
    def list_offers(self) -> list[dict]:
        return self._request("GET", "/offers")

    def list_domains(self) -> list[dict]:
        return self._request("GET", "/domains")

    def list_groups(self) -> list[dict]:
        return self._request("GET", "/groups", params={"type": "campaigns"})

    def list_traffic_sources(self) -> list[dict]:
        return self._request("GET", "/traffic_sources")
