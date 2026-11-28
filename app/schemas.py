from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


# ---------- состояние редактора
class OfferInStream(BaseModel):
    offer_id: int
    name: str
    country: list[str]
    share: int
    pinned: bool
    removed: bool
    pending: Literal["added", "removed", "changed"] | None = None
    published_share: int | None = None


class StreamState(BaseModel):
    id: int
    keitaro_id: int
    name: str
    type: str
    stream_schema: str = Field(serialization_alias="schema")
    position: int
    editable: bool
    dirty: bool
    total: int
    offers: list[OfferInStream]
    notices: list[str] = []


class CampaignInfo(BaseModel):
    id: int
    keitaro_id: int
    name: str
    alias: str | None = None
    fetched_at: datetime | None = None
    admin_url: str


class CampaignState(BaseModel):
    campaign: CampaignInfo
    streams: list[StreamState]
    dirty: bool


# ---------- каталог и создаватор
class OfferInfo(BaseModel):
    id: int
    name: str
    country: list[str]


class RemoteCampaign(BaseModel):
    id: int
    name: str
    alias: str | None = None
    state: str | None = None


class CreateCampaignRequest(BaseModel):
    name: str
    geo: str | list[str]
    offer_id: int


class AddOfferRequest(BaseModel):
    offer_id: int


class CreatedStream(BaseModel):
    id: int
    name: str


class CreatedCampaign(BaseModel):
    id: int
    name: str
    alias: str | None = None
    admin_url: str


class CreateCampaignResponse(BaseModel):
    campaign: CreatedCampaign
    streams: list[CreatedStream]


class DefaultsInfo(BaseModel):
    domain: str
    group: str
    source: str


class MetaResponse(BaseModel):
    admin_url: str
    configured: bool
    defaults: DefaultsInfo | None = None
