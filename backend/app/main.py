"""FastAPI application entry point."""

from fastapi import FastAPI

from app.api.health import router as health_router
from app.settings import Settings

app = FastAPI(title=Settings().app_name)
app.include_router(health_router, prefix="/api")
