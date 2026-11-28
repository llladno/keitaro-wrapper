import httpx
import pytest

from app.keitaro.client import KeitaroClient, KeitaroError


def test_sends_api_key_and_parses_json(fake, client):
    fake.seed_campaign("alpha")
    assert client.list_campaigns()[0]["name"] == "alpha"
    assert fake.api_key_seen == {"secret"}


def test_non_2xx_becomes_keitaro_error(fake, client):
    fake.fail("GET", r"^/offers$", status=500)
    with pytest.raises(KeitaroError) as exc:
        client.list_offers()
    assert exc.value.status_code == 500
    assert "injected failure" in exc.value.body


def test_network_failure_becomes_keitaro_error():
    def boom(request):
        raise httpx.ConnectError("down")

    client = KeitaroClient("https://kt.test/admin_api/v1", "k", transport=httpx.MockTransport(boom))
    with pytest.raises(KeitaroError) as exc:
        client.list_offers()
    assert exc.value.status_code is None


def test_update_stream_sends_put_with_payload(fake, client):
    cid = fake.seed_campaign()
    sid = fake.seed_stream(cid, "Offers", offers=[(18001, 100)])
    client.update_stream(sid, {"offers": [{"offer_id": 18002, "share": 100, "state": "active"}]})
    assert fake.stream_offers(sid) == [(18002, 100)]
