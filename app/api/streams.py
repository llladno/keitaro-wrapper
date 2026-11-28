from fastapi import APIRouter, Depends

from app.deps import get_editor
from app.schemas import AddOfferRequest, StreamState
from app.services.editor import EditorService, Outcome
from app.services.state import stream_state

router = APIRouter(prefix="/api/streams")


def _render(outcome: Outcome) -> StreamState:
    return stream_state(outcome.stream, outcome.notices)


@router.post("/{stream_id}/offers")
def add_offer(stream_id: int, body: AddOfferRequest, editor: EditorService = Depends(get_editor)) -> StreamState:
    return _render(editor.add_offer(stream_id, body.offer_id))


@router.delete("/{stream_id}/offers/{offer_id}")
def remove_offer(stream_id: int, offer_id: int, editor: EditorService = Depends(get_editor)) -> StreamState:
    return _render(editor.remove_offer(stream_id, offer_id))


@router.post("/{stream_id}/offers/{offer_id}/restore")
def restore_offer(stream_id: int, offer_id: int, editor: EditorService = Depends(get_editor)) -> StreamState:
    return _render(editor.restore_offer(stream_id, offer_id))


@router.post("/{stream_id}/offers/{offer_id}/pin")
def pin_offer(stream_id: int, offer_id: int, editor: EditorService = Depends(get_editor)) -> StreamState:
    return _render(editor.pin_offer(stream_id, offer_id))


@router.delete("/{stream_id}/offers/{offer_id}/pin")
def unpin_offer(stream_id: int, offer_id: int, editor: EditorService = Depends(get_editor)) -> StreamState:
    return _render(editor.unpin_offer(stream_id, offer_id))


@router.post("/{stream_id}/cancel")
def cancel_stream(stream_id: int, editor: EditorService = Depends(get_editor)) -> StreamState:
    return _render(editor.cancel_stream(stream_id))


@router.post("/{stream_id}/push")
def push_stream(stream_id: int, editor: EditorService = Depends(get_editor)) -> StreamState:
    return _render(editor.push_stream(stream_id))
