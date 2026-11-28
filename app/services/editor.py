from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ConflictError, NotFoundError
from app.keitaro.catalog import Catalog
from app.keitaro.client import KeitaroClient, KeitaroError
from app.models import Campaign, Offer, Stream, StreamOffer
from app.services.state import EDITABLE_SCHEMA, stream_dirty
from app.services.weights import WeightItem, rebalance


@dataclass
class Outcome:
    stream: Stream
    notices: list[str] = field(default_factory=list)


class EditorService:
    """Правки потоков кампании локально, публикация в Keitaro только по Push.

    Состояние привязки оффера к потоку (см. models.StreamOffer):
    removed/published описывают, что в обёртке и что сейчас в Keitaro.
    """

    def __init__(self, session: Session, client: KeitaroClient, catalog: Catalog):
        self._db = session
        self._client = client
        self._catalog = catalog

    # ---------- чтение / синхронизация
    def get_campaign(self, keitaro_id: int) -> Campaign:
        campaign = self._db.scalar(select(Campaign).where(Campaign.keitaro_id == keitaro_id))
        if campaign is None:
            raise NotFoundError("Кампания ещё не загружена, нажмите Fetch streams")
        return campaign

    def fetch_campaign(self, keitaro_id: int) -> Campaign:
        """Приводит локальную БД к состоянию Keitaro, несохранённые правки сбрасываются."""
        remote_campaign = self._client.get_campaign(keitaro_id)
        remote_streams = self._client.list_campaign_streams(keitaro_id)

        campaign = self._db.scalar(select(Campaign).where(Campaign.keitaro_id == keitaro_id))
        if campaign is None:
            campaign = Campaign(keitaro_id=keitaro_id, name="")
            self._db.add(campaign)
        campaign.name = remote_campaign.get("name") or f"Campaign {keitaro_id}"
        campaign.alias = remote_campaign.get("alias")
        campaign.fetched_at = datetime.now(timezone.utc)

        existing = {s.keitaro_id: s for s in campaign.streams}
        seen: set[int] = set()
        for remote in sorted(remote_streams, key=lambda s: (s.get("position") or 0, s["id"])):
            stream = existing.get(remote["id"])
            if stream is None:
                stream = Stream(keitaro_id=remote["id"], name="")
                campaign.streams.append(stream)
            stream.name = remote.get("name") or f"Stream {remote['id']}"
            stream.type = remote.get("type") or "regular"
            stream.schema = remote.get("schema") or ""
            stream.position = remote.get("position") or 0
            self._sync_links(stream, remote.get("offers") or [])
            seen.add(remote["id"])
        for keitaro_stream_id, stream in existing.items():
            if keitaro_stream_id not in seen:
                campaign.streams.remove(stream)

        self._db.commit()
        return campaign

    def _sync_links(self, stream: Stream, remote_offers: list[dict]) -> None:
        remote = {int(o["offer_id"]): o for o in remote_offers}
        known = {link.offer_id: link for link in stream.links}
        for offer_id, remote_offer in remote.items():
            link = known.get(offer_id)
            if link is None:
                link = StreamOffer(offer=self._ensure_offer(offer_id))
                stream.links.append(link)
            link.removed = False
            link.published = True
            link.share = link.published_share = int(remote_offer.get("share") or 0)
        for offer_id, link in known.items():
            if offer_id in remote:
                continue
            if link.published:  # был в Keitaro и пропал: уходит в архив (серый, 0%)
                link.removed, link.published = True, False
                link.published_share, link.share, link.pinned = None, 0, False
            elif not link.removed:  # несохранённый черновик
                stream.links.remove(link)

    def _ensure_offer(self, offer_id: int) -> Offer:
        info = self._catalog.offer(offer_id)
        offer = self._db.get(Offer, offer_id)
        if offer is None:
            offer = Offer(id=offer_id, name=f"Offer {offer_id}", country=[])
            self._db.add(offer)
        if info:
            offer.name, offer.country = info["name"], list(info["country"])
        return offer

    # ---------- операции над потоком
    def add_offer(self, stream_id: int, offer_id: int) -> Outcome:
        stream = self._editable_stream(stream_id)
        if self._catalog.offer(offer_id) is None:
            raise NotFoundError(f"Оффер {offer_id} не найден в Keitaro")
        link = self._find(stream, offer_id)
        if link is not None and not link.removed:
            raise ConflictError("Оффер уже есть в потоке")
        if link is None:
            stream.links.append(StreamOffer(offer=self._ensure_offer(offer_id), share=0))
        else:
            link.removed, link.share, link.pinned = False, 0, False
        return self._finish(stream)

    def remove_offer(self, stream_id: int, offer_id: int) -> Outcome:
        stream = self._editable_stream(stream_id)
        link = self._require_link(stream, offer_id)
        if link.removed:
            raise ConflictError("Оффер уже удалён из потока")
        if link.published:
            link.removed, link.share, link.pinned = True, 0, False
        else:  # в Keitaro его не было, просто убираем черновик
            stream.links.remove(link)
        return self._finish(stream)

    def restore_offer(self, stream_id: int, offer_id: int) -> Outcome:
        stream = self._editable_stream(stream_id)
        link = self._require_link(stream, offer_id)
        if not link.removed:
            raise ConflictError("Оффер и так активен")
        link.removed, link.share, link.pinned = False, 0, False
        return self._finish(stream)

    def pin_offer(self, stream_id: int, offer_id: int) -> Outcome:
        stream = self._editable_stream(stream_id)
        link = self._require_link(stream, offer_id)
        if link.removed or link.pinned:
            raise ConflictError("Закрепить можно только активный незакреплённый оффер")
        others = [l for l in stream.links if not l.removed and not l.pinned and l is not link]
        if not others:
            raise ConflictError("Нельзя закрепить последний незакреплённый оффер потока")
        link.pinned = True
        self._db.commit()
        return Outcome(stream)

    def unpin_offer(self, stream_id: int, offer_id: int) -> Outcome:
        stream = self._editable_stream(stream_id)
        link = self._require_link(stream, offer_id)
        if link.removed or not link.pinned:
            raise ConflictError("Оффер не закреплён")
        link.pinned = False
        return self._finish(stream)

    def cancel_stream(self, stream_id: int) -> Outcome:
        """Откат к снимку Keitaro: черновики исчезают, удалённые возвращаются, доли как были."""
        stream = self._stream(stream_id)
        for link in list(stream.links):
            if link.removed:
                if link.published:
                    link.removed, link.share = False, link.published_share or 0
            elif not link.published:
                stream.links.remove(link)
            else:
                link.share = link.published_share or 0
        self._db.commit()
        return Outcome(stream)

    def push_stream(self, stream_id: int) -> Outcome:
        stream = self._stream(stream_id)
        if not stream_dirty(stream):
            raise ConflictError("В потоке нет несохранённых изменений")
        self._ensure_in_sync(stream)
        self._publish(stream)
        return Outcome(stream)

    def push_campaign(self, keitaro_id: int) -> Campaign:
        campaign = self.get_campaign(keitaro_id)
        dirty = [s for s in campaign.streams if stream_dirty(s)]
        if not dirty:
            raise ConflictError("Нет несохранённых изменений")
        for stream in dirty:  # сначала сверяем все потоки: при конфликте не уйдёт ни один
            self._ensure_in_sync(stream)
        for stream in dirty:
            self._publish(stream)
        return campaign

    def _ensure_in_sync(self, stream: Stream) -> None:
        """PUT заменяет офферы потока целиком, поэтому перед записью сверяем Keitaro с последней загрузкой.

        Иначе правки, сделанные в Keitaro после Fetch, были бы молча затёрты.
        """
        try:
            remote = self._client.get_stream(stream.keitaro_id)
        except KeitaroError as exc:
            if exc.status_code == 404:
                raise ConflictError(f"Поток «{stream.name}» удалён в Keitaro. Нажмите «Загрузить потоки».") from exc
            raise
        actual = {int(o["offer_id"]): int(o.get("share") or 0) for o in remote.get("offers") or []}
        known = {link.offer_id: link.published_share or 0 for link in stream.links if link.published}
        if actual == known:
            return

        added = sorted(set(actual) - set(known))
        removed = sorted(set(known) - set(actual))
        changed = sorted(offer_id for offer_id in set(actual) & set(known) if actual[offer_id] != known[offer_id])
        parts = []
        if added:
            parts.append(f"добавлены: {', '.join(map(str, added))}")
        if removed:
            parts.append(f"удалены: {', '.join(map(str, removed))}")
        if changed:
            parts.append(f"доли изменены: {', '.join(map(str, changed))}")
        raise ConflictError(
            f"Поток «{stream.name}» изменили в Keitaro после загрузки ({'; '.join(parts)}). "
            "Нажмите «Загрузить потоки»: правки в обёртке сбросятся, и их можно сделать заново."
        )

    def _publish(self, stream: Stream) -> None:
        self._db.flush()
        active = sorted((l for l in stream.links if not l.removed), key=lambda l: l.id)
        # пока API не ответил, БД не меняем
        self._client.update_stream(
            stream.keitaro_id,
            {"offers": [{"offer_id": l.offer_id, "share": l.share, "state": "active"} for l in active]},
        )
        for link in stream.links:
            if link.removed:
                link.published, link.published_share = False, None
            else:
                link.published, link.published_share = True, link.share
        self._db.commit()

    # ---------- внутреннее
    def _stream(self, stream_id: int) -> Stream:
        stream = self._db.get(Stream, stream_id)
        if stream is None:
            raise NotFoundError("Поток не найден")
        return stream

    def _editable_stream(self, stream_id: int) -> Stream:
        stream = self._stream(stream_id)
        if stream.schema != EDITABLE_SCHEMA:
            raise ConflictError("Офферы этого потока не редактируются")
        return stream

    @staticmethod
    def _find(stream: Stream, offer_id: int) -> StreamOffer | None:
        return next((l for l in stream.links if l.offer_id == offer_id), None)

    def _require_link(self, stream: Stream, offer_id: int) -> StreamOffer:
        link = self._find(stream, offer_id)
        if link is None:
            raise NotFoundError(f"Оффер {offer_id} не привязан к потоку")
        return link

    def _finish(self, stream: Stream) -> Outcome:
        notices = self._rebalance(stream)
        self._db.commit()
        return Outcome(stream, notices)

    def _rebalance(self, stream: Stream) -> list[str]:
        self._db.flush()  # у новых привязок появляются id: по ним стабильный порядок
        active = sorted((l for l in stream.links if not l.removed), key=lambda l: l.id)
        result = rebalance([WeightItem(l.id, l.share, l.pinned) for l in active])
        for link in active:
            link.share = result.shares[link.id]
            link.pinned = result.pins[link.id]
        if result.pins_released:
            return ["Все офферы потока были закреплены: закрепления сняты, доли выровнены"]
        return []
