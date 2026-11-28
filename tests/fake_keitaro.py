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
        """Все подходящие запросы начиная с (skip+1)-го отвечают ошибкой."""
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
            "id": sid,
            "campaign_id": campaign_id,
            "name": name,
            "type": type,
            "schema": schema,
            "position": position,
            "state": "active",
            "filters": [],
            "offers": [],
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
        def ok(data):
            return httpx.Response(200, json=data)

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
                body["campaign_id"],
                body["name"],
                schema=body.get("schema", "landings"),
                type=body.get("type", "regular"),
                position=body.get("position"),
                offers=offers,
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
