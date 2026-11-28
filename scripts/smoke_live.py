"""Сквозной прогон на живом эмуляторе: создать кампанию, поправить потоки, удалить кампанию.

Запуск (из корня проекта, нужен .env с ключом):
    .venv/bin/python scripts/smoke_live.py --prefix test_ivanov_

Все запросы видны в разделе «Журнал» эмулятора, поэтому имя кампании начинается с вашего префикса.
Созданная кампания в конце удаляется.
"""
import argparse
import tempfile
from pathlib import Path

import app.models  # noqa: F401
from app.config import get_settings
from app.db import Base, make_engine, make_session_factory
from app.errors import ConflictError
from app.keitaro.catalog import Catalog
from app.keitaro.client import KeitaroClient
from app.services.creator import CampaignCreator
from app.services.editor import EditorService
from app.services.state import stream_dirty


def remote_offers(client: KeitaroClient, campaign_id: int) -> list[tuple[int, int]]:
    streams = client.list_campaign_streams(campaign_id)
    landing = next(s for s in streams if s.get("schema") == "landings")
    return [(o["offer_id"], o["share"]) for o in landing["offers"]]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prefix", required=True, help="префикс имени кампании, например test_ivanov_")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.keitaro_api_key:
        raise SystemExit("KEITARO_API_KEY не задан в .env")
    client = KeitaroClient(settings.api_base, settings.keitaro_api_key)
    catalog = Catalog(client, settings.catalog_ttl_seconds)
    first, extra, third = catalog.offers()[:3]

    url = f"sqlite:///{Path(tempfile.mkdtemp()) / 'smoke.db'}"
    Base.metadata.create_all(make_engine(url))
    editor = EditorService(make_session_factory(url)(), client, catalog)

    created = CampaignCreator(client, catalog, settings).create(f"{args.prefix}smoke", "AU,MX", first["id"])
    campaign_id = created["campaign"]["id"]
    print("создана кампания", campaign_id, created["campaign"]["admin_url"])
    try:
        campaign = editor.fetch_campaign(campaign_id)
        stream = next(s for s in campaign.streams if s.schema == "landings")
        print("fetch:", [(link.offer_id, link.share) for link in stream.links])
        assert [s.schema for s in campaign.streams] == ["redirect", "landings"], "ожидали 2 потока: redirect и landings"

        editor.add_offer(stream.id, extra["id"])
        assert stream_dirty(stream)
        editor.push_stream(stream.id)
        after_add = remote_offers(client, campaign_id)
        print("после add+push в Keitaro:", after_add)
        assert after_add == [(first["id"], 50), (extra["id"], 50)]

        editor.remove_offer(stream.id, extra["id"])
        editor.push_stream(stream.id)
        after_remove = remote_offers(client, campaign_id)
        print("после remove+push в Keitaro:", after_remove)
        assert after_remove == [(first["id"], 100)]

        editor.restore_offer(stream.id, extra["id"])
        assert stream_dirty(stream)
        editor.cancel_stream(stream.id)
        assert not stream_dirty(stream)

        editor.fetch_campaign(campaign_id)

        # защита Push: поток поменяли в Keitaro после загрузки, Push обязан отказаться
        editor.add_offer(stream.id, extra["id"])
        landing_id = next(s["id"] for s in client.list_campaign_streams(campaign_id) if s.get("schema") == "landings")
        client.update_stream(
            landing_id,
            {
                "offers": [
                    {"offer_id": first["id"], "share": 70, "state": "active"},
                    {"offer_id": third["id"], "share": 30, "state": "active"},
                ]
            },
        )
        try:
            editor.push_stream(stream.id)
        except ConflictError as exc:
            print("защита Push сработала:", exc)
        else:
            raise AssertionError("Push должен был отказаться: поток изменили в Keitaro")
        assert remote_offers(client, campaign_id) == [(first["id"], 70), (third["id"], 30)]
        editor.fetch_campaign(campaign_id)
        assert not stream_dirty(stream)

        print("OK: create / fetch / add / push / remove / bring back / cancel и защита Push отработали")
    finally:
        client.delete_campaign(campaign_id)
        print("кампания", campaign_id, "удалена")


if __name__ == "__main__":
    main()
