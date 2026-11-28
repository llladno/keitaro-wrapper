from collections.abc import Iterable

from app.models import Campaign, Stream, StreamOffer
from app.schemas import CampaignInfo, CampaignState, OfferInStream, StreamState

EDITABLE_SCHEMA = "landings"


def link_pending(link: StreamOffer) -> str | None:
    """Чем привязка отличается от опубликованного в Keitaro: added / removed / changed."""
    if link.removed:
        return "removed" if link.published else None
    if not link.published:
        return "added"
    if link.share != link.published_share:
        return "changed"
    return None


def stream_dirty(stream: Stream) -> bool:
    return any(link_pending(link) for link in stream.links)


def stream_state(stream: Stream, notices: Iterable[str] = ()) -> StreamState:
    # активные по порядку добавления, удалённые (серые) в конце
    links = sorted(stream.links, key=lambda link: (link.removed, link.id or 0))
    return StreamState(
        id=stream.id,
        keitaro_id=stream.keitaro_id,
        name=stream.name,
        type=stream.type,
        stream_schema=stream.schema,
        position=stream.position,
        editable=stream.schema == EDITABLE_SCHEMA,
        dirty=stream_dirty(stream),
        total=sum(link.share for link in links if not link.removed),
        offers=[
            OfferInStream(
                offer_id=link.offer_id,
                name=link.offer.name,
                country=list(link.offer.country or []),
                share=link.share,
                pinned=link.pinned,
                removed=link.removed,
                pending=link_pending(link),
                published_share=link.published_share,
            )
            for link in links
        ],
        notices=list(notices),
    )


def campaign_state(campaign: Campaign, admin_url: str) -> CampaignState:
    streams = [stream_state(s) for s in campaign.streams]
    return CampaignState(
        campaign=CampaignInfo(
            id=campaign.id,
            keitaro_id=campaign.keitaro_id,
            name=campaign.name,
            alias=campaign.alias,
            fetched_at=campaign.fetched_at,
            admin_url=f"{admin_url}#!/campaign.editor/{campaign.keitaro_id}",
        ),
        streams=streams,
        dirty=any(s.dirty for s in streams),
    )
