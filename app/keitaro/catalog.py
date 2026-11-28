import time
from collections.abc import Callable
from dataclasses import dataclass

from app.errors import ConfigError
from app.keitaro.client import KeitaroClient


@dataclass(frozen=True)
class CampaignDefaults:
    domain_id: int
    domain_name: str
    group_id: int
    group_name: str
    source_id: int
    source_name: str


class Catalog:
    """Кэш только читаемых справочников Keitaro (офферы, домены, группы, источники)."""

    def __init__(
        self,
        client: KeitaroClient,
        ttl_seconds: int = 300,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._client = client
        self._ttl = ttl_seconds
        self._clock = clock
        self._cache: dict[str, tuple[float, list[dict]]] = {}

    def _cached(self, key: str, loader: Callable[[], list[dict]]) -> list[dict]:
        entry = self._cache.get(key)
        now = self._clock()
        if entry and now - entry[0] < self._ttl:
            return entry[1]
        value = loader()
        self._cache[key] = (now, value)
        return value

    def offers(self) -> list[dict]:
        def load() -> list[dict]:
            return [
                {"id": int(o["id"]), "name": o.get("name") or f"Offer {o['id']}", "country": o.get("country") or []}
                for o in self._client.list_offers()
            ]

        return self._cached("offers", load)

    def offer(self, offer_id: int) -> dict | None:
        return next((o for o in self.offers() if o["id"] == offer_id), None)

    def search_offers(self, query: str, limit: int = 20) -> list[dict]:
        needle = query.strip().lower()
        matches = [o for o in self.offers() if not needle or needle in str(o["id"]) or needle in o["name"].lower()]
        matches.sort(key=lambda o: (str(o["id"]) != needle, o["id"]))
        return matches[:limit]

    def resolve_defaults(self, domain_id: int | None, group_name: str, source_name: str) -> CampaignDefaults:
        domains = self._cached("domains", self._client.list_domains)
        groups = self._cached("groups", self._client.list_groups)
        sources = self._cached("sources", self._client.list_traffic_sources)

        if domain_id is not None:
            domain = next((d for d in domains if d["id"] == domain_id), None)
            if domain is None:
                raise ConfigError(f"Домен с id {domain_id} не найден в Keitaro")
        else:
            domain = next((d for d in domains if d.get("state", "active") == "active"), None)
            if domain is None:
                raise ConfigError("В Keitaro нет активных доменов")

        group = _by_name(groups, group_name, "Группа")
        source = _by_name(sources, source_name, "Источник")
        return CampaignDefaults(domain["id"], domain["name"], group["id"], group["name"], source["id"], source["name"])


def _by_name(items: list[dict], name: str, label: str) -> dict:
    found = next((i for i in items if i["name"].lower() == name.lower()), None)
    if found is None:
        raise ConfigError(f"{label} {name!r} не найдена в Keitaro")
    return found
