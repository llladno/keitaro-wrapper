from fastapi import APIRouter, Depends, Query, Request

from app.config import Settings
from app.deps import get_catalog, get_client, get_settings
from app.keitaro.catalog import Catalog
from app.keitaro.client import KeitaroClient
from app.schemas import DefaultsInfo, MetaResponse, OfferInfo, RemoteCampaign

router = APIRouter(prefix="/api")


@router.get("/meta")
def meta(request: Request, settings: Settings = Depends(get_settings)) -> MetaResponse:
    catalog: Catalog | None = request.app.state.catalog
    if catalog is None:
        return MetaResponse(admin_url=settings.admin_url, configured=False)
    defaults = catalog.resolve_defaults(
        settings.default_domain_id, settings.default_group_name, settings.default_source_name
    )
    return MetaResponse(
        admin_url=settings.admin_url,
        configured=True,
        defaults=DefaultsInfo(domain=defaults.domain_name, group=defaults.group_name, source=defaults.source_name),
    )


@router.get("/offers")
def search_offers(
    q: str = "", limit: int = Query(20, ge=1, le=100), catalog: Catalog = Depends(get_catalog)
) -> list[OfferInfo]:
    return [OfferInfo(**o) for o in catalog.search_offers(q, limit)]


@router.get("/campaigns")
def list_campaigns(client: KeitaroClient = Depends(get_client)) -> list[RemoteCampaign]:
    return [
        RemoteCampaign(id=c["id"], name=c.get("name") or "", alias=c.get("alias"), state=c.get("state"))
        for c in client.list_campaigns()
    ]
