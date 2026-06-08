from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.database import init_db
from app.routers import alerts, analytics, check, data, metrics, rules, sources


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Anomaly Detection Service",
    description="REST API for metric ingestion, anomaly detection, and analytics",
    version="1.0.0",
    lifespan=lifespan,
)


@app.exception_handler(HTTPException)
def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    if isinstance(exc.detail, dict):
        return JSONResponse(status_code=exc.status_code, content=exc.detail)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail, "code": "error"})

app.include_router(sources.router)
app.include_router(metrics.router)
app.include_router(data.router)
app.include_router(rules.router)
app.include_router(check.router)
app.include_router(alerts.router)
app.include_router(analytics.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
