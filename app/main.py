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


class NoCacheStaticFiles(StaticFiles):
    """Браузер перепроверяет статику при каждой загрузке, чтобы после правок не оставался старый CSS/JS."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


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
        app.mount("/", NoCacheStaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


app = create_app()
