import random
import re
import string
from collections.abc import Callable

from app.config import Settings
from app.errors import NotFoundError, ValidationFailed
from app.keitaro.catalog import Catalog
from app.keitaro.client import KeitaroClient, KeitaroError

GOOGLE_URL = "https://google.com"
_SPLIT = re.compile(r"[,;\s]+")
_CODE = re.compile(r"^[A-Z]{2}$")


def parse_geo(raw: str | list[str]) -> list[str]:
    """Разбирает `MX,AU ro` в ['MX', 'AU', 'RO'], проверяя двухбуквенные коды."""
    chunks = [raw] if isinstance(raw, str) else list(raw)
    codes: list[str] = []
    for chunk in chunks:
        for part in _SPLIT.split(chunk):
            code = part.strip().upper()
            if not code:
                continue
            if not _CODE.match(code):
                raise ValidationFailed(f"Некорректный гео-код: {part!r}. Нужны двухбуквенные коды, например MX,AU,RO")
            if code not in codes:
                codes.append(code)
    if not codes:
        raise ValidationFailed("Укажите хотя бы один гео-код, например MX,AU,RO")
    return codes


def random_alias() -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=6))


class CampaignCreator:
    """Создаёт кампанию с двумя потоками: страна → Google и всё остальное → оффер."""

    def __init__(
        self,
        client: KeitaroClient,
        catalog: Catalog,
        settings: Settings,
        alias_factory: Callable[[], str] = random_alias,
    ):
        self._client = client
        self._catalog = catalog
        self._settings = settings
        self._alias_factory = alias_factory

    def create(self, name: str, geo: str | list[str], offer_id: int) -> dict:
        name = name.strip()
        if not name or len(name) > 255:
            raise ValidationFailed("Название кампании: от 1 до 255 символов")
        codes = parse_geo(geo)
        if self._catalog.offer(offer_id) is None:
            raise NotFoundError(f"Оффер {offer_id} не найден в Keitaro")
        defaults = self._catalog.resolve_defaults(
            self._settings.default_domain_id, self._settings.default_group_name, self._settings.default_source_name
        )

        campaign = self._client.create_campaign(
            {
                "name": name,
                "alias": self._alias_factory(),
                "type": "position",
                "state": "active",
                "domain_id": defaults.domain_id,
                "group_id": defaults.group_id,
                "traffic_source_id": defaults.source_id,
            }
        )
        try:
            geo_stream = self._client.create_stream(
                {
                    "campaign_id": campaign["id"],
                    "name": f"Geo {','.join(codes)}",
                    "type": "regular",
                    "schema": "redirect",
                    "action_type": "http",
                    "action_payload": GOOGLE_URL,
                    "position": 1,
                    "state": "active",
                    "filters": [{"name": "country", "mode": "accept", "payload": codes}],
                }
            )
            offer_stream = self._client.create_stream(
                {
                    "campaign_id": campaign["id"],
                    "name": "Offers",
                    "type": "default",
                    "schema": "landings",
                    "position": 2,
                    "state": "active",
                    "offers": [{"offer_id": offer_id, "share": 100, "state": "active"}],
                }
            )
        except KeitaroError as exc:
            note = "Кампания удалена" if self._rollback(campaign["id"]) else "Кампания НЕ удалена, удалите её вручную"
            raise KeitaroError(f"{exc}. {note}", exc.status_code, exc.body) from exc

        return {
            "campaign": {
                "id": campaign["id"],
                "name": campaign.get("name", name),
                "alias": campaign.get("alias"),
                "admin_url": f"{self._settings.admin_url}#!/campaign.editor/{campaign['id']}",
            },
            "streams": [
                {"id": geo_stream["id"], "name": geo_stream.get("name", "")},
                {"id": offer_stream["id"], "name": offer_stream.get("name", "")},
            ],
        }

    def _rollback(self, campaign_id: int) -> bool:
        try:
            self._client.delete_campaign(campaign_id)
            return True
        except KeitaroError:
            return False
