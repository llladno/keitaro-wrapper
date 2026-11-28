import pytest

from app.errors import ConflictError, NotFoundError
from app.keitaro.client import KeitaroError
from app.services.state import stream_dirty


@pytest.fixture
def seeded(fake):
    cid = fake.seed_campaign("test_demo")
    google = fake.seed_stream(cid, "Geo AU", schema="redirect", type="regular", position=1)
    offers = fake.seed_stream(
        cid,
        "Offers",
        schema="landings",
        type="default",
        position=2,
        offers=[(18001, 34), (18002, 33), (18003, 33)],
    )
    return cid, google, offers


@pytest.fixture
def stream(editor, seeded):
    """Редактируемый поток после Fetch."""
    campaign = editor.fetch_campaign(seeded[0])
    return next(s for s in campaign.streams if s.schema == "landings")


def active(stream):
    return {link.offer_id: link.share for link in stream.links if not link.removed}


def link(stream, offer_id):
    return next(l for l in stream.links if l.offer_id == offer_id)


# ---------- Fetch


def test_fetch_imports_streams_and_offers(editor, seeded):
    campaign = editor.fetch_campaign(seeded[0])
    assert campaign.name == "test_demo"
    google, offers = campaign.streams
    assert google.links == [] and google.schema == "redirect"
    assert active(offers) == {18001: 34, 18002: 33, 18003: 33}
    assert not stream_dirty(offers)
    assert link(offers, 18001).offer.name.startswith("18001")


def test_fetch_is_idempotent(editor, seeded):
    editor.fetch_campaign(seeded[0])
    campaign = editor.fetch_campaign(seeded[0])
    assert len(campaign.streams) == 2
    assert len(campaign.streams[1].links) == 3


def test_offer_removed_in_keitaro_becomes_archived_on_next_fetch(editor, stream, fake, seeded):
    fake.set_stream_offers(seeded[2], [(18001, 50), (18003, 50)])
    campaign = editor.fetch_campaign(seeded[0])
    refreshed = campaign.streams[1]
    gone = link(refreshed, 18002)
    assert gone.removed and not gone.published and gone.share == 0
    assert active(refreshed) == {18001: 50, 18003: 50}
    assert not stream_dirty(refreshed)


def test_archived_offer_can_be_brought_back_and_pushed(editor, stream, fake, seeded):
    fake.set_stream_offers(seeded[2], [(18001, 50), (18003, 50)])
    editor.fetch_campaign(seeded[0])
    outcome = editor.restore_offer(stream.id, 18002)
    assert stream_dirty(outcome.stream)
    editor.push_stream(stream.id)
    assert {oid for oid, _ in fake.stream_offers(seeded[2])} == {18001, 18002, 18003}


def test_fetch_discards_unpublished_edits(editor, stream, seeded):
    editor.add_offer(stream.id, 18004)
    campaign = editor.fetch_campaign(seeded[0])
    refreshed = campaign.streams[1]
    assert all(l.offer_id != 18004 for l in refreshed.links)
    assert not stream_dirty(refreshed)


def test_fetch_forgets_streams_deleted_in_keitaro(editor, fake, seeded):
    editor.fetch_campaign(seeded[0])
    del fake.streams[seeded[1]]
    campaign = editor.fetch_campaign(seeded[0])
    assert [s.keitaro_id for s in campaign.streams] == [seeded[2]]


def test_get_campaign_requires_prior_fetch(editor):
    with pytest.raises(NotFoundError, match="Fetch"):
        editor.get_campaign(1)


# ---------- Add / Remove / Bring back


def test_add_offer_rebalances_and_marks_dirty(editor, stream, fake, seeded):
    outcome = editor.add_offer(stream.id, 18004)
    assert active(outcome.stream) == {18001: 25, 18002: 25, 18003: 25, 18004: 25}
    assert stream_dirty(outcome.stream)
    assert fake.stream_offers(seeded[2]) == [(18001, 34), (18002, 33), (18003, 33)]  # Keitaro не тронут


def test_add_conflicts_and_not_found(editor, stream):
    with pytest.raises(ConflictError, match="уже есть"):
        editor.add_offer(stream.id, 18001)
    with pytest.raises(NotFoundError):
        editor.add_offer(stream.id, 99999)
    with pytest.raises(NotFoundError):
        editor.add_offer(424242, 18004)


def test_add_on_removed_offer_acts_as_restore(editor, stream):
    editor.remove_offer(stream.id, 18002)
    outcome = editor.add_offer(stream.id, 18002)
    assert active(outcome.stream) == {18001: 34, 18002: 33, 18003: 33}


def test_non_editable_stream_rejects_changes(editor, seeded):
    campaign = editor.fetch_campaign(seeded[0])
    google = campaign.streams[0]
    with pytest.raises(ConflictError, match="не редактируются"):
        editor.add_offer(google.id, 18001)


def test_remove_published_offer_greys_it_out_then_push_archives_it(editor, stream, fake, seeded):
    outcome = editor.remove_offer(stream.id, 18002)
    removed = link(outcome.stream, 18002)
    assert removed.removed and removed.share == 0
    assert active(outcome.stream) == {18001: 50, 18003: 50}
    assert stream_dirty(outcome.stream)

    editor.push_stream(stream.id)
    assert fake.stream_offers(seeded[2]) == [(18001, 50), (18003, 50)]
    archived = link(stream, 18002)
    assert archived.removed and not archived.published and archived.published_share is None
    assert not stream_dirty(stream)


def test_restore_after_push_brings_offer_back(editor, stream, fake, seeded):
    editor.remove_offer(stream.id, 18002)
    editor.push_stream(stream.id)
    outcome = editor.restore_offer(stream.id, 18002)
    assert active(outcome.stream) == {18001: 34, 18002: 33, 18003: 33}
    assert stream_dirty(outcome.stream)
    editor.push_stream(stream.id)
    assert fake.stream_offers(seeded[2]) == [(18001, 34), (18002, 33), (18003, 33)]


def test_removing_a_draft_deletes_the_link(editor, stream):
    editor.add_offer(stream.id, 18004)
    outcome = editor.remove_offer(stream.id, 18004)
    assert all(l.offer_id != 18004 for l in outcome.stream.links)
    assert active(outcome.stream) == {18001: 34, 18002: 33, 18003: 33}
    assert not stream_dirty(outcome.stream)


# ---------- Cancel / Push


def test_cancel_drops_drafts_and_restores_shares(editor, stream):
    editor.add_offer(stream.id, 18004)
    outcome = editor.cancel_stream(stream.id)
    assert active(outcome.stream) == {18001: 34, 18002: 33, 18003: 33}
    assert not stream_dirty(outcome.stream)
    assert all(l.offer_id != 18004 for l in outcome.stream.links)


def test_cancel_undoes_pending_removal(editor, stream):
    editor.remove_offer(stream.id, 18002)
    outcome = editor.cancel_stream(stream.id)
    assert active(outcome.stream) == {18001: 34, 18002: 33, 18003: 33}
    assert not stream_dirty(outcome.stream)


def test_push_sends_full_offer_list_and_clears_dirty(editor, stream, fake, seeded):
    editor.add_offer(stream.id, 18004)
    outcome = editor.push_stream(stream.id)
    assert fake.stream_offers(seeded[2]) == [(18001, 25), (18002, 25), (18003, 25), (18004, 25)]
    assert not stream_dirty(outcome.stream)
    assert all(l.published for l in outcome.stream.links)
    method, path, body = fake.requests[-1]
    assert (method, path) == ("PUT", f"/streams/{seeded[2]}")
    assert all(o["state"] == "active" for o in body["offers"])


def test_push_requires_changes(editor, stream):
    with pytest.raises(ConflictError, match="нет несохранённых"):
        editor.push_stream(stream.id)


def test_failed_push_leaves_state_unchanged(editor, stream, fake):
    editor.add_offer(stream.id, 18004)
    fake.fail("PUT", r"^/streams/")
    with pytest.raises(KeitaroError):
        editor.push_stream(stream.id)
    assert stream_dirty(stream)
    assert not link(stream, 18004).published


def test_push_campaign_publishes_every_dirty_stream(editor, stream, fake, seeded):
    editor.add_offer(stream.id, 18004)
    campaign = editor.push_campaign(seeded[0])
    assert len(fake.stream_offers(seeded[2])) == 4
    assert not any(stream_dirty(s) for s in campaign.streams)
    with pytest.raises(ConflictError):
        editor.push_campaign(seeded[0])


# ---------- Pin


def test_pin_keeps_share_through_rebalance(editor, stream):
    editor.pin_offer(stream.id, 18001)
    outcome = editor.add_offer(stream.id, 18004)
    assert active(outcome.stream) == {18001: 34, 18002: 22, 18003: 22, 18004: 22}
    assert link(outcome.stream, 18001).pinned


def test_unpin_rebalances(editor, stream):
    editor.pin_offer(stream.id, 18001)
    editor.add_offer(stream.id, 18004)
    outcome = editor.unpin_offer(stream.id, 18001)
    assert active(outcome.stream) == {18001: 25, 18002: 25, 18003: 25, 18004: 25}


def test_cannot_pin_the_last_free_offer(editor, stream):
    editor.pin_offer(stream.id, 18001)
    editor.pin_offer(stream.id, 18002)
    with pytest.raises(ConflictError, match="последний"):
        editor.pin_offer(stream.id, 18003)


def test_removing_down_to_pinned_only_releases_pins(editor, stream):
    editor.pin_offer(stream.id, 18001)
    editor.remove_offer(stream.id, 18002)
    outcome = editor.remove_offer(stream.id, 18003)
    assert active(outcome.stream) == {18001: 100}
    assert not link(outcome.stream, 18001).pinned
    assert outcome.notices


def test_remove_clears_pin(editor, stream):
    editor.pin_offer(stream.id, 18001)
    editor.remove_offer(stream.id, 18001)
    assert not link(stream, 18001).pinned


# ---------- защита Push от затирания правок, сделанных в Keitaro после загрузки


def test_push_is_refused_when_offer_was_added_in_keitaro_after_fetch(editor, stream, fake, seeded):
    editor.add_offer(stream.id, 18004)
    external = [(18001, 34), (18002, 33), (18003, 33), (18005, 10)]
    fake.set_stream_offers(seeded[2], external)
    with pytest.raises(ConflictError, match=r"изменили в Keitaro.*добавлены: 18005"):
        editor.push_stream(stream.id)
    assert fake.stream_offers(seeded[2]) == external  # чужая правка не затёрта
    assert not any(method == "PUT" for method, _, _ in fake.requests)
    assert stream_dirty(stream)  # черновик остался на месте


def test_conflict_message_lists_removed_and_changed_offers(editor, stream, fake, seeded):
    editor.add_offer(stream.id, 18004)
    fake.set_stream_offers(seeded[2], [(18001, 50), (18003, 50)])
    with pytest.raises(ConflictError) as exc:
        editor.push_stream(stream.id)
    assert "удалены: 18002" in str(exc.value)
    assert "доли изменены: 18001, 18003" in str(exc.value)


def test_push_works_after_refetch_when_keitaro_changed(editor, stream, fake, seeded):
    fake.set_stream_offers(seeded[2], [(18001, 50), (18002, 50)])
    editor.fetch_campaign(seeded[0])  # забираем чужие правки
    editor.add_offer(stream.id, 18004)
    editor.push_stream(stream.id)
    assert fake.stream_offers(seeded[2]) == [(18001, 34), (18002, 33), (18004, 33)]


def test_push_is_refused_when_stream_was_deleted_in_keitaro(editor, stream, fake, seeded):
    editor.add_offer(stream.id, 18004)
    del fake.streams[seeded[2]]
    with pytest.raises(ConflictError, match="удалён в Keitaro"):
        editor.push_stream(stream.id)


def test_push_campaign_checks_every_stream_before_writing(editor, fake, seeded):
    second = fake.seed_stream(seeded[0], "More offers", position=3, offers=[(18004, 100)])
    campaign = editor.fetch_campaign(seeded[0])
    first_stream, second_stream = campaign.streams[1], campaign.streams[2]
    editor.add_offer(first_stream.id, 18005)
    editor.add_offer(second_stream.id, 18001)
    fake.set_stream_offers(second, [(18004, 60), (18002, 40)])  # чужая правка во втором потоке
    with pytest.raises(ConflictError, match="More offers"):
        editor.push_campaign(seeded[0])
    assert not any(method == "PUT" for method, _, _ in fake.requests)  # не ушёл и первый поток
    assert fake.stream_offers(seeded[2]) == [(18001, 34), (18002, 33), (18003, 33)]
    assert stream_dirty(first_stream)
