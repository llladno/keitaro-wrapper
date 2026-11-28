from app.config import Settings


def test_api_base_and_admin_url_strip_trailing_slash():
    s = Settings(_env_file=None, keitaro_base_url="https://kt.test/", keitaro_api_key="k")
    assert s.api_base == "https://kt.test/admin_api/v1"
    assert s.admin_url == "https://kt.test/admin/"


def test_empty_optional_env_values_are_ignored(monkeypatch):
    monkeypatch.setenv("DEFAULT_DOMAIN_ID", "")
    s = Settings(_env_file=None)
    assert s.default_domain_id is None
    assert s.default_group_name == "FORTESTS"
