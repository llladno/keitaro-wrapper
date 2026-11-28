import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def api(client, session_factory, settings):
    return TestClient(create_app(client=client, session_factory=session_factory, settings=settings))


@pytest.fixture
def campaign_id(fake):
    cid = fake.seed_campaign("test_demo")
    fake.seed_stream(cid, "Geo AU", schema="redirect", type="regular", position=1)
    fake.seed_stream(cid, "Offers", position=2, offers=[(18001, 34), (18002, 33), (18003, 33)])
    return cid


def landing(state):
    return next(s for s in state["streams"] if s["schema"] == "landings")


def test_healthz(api):
    assert api.get("/healthz").json() == {"status": "ok"}


def test_index_page_is_served(api):
    response = api.get("/")
    assert response.status_code == 200
    assert "Keitaro" in response.text
    assert api.get("/app.js").status_code == 200
    assert api.get("/style.css").status_code == 200


def test_static_files_are_always_revalidated(api):
    for path in ("/", "/app.js", "/style.css"):
        assert api.get(path).headers["cache-control"] == "no-cache"


def test_meta_reports_resolved_defaults(api):
    body = api.get("/api/meta").json()
    assert body["configured"] is True
    assert body["defaults"] == {"domain": "kt-emulator.test", "group": "FORTESTS", "source": "FORTESTS"}


def test_search_offers(api):
    body = api.get("/api/offers", params={"q": "slimora"}).json()
    assert body == [{"id": 18003, "name": "18003 Slimora [DIET-CO]", "country": ["CO"]}]


def test_list_campaigns_comes_from_keitaro(api, campaign_id):
    assert [c["id"] for c in api.get("/api/campaigns").json()] == [campaign_id]


def test_create_campaign(api, fake):
    response = api.post("/api/campaigns", json={"name": "test_x_demo", "geo": "AU,MX", "offer_id": 18001})
    assert response.status_code == 201
    body = response.json()
    assert body["campaign"]["name"] == "test_x_demo"
    assert len(body["streams"]) == 2
    assert len(fake.streams) == 2


def test_create_campaign_accepts_geo_as_list(api, fake):
    """Интерфейс шлёт выбранные страны массивом."""
    response = api.post("/api/campaigns", json={"name": "test_x_list", "geo": ["AU", "MX", "RO"], "offer_id": 18001})
    assert response.status_code == 201
    geo_stream = min(fake.streams.values(), key=lambda s: s["position"])
    assert geo_stream["filters"][0]["payload"] == ["AU", "MX", "RO"]


def test_create_campaign_validation_error(api):
    response = api.post("/api/campaigns", json={"name": "x", "geo": "AUS", "offer_id": 18001})
    assert response.status_code == 422
    assert "гео-код" in response.json()["detail"]


def test_fetch_then_edit_flow(api, campaign_id, fake):
    state = api.post(f"/api/campaigns/{campaign_id}/fetch").json()
    stream = landing(state)
    assert stream["editable"] and not stream["dirty"] and stream["total"] == 100
    assert state["dirty"] is False

    added = api.post(f"/api/streams/{stream['id']}/offers", json={"offer_id": 18004}).json()
    assert added["dirty"] and [o["share"] for o in added["offers"]] == [25, 25, 25, 25]
    assert added["offers"][-1]["pending"] == "added"

    pushed = api.post(f"/api/streams/{stream['id']}/push").json()
    assert not pushed["dirty"]
    assert len(fake.stream_offers(stream["keitaro_id"])) == 4

    removed = api.delete(f"/api/streams/{stream['id']}/offers/18002").json()
    gone = next(o for o in removed["offers"] if o["offer_id"] == 18002)
    assert gone["removed"] and gone["share"] == 0 and removed["offers"][-1]["offer_id"] == 18002

    cancelled = api.post(f"/api/streams/{stream['id']}/cancel").json()
    assert not cancelled["dirty"]

    pinned = api.post(f"/api/streams/{stream['id']}/offers/18001/pin").json()
    assert next(o for o in pinned["offers"] if o["offer_id"] == 18001)["pinned"]
    unpinned = api.delete(f"/api/streams/{stream['id']}/offers/18001/pin").json()
    assert not next(o for o in unpinned["offers"] if o["offer_id"] == 18001)["pinned"]

    assert api.get(f"/api/campaigns/{campaign_id}").json()["campaign"]["name"] == "test_demo"


def test_push_all(api, campaign_id):
    stream = landing(api.post(f"/api/campaigns/{campaign_id}/fetch").json())
    api.post(f"/api/streams/{stream['id']}/offers", json={"offer_id": 18004})
    assert api.post(f"/api/campaigns/{campaign_id}/push").json()["dirty"] is False
    assert api.post(f"/api/campaigns/{campaign_id}/push").status_code == 409


def test_push_conflict_when_keitaro_changed_after_fetch(api, campaign_id, fake):
    stream = landing(api.post(f"/api/campaigns/{campaign_id}/fetch").json())
    api.post(f"/api/streams/{stream['id']}/offers", json={"offer_id": 18004})
    fake.set_stream_offers(stream["keitaro_id"], [(18001, 100)])  # кто-то поправил поток в Keitaro
    response = api.post(f"/api/streams/{stream['id']}/push")
    assert response.status_code == 409
    assert "изменили в Keitaro" in response.json()["detail"]
    assert fake.stream_offers(stream["keitaro_id"]) == [(18001, 100)]


def test_error_mapping(api, campaign_id):
    assert api.get("/api/campaigns/999").status_code == 404
    assert api.post("/api/streams/999/cancel").status_code == 404
    stream = landing(api.post(f"/api/campaigns/{campaign_id}/fetch").json())
    assert api.post(f"/api/streams/{stream['id']}/offers", json={"offer_id": 18001}).status_code == 409
    assert api.post(f"/api/streams/{stream['id']}/push").status_code == 409


def test_keitaro_failure_is_502(api, fake, campaign_id):
    fake.fail("GET", r"^/campaigns/\d+/streams$", status=500)
    response = api.post(f"/api/campaigns/{campaign_id}/fetch")
    assert response.status_code == 502
    assert "500" in response.json()["detail"]


def test_missing_api_key_is_503(session_factory):
    app = create_app(session_factory=session_factory, settings=Settings(_env_file=None, keitaro_api_key=""))
    api = TestClient(app)
    response = api.get("/api/offers")
    assert response.status_code == 503
    assert "KEITARO_API_KEY" in response.json()["detail"]
    assert api.get("/api/meta").json()["configured"] is False
