from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.config import Settings
from app.errors import ConfigError
from app.keitaro.catalog import Catalog
from app.keitaro.client import KeitaroClient
from app.services.creator import CampaignCreator
from app.services.editor import EditorService


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_client(request: Request) -> KeitaroClient:
    client = request.app.state.client
    if client is None:
        raise ConfigError("KEITARO_API_KEY не задан: добавьте ключ в .env и перезапустите сервер")
    return client


def get_catalog(request: Request, _client: KeitaroClient = Depends(get_client)) -> Catalog:
    return request.app.state.catalog


def get_db(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def get_editor(
    db: Session = Depends(get_db),
    client: KeitaroClient = Depends(get_client),
    catalog: Catalog = Depends(get_catalog),
) -> EditorService:
    return EditorService(db, client, catalog)


def get_creator(
    client: KeitaroClient = Depends(get_client),
    catalog: Catalog = Depends(get_catalog),
    settings: Settings = Depends(get_settings),
) -> CampaignCreator:
    return CampaignCreator(client, catalog, settings)
