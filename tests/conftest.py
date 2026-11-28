import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.keitaro.catalog import Catalog
from app.keitaro.client import KeitaroClient
from tests.fake_keitaro import FakeKeitaro

OFFERS = [
    (18001, "18001 Detoxin [HAIR-CL]", ("CL",)),
    (18002, "18002 Fungiclean [PARASITE-TH]", ("TH",)),
    (18003, "18003 Slimora [DIET-CO]", ("CO",)),
    (18004, "18004 Keto Light [DIET-AU]", ("AU",)),
    (18005, "18005 Hairex [HAIR-MX]", ("MX",)),
]


@pytest.fixture
def settings():
    return Settings(_env_file=None, keitaro_api_key="secret", keitaro_base_url="https://kt.test")


@pytest.fixture
def fake():
    keitaro = FakeKeitaro()
    for offer_id, name, country in OFFERS:
        keitaro.add_offer(offer_id, name, country)
    return keitaro


@pytest.fixture
def client(fake):
    return KeitaroClient("https://kt.test/admin_api/v1", "secret", transport=fake.transport())


@pytest.fixture
def catalog(client):
    return Catalog(client, ttl_seconds=300)


@pytest.fixture
def session_factory():
    import app.models  # noqa: F401  (регистрирует таблицы в Base.metadata)
    from app.db import Base

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def session(session_factory):
    with session_factory() as db:
        yield db


@pytest.fixture
def editor(session, client, catalog):
    from app.services.editor import EditorService

    return EditorService(session, client, catalog)


@pytest.fixture
def creator(client, catalog, settings):
    from app.services.creator import CampaignCreator

    return CampaignCreator(client, catalog, settings, alias_factory=lambda: "abc123")
