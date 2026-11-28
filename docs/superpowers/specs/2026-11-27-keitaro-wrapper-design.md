# Обёртка над Keitaro: дизайн

Дата: 2026-11-27. Статус: согласован с автором в чате, правки по ходу реализации фиксируются здесь же.

## 1. Цель

Веб-приложение поверх Admin API трекера Keitaro (в нашем случае эмулятора `keitaro-for-tests.etolegko.com`) из двух частей:

1. **Создаватор кампаний.** Принимает название, гео-код(ы) страны и ID оффера. Создаёт кампанию с двумя потоками (страна → Google, всё остальное → оффер), доменом, группой и источником.
2. **Редактор кампании.** Добавляет и удаляет офферы в потоках существующей кампании, пересчитывает веса, умеет закреплять вес, откатывать и публиковать изменения. Поведение описано в видео из ТЗ (`youtu.be/jNloscEWCjA`).

Стек по ТЗ: FastAPI + SQLAlchemy. Фронт: HTML + Alpine.js без сборки. Сдаётся публичным репозиторием с README по миграциям и запуску.

## 2. Не входит в объём

Авторизация в самой обёртке, статистика и клики, лендинги, ручное редактирование веса (только закрепление текущего), редактирование фильтров и редиректов, оффер в состоянии `disabled` внутри Keitaro (трактуется как активный), мультиаккаунтность.

## 3. Факты об эмуляторе

Источники: официальная схема `admin-api.docs.keitaro.io/openapi.json`, страница «Документация» самого стенда, чтение живого API.

- База: `{KEITARO_BASE_URL}/admin_api/v1`, ключ в заголовке `Api-Key`. Каждый видит только свои кампании.
- Поддержано: `/campaigns` (CRUD, enable/disable), `/campaigns/{id}/streams`, `/streams` (CRUD, enable/disable), `/offers` и `/offers/{id}`, `/groups?type=campaigns`, `/domains`, `/traffic_sources`. Справочники только для чтения.
- `POST /campaigns`: обязателен `name`. `POST /streams`: обязательны `campaign_id` и `name`.
- `PUT /streams/{id}`: поле `offers` **заменяет состав целиком**, `filters` заменяет фильтры целиком.
- `DELETE /campaigns/{id}` удаляет кампанию вместе с потоками, архива нет.
- Раздел «Журнал» стенда показывает каждый запрос обёртки, проверяющий видит тот же журнал. Поэтому приложение не шлёт лишних запросов и откатывает за собой неудачные создания.
- На стенде: 170 офферов, 1 домен (`kt-emulator.test`), группа и источник `FORTESTS`.
- Формат оффера в потоке: `{"offer_id": int, "share": int, "state": "active"|"disabled"}`. Фильтр: `{"name": "country", "mode": "accept", "payload": ["AU"]}`.

## 4. Архитектура

```
Браузер (Alpine) ──HTTP/JSON──> FastAPI (app/api) ──> services ──> KeitaroClient ──> Keitaro
                                                         │
                                                         └──> SQLAlchemy ──> SQLite (Postgres через DATABASE_URL)
```

Всё синхронное: `def`-эндпоинты (threadpool), `httpx.Client`, sync `Session`. Состояние редактора хранится на сервере, веса считает только сервер чистой функцией, фронт их лишь показывает.

Слои и границы:

| Модуль | Назначение | Зависит от |
|---|---|---|
| `app/config.py` | настройки из `.env` | pydantic-settings |
| `app/keitaro/client.py` | тонкий типизированный клиент API, `KeitaroError` | httpx |
| `app/keitaro/catalog.py` | кэш справочников и поиск офферов, резолв домена/группы/источника | client |
| `app/services/weights.py` | чистые функции расчёта весов | ничего |
| `app/services/creator.py` | создание кампании с откатом | client, catalog |
| `app/services/editor.py` | fetch / add / remove / restore / pin / cancel / push | client, catalog, models, weights |
| `app/api/*` | роуты, схемы ответов, маппинг ошибок | services |
| `app/static/*` | UI | только HTTP API |

## 5. Модель данных

SQLAlchemy 2.0, миграции Alembic (`0001_initial`).

- **campaigns**: `id`, `keitaro_id` (уникальный), `name`, `alias`, `fetched_at`.
- **streams**: `id`, `campaign_id` → campaigns (CASCADE), `keitaro_id` (уникальный), `name`, `type`, `schema`, `position`.
- **offers** (кэш офферов, о которых знает обёртка): `id` = ID оффера в Keitaro, `name`, `country` (JSON-список).
- **stream_offers** (привязки): `id`, `stream_id` → streams (CASCADE), `offer_id` → offers, `share` int, `pinned` bool, `removed` bool, `published` bool, `published_share` int null. Уникальность `(stream_id, offer_id)`.

Состояния привязки:

| removed | published | Смысл | Цвет в UI |
|---|---|---|---|
| нет | да | оффер есть и в Keitaro, и в обёртке | обычный |
| нет | нет | добавлен, ещё не опубликован | жёлтый |
| да | да | удалён в обёртке, в Keitaro ещё есть | жёлтый |
| да | нет | в архиве, в Keitaro его нет | серый, 0% |

Поток **редактируемый**, если `schema == "landings"`. Остальные потоки (например, редирект на Google) показываются карточкой без деталей и без кнопок, фильтры и редиректы не разбираются.

Поток **жёлтый (dirty)**, если у любой привязки: `removed=нет и (published=нет или share != published_share)` либо `removed=да и published=да`. Флаг не хранится, вычисляется.

## 6. Расчёт весов (`weights.py`)

Вход: активные привязки потока (стабильно упорядочены по `id`) с полями `share`, `pinned`. Выход: новые доли и флаг `pins_released`.

1. `free` = активные незакреплённые, `pinned` = закреплённые.
2. Если `free` пуст, а активные есть: закрепления снимаются, `free` = все активные, `pins_released = true`.
3. `remainder = max(0, 100 − sum(share закреплённых))`.
4. `base, extra = divmod(remainder, len(free))`. Первые `extra` из `free` получают `base+1`, остальные `base`.

Свойства (проверяются тестами): сумма долей = 100, когда `free` непуст и закреплённые ≤ 100; доли `free` отличаются не более чем на 1; закреплённые не меняются; результат детерминирован.

Перерасчёт вызывается после: add, remove, restore, unpin. Pin доли не меняет. Fetch берёт доли из Keitaro как есть.

## 7. Создаватор

Вход: `name` (1–255 символов после trim), `geo` (строка `MX,AU,RO` или список; разделители запятая, `;`, пробел; приводится к верхнему регистру, каждый код `^[A-Z]{2}$`, дубликаты убираются, минимум один), `offer_id` (должен существовать в каталоге).

Параметры кампании:
- домен: `DEFAULT_DOMAIN_ID` или первый активный домен каталога;
- группа: `DEFAULT_GROUP_NAME` (по умолчанию `FORTESTS`);
- источник: `DEFAULT_SOURCE_NAME` (по умолчанию `FORTESTS`);
- alias: случайные 6 символов `[a-z0-9]`; тип ротации `position`; состояние `active`.

Шаги:
1. `POST /campaigns`.
2. `POST /streams`: имя `Geo <коды>`, `type=regular`, `schema=redirect`, `action_type=http`, `action_payload=https://google.com`, `position=1`, `filters=[{name: country, mode: accept, payload: geo}]`.
3. `POST /streams`: имя `Offers`, `type=default`, `schema=landings`, `position=2`, `offers=[{offer_id, share: 100, state: active}]`.

Если шаг 2 или 3 упал, выполняется `DELETE /campaigns/{id}` (поток удаляется вместе с кампанией), ошибка возвращается с пометкой, удалось ли откатить. Локальная БД создателем не пишется, редактор подтягивает кампанию через Fetch.

Ответ: `{campaign: {id, name, alias, admin_url}, streams: [{id, name}]}`.

## 8. Редактор: операции

Все операции возвращают актуальное состояние потока (`StreamState`) с полем `notices`.

- **Fetch** (`POST /api/campaigns/{kid}/fetch`): читает кампанию и потоки из Keitaro и приводит БД к их состоянию, несохранённые правки сбрасываются.
  - Потоки: upsert по `keitaro_id`, потоки, которых в Keitaro больше нет, удаляются из БД.
  - Привязки оффера, который есть в Keitaro: `removed=нет, published=да, share=published_share=доля Keitaro`, закрепление сохраняется.
  - Привязка, которой в Keitaro нет: была опубликована (`published=да`) → становится архивной (`removed=да, published=нет, share=0, pinned=нет`); была черновиком (`published=нет, removed=нет`) → удаляется; уже архивная остаётся.
  - Новые офферы получают имя и страны из каталога.
- **Add** (`POST /api/streams/{id}/offers {offer_id}`): оффер должен быть в каталоге, поток редактируемый. Если привязка есть и активна → 409. Если удалённая (`removed=да`) → ведёт себя как Restore. Иначе создаётся привязка `published=нет`, затем перерасчёт.
- **Remove** (`DELETE .../offers/{offer_id}`): привязка должна быть активной. Черновик (`published=нет`) удаляется целиком. Опубликованная: `removed=да, share=0, pinned=нет`, перерасчёт.
- **Restore / Bring back** (`POST .../offers/{offer_id}/restore`): привязка должна быть удалённой (`removed=да`, неважно, опубликовано удаление или нет). `removed=нет, share=0`, перерасчёт (оффер становится незакреплённым).
- **Pin / Unpin** (`POST|DELETE .../offers/{offer_id}/pin`): Pin допустим только для активной незакреплённой привязки и только если останется хотя бы один незакреплённый активный оффер, иначе 409. Unpin снимает флаг и делает перерасчёт.
- **Cancel** (`POST /api/streams/{id}/cancel`): откат к снимку Keitaro. Черновики удаляются; `removed=да, published=да` → `removed=нет, share=published_share`; активные опубликованные получают `share=published_share`.
- **Push** (`POST /api/streams/{id}/push`, `POST /api/campaigns/{kid}/push` для всех жёлтых): `PUT /streams/{keitaro_id}` с `offers = [{offer_id, share, state: active}]` для всех активных привязок. После успешного ответа активные получают `published=да, published_share=share`, удалённые становятся архивными (`published=нет`). При ошибке API БД не меняется. Поток без изменений публиковать нельзя (409). Перед записью поток читается из Keitaro (`GET /streams/{id}`) и сверяется со снимком (`published_share` опубликованных привязок): если его изменили или удалили в Keitaro после Fetch, возвращается 409 с описанием изменений и ничего не пишется. Общий Push сначала сверяет все потоки и только потом пишет.

Перерасчёт, снимающий закрепления, добавляет в `notices` сообщение.

## 9. HTTP API

```
GET    /healthz
GET    /api/meta                       defaults (домен/группа/источник), admin_url
GET    /api/offers?q=&limit=20         поиск по ID и названию → [{id, name, country}]
GET    /api/campaigns                  кампании из Keitaro, новые сверху
POST   /api/campaigns                  создаватор
GET    /api/campaigns/{kid}            состояние из локальной БД (404, если не было Fetch)
POST   /api/campaigns/{kid}/fetch
POST   /api/campaigns/{kid}/push
POST   /api/streams/{id}/offers
DELETE /api/streams/{id}/offers/{offer_id}
POST   /api/streams/{id}/offers/{offer_id}/restore
POST   /api/streams/{id}/offers/{offer_id}/pin
DELETE /api/streams/{id}/offers/{offer_id}/pin
POST   /api/streams/{id}/cancel
POST   /api/streams/{id}/push
```

`CampaignState`: `{campaign, streams: [StreamState], dirty: bool}`.
`StreamState`: `{id, keitaro_id, name, type, schema, position, editable, dirty, total, offers: [...], notices: []}`.
Оффер в потоке: `{offer_id, name, country, share, pinned, removed, pending: "added"|"removed"|"changed"|null, published_share}`. Порядок: активные по `id` привязки, затем архивные.

Ошибки: `404` нет сущности, `409` нарушение правила (оффер уже в потоке, нечего публиковать, нельзя закрепить последний, поток изменён в Keitaro после загрузки), `422` валидация, `502` ошибка Keitaro (в `detail` код и тело ответа апстрима), `503` не настроен ключ. Тело ошибки: `{"detail": "..."}`.

## 10. Интерфейс

Одна страница, две вкладки.

- **Создать кампанию**: поля «Название», «Гео» (свой выпадающий список с чекбоксами и поиском, 249 стран, выбранные показаны плашками; на сервер уходит массив кодов), «Оффер» с автокомплитом (debounce 250 мс, по ID и названию, показывает страны оффера); кнопка «Создать кампанию». Все подписи по-русски, в видео им соответствуют Create, Fetch streams, Push, Cancel, Remove, Bring back, Pin. Выпадающие списки собственные (без нативных `<select>`), с анимациями и управлением с клавиатуры. После успеха блок с ID кампании, ссылкой в админку Keitaro и кнопкой «Открыть в редакторе».
- **Редактор**: выбор кампании из списка, кнопки **Fetch streams** (с подтверждением, если есть жёлтые потоки) и **Push to Keitaro** (активна, когда есть жёлтые). Карточки потоков по порядку позиции: у редактируемого таблица офферов (ID, название, страны, доля %, кнопка закрепления, Remove), удалённые серые со 0% и кнопкой Bring back; под таблицей поиск оффера с кнопкой Add; жёлтый фон и кнопки Cancel / Push у несохранённого потока; сумма долей в заголовке. Нередактируемые потоки: имя и тип без деталей.
- Ошибки и `notices` показываются в уведомлении сверху. Alpine подключается с CDN (зафиксированная версия).

## 11. Конфигурация

`.env` (образец в `.env.example`, сам `.env` в `.gitignore`):

```
KEITARO_BASE_URL=https://keitaro-for-tests.etolegko.com
KEITARO_API_KEY=
DATABASE_URL=sqlite:///./wrapper.db
DEFAULT_DOMAIN_ID=
DEFAULT_GROUP_NAME=FORTESTS
DEFAULT_SOURCE_NAME=FORTESTS
CATALOG_TTL_SECONDS=300
```

Ключ нигде не логируется и не отдаётся наружу.

## 12. Тестирование

- `test_weights.py`: табличные случаи и свойства из раздела 6.
- Фейковый Keitaro на `httpx.MockTransport` с семантикой эмулятора (замена офферов при PUT, каскадное удаление кампании).
- `test_creator.py`: успешный путь, валидация гео, откат при падении шага 2 и 3.
- `test_editor.py`: все операции раздела 8, включая сценарий из видео (3 → 4 оффера по 25%, Cancel, Remove + Push + Bring back, удаление в Keitaro и повторный Fetch, закрепление 25% и возврат оффера).
- `test_api.py`: роуты через `TestClient` с подменой клиента и БД, коды ошибок.
- `test_migrations.py`: `alembic upgrade head` на временной БД, схема совпадает с моделями.
- `scripts/smoke_live.py`: необязательный прогон на живом эмуляторе с префиксом имени из аргумента, в конце удаляет созданную кампанию.

## 13. Поставка

Репозиторий с `README.md`: требования (Python 3.11+), установка, `.env`, `alembic upgrade head`, запуск `uvicorn app.main:app`, тесты, описание сценариев, ограничения. Ничего не коммитится автором без отдельной просьбы.
