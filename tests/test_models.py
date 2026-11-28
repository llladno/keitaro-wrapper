import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Campaign, Offer, Stream, StreamOffer


def make_tree(session):
    campaign = Campaign(keitaro_id=1, name="c")
    stream = Stream(keitaro_id=10, name="s", type="default", schema="landings", position=2)
    offer = Offer(id=18001, name="o", country=["CL"])
    stream.links.append(StreamOffer(offer=offer, share=100))
    campaign.streams.append(stream)
    session.add(campaign)
    session.commit()
    return campaign


def test_defaults_and_relations(session):
    campaign = make_tree(session)
    link = campaign.streams[0].links[0]
    assert (link.pinned, link.removed, link.published, link.published_share) == (False, False, False, None)
    assert link.offer.country == ["CL"]


def test_deleting_campaign_cascades(session):
    campaign = make_tree(session)
    session.delete(campaign)
    session.commit()
    assert session.query(Stream).count() == 0
    assert session.query(StreamOffer).count() == 0
    assert session.query(Offer).count() == 1  # кэш офферов остаётся


def test_link_is_unique_per_stream_and_offer(session):
    campaign = make_tree(session)
    stream = campaign.streams[0]
    stream.links.append(StreamOffer(offer_id=18001, share=0))
    with pytest.raises(IntegrityError):
        session.commit()
