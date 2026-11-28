# Keitaro Wrapper Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Веб-обёртка над Admin API Keitaro: создаватор кампаний (2 потока, домен/группа/источник) и редактор офферов в потоках с весами, закреплением, Cancel и Push.

**Architecture:** FastAPI (sync) + SQLAlchemy 2.0 + Alembic (SQLite). Состояние редактора хранится в БД (привязки оффер↔поток со снимком опубликованного состояния). Веса считает чистая функция. Keitaro вызывается через тонкий httpx-клиент, в тестах подменяется фейком на `httpx.MockTransport`. UI: статический HTML + Alpine.js, раздаётся самим FastAPI.

**Tech Stack:** Python 3.11+, FastAPI, SQLAlchemy 2.0, Alembic, httpx, pydantic-settings, pytest, Alpine.js 3 (CDN).

**Spec:** `docs/superpowers/specs/2026-11-27-keitaro-wrapper-design.md`

## Global Constraints

- Python `>=3.11`; интерпретатор для venv: `/opt/homebrew/bin/python3.11`.
- Все эндпоинты синхронные (`def`), `httpx.Client`, sync `Session`.
- Заголовок авторизации Keitaro: `Api-Key`. База API: `{KEITARO_BASE_URL}/admin_api/v1`.
- Доля оффера (`share`) целое число; сумма активных долей потока равна 100 после любой операции перерасчёта.
- `PUT /streams/{id}` с `offers` заменяет состав целиком, в `offers` уходят только активные привязки со `state: "active"`.
- Редактируемый поток: `schema == "landings"`.
- Ключ API только в `.env` (в `.gitignore`), не логируется и не возвращается из API.
- **Коммиты не делаем** (запрет автора). Шагов `git commit` в плане нет.
- Тексты ошибок и интерфейса на русском, идентификаторы в коде на английском.
- Рабочая папка проекта: `/Users/grisha/Desktop/projects/keitaro-wrapper`. Команды ниже выполняются из неё.

## File Structure

```
pyproject.toml  .gitignore  .env.example  alembic.ini  README.md
alembic/env.py  alembic/script.py.mako  alembic/versions/0001_initial.py
app/__init__.py
app/config.py            настройки
app/db.py                Base, engine, session factory
app/errors.py            AppError и наследники
app/models.py            Campaign, Stream, Offer, StreamOffer
app/schemas.py           pydantic-схемы запросов и ответов
app/keitaro/__init__.py
app/keitaro/client.py    KeitaroClient, KeitaroError
app/keitaro/catalog.py   Catalog (кэш справочников, поиск офферов, defaults)
app/services/__init__.py
app/services/weights.py  чистый расчёт весов
app/services/state.py    pending/dirty и сборка StreamState/CampaignState
app/services/creator.py  CampaignCreator, parse_geo
app/services/editor.py   EditorService
app/deps.py              зависимости FastAPI
app/api/__init__.py  app/api/catalog.py  app/api/campaigns.py  app/api/streams.py
app/main.py              create_app(), app
app/static/index.html  app/static/app.js  app/static/style.css
scripts/smoke_live.py
tests/__init__.py  tests/conftest.py  tests/fake_keitaro.py
tests/test_config.py  test_weights.py  test_client.py  test_catalog.py
tests/test_models.py  test_migrations.py  test_creator.py  test_editor.py  test_api.py
```

---

### Task 1: Каркас проекта, конфиг, БД, ошибки

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.example`, `app/__init__.py`, `app/config.py`, `app/db.py`, `app/errors.py`, `tests/__init__.py`, `tests/test_config.py`

**Interfaces:**
- Produces: `app.config.Settings` (поля `keitaro_base_url, keitaro_api_key, database_url, default_domain_id, default_group_name, default_source_name, catalog_ttl_seconds`, свойства `api_base`, `admin_url`), `app.config.get_settings()`; `app.db.Base`, `app.db.make_engine(url)`, `app.db.make_session_factory(url)`; `app.errors.{AppError, NotFoundError, ConflictError, ValidationFailed, ConfigError}` (у каждого `status_code`).

- [ ] **Step 1: Создать venv и файлы упаковки**

```bash
cd /Users/grisha/Desktop/projects/keitaro-wrapper
/opt/homebrew/bin/python3.11 -m venv .venv
```

`pyproject.toml`:

```toml
[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[project]
name = "keitaro-wrapper"
version = "0.1.0"
description = "Обёртка над Keitaro Admin API: создаватор кампаний и редактор офферов"
requires-python = ">=3.11"
dependencies = [
  "fastapi>=0.115",
  "uvicorn[standard]>=0.30",
  "sqlalchemy>=2.0",
  "alembic>=1.13",
  "httpx>=0.27",
  "pydantic-settings>=2.4",
]

[project.optional-dependencies]
dev = ["pytest>=8"]

[tool.setuptools.packages.find]
include = ["app*"]

[tool.setuptools.package-data]
app = ["static/**/*"]

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["."]
```

`.gitignore`:

```
.venv/
__pycache__/
*.egg-info/
.pytest_cache/
.env
*.db
.idea/
.DS_Store
```

`.env.example`:

```
# Адрес стенда без /admin_api/v1
KEITARO_BASE_URL=https://keitaro-for-tests.etolegko.com
# Ключ из админки Keitaro (кнопка «API ключ»)
KEITARO_API_KEY=
DATABASE_URL=sqlite:///./wrapper.db
# Необязательно: ID домена; по умолчанию первый активный
DEFAULT_DOMAIN_ID=
DEFAULT_GROUP_NAME=FORTESTS
DEFAULT_SOURCE_NAME=FORTESTS
CATALOG_TTL_SECONDS=300
```

- [ ] **Step 2: Установить зависимости**

Run: `.venv/bin/pip install -e ".[dev]"`
Expected: установка завершается без ошибок.

- [ ] **Step 3: Написать падающий тест конфига**

`tests/__init__.py` пустой. `tests/test_config.py`:

```python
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
```

Run: `.venv/bin/pytest tests/test_config.py -v` → FAIL (`ModuleNotFoundError: app`).

- [ ] **Step 4: Реализовать конфиг, БД и ошибки**

`app/__init__.py` пустой. `app/config.py`:

```python
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    keitaro_base_url: str = "https://keitaro-for-tests.etolegko.com"
    keitaro_api_key: str = ""
    database_url: str = "sqlite:///./wrapper.db"
    default_domain_id: int | None = None
    default_group_name: str = "FORTESTS"
    default_source_name: str = "FORTESTS"
    catalog_ttl_seconds: int = 300

    @property
    def api_base(self) -> str:
        return self.keitaro_base_url.rstrip("/") + "/admin_api/v1"

    @property
    def admin_url(self) -> str:
        return self.keitaro_base_url.rstrip("/") + "/admin/"


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

`app/db.py`:

```python
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _enable_foreign_keys(dbapi_connection, _record):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")

        return engine
    return create_engine(url)


def make_session_factory(url: str) -> sessionmaker[Session]:
    return sessionmaker(make_engine(url), expire_on_commit=False)
```

`app/errors.py`:

```python
class AppError(Exception):
    status_code = 400


class NotFoundError(AppError):
    status_code = 404


class ConflictError(AppError):
    status_code = 409


class ValidationFailed(AppError):
    status_code = 422


class ConfigError(AppError):
    status_code = 503
```

- [ ] **Step 5: Прогнать тесты**

Run: `.venv/bin/pytest tests/test_config.py -v`
Expected: 2 passed.

---

### Task 2: Расчёт весов

**Files:**
- Create: `app/services/__init__.py`, `app/services/weights.py`, `tests/test_weights.py`

**Interfaces:**
- Produces: `weights.TOTAL = 100`; `WeightItem(key:int, share:int, pinned:bool)`; `WeightResult(shares:dict[int,int], pins:dict[int,bool], pins_released:bool)`; `distribute(total:int, n:int) -> list[int]`; `rebalance(items:list[WeightItem]) -> WeightResult` (вызывающий передаёт элементы в стабильном порядке).

- [ ] **Step 1: Написать падающие тесты**

`tests/test_weights.py`:

```python
import pytest

from app.services.weights import WeightItem, distribute, rebalance


@pytest.mark.parametrize(
    "total,n,expected",
    [
        (100, 1, [100]),
        (100, 3, [34, 33, 33]),
        (100, 4, [25, 25, 25, 25]),
        (75, 2, [38, 37]),
        (0, 3, [0, 0, 0]),
        (100, 0, []),
    ],
)
def test_distribute(total, n, expected):
    assert distribute(total, n) == expected


@pytest.mark.parametrize("n", range(1, 13))
def test_rebalance_unpinned_sums_to_100_and_is_even(n):
    result = rebalance([WeightItem(i, 0, False) for i in range(n)])
    values = list(result.shares.values())
    assert sum(values) == 100
    assert max(values) - min(values) <= 1
    assert not result.pins_released


def test_rebalance_empty():
    result = rebalance([])
    assert result.shares == {} and result.pins == {} and not result.pins_released


def test_pinned_share_is_kept_and_rest_share_the_remainder():
    items = [WeightItem(1, 25, True), WeightItem(2, 0, False), WeightItem(3, 0, False)]
    result = rebalance(items)
    assert result.shares == {1: 25, 2: 38, 3: 37}
    assert result.pins == {1: True, 2: False, 3: False}


def test_all_pinned_releases_pins_and_equalizes():
    items = [WeightItem(1, 60, True), WeightItem(2, 15, True)]
    result = rebalance(items)
    assert result.shares == {1: 50, 2: 50}
    assert result.pins == {1: False, 2: False}
    assert result.pins_released


def test_pinned_over_100_leaves_zero_for_free_offers():
    items = [WeightItem(1, 70, True), WeightItem(2, 50, True), WeightItem(3, 0, False)]
    result = rebalance(items)
    assert result.shares[3] == 0
```

Run: `.venv/bin/pytest tests/test_weights.py -v` → FAIL (нет модуля).

- [ ] **Step 2: Реализовать**

`app/services/__init__.py` пустой. `app/services/weights.py`:

```python
from dataclasses import dataclass

TOTAL = 100


@dataclass(frozen=True)
class WeightItem:
    key: int
    share: int
    pinned: bool


@dataclass(frozen=True)
class WeightResult:
    shares: dict[int, int]
    pins: dict[int, bool]
    pins_released: bool


def distribute(total: int, n: int) -> list[int]:
    """Делит total на n целых долей, лишние единицы достаются первым."""
    if n <= 0:
        return []
    base, extra = divmod(max(total, 0), n)
    return [base + 1 if i < extra else base for i in range(n)]


def rebalance(items: list[WeightItem]) -> WeightResult:
    """Закреплённые доли не трогаем, остаток делим поровну между остальными.

    Если закреплены все, закрепления снимаются и доли выравниваются.
    """
    if not items:
        return WeightResult({}, {}, False)

    pinned = [i for i in items if i.pinned]
    free = [i for i in items if not i.pinned]
    released = False
    if not free:
        released = True
        pinned, free = [], list(items)

    remainder = max(0, TOTAL - sum(i.share for i in pinned))
    shares = {i.key: i.share for i in pinned}
    for item, share in zip(free, distribute(remainder, len(free))):
        shares[item.key] = share
    pins = {i.key: i.pinned and not released for i in items}
    return WeightResult(shares, pins, released)
```

- [ ] **Step 3: Прогнать тесты**

Run: `.venv/bin/pytest tests/test_weights.py -v`
Expected: все passed.

---

### Task 3: Клиент Keitaro, каталог и фейк для тестов

**Files:**
- Create: `app/keitaro/__init__.py`, `app/keitaro/client.py`, `app/keitaro/catalog.py`, `tests/fake_keitaro.py`, `tests/conftest.py`, `tests/test_client.py`, `tests/test_catalog.py`

**Interfaces:**
- Consumes: `app.errors.ConfigError`.
- Produces:
  - `KeitaroError(message, status_code=None, body=None)`.
  - `KeitaroClient(api_base:str, api_key:str, transport=None, timeout=20.0)` с методами `list_campaigns(limit=200)`, `get_campaign(campaign_id)`, `create_campaign(payload)`, `delete_campaign(campaign_id)`, `list_campaign_streams(campaign_id)`, `create_stream(payload)`, `update_stream(stream_id, payload)`, `list_offers()`, `list_domains()`, `list_groups()`, `list_traffic_sources()`, `close()`. Все возвращают разобранный JSON (`dict | list | None`).
  - `CampaignDefaults(domain_id, domain_name, group_id, group_name, source_id, source_name)`.
  - `Catalog(client, ttl_seconds=300, clock=time.monotonic)`: `offers() -> list[dict]` (нормализованные `{"id","name","country"}`), `offer(offer_id) -> dict | None`, `search_offers(query, limit=20) -> list[dict]`, `resolve_defaults(domain_id, group_name, source_name) -> CampaignDefaults`.
  - `tests.fake_keitaro.FakeKeitaro`: `add_offer(id, name, country)`, `fail(method, pattern, status=500, skip=0)`, `seed_campaign(name) -> int`, `seed_stream(campaign_id, name, schema="landings", type="default", position=None, offers=()) -> int` (offers как `[(offer_id, share)]`), `set_stream_offers(stream_id, offers)`, `stream_offers(stream_id) -> [(offer_id, share)]`, `transport()`, атрибуты `campaigns`, `streams`, `requests`, `api_key_seen`.

- [ ] **Step 1: Написать фейк Keitaro**

`tests/fake_keitaro.py`:

```python
import json
import re

import httpx


class FakeKeitaro:
    """Минимальная in-memory модель эмулятора Keitaro для тестов."""

    def __init__(self):
        self.campaigns: dict[int, dict] = {}
        self.streams: dict[int, dict] = {}
        self.offers: list[dict] = []
        self.domains = [{"id": 1813, "name": "kt-emulator.test", "state": "active"}]
        self.groups = [{"id": 10332, "name": "FORTESTS", "type": "campaigns"}]
        self.sources = [{"id": 836, "name": "FORTESTS", "state": "active"}]
        self.requests: list[tuple[str, str, dict | None]] = []
        self.api_key_seen: set[str] = set()
        self._failures: list[dict] = []
        self._ids = {"campaign": 100, "stream": 500, "link": 9000}

    # ---- помощники для тестов
    def add_offer(self, offer_id: int, name: str, country=("AU",)):
        self.offers.append({"id": offer_id, "name": name, "country": list(country), "state": "active"})

    def fail(self, method: str, pattern: str, status: int = 500, skip: int = 0):
        self._failures.append({"method": method, "re": re.compile(pattern), "status": status, "skip": skip})

    def seed_campaign(self, name: str = "test_campaign") -> int:
        cid = self._next("campaign")
        self.campaigns[cid] = {"id": cid, "name": name, "alias": f"alias{cid}", "state": "active"}
        return cid

    def seed_stream(self, campaign_id, name, schema="landings", type="default", position=None, offers=()) -> int:
        sid = self._next("stream")
        if position is None:
            position = 1 + sum(1 for s in self.streams.values() if s["campaign_id"] == campaign_id)
        self.streams[sid] = {
            "id": sid, "campaign_id": campaign_id, "name": name, "type": type, "schema": schema,
            "position": position, "state": "active", "filters": [], "offers": [],
        }
        self.set_stream_offers(sid, offers)
        return sid

    def set_stream_offers(self, stream_id: int, offers):
        self.streams[stream_id]["offers"] = [
            {"id": self._next("link"), "stream_id": stream_id, "offer_id": oid, "share": share, "state": "active"}
            for oid, share in offers
        ]

    def stream_offers(self, stream_id: int) -> list[tuple[int, int]]:
        return [(o["offer_id"], o["share"]) for o in self.streams[stream_id]["offers"]]

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    # ---- внутренняя кухня
    def _next(self, kind: str) -> int:
        value = self._ids[kind]
        self._ids[kind] += 1
        return value

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/admin_api/v1")
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, path, body))
        self.api_key_seen.add(request.headers.get("Api-Key", ""))
        for failure in self._failures:
            if failure["method"] == request.method and failure["re"].search(path):
                if failure["skip"] > 0:
                    failure["skip"] -= 1
                    continue
                return httpx.Response(failure["status"], json={"error": "injected failure"})
        return self._route(request.method, path, body)

    def _route(self, method: str, path: str, body):
        ok = lambda data: httpx.Response(200, json=data)  # noqa: E731
        missing = httpx.Response(404, json={"error": "not found"})

        if path == "/campaigns":
            if method == "GET":
                return ok(sorted(self.campaigns.values(), key=lambda c: -c["id"]))
            if method == "POST":
                if not body or not body.get("name"):
                    return httpx.Response(422, json={"error": "name is required"})
                cid = self._next("campaign")
                self.campaigns[cid] = {"state": "active", "alias": f"alias{cid}", **body, "id": cid}
                return ok(self.campaigns[cid])

        match = re.fullmatch(r"/campaigns/(\d+)", path)
        if match:
            cid = int(match[1])
            if cid not in self.campaigns:
                return missing
            if method == "GET":
                return ok(self.campaigns[cid])
            if method == "DELETE":
                del self.campaigns[cid]
                for sid in [s for s, v in self.streams.items() if v["campaign_id"] == cid]:
                    del self.streams[sid]
                return ok({})

        match = re.fullmatch(r"/campaigns/(\d+)/streams", path)
        if match and method == "GET":
            cid = int(match[1])
            if cid not in self.campaigns:
                return missing
            streams = [s for s in self.streams.values() if s["campaign_id"] == cid]
            return ok(sorted(streams, key=lambda s: s["position"]))

        if path == "/streams" and method == "POST":
            if not body or not body.get("campaign_id") or not body.get("name"):
                return httpx.Response(422, json={"error": "campaign_id and name are required"})
            offers = [(o["offer_id"], o["share"]) for o in body.get("offers", [])]
            sid = self.seed_stream(
                body["campaign_id"], body["name"], schema=body.get("schema", "landings"),
                type=body.get("type", "regular"), position=body.get("position"), offers=offers,
            )
            stream = self.streams[sid]
            for key in ("action_type", "action_payload", "filters", "state"):
                if key in body:
                    stream[key] = body[key]
            return ok(stream)

        match = re.fullmatch(r"/streams/(\d+)", path)
        if match:
            sid = int(match[1])
            if sid not in self.streams:
                return missing
            if method == "GET":
                return ok(self.streams[sid])
            if method == "DELETE":
                del self.streams[sid]
                return ok({})
            if method == "PUT":
                payload = dict(body or {})
                offers = payload.pop("offers", None)
                self.streams[sid].update(payload)
                if offers is not None:
                    self.set_stream_offers(sid, [(o["offer_id"], o["share"]) for o in offers])
                return ok(self.streams[sid])

        if method == "GET" and path == "/offers":
            return ok(self.offers)
        if method == "GET" and path == "/domains":
            return ok(self.domains)
        if method == "GET" and path == "/groups":
            return ok(self.groups)
        if method == "GET" and path == "/traffic_sources":
            return ok(self.sources)
        return missing
```

- [ ] **Step 2: Написать conftest**

`tests/conftest.py`:

```python
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (регистрирует таблицы в Base.metadata)
from app.config import Settings
from app.db import Base
from app.keitaro.catalog import Catalog
from app.keitaro.client import KeitaroClient
from app.services.creator import CampaignCreator
from app.services.editor import EditorService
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
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def session(session_factory):
    with session_factory() as db:
        yield db


@pytest.fixture
def editor(session, client, catalog):
    return EditorService(session, client, catalog)


@pytest.fixture
def creator(client, catalog, settings):
    return CampaignCreator(client, catalog, settings, alias_factory=lambda: "abc123")
```

- [ ] **Step 3: Написать падающие тесты клиента и каталога**

`tests/test_client.py`:

```python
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
```

`tests/test_catalog.py`:

```python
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
```

Run: `.venv/bin/pytest tests/test_client.py tests/test_catalog.py -v` → FAIL (нет модулей).

- [ ] **Step 4: Реализовать клиент**

`app/keitaro/__init__.py` пустой. `app/keitaro/client.py`:

```python
import httpx


class KeitaroError(Exception):
    def __init__(self, message: str, status_code: int | None = None, body: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class KeitaroClient:
    def __init__(
        self,
        api_base: str,
        api_key: str,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 20.0,
    ):
        self._http = httpx.Client(
            base_url=api_base, headers={"Api-Key": api_key}, transport=transport, timeout=timeout
        )

    def close(self) -> None:
        self._http.close()

    def _request(self, method: str, path: str, **kwargs):
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise KeitaroError(f"Keitaro недоступен: {exc}") from exc
        if response.status_code >= 400:
            raise KeitaroError(
                f"Keitaro ответил {response.status_code} на {method} {path}",
                response.status_code,
                response.text[:500],
            )
        return response.json() if response.content else None

    # кампании
    def list_campaigns(self, limit: int = 200) -> list[dict]:
        return self._request("GET", "/campaigns", params={"limit": limit})

    def get_campaign(self, campaign_id: int) -> dict:
        return self._request("GET", f"/campaigns/{campaign_id}")

    def create_campaign(self, payload: dict) -> dict:
        return self._request("POST", "/campaigns", json=payload)

    def delete_campaign(self, campaign_id: int) -> None:
        self._request("DELETE", f"/campaigns/{campaign_id}")

    # потоки
    def list_campaign_streams(self, campaign_id: int) -> list[dict]:
        return self._request("GET", f"/campaigns/{campaign_id}/streams")

    def create_stream(self, payload: dict) -> dict:
        return self._request("POST", "/streams", json=payload)

    def update_stream(self, stream_id: int, payload: dict) -> dict:
        return self._request("PUT", f"/streams/{stream_id}", json=payload)

    # справочники
    def list_offers(self) -> list[dict]:
        return self._request("GET", "/offers")

    def list_domains(self) -> list[dict]:
        return self._request("GET", "/domains")

    def list_groups(self) -> list[dict]:
        return self._request("GET", "/groups", params={"type": "campaigns"})

    def list_traffic_sources(self) -> list[dict]:
        return self._request("GET", "/traffic_sources")
```

- [ ] **Step 5: Реализовать каталог**

`app/keitaro/catalog.py`:

```python
import time
from collections.abc import Callable
from dataclasses import dataclass

from app.errors import ConfigError
from app.keitaro.client import KeitaroClient


@dataclass(frozen=True)
class CampaignDefaults:
    domain_id: int
    domain_name: str
    group_id: int
    group_name: str
    source_id: int
    source_name: str


class Catalog:
    """Кэш только читаемых справочников Keitaro."""

    def __init__(self, client: KeitaroClient, ttl_seconds: int = 300, clock: Callable[[], float] = time.monotonic):
        self._client = client
        self._ttl = ttl_seconds
        self._clock = clock
        self._cache: dict[str, tuple[float, list[dict]]] = {}

    def _cached(self, key: str, loader: Callable[[], list[dict]]) -> list[dict]:
        entry = self._cache.get(key)
        now = self._clock()
        if entry and now - entry[0] < self._ttl:
            return entry[1]
        value = loader()
        self._cache[key] = (now, value)
        return value

    def offers(self) -> list[dict]:
        def load():
            return [
                {"id": int(o["id"]), "name": o.get("name") or f"Offer {o['id']}", "country": o.get("country") or []}
                for o in self._client.list_offers()
            ]

        return self._cached("offers", load)

    def offer(self, offer_id: int) -> dict | None:
        return next((o for o in self.offers() if o["id"] == offer_id), None)

    def search_offers(self, query: str, limit: int = 20) -> list[dict]:
        needle = query.strip().lower()
        matches = [o for o in self.offers() if not needle or needle in str(o["id"]) or needle in o["name"].lower()]
        matches.sort(key=lambda o: (str(o["id"]) != needle, o["id"]))
        return matches[:limit]

    def resolve_defaults(self, domain_id: int | None, group_name: str, source_name: str) -> CampaignDefaults:
        domains = self._cached("domains", self._client.list_domains)
        groups = self._cached("groups", self._client.list_groups)
        sources = self._cached("sources", self._client.list_traffic_sources)

        if domain_id is not None:
            domain = next((d for d in domains if d["id"] == domain_id), None)
            if domain is None:
                raise ConfigError(f"Домен с id {domain_id} не найден в Keitaro")
        else:
            domain = next((d for d in domains if d.get("state", "active") == "active"), None)
            if domain is None:
                raise ConfigError("В Keitaro нет активных доменов")

        group = _by_name(groups, group_name, "Группа")
        source = _by_name(sources, source_name, "Источник")
        return CampaignDefaults(domain["id"], domain["name"], group["id"], group["name"], source["id"], source["name"])


def _by_name(items: list[dict], name: str, label: str) -> dict:
    found = next((i for i in items if i["name"].lower() == name.lower()), None)
    if found is None:
        raise ConfigError(f"{label} {name!r} не найдена в Keitaro")
    return found
```

- [ ] **Step 6: Прогнать тесты клиента и каталога**

Run: `.venv/bin/pytest tests/test_client.py tests/test_catalog.py -v`
Expected: все passed. (Импорты `CampaignCreator`/`EditorService` в `conftest.py` появятся в Task 5–6, до тех пор временно закомментируйте их импорты и фикстуры `editor`/`creator`, затем раскомментируйте.)

---

### Task 4: Модели и миграции

**Files:**
- Create: `app/models.py`, `alembic.ini`, `alembic/env.py`, `alembic/script.py.mako`, `alembic/versions/0001_initial.py`, `tests/test_models.py`, `tests/test_migrations.py`

**Interfaces:**
- Consumes: `app.db.Base`, `app.config.get_settings`.
- Produces: ORM-классы `Campaign(id, keitaro_id, name, alias, fetched_at, streams)`, `Stream(id, campaign_id, keitaro_id, name, type, schema, position, links)`, `Offer(id, name, country)`, `StreamOffer(id, stream_id, offer_id, share, pinned, removed, published, published_share, offer)`; миграция `0001`.

- [ ] **Step 1: Написать падающий тест моделей**

`tests/test_models.py`:

```python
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
```

Run → FAIL (нет `app.models`).

- [ ] **Step 2: Реализовать модели**

`app/models.py`:

```python
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[int] = mapped_column(primary_key=True)
    keitaro_id: Mapped[int] = mapped_column(unique=True)
    name: Mapped[str] = mapped_column(String(255))
    alias: Mapped[str | None] = mapped_column(String(255))
    fetched_at: Mapped[datetime | None]

    streams: Mapped[list["Stream"]] = relationship(
        back_populates="campaign", cascade="all, delete-orphan", order_by="Stream.position, Stream.id"
    )


class Stream(Base):
    __tablename__ = "streams"

    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"))
    keitaro_id: Mapped[int] = mapped_column(unique=True)
    name: Mapped[str] = mapped_column(String(255))
    type: Mapped[str] = mapped_column(String(32), default="regular")
    schema: Mapped[str] = mapped_column(String(32), default="")
    position: Mapped[int] = mapped_column(default=0)

    campaign: Mapped[Campaign] = relationship(back_populates="streams")
    links: Mapped[list["StreamOffer"]] = relationship(
        back_populates="stream", cascade="all, delete-orphan", order_by="StreamOffer.id"
    )


class Offer(Base):
    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(255))
    country: Mapped[list[str]] = mapped_column(JSON, default=list)


class StreamOffer(Base):
    __tablename__ = "stream_offers"
    __table_args__ = (UniqueConstraint("stream_id", "offer_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    stream_id: Mapped[int] = mapped_column(ForeignKey("streams.id", ondelete="CASCADE"))
    offer_id: Mapped[int] = mapped_column(ForeignKey("offers.id"))
    share: Mapped[int] = mapped_column(default=0)
    pinned: Mapped[bool] = mapped_column(default=False)
    removed: Mapped[bool] = mapped_column(default=False)
    published: Mapped[bool] = mapped_column(default=False)
    published_share: Mapped[int | None]

    stream: Mapped[Stream] = relationship(back_populates="links")
    offer: Mapped[Offer] = relationship()
```

Run: `.venv/bin/pytest tests/test_models.py -v` → passed.

- [ ] **Step 3: Настроить Alembic**

`alembic.ini`:

```ini
[alembic]
script_location = alembic
sqlalchemy.url =

[loggers]
keys = root

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARNING
handlers = console

[handler_console]
class = StreamHandler
args = (sys.stderr,)
level = NOTSET
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
```

`alembic/env.py`:

```python
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine

import app.models  # noqa: F401
from app.config import get_settings
from app.db import Base, make_engine

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _url() -> str:
    return config.get_main_option("sqlalchemy.url") or get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = make_engine(_url())
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
```

(`create_engine` из импорта убрать, если не используется.) `alembic/script.py.mako`:

```mako
"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}
"""
from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = ${repr(branch_labels)}
depends_on = ${repr(depends_on)}


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
```

- [ ] **Step 4: Сгенерировать начальную миграцию**

Run:

```bash
mkdir -p alembic/versions
DATABASE_URL=sqlite:///./_gen.db .venv/bin/alembic revision --autogenerate -m "initial schema" --rev-id 0001
rm -f _gen.db
```

Expected: создан `alembic/versions/0001_initial_schema.py` с четырьмя `op.create_table`. Проверить файл глазами: таблицы `campaigns`, `streams`, `offers`, `stream_offers`, уникальные ограничения, внешние ключи с `ondelete='CASCADE'` для `streams.campaign_id` и `stream_offers.stream_id`.

- [ ] **Step 5: Тест миграций**

`tests/test_migrations.py`:

```python
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

import app.models  # noqa: F401
from app.db import Base

ROOT = Path(__file__).resolve().parents[1]


def _config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_upgrade_head_creates_schema_matching_models(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    command.upgrade(_config(url), "head")
    engine = create_engine(url)
    assert {"campaigns", "streams", "offers", "stream_offers"} <= set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []


def test_downgrade_to_base_drops_tables(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = _config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    assert "campaigns" not in inspect(create_engine(url)).get_table_names()
```

Run: `.venv/bin/pytest tests/test_migrations.py tests/test_models.py -v` → passed.

---

### Task 5: Создаватор кампаний

**Files:**
- Create: `app/services/creator.py`, `tests/test_creator.py`

**Interfaces:**
- Consumes: `KeitaroClient`, `KeitaroError`, `Catalog`, `Settings`, `ValidationFailed`, `NotFoundError`.
- Produces: `parse_geo(raw: str | list[str]) -> list[str]`; `random_alias() -> str`; `CampaignCreator(client, catalog, settings, alias_factory=random_alias)` с методом `create(name, geo, offer_id) -> dict` вида `{"campaign": {"id","name","alias","admin_url"}, "streams": [{"id","name"}, {"id","name"}]}`.

- [ ] **Step 1: Написать падающие тесты**

`tests/test_creator.py`:

```python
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
```

Run → FAIL (нет модуля).

- [ ] **Step 2: Реализовать**

`app/services/creator.py`:

```python
import random
import re
import string
from collections.abc import Callable

from app.config import Settings
from app.errors import NotFoundError, ValidationFailed
from app.keitaro.catalog import Catalog
from app.keitaro.client import KeitaroClient, KeitaroError

GOOGLE_URL = "https://google.com"
_SPLIT = re.compile(r"[,;\s]+")
_CODE = re.compile(r"^[A-Z]{2}$")


def parse_geo(raw: str | list[str]) -> list[str]:
    chunks = [raw] if isinstance(raw, str) else list(raw)
    codes: list[str] = []
    for chunk in chunks:
        for part in _SPLIT.split(chunk):
            code = part.strip().upper()
            if not code:
                continue
            if not _CODE.match(code):
                raise ValidationFailed(f"Некорректный гео-код: {part!r}. Нужны двухбуквенные коды, например MX,AU,RO")
            if code not in codes:
                codes.append(code)
    if not codes:
        raise ValidationFailed("Укажите хотя бы один гео-код, например MX,AU,RO")
    return codes


def random_alias() -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=6))


class CampaignCreator:
    def __init__(
        self,
        client: KeitaroClient,
        catalog: Catalog,
        settings: Settings,
        alias_factory: Callable[[], str] = random_alias,
    ):
        self._client = client
        self._catalog = catalog
        self._settings = settings
        self._alias_factory = alias_factory

    def create(self, name: str, geo: str | list[str], offer_id: int) -> dict:
        name = name.strip()
        if not name or len(name) > 255:
            raise ValidationFailed("Название кампании: от 1 до 255 символов")
        codes = parse_geo(geo)
        if self._catalog.offer(offer_id) is None:
            raise NotFoundError(f"Оффер {offer_id} не найден в Keitaro")
        defaults = self._catalog.resolve_defaults(
            self._settings.default_domain_id, self._settings.default_group_name, self._settings.default_source_name
        )

        campaign = self._client.create_campaign(
            {
                "name": name,
                "alias": self._alias_factory(),
                "type": "position",
                "state": "active",
                "domain_id": defaults.domain_id,
                "group_id": defaults.group_id,
                "traffic_source_id": defaults.source_id,
            }
        )
        try:
            geo_stream = self._client.create_stream(
                {
                    "campaign_id": campaign["id"],
                    "name": f"Geo {','.join(codes)}",
                    "type": "regular",
                    "schema": "redirect",
                    "action_type": "http",
                    "action_payload": GOOGLE_URL,
                    "position": 1,
                    "state": "active",
                    "filters": [{"name": "country", "mode": "accept", "payload": codes}],
                }
            )
            offer_stream = self._client.create_stream(
                {
                    "campaign_id": campaign["id"],
                    "name": "Offers",
                    "type": "default",
                    "schema": "landings",
                    "position": 2,
                    "state": "active",
                    "offers": [{"offer_id": offer_id, "share": 100, "state": "active"}],
                }
            )
        except KeitaroError as exc:
            note = "Кампания удалена" if self._rollback(campaign["id"]) else "Кампания НЕ удалена, удалите её вручную"
            raise KeitaroError(f"{exc}. {note}", exc.status_code, exc.body) from exc

        return {
            "campaign": {
                "id": campaign["id"],
                "name": campaign.get("name", name),
                "alias": campaign.get("alias"),
                "admin_url": f"{self._settings.admin_url}#!/campaign.editor/{campaign['id']}",
            },
            "streams": [
                {"id": geo_stream["id"], "name": geo_stream.get("name", "")},
                {"id": offer_stream["id"], "name": offer_stream.get("name", "")},
            ],
        }

    def _rollback(self, campaign_id: int) -> bool:
        try:
            self._client.delete_campaign(campaign_id)
            return True
        except KeitaroError:
            return False
```

- [ ] **Step 3: Прогнать тесты**

Run: `.venv/bin/pytest tests/test_creator.py -v`
Expected: все passed. (Если `conftest.py` ещё импортирует `EditorService`, который появится в Task 6, временно создайте пустую заглушку класса или закомментируйте импорт.)

---

### Task 6: Редактор потоков (состояние, сервис)

**Files:**
- Create: `app/schemas.py`, `app/services/state.py`, `app/services/editor.py`, `tests/test_editor.py`

**Interfaces:**
- Consumes: модели из Task 4, `weights.rebalance/WeightItem`, `Catalog.offer`, `KeitaroClient.get_campaign/list_campaign_streams/update_stream`, ошибки.
- Produces:
  - `schemas.{OfferInStream, StreamState, CampaignInfo, CampaignState}` (полное определение ниже, остальные схемы добавляются в Task 7).
  - `state.link_pending(link) -> "added"|"removed"|"changed"|None`; `state.stream_dirty(stream) -> bool`; `state.stream_state(stream, notices=()) -> StreamState`; `state.campaign_state(campaign, admin_url) -> CampaignState`.
  - `EditorService(session, client, catalog)` и `Outcome(stream, notices)`; методы `fetch_campaign(kid)`, `get_campaign(kid)`, `add_offer(stream_id, offer_id)`, `remove_offer`, `restore_offer`, `pin_offer`, `unpin_offer`, `cancel_stream(stream_id)`, `push_stream(stream_id)` (все `-> Outcome`), `push_campaign(kid) -> Campaign`.

- [ ] **Step 1: Схемы состояния**

`app/schemas.py`:

```python
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class OfferInStream(BaseModel):
    offer_id: int
    name: str
    country: list[str]
    share: int
    pinned: bool
    removed: bool
    pending: Literal["added", "removed", "changed"] | None = None
    published_share: int | None = None


class StreamState(BaseModel):
    id: int
    keitaro_id: int
    name: str
    type: str
    stream_schema: str = Field(serialization_alias="schema")
    position: int
    editable: bool
    dirty: bool
    total: int
    offers: list[OfferInStream]
    notices: list[str] = []


class CampaignInfo(BaseModel):
    id: int
    keitaro_id: int
    name: str
    alias: str | None = None
    fetched_at: datetime | None = None
    admin_url: str


class CampaignState(BaseModel):
    campaign: CampaignInfo
    streams: list[StreamState]
    dirty: bool
```

`app/services/state.py`:

```python
from collections.abc import Iterable

from app.models import Campaign, Stream, StreamOffer
from app.schemas import CampaignInfo, CampaignState, OfferInStream, StreamState

EDITABLE_SCHEMA = "landings"


def link_pending(link: StreamOffer) -> str | None:
    if link.removed:
        return "removed" if link.published else None
    if not link.published:
        return "added"
    if link.share != link.published_share:
        return "changed"
    return None


def stream_dirty(stream: Stream) -> bool:
    return any(link_pending(link) for link in stream.links)


def stream_state(stream: Stream, notices: Iterable[str] = ()) -> StreamState:
    links = sorted(stream.links, key=lambda link: (link.removed, link.id or 0))
    return StreamState(
        id=stream.id,
        keitaro_id=stream.keitaro_id,
        name=stream.name,
        type=stream.type,
        stream_schema=stream.schema,
        position=stream.position,
        editable=stream.schema == EDITABLE_SCHEMA,
        dirty=stream_dirty(stream),
        total=sum(link.share for link in links if not link.removed),
        offers=[
            OfferInStream(
                offer_id=link.offer_id,
                name=link.offer.name,
                country=list(link.offer.country or []),
                share=link.share,
                pinned=link.pinned,
                removed=link.removed,
                pending=link_pending(link),
                published_share=link.published_share,
            )
            for link in links
        ],
        notices=list(notices),
    )


def campaign_state(campaign: Campaign, admin_url: str) -> CampaignState:
    streams = [stream_state(s) for s in campaign.streams]
    return CampaignState(
        campaign=CampaignInfo(
            id=campaign.id,
            keitaro_id=campaign.keitaro_id,
            name=campaign.name,
            alias=campaign.alias,
            fetched_at=campaign.fetched_at,
            admin_url=f"{admin_url}#!/campaign.editor/{campaign.keitaro_id}",
        ),
        streams=streams,
        dirty=any(s.dirty for s in streams),
    )
```

- [ ] **Step 2: Написать падающие тесты редактора**

`tests/test_editor.py`:

```python
import pytest

from app.errors import ConflictError, NotFoundError
from app.keitaro.client import KeitaroError
from app.services.state import stream_dirty


@pytest.fixture
def seeded(fake):
    cid = fake.seed_campaign("test_demo")
    google = fake.seed_stream(cid, "Geo AU", schema="redirect", type="regular", position=1)
    offers = fake.seed_stream(
        cid, "Offers", schema="landings", type="default", position=2,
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


def test_add_offer_rebalances_and_marks_dirty(editor, stream, fake, seeded):
    outcome = editor.add_offer(stream.id, 18004)
    assert active(outcome.stream) == {18001: 25, 18002: 25, 18003: 25, 18004: 25}
    assert stream_dirty(outcome.stream)
    assert fake.stream_offers(seeded[2]) == [(18001, 34), (18002, 33), (18003, 33)]  # Keitaro не тронут


def test_cancel_drops_drafts_and_restores_shares(editor, stream):
    editor.add_offer(stream.id, 18004)
    outcome = editor.cancel_stream(stream.id)
    assert active(outcome.stream) == {18001: 34, 18002: 33, 18003: 33}
    assert not stream_dirty(outcome.stream)
    assert all(l.offer_id != 18004 for l in outcome.stream.links)


def test_push_sends_full_offer_list_and_clears_dirty(editor, stream, fake, seeded):
    editor.add_offer(stream.id, 18004)
    outcome = editor.push_stream(stream.id)
    assert fake.stream_offers(seeded[2]) == [(18001, 25), (18002, 25), (18003, 25), (18004, 25)]
    assert not stream_dirty(outcome.stream)
    assert all(l.published for l in outcome.stream.links)
    method, path, body = fake.requests[-1]
    assert (method, path) == ("PUT", f"/streams/{seeded[2]}")
    assert all(o["state"] == "active" for o in body["offers"])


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


def test_cancel_undoes_pending_removal(editor, stream):
    editor.remove_offer(stream.id, 18002)
    outcome = editor.cancel_stream(stream.id)
    assert active(outcome.stream) == {18001: 34, 18002: 33, 18003: 33}
    assert not stream_dirty(outcome.stream)


def test_removing_a_draft_deletes_the_link(editor, stream):
    editor.add_offer(stream.id, 18004)
    outcome = editor.remove_offer(stream.id, 18004)
    assert all(l.offer_id != 18004 for l in outcome.stream.links)
    assert active(outcome.stream) == {18001: 34, 18002: 33, 18003: 33}
    assert not stream_dirty(outcome.stream)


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


def test_add_conflicts_and_not_found(editor, stream, seeded):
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


def test_get_campaign_requires_prior_fetch(editor):
    with pytest.raises(NotFoundError, match="Fetch"):
        editor.get_campaign(1)
```

Run → FAIL (нет `EditorService`).

- [ ] **Step 3: Реализовать сервис**

`app/services/editor.py`:

```python
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ConflictError, NotFoundError
from app.keitaro.catalog import Catalog
from app.keitaro.client import KeitaroClient
from app.models import Campaign, Offer, Stream, StreamOffer
from app.services.state import EDITABLE_SCHEMA, stream_dirty
from app.services.weights import WeightItem, rebalance


@dataclass
class Outcome:
    stream: Stream
    notices: list[str] = field(default_factory=list)


class EditorService:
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
            if link.published:  # был в Keitaro, пропал: в архив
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
        else:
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
        self._db.flush()
        active = sorted((l for l in stream.links if not l.removed), key=lambda l: l.id)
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
        return Outcome(stream)

    def push_campaign(self, keitaro_id: int) -> Campaign:
        campaign = self.get_campaign(keitaro_id)
        dirty = [s for s in campaign.streams if stream_dirty(s)]
        if not dirty:
            raise ConflictError("Нет несохранённых изменений")
        for stream in dirty:
            self.push_stream(stream.id)
        return campaign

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
        self._db.flush()  # у новых привязок появляются id для стабильного порядка
        active = sorted((l for l in stream.links if not l.removed), key=lambda l: l.id)
        result = rebalance([WeightItem(l.id, l.share, l.pinned) for l in active])
        for link in active:
            link.share = result.shares[link.id]
            link.pinned = result.pins[link.id]
        if result.pins_released:
            return ["Все офферы потока были закреплены: закрепления сняты, доли выровнены"]
        return []
```

- [ ] **Step 4: Прогнать тесты**

Run: `.venv/bin/pytest tests/test_editor.py -v`
Expected: все passed. Если какой-то тест падает, чинить сервис, а не тест (тесты отражают спек §6 и §8).

---

### Task 7: HTTP API и приложение

**Files:**
- Modify: `app/schemas.py` (добавить схемы запросов/ответов)
- Create: `app/deps.py`, `app/api/__init__.py`, `app/api/catalog.py`, `app/api/campaigns.py`, `app/api/streams.py`, `app/main.py`, `tests/test_api.py`

**Interfaces:**
- Consumes: всё из Task 1–6.
- Produces: `app.main.create_app(*, client=None, session_factory=None, settings=None) -> FastAPI` и `app.main.app`; эндпоинты из спека §9.

- [ ] **Step 1: Дополнить схемы**

Добавить в конец `app/schemas.py`:

```python
class OfferInfo(BaseModel):
    id: int
    name: str
    country: list[str]


class RemoteCampaign(BaseModel):
    id: int
    name: str
    alias: str | None = None
    state: str | None = None


class CreateCampaignRequest(BaseModel):
    name: str
    geo: str | list[str]
    offer_id: int


class AddOfferRequest(BaseModel):
    offer_id: int


class CreatedStream(BaseModel):
    id: int
    name: str


class CreatedCampaign(BaseModel):
    id: int
    name: str
    alias: str | None = None
    admin_url: str


class CreateCampaignResponse(BaseModel):
    campaign: CreatedCampaign
    streams: list[CreatedStream]


class DefaultsInfo(BaseModel):
    domain: str
    group: str
    source: str


class MetaResponse(BaseModel):
    admin_url: str
    configured: bool
    defaults: DefaultsInfo | None = None
```

- [ ] **Step 2: Зависимости**

`app/deps.py`:

```python
from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.config import Settings
from app.errors import ConfigError
from app.keitaro.catalog import Catalog
from app.keitaro.client import KeitaroClient
from app.services.creator import CampaignCreator
from app.services.editor import EditorService


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_client(request: Request) -> KeitaroClient:
    client = request.app.state.client
    if client is None:
        raise ConfigError("KEITARO_API_KEY не задан: добавьте ключ в .env и перезапустите сервер")
    return client


def get_catalog(request: Request, _client: KeitaroClient = Depends(get_client)) -> Catalog:
    return request.app.state.catalog


def get_db(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def get_editor(
    db: Session = Depends(get_db),
    client: KeitaroClient = Depends(get_client),
    catalog: Catalog = Depends(get_catalog),
) -> EditorService:
    return EditorService(db, client, catalog)


def get_creator(
    client: KeitaroClient = Depends(get_client),
    catalog: Catalog = Depends(get_catalog),
    settings: Settings = Depends(get_settings),
) -> CampaignCreator:
    return CampaignCreator(client, catalog, settings)
```

- [ ] **Step 3: Роуты**

`app/api/__init__.py` пустой. `app/api/catalog.py`:

```python
from fastapi import APIRouter, Depends, Query, Request

from app.config import Settings
from app.deps import get_catalog, get_client, get_settings
from app.keitaro.catalog import Catalog
from app.keitaro.client import KeitaroClient
from app.schemas import DefaultsInfo, MetaResponse, OfferInfo, RemoteCampaign

router = APIRouter(prefix="/api")


@router.get("/meta")
def meta(request: Request, settings: Settings = Depends(get_settings)) -> MetaResponse:
    catalog: Catalog | None = request.app.state.catalog
    if catalog is None:
        return MetaResponse(admin_url=settings.admin_url, configured=False)
    defaults = catalog.resolve_defaults(
        settings.default_domain_id, settings.default_group_name, settings.default_source_name
    )
    return MetaResponse(
        admin_url=settings.admin_url,
        configured=True,
        defaults=DefaultsInfo(domain=defaults.domain_name, group=defaults.group_name, source=defaults.source_name),
    )


@router.get("/offers")
def search_offers(
    q: str = "", limit: int = Query(20, ge=1, le=100), catalog: Catalog = Depends(get_catalog)
) -> list[OfferInfo]:
    return [OfferInfo(**o) for o in catalog.search_offers(q, limit)]


@router.get("/campaigns")
def list_campaigns(client: KeitaroClient = Depends(get_client)) -> list[RemoteCampaign]:
    return [
        RemoteCampaign(id=c["id"], name=c.get("name") or "", alias=c.get("alias"), state=c.get("state"))
        for c in client.list_campaigns()
    ]
```

`app/api/campaigns.py`:

```python
from fastapi import APIRouter, Depends

from app.config import Settings
from app.deps import get_creator, get_editor, get_settings
from app.schemas import CampaignState, CreateCampaignRequest, CreateCampaignResponse
from app.services.creator import CampaignCreator
from app.services.editor import EditorService
from app.services.state import campaign_state

router = APIRouter(prefix="/api/campaigns")


@router.post("", status_code=201)
def create_campaign(body: CreateCampaignRequest, creator: CampaignCreator = Depends(get_creator)) -> CreateCampaignResponse:
    return CreateCampaignResponse(**creator.create(body.name, body.geo, body.offer_id))


@router.get("/{keitaro_id}")
def get_campaign(
    keitaro_id: int, editor: EditorService = Depends(get_editor), settings: Settings = Depends(get_settings)
) -> CampaignState:
    return campaign_state(editor.get_campaign(keitaro_id), settings.admin_url)


@router.post("/{keitaro_id}/fetch")
def fetch_campaign(
    keitaro_id: int, editor: EditorService = Depends(get_editor), settings: Settings = Depends(get_settings)
) -> CampaignState:
    return campaign_state(editor.fetch_campaign(keitaro_id), settings.admin_url)


@router.post("/{keitaro_id}/push")
def push_campaign(
    keitaro_id: int, editor: EditorService = Depends(get_editor), settings: Settings = Depends(get_settings)
) -> CampaignState:
    return campaign_state(editor.push_campaign(keitaro_id), settings.admin_url)
```

`app/api/streams.py`:

```python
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
```

- [ ] **Step 4: Приложение**

`app/main.py`:

```python
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session, sessionmaker

from app.api import campaigns, catalog, streams
from app.config import Settings, get_settings
from app.db import make_session_factory
from app.errors import AppError
from app.keitaro.catalog import Catalog
from app.keitaro.client import KeitaroClient, KeitaroError

STATIC_DIR = Path(__file__).parent / "static"


def create_app(
    *,
    client: KeitaroClient | None = None,
    session_factory: sessionmaker[Session] | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    if client is None and settings.keitaro_api_key:
        client = KeitaroClient(settings.api_base, settings.keitaro_api_key)

    app = FastAPI(title="Keitaro wrapper")
    app.state.settings = settings
    app.state.client = client
    app.state.catalog = Catalog(client, settings.catalog_ttl_seconds) if client else None
    app.state.session_factory = session_factory or make_session_factory(settings.database_url)

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status_code)

    @app.exception_handler(KeitaroError)
    async def _keitaro_error(_: Request, exc: KeitaroError):
        detail = f"{exc} {exc.body}" if exc.body else str(exc)
        return JSONResponse({"detail": detail}, status_code=502)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    app.include_router(catalog.router)
    app.include_router(campaigns.router)
    app.include_router(streams.router)
    if STATIC_DIR.exists():
        app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


app = create_app()
```

- [ ] **Step 5: Тесты API**

`tests/test_api.py`:

```python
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


def test_push_all(api, campaign_id, fake):
    stream = landing(api.post(f"/api/campaigns/{campaign_id}/fetch").json())
    api.post(f"/api/streams/{stream['id']}/offers", json={"offer_id": 18004})
    assert api.post(f"/api/campaigns/{campaign_id}/push").json()["dirty"] is False
    assert api.post(f"/api/campaigns/{campaign_id}/push").status_code == 409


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
    assert api.get("/api/offers").status_code == 503
    assert "KEITARO_API_KEY" in api.get("/api/offers").json()["detail"]
    assert api.get("/api/meta").json()["configured"] is False
```

Run: `.venv/bin/pytest -q`
Expected: все тесты проекта passed. Падение `test_missing_api_key_is_503` из-за `get_client` в `get_catalog`: исправить порядок зависимостей, а не тест.

---

### Task 8: Фронтенд (HTML + Alpine.js)

**Files:**
- Create: `app/static/index.html`, `app/static/app.js`, `app/static/style.css`
- Modify: `tests/test_api.py` (добавить проверку раздачи статики)

**Interfaces:**
- Consumes: HTTP API из Task 7.
- Produces: страница `/` с вкладками «Создать кампанию» и «Редактор».

- [ ] **Step 1: Тест раздачи статики**

Добавить в `tests/test_api.py`:

```python
def test_index_page_is_served(api):
    response = api.get("/")
    assert response.status_code == 200
    assert "Keitaro" in response.text
    assert api.get("/app.js").status_code == 200
```

Run → FAIL (404).

- [ ] **Step 2: `app/static/app.js`**

```javascript
const api = async (method, path, body) => {
  const response = await fetch(`/api${path}`, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data && data.detail;
    throw new Error(Array.isArray(detail) ? detail.map((d) => d.msg).join('; ') : detail || `HTTP ${response.status}`);
  }
  return data;
};

function offerPicker() {
  return {
    query: '',
    results: [],
    open: false,
    picked: null,
    timer: null,
    onInput() {
      this.picked = null;
      clearTimeout(this.timer);
      this.timer = setTimeout(() => this.search(), 250);
    },
    async search() {
      try {
        this.results = await api('GET', `/offers?limit=10&q=${encodeURIComponent(this.query)}`);
        this.open = true;
      } catch (e) {
        this.results = [];
      }
    },
    pick(offer) {
      this.picked = offer;
      this.query = `${offer.id} ${offer.name}`;
      this.open = false;
    },
    reset() {
      this.picked = null;
      this.query = '';
      this.results = [];
      this.open = false;
    },
  };
}

function app() {
  return {
    tab: 'create',
    busy: false,
    toast: null,
    meta: null,
    form: { name: '', geo: '' },
    created: null,
    campaigns: [],
    selected: '',
    state: null,

    async init() {
      this.meta = await api('GET', '/meta').catch((e) => (this.notify('error', e.message), null));
      await this.loadCampaigns();
    },

    notify(kind, text) {
      this.toast = { kind, text };
      clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => (this.toast = null), kind === 'error' ? 9000 : 5000);
    },

    async run(action) {
      this.busy = true;
      try {
        return await action();
      } catch (e) {
        this.notify('error', e.message);
      } finally {
        this.busy = false;
      }
    },

    async loadCampaigns() {
      this.campaigns = (await this.run(() => api('GET', '/campaigns'))) || [];
    },

    // ---- создаватор
    async createCampaign(picker) {
      const result = await this.run(() =>
        api('POST', '/campaigns', { name: this.form.name, geo: this.form.geo, offer_id: picker.picked.id }),
      );
      if (!result) return;
      this.created = result.campaign;
      this.form = { name: '', geo: '' };
      picker.reset();
      await this.loadCampaigns();
    },

    openInEditor(campaignId) {
      this.tab = 'editor';
      this.selected = String(campaignId);
      return this.fetchStreams(true);
    },

    // ---- редактор
    async fetchStreams(skipConfirm = false) {
      if (!this.selected) return;
      if (!skipConfirm && this.state && this.state.dirty && !confirm('Есть неопубликованные изменения. Fetch их сбросит. Продолжить?')) {
        return;
      }
      const state = await this.run(() => api('POST', `/campaigns/${this.selected}/fetch`));
      if (state) this.state = state;
    },

    async pushAll() {
      const state = await this.run(() => api('POST', `/campaigns/${this.selected}/push`));
      if (state) {
        this.state = state;
        this.notify('info', 'Изменения опубликованы в Keitaro');
      }
    },

    applyStream(updated) {
      this.state.streams = this.state.streams.map((s) => (s.id === updated.id ? updated : s));
      this.state.dirty = this.state.streams.some((s) => s.dirty);
      (updated.notices || []).forEach((text) => this.notify('info', text));
    },

    async streamAction(stream, method, path, body, okMessage) {
      const updated = await this.run(() => api(method, `/streams/${stream.id}${path}`, body));
      if (!updated) return;
      this.applyStream(updated);
      if (okMessage) this.notify('info', okMessage);
    },

    addOffer(stream, picker) {
      if (!picker.picked) return;
      const offerId = picker.picked.id;
      picker.reset();
      return this.streamAction(stream, 'POST', '/offers', { offer_id: offerId });
    },
    removeOffer(stream, offer) { return this.streamAction(stream, 'DELETE', `/offers/${offer.offer_id}`); },
    restoreOffer(stream, offer) { return this.streamAction(stream, 'POST', `/offers/${offer.offer_id}/restore`); },
    togglePin(stream, offer) {
      return this.streamAction(stream, offer.pinned ? 'DELETE' : 'POST', `/offers/${offer.offer_id}/pin`);
    },
    cancelStream(stream) { return this.streamAction(stream, 'POST', '/cancel'); },
    pushStream(stream) { return this.streamAction(stream, 'POST', '/push', undefined, 'Поток опубликован в Keitaro'); },

    get dirtyCount() {
      return this.state ? this.state.streams.filter((s) => s.dirty).length : 0;
    },
    get canCreate() {
      return this.form.name.trim() && this.form.geo.trim();
    },
  };
}
```

- [ ] **Step 3: `app/static/index.html`**

Страница с `<body x-data="app()" x-init="init()">`, подключение `https://cdn.jsdelivr.net/npm/alpinejs@3.14.1/dist/cdn.min.js` с `defer`, `style.css`, `app.js` (скрипты `app.js` подключается до Alpine, чтобы `app()` и `offerPicker()` были определены). Разметка:

```html
<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Обёртка над Keitaro</title>
  <link rel="stylesheet" href="/style.css">
  <script src="/app.js"></script>
  <script defer src="https://cdn.jsdelivr.net/npm/alpinejs@3.14.1/dist/cdn.min.js"></script>
</head>
<body x-data="app()" x-init="init()">
  <header class="top">
    <h1>Обёртка над Keitaro</h1>
    <nav>
      <button :class="{active: tab === 'create'}" @click="tab = 'create'">Создать кампанию</button>
      <button :class="{active: tab === 'editor'}" @click="tab = 'editor'">Редактор</button>
    </nav>
    <a x-show="meta" :href="meta && meta.admin_url" target="_blank" rel="noopener">Админка Keitaro ↗</a>
  </header>

  <div class="toast" :class="toast && toast.kind" x-show="toast" x-text="toast && toast.text" @click="toast = null"></div>

  <!-- Создаватор -->
  <main x-show="tab === 'create'" x-data="offerPicker()" class="card narrow">
    <h2>Новая кампания</h2>
    <template x-if="meta && meta.defaults">
      <p class="hint">Домен <b x-text="meta.defaults.domain"></b>, группа <b x-text="meta.defaults.group"></b>, источник <b x-text="meta.defaults.source"></b></p>
    </template>
    <label>Название <input id="name" x-model="form.name" placeholder="test_фамилия_campaign1"></label>
    <label>Гео <input id="geo" x-model="form.geo" placeholder="MX,AU,RO"></label>
    <label class="picker">Оффер
      <input id="offer" x-model="query" @input="onInput()" @focus="search()" @keydown.escape="open = false" placeholder="ID или название" autocomplete="off">
      <ul class="dropdown" x-show="open && results.length" @click.outside="open = false">
        <template x-for="o in results" :key="o.id">
          <li @click="pick(o)"><b x-text="o.id"></b> <span x-text="o.name"></span> <em x-text="o.country.join(', ')"></em></li>
        </template>
      </ul>
    </label>
    <button class="primary" id="create" :disabled="busy || !canCreate || !picked" @click="createCampaign($data)">Create</button>

    <div class="result" x-show="created">
      <p>Кампания создана: <b x-text="created && created.name"></b> (ID <span x-text="created && created.id"></span>)</p>
      <a :href="created && created.admin_url" target="_blank" rel="noopener">Открыть в Keitaro ↗</a>
      <button @click="openInEditor(created.id)">Открыть в редакторе</button>
    </div>
  </main>

  <!-- Редактор -->
  <main x-show="tab === 'editor'" class="editor">
    <div class="toolbar">
      <select x-model="selected" @change="state = null">
        <option value="">Выберите кампанию</option>
        <template x-for="c in campaigns" :key="c.id"><option :value="c.id" x-text="`${c.id} · ${c.name}`"></option></template>
      </select>
      <button @click="loadCampaigns()" title="Обновить список">↻</button>
      <button id="fetch" :disabled="busy || !selected" @click="fetchStreams()">Fetch streams</button>
      <button id="push-all" class="primary" :disabled="busy || !dirtyCount" @click="pushAll()">Push to Keitaro<span x-show="dirtyCount" x-text="` (${dirtyCount})`"></span></button>
    </div>

    <p class="hint" x-show="!state">Выберите кампанию и нажмите Fetch streams.</p>

    <template x-if="state">
      <div class="streams">
        <template x-for="stream in state.streams" :key="stream.id">
          <section class="stream" :class="{dirty: stream.dirty, muted: !stream.editable}" x-data="offerPicker()">
            <header>
              <h3><span x-text="`#${stream.position}`"></span> <span x-text="stream.name"></span></h3>
              <span class="badge" x-text="`${stream.type} · ${stream.schema}`"></span>
              <span class="badge warn" x-show="stream.dirty">не опубликован</span>
              <span class="badge" x-show="stream.editable" x-text="`Σ ${stream.total}%`"></span>
              <span class="spacer"></span>
              <template x-if="stream.dirty">
                <span class="actions">
                  <button @click="cancelStream(stream)" :disabled="busy">Cancel</button>
                  <button class="primary" @click="pushStream(stream)" :disabled="busy">Push</button>
                </span>
              </template>
            </header>

            <p class="hint" x-show="!stream.editable">Поток без офферов, содержимое не разбираем.</p>

            <table x-show="stream.editable && stream.offers.length">
              <thead><tr><th>ID</th><th>Оффер</th><th>Гео</th><th class="num">Доля</th><th></th></tr></thead>
              <tbody>
                <template x-for="offer in stream.offers" :key="offer.offer_id">
                  <tr :class="{removed: offer.removed, pending: offer.pending}">
                    <td x-text="offer.offer_id"></td>
                    <td x-text="offer.name"></td>
                    <td x-text="offer.country.join(', ')"></td>
                    <td class="num"><b x-text="`${offer.share}%`"></b></td>
                    <td class="row-actions">
                      <template x-if="!offer.removed">
                        <span>
                          <button class="pin" :class="{on: offer.pinned}" @click="togglePin(stream, offer)" :disabled="busy" :title="offer.pinned ? 'Открепить вес' : 'Закрепить вес'" x-text="offer.pinned ? '📌 Pinned' : 'Pin'"></button>
                          <button @click="removeOffer(stream, offer)" :disabled="busy">Remove</button>
                        </span>
                      </template>
                      <template x-if="offer.removed">
                        <button @click="restoreOffer(stream, offer)" :disabled="busy">Bring back</button>
                      </template>
                    </td>
                  </tr>
                </template>
              </tbody>
            </table>

            <div class="add picker" x-show="stream.editable">
              <input x-model="query" @input="onInput()" @focus="search()" @keydown.escape="open = false" placeholder="Добавить оффер: ID или название" autocomplete="off">
              <ul class="dropdown" x-show="open && results.length" @click.outside="open = false">
                <template x-for="o in results" :key="o.id">
                  <li @click="pick(o)"><b x-text="o.id"></b> <span x-text="o.name"></span> <em x-text="o.country.join(', ')"></em></li>
                </template>
              </ul>
              <button :disabled="busy || !picked" @click="addOffer(stream, $data)">Add</button>
            </div>
          </section>
        </template>
      </div>
    </template>
  </main>
</body>
</html>
```

Заметка по scope Alpine: в создавателе `x-data="offerPicker()"` на `<main>` вложен в корневой `app()`, поэтому `form`, `created`, `createCampaign` берутся из родителя, а `query/results/picked` из пикера; `createCampaign($data)` получает объект пикера.

- [ ] **Step 4: `app/static/style.css`**

Тёмная нейтральная тема на CSS-переменных (`--bg:#16181d; --card:#1f2229; --text:#e6e8ec; --muted:#8b93a1; --accent:#4caf68; --warn-bg:#3a3314; --warn:#e6c34a; --danger:#e5534b`), `body` с системным шрифтом. Обязательные правила:
- `.top` flex с `nav button.active` акцентной подсветкой; `.card.narrow` ширина до 560px, `label` блочные с полями на всю ширину; `.primary` зелёная кнопка; `button:disabled` приглушены и без курсора.
- `.stream` карточка с рамкой; **`.stream.dirty` жёлтый фон `--warn-bg` и жёлтая рамка**; `.stream.muted` приглушён; `.badge` маленькие плашки, `.badge.warn` жёлтая; `.spacer { flex: 1 }`.
- `table` на всю ширину; **`tr.removed` серый текст и `opacity: .55`**, доля `0%`; `tr.pending` слегка подсвечена жёлтым; `.num` выравнивание вправо; `.pin.on` акцентная рамка.
- `.picker { position: relative }` и `.dropdown` абсолютно позиционированный список (`z-index: 10`, фон карточки, рамка, максимальная высота 240px со скроллом, `li:hover` подсветка).
- `.toast` фиксирован сверху по центру, `.toast.error` красный фон, `.toast.info` зелёный.
- Адаптивность: при ширине < 720px `.toolbar` и `.stream header` переносятся (`flex-wrap: wrap`), таблица получает горизонтальный скролл.

- [ ] **Step 5: Прогнать тесты и открыть страницу**

Run: `.venv/bin/pytest -q` → все passed.
Run: `.venv/bin/uvicorn app.main:app --port 8000` (в фоне через preview/терминал), открыть `http://localhost:8000/`, убедиться, что страница рендерится без ошибок в консоли.

---

### Task 9: Живая проверка на эмуляторе

**Files:**
- Create: `scripts/smoke_live.py`, `.env` (локально, не в репозиторий)

**Interfaces:**
- Consumes: весь бэкенд.
- Produces: скрипт `python scripts/smoke_live.py --prefix test_<фамилия>_`, печатающий шаги и удаляющий созданную кампанию.

- [ ] **Step 1: Спросить у автора фамилию латиницей** для префикса `test_<фамилия>_` (используется во всех тестовых кампаниях в живом журнале).

- [ ] **Step 2: Положить ключ в `.env`**

Скопировать `.env.example` в `.env`, подставить ключ автора из админки Keitaro (кнопка «API ключ»), `chmod 600 .env`. Значение ключа не выводить в чат и логи.

- [ ] **Step 3: Применить миграции**

Run: `.venv/bin/alembic upgrade head`
Expected: создан `wrapper.db`, лог без ошибок.

- [ ] **Step 4: Написать `scripts/smoke_live.py`**

```python
"""Сквозной прогон на живом эмуляторе: создать кампанию, поправить потоки, удалить кампанию.

Запуск: .venv/bin/python scripts/smoke_live.py --prefix test_ivanov_
"""
import argparse
import tempfile
from pathlib import Path

from app.config import get_settings
from app.db import Base, make_engine, make_session_factory
from app.keitaro.catalog import Catalog
from app.keitaro.client import KeitaroClient
from app.services.creator import CampaignCreator
from app.services.editor import EditorService
from app.services.state import stream_dirty
import app.models  # noqa: F401


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prefix", required=True, help="префикс имени, например test_ivanov_")
    args = parser.parse_args()

    settings = get_settings()
    client = KeitaroClient(settings.api_base, settings.keitaro_api_key)
    catalog = Catalog(client, settings.catalog_ttl_seconds)
    offers = catalog.offers()[:4]
    first, extra = offers[0], offers[1]

    db_path = Path(tempfile.mkdtemp()) / "smoke.db"
    url = f"sqlite:///{db_path}"
    Base.metadata.create_all(make_engine(url))
    session = make_session_factory(url)()
    editor = EditorService(session, client, catalog)

    created = CampaignCreator(client, catalog, settings).create(f"{args.prefix}smoke", "AU,MX", first["id"])
    campaign_id = created["campaign"]["id"]
    print("создана кампания", campaign_id, created["campaign"]["admin_url"])
    try:
        campaign = editor.fetch_campaign(campaign_id)
        stream = next(s for s in campaign.streams if s.schema == "landings")
        print("fetch:", [(l.offer_id, l.share) for l in stream.links])

        editor.add_offer(stream.id, extra["id"])
        assert stream_dirty(stream)
        editor.push_stream(stream.id)
        print("после add+push в Keitaro:", [(o["offer_id"], o["share"]) for o in
              client.list_campaign_streams(campaign_id)[1]["offers"]])

        editor.remove_offer(stream.id, extra["id"])
        editor.push_stream(stream.id)
        editor.restore_offer(stream.id, extra["id"])
        editor.cancel_stream(stream.id)
        assert not stream_dirty(stream)
        print("OK: add / push / remove / bring back / cancel отработали")
    finally:
        client.delete_campaign(campaign_id)
        print("кампания", campaign_id, "удалена")


if __name__ == "__main__":
    main()
```

- [ ] **Step 5: Запустить смоук**

Run: `.venv/bin/python scripts/smoke_live.py --prefix test_<фамилия>_`
Expected: шаги печатаются, итог `OK: ...`, кампания удалена. Если эмулятор отвечает иначе, чем фейк (например, тип `group_id`, формат `offers` в потоке, поле `schema`), подправить `creator.py`/`editor.py` и добавить регрессионный тест в фейк.

- [ ] **Step 6: Прогон через UI в браузере**

Запустить `uvicorn`, в браузере: создать кампанию `test_<фамилия>_ui` (Geo `AU,MX`, оффер через автокомплит) → «Открыть в редакторе» → Add оффер (жёлтый поток, веса 50/50) → Cancel (белый) → Add + Push → Pin одного → Remove другого → Push → Bring back → Push. Сверить итог в админке Keitaro (`/admin/#!/campaign.editor/<id>`) и в «Журнале». Проверить консоль браузера на ошибки. Тестовую кампанию удалить в конце (через админку или `DELETE /campaigns/{id}` из скрипта).

---

### Task 10: README и финальная проверка

**Files:**
- Create: `README.md`

- [ ] **Step 1: Написать README**

Разделы (по-русски, команды в `bash`-блоках):
1. **Что это**: две части, ссылка на ТЗ, скриншоты-описание поведения.
2. **Стек и структура**: слои из спека §4.
3. **Требования**: Python 3.11+, доступ в интернет (Alpine с CDN и стенд).
4. **Установка и запуск**: `python3.11 -m venv .venv`, `source .venv/bin/activate`, `pip install -e ".[dev]"`, `cp .env.example .env`, где взять ключ (админка → «API ключ»), **миграции** `alembic upgrade head`, запуск `uvicorn app.main:app --reload`, адрес `http://localhost:8000`, Swagger `/docs`.
5. **Миграции**: как применить, откатить (`alembic downgrade -1`), создать новую (`alembic revision --autogenerate -m "..."`), смена БД через `DATABASE_URL` (Postgres).
6. **Как пользоваться**: сценарии создаватора и редактора, правила весов и закрепления, жёлтый поток, Cancel/Push, Bring back, что делает Fetch.
7. **Тесты**: `pytest`, описание фейка; живой смоук `scripts/smoke_live.py`.
8. **Решения и ограничения**: список из спека §2 и «решения, принятые самостоятельно».
9. **Как использовался ИИ** и **что не успел / что бы доделал**: черновики ответов для формы сдачи.

- [ ] **Step 2: Финальная проверка**

Run: `.venv/bin/pytest -q` → все passed.
Run: `git status --short` → убедиться, что `.env`, `wrapper.db`, `.venv` не попадают в список неотслеживаемых (игнорируются), коммитов нет (`git log` пуст).
Run: `grep -rn "KEITARO_API_KEY=" . --include="*" -I --exclude-dir=.venv --exclude-dir=.git | grep -v ".env"` → ключ нигде, кроме `.env`, не встречается; значение ключа не найдено в коде и документах.
Закрыть вкладку Chrome, открытую для чтения админки, и остановить dev-сервер.

---

## Self-Review (план против спека)

- §1–2 цель и границы: Task 7–8 (всё в объёме), ограничения в README (Task 10).
- §3 факты об эмуляторе: учтены в клиенте (`Api-Key`, PUT заменяет `offers`), фейке и смоуке (Task 3, 9).
- §4 архитектура: File Structure и Task 1–7.
- §5 модель данных и состояния: Task 4 (модели, миграция), Task 6 (`link_pending`, `stream_dirty`).
- §6 веса: Task 2.
- §7 создаватор: Task 5 (парсинг гео, шаги 1–3, откат).
- §8 операции: Task 6 (fetch, add, remove, restore, pin/unpin, cancel, push, push all) с тестами сценария из видео.
- §9 HTTP API: Task 7, коды ошибок покрыты `test_error_mapping`, `test_keitaro_failure_is_502`, `test_missing_api_key_is_503`.
- §10 интерфейс: Task 8.
- §11 конфиг: Task 1, `.env.example`.
- §12 тесты: Tasks 2–7, смоук Task 9.
- §13 поставка: Task 10.

Согласованность имён: `WeightItem/WeightResult.pins`, `Outcome(stream, notices)`, `EditorService.*_offer`, `stream_state/campaign_state`, `create_app(client=, session_factory=, settings=)`, `CampaignCreator(client, catalog, settings, alias_factory)`, `Catalog.resolve_defaults(domain_id, group_name, source_name)` используются одинаково во всех задачах.
