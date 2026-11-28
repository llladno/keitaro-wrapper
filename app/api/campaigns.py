from fastapi import APIRouter, Depends

from app.config import Settings
from app.deps import get_creator, get_editor, get_settings
from app.schemas import CampaignState, CreateCampaignRequest, CreateCampaignResponse
from app.services.creator import CampaignCreator
from app.services.editor import EditorService
from app.services.state import campaign_state

router = APIRouter(prefix="/api/campaigns")


@router.post("", status_code=201)
def create_campaign(
    body: CreateCampaignRequest, creator: CampaignCreator = Depends(get_creator)
) -> CreateCampaignResponse:
    return CreateCampaignResponse(**creator.create(body.name, body.geo, body.offer_id))


@router.get("/{keitaro_id}")
def get_campaign(
    keitaro_id: int, editor: EditorService = Depends(get_editor), settings: Settings = Depends(get_settings)
) -> CampaignState:
    return campaign_state(editor.get_campaign(keitaro_id), settings.admin_url)


@router.post("/{keitaro_id}/fetch")
def fetch_campaign(
    keitaro_id: int, editor: EditorService = Depends(get_editor), settings: Settings = Depends(get_settings)
) -> CampaignState:
    return campaign_state(editor.fetch_campaign(keitaro_id), settings.admin_url)


@router.post("/{keitaro_id}/push")
def push_campaign(
    keitaro_id: int, editor: EditorService = Depends(get_editor), settings: Settings = Depends(get_settings)
) -> CampaignState:
    return campaign_state(editor.push_campaign(keitaro_id), settings.admin_url)
