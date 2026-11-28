import pytest

from app.errors import ConfigError
from app.keitaro.catalog import Catalog


def test_offers_are_normalized(catalog):
    first = catalog.offers()[0]
    assert set(first) == {"id", "name", "country"}
    assert first["country"] == ["CL"]


def test_search_by_name_is_case_insensitive(catalog):
    assert [o["id"] for o in catalog.search_offers("slimora")] == [18003]


def test_search_by_id_and_limit(catalog):
    assert [o["id"] for o in catalog.search_offers("18004")] == [18004]
    assert len(catalog.search_offers("", limit=2)) == 2


def test_offer_lookup(catalog):
    assert catalog.offer(18002)["name"].startswith("18002")
    assert catalog.offer(99999) is None


def test_offers_are_cached_until_ttl(fake, client):
    now = [0.0]
    catalog = Catalog(client, ttl_seconds=60, clock=lambda: now[0])
    catalog.offers()
    catalog.offers()
    assert sum(1 for m, p, _ in fake.requests if (m, p) == ("GET", "/offers")) == 1
    now[0] = 61
    catalog.offers()
    assert sum(1 for m, p, _ in fake.requests if (m, p) == ("GET", "/offers")) == 2


def test_resolve_defaults(catalog):
    defaults = catalog.resolve_defaults(None, "fortests", "FORTESTS")
    assert (defaults.domain_id, defaults.group_id, defaults.source_id) == (1813, 10332, 836)


def test_resolve_defaults_explicit_domain(catalog):
    assert catalog.resolve_defaults(1813, "FORTESTS", "FORTESTS").domain_name == "kt-emulator.test"


def test_resolve_defaults_missing_group(catalog):
    with pytest.raises(ConfigError, match="NOPE"):
        catalog.resolve_defaults(None, "NOPE", "FORTESTS")
