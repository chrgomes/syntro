import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .db import Base, engine
from .alerts import scheduler
from .routers import account, admin, alerts, contact, journal, market, overview, portfolio, predictor, public, tax, tools

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.auto_create_tables:
        Base.metadata.create_all(engine)
    scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(
    title="SYNTRO Capital API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None if settings.is_production else "/api/docs",
    openapi_url=None if settings.is_production else "/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Frame-Options", "DENY")
    if request.url.path.startswith("/api/admin") or request.url.path.startswith("/api/contact"):
        response.headers["Cache-Control"] = "no-store"
    return response


app.include_router(public.router)
app.include_router(contact.router)
app.include_router(admin.router)
app.include_router(account.router)
app.include_router(predictor.router)
app.include_router(market.router)
app.include_router(portfolio.router)
app.include_router(alerts.router)
app.include_router(tax.router)
app.include_router(journal.router)
app.include_router(overview.router)
app.include_router(tools.router)


@app.get("/api/health", tags=["meta"])
def health():
    return {"status": "ok"}
