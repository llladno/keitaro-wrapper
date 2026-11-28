import pytest

from app.errors import NotFoundError, ValidationFailed
from app.keitaro.client import KeitaroError
from app.services.creator import parse_geo


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("AU,MX", ["AU", "MX"]),
        ("au mx;ro", ["AU", "MX", "RO"]),
        ("AU, au", ["AU"]),
        (["au", "mx,ro"], ["AU", "MX", "RO"]),
    ],
)
def test_parse_geo(raw, expected):
    assert parse_geo(raw) == expected


@pytest.mark.parametrize("raw", ["", "  ,; ", "A1", "AUS", ["x"]])
def test_parse_geo_rejects_bad_input(raw):
    with pytest.raises(ValidationFailed):
        parse_geo(raw)


def test_creates_campaign_with_two_streams(fake, creator):
    result = creator.create("test_ivanov_demo", "au, mx", 18001)

    campaign = fake.campaigns[result["campaign"]["id"]]
    assert campaign["name"] == "test_ivanov_demo"
    assert campaign["alias"] == "abc123"
    assert (campaign["domain_id"], campaign["group_id"], campaign["traffic_source_id"]) == (1813, 10332, 836)

    geo, offers = sorted(fake.streams.values(), key=lambda s: s["position"])
    assert (geo["type"], geo["schema"], geo["action_type"]) == ("regular", "redirect", "http")
    assert geo["action_payload"] == "https://google.com"
    assert geo["filters"] == [{"name": "country", "mode": "accept", "payload": ["AU", "MX"]}]
    assert (offers["type"], offers["schema"]) == ("default", "landings")
    assert fake.stream_offers(offers["id"]) == [(18001, 100)]

    assert result["campaign"]["admin_url"] == f"https://kt.test/admin/#!/campaign.editor/{campaign['id']}"
    assert [s["id"] for s in result["streams"]] == [geo["id"], offers["id"]]


def test_rolls_back_campaign_when_second_stream_fails(fake, creator):
    fake.fail("POST", r"^/streams$", skip=1)
    with pytest.raises(KeitaroError, match="Кампания удалена"):
        creator.create("test_x", "AU", 18001)
    assert fake.campaigns == {} and fake.streams == {}


def test_rolls_back_when_first_stream_fails(fake, creator):
    fake.fail("POST", r"^/streams$")
    with pytest.raises(KeitaroError):
        creator.create("test_x", "AU", 18001)
    assert fake.campaigns == {}


def test_reports_when_rollback_itself_fails(fake, creator):
    fake.fail("POST", r"^/streams$")
    fake.fail("DELETE", r"^/campaigns/")
    with pytest.raises(KeitaroError, match="НЕ удалена"):
        creator.create("test_x", "AU", 18001)


def test_unknown_offer_creates_nothing(fake, creator):
    with pytest.raises(NotFoundError):
        creator.create("test_x", "AU", 99999)
    assert fake.campaigns == {}


@pytest.mark.parametrize("name", ["", "   ", "x" * 256])
def test_rejects_bad_name(creator, name):
    with pytest.raises(ValidationFailed):
        creator.create(name, "AU", 18001)
